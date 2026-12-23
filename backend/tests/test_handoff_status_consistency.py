"""11-18 事故：管理员看到「制作检查：检查中」，但 8 个镜头其实都已转人工。

三处各说各话：

1. `present()` 只看数据库原始状态 `running`，就把「没有 quality.json / unchecked」
   兜底成 `checking` —— 制作检查明明已经停下等人了；
2. 任务被取消时 `CancelledError` 分支无条件写 `failed`，把已转人工的片子写成「生成失败」；
3. 协调器没有「所有剩余镜头都转人工就停机」的闸门，`handoff_shot()` 之后的 worker
   继续改同一批镜头、继续被工具拒绝，10:53–12:16 空转了 1518 次模型调用。

这里钉住修复；先写这些用例再改实现（tests/test.md 的规矩）。
"""

import asyncio
import contextlib
import json
import sqlite3
from pathlib import Path

import pytest

from services.daily_courses import videos
from services.explainer_video.lab.director.stages import parallel


VIDEO_ID = "v-c1"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(videos, "root", lambda: tmp_path)
    monkeypatch.setattr(videos, "pause_path", lambda: tmp_path / ".paused")
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE daily_course_videos (course_id TEXT, id TEXT, status TEXT, "
        "stage TEXT, progress REAL, note TEXT, error TEXT, result TEXT, "
        "review_note TEXT, reviewed_at TEXT, created_at TEXT, updated_at TEXT)"
    )

    @contextlib.contextmanager
    def fake_db():
        yield conn

    monkeypatch.setattr(videos.database, "get_db", fake_db)
    monkeypatch.setattr(videos, "_TASKS", {})
    monkeypatch.setattr(
        videos.repo,
        "get_course",
        lambda cid: {"id": cid, "date": "2026-11-18", "status": "ready"},
    )
    return tmp_path, conn


def _insert(conn, status="running"):
    now = videos.repo.utcnow()
    conn.execute(
        "INSERT INTO daily_course_videos(course_id,id,status,stage,progress,note,error,"
        "result,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            "c1",
            VIDEO_ID,
            status,
            "agent_film",
            0.55,
            "逐镜完成全片、跨镜审查并导出",
            "",
            "{}",
            now,
            now,
        ),
    )
    conn.commit()


def _handed_over_session(root, shots=("s2", "s3", "s4")):
    """制作现场：全部剩余镜头都已转人工、且都没有过审。"""
    visual = root / VIDEO_ID / "agent" / "visual"
    visual.mkdir(parents=True, exist_ok=True)
    state = {
        "status": "needs_human_visual_judgement",
        "shot_reviews": {sid: {"pass": False, "blockers": []} for sid in shots},
        "handoff": {sid: {"shot_id": sid, "version": 15} for sid in shots},
        "admin_attention": [],
    }
    (visual / "visual-session.json").write_text(
        json.dumps(state, ensure_ascii=False), encoding="utf-8"
    )
    return state


def test_present_does_not_say_checking_when_all_shots_are_handed_over(env):
    """没有 quality.json + DB=running 不能再显示「检查中」：现场已经停下等人了。"""
    root, conn = env
    _insert(conn)
    _handed_over_session(root)
    out = videos.present("c1")
    assert out["status"] == "needs_admin"
    assert out["status_label"] == "需要人工处理"
    assert out["quality"]["status"] != "checking"
    assert out["quality"]["status"] == "needs_admin"


def test_present_still_says_checking_while_a_real_run_is_active(env):
    """没有转人工时，运行中的任务仍显示「检查中」，不能把兜底整个删掉。"""
    root, conn = env
    _insert(conn)
    visual = root / VIDEO_ID / "agent" / "visual"
    visual.mkdir(parents=True, exist_ok=True)
    (visual / "visual-session.json").write_text(
        json.dumps({"status": "producing_film", "shot_reviews": {}, "handoff": {}}),
        encoding="utf-8",
    )
    out = videos.present("c1")
    assert out["status"] == "rendering"
    assert out["quality"]["status"] == "checking"


def test_cancelling_a_handed_over_run_stays_needs_admin(env, monkeypatch):
    """优雅停机/服务重启不能把已转人工的片子重新写成「生成失败」。"""
    root, conn = env
    _insert(conn, status="queued")
    _handed_over_session(root)

    async def cancelled(*args, **kwargs):
        raise asyncio.CancelledError()

    monkeypatch.setattr(videos, "_work", cancelled)

    async def scenario():
        with pytest.raises(asyncio.CancelledError):
            await videos._run("c1", VIDEO_ID)

    asyncio.run(scenario())
    assert (
        conn.execute(
            "SELECT status FROM daily_course_videos WHERE course_id='c1'"
        ).fetchone()[0]
        == "needs_admin"
    )


def test_cancelling_a_normal_run_still_fails(env, monkeypatch):
    """没转人工的正常任务被取消仍是 failed，语义不能被放宽。"""
    root, conn = env
    _insert(conn, status="queued")
    visual = root / VIDEO_ID / "agent" / "visual"
    visual.mkdir(parents=True, exist_ok=True)
    (visual / "visual-session.json").write_text(
        json.dumps({"status": "producing_film", "shot_reviews": {}, "handoff": {}}),
        encoding="utf-8",
    )

    async def cancelled(*args, **kwargs):
        raise asyncio.CancelledError()

    monkeypatch.setattr(videos, "_work", cancelled)

    async def scenario():
        with pytest.raises(asyncio.CancelledError):
            await videos._run("c1", VIDEO_ID)

    asyncio.run(scenario())
    assert (
        conn.execute(
            "SELECT status FROM daily_course_videos WHERE course_id='c1'"
        ).fetchone()[0]
        == "failed"
    )


def test_handoff_gate_only_fires_when_every_remaining_shot_is_handed_over():
    """闸门不能被单个转人工镜头误触发，也不能漏掉已接受/已过审的旧 handoff。"""
    state = {
        "handoff": {"s2": {}, "s3": {}, "s9": {}},
        "shot_reviews": {
            "s2": {"pass": False},
            "s3": {"pass": False},
            "s9": {"pass": True},  # 管理员已接受：不再是未解决的人工项
        },
    }
    assert parallel.should_stop_for_handoff(["s2", "s3"], state) is True
    assert parallel.should_stop_for_handoff(["s2", "s3", "s9"], state) is False
    assert parallel.should_stop_for_handoff(["s2", "s5"], state) is False
    assert parallel.should_stop_for_handoff([], state) is False
    assert (
        parallel.should_stop_for_handoff(["s2"], {"handoff": {}, "shot_reviews": {}})
        is False
    )


def test_film_exits_without_dispatching_when_all_shots_are_handed_over(monkeypatch):
    """续跑一部已全部转人工的片子：直接确定性收尾，绝不再拉起 worker 烧模型。"""
    state = {
        "status": "needs_human_visual_judgement",
        "handoff": {"s2": {}, "s3": {}},
        "shot_reviews": {"s2": {"pass": False}, "s3": {"pass": False}},
    }
    persisted = []

    class FakeSession:
        def __init__(self, *a, **k):
            self.state = state
            self.folder = Path("/tmp/fake-visual")

        def film_status(self):
            return {"remaining": ["s2", "s3"], "shots": []}

        def persist(self):
            persisted.append(dict(self.state))

    @contextlib.contextmanager
    def fake_lock(folder):
        yield None

    called = []

    async def must_not_run(*a, **k):
        called.append("run_film")
        return {"status": "film_ready_for_human_review"}

    monkeypatch.setattr(parallel, "VisualSession", FakeSession)
    monkeypatch.setattr(parallel, "check_budget_headroom", lambda *a, **k: None)
    monkeypatch.setattr(parallel, "RunLock", fake_lock)
    monkeypatch.setattr(parallel, "run_film", must_not_run)

    out = asyncio.run(
        parallel.film(Path("/tmp/fake-visual"), Path("/tmp/fake-editorial"))
    )
    assert out["status"] == "needs_human_visual_judgement"
    assert not called
    assert persisted
    assert state["status"] == "needs_human_visual_judgement"
