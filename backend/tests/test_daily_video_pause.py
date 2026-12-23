"""11-17 事故：管理员说「把视频生成都断一下」，后台却还在密集调用大模型。

当时根本没有停止入口：改数据库状态只会让 report() 的 expect=("running",) 写不进去，
内存里的 asyncio.Task 仍在跑，服务重启还会把它恢复成 queued。这里钉住四件事：

1. 暂停开关是持久的（重启后仍然生效）；
2. 停止时把所有 queued/running 落库为 canceled，并真正取消内存里的 Task；
3. queue / resume / _retry_at_tail / start_background 在暂停期间都不许拉起任何任务；
4. 解除暂停不会自动复活已取消的任务。
"""

import asyncio
import contextlib
import json
import sqlite3

import pytest

from services.daily_courses import videos


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(videos, "root", lambda: tmp_path)
    # conftest 已把开关隔离到每个测试自己的临时目录；这里显式对齐到同一目录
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
    return tmp_path, conn


def _insert(conn, course_id, status):
    conn.execute(
        "INSERT INTO daily_course_videos(course_id,id,status,note,error,updated_at) "
        "VALUES(?,?,?,?,?,?)",
        (course_id, f"v-{course_id}", status, "", "", "2026-11-17T00:00:00+00:00"),
    )
    conn.commit()


def _run(coro):
    return asyncio.run(coro)


def test_pause_flag_survives_a_new_process(env):
    tmp_path, _ = env
    assert videos.pipeline_paused() is False
    videos.set_pipeline_paused(True, "管理员暂停：等待直接渲染验证")
    assert videos.pipeline_paused() is True
    assert "直接渲染" in videos.pause_state()["reason"]
    assert (tmp_path / ".paused").is_file()
    # 新进程/新模块实例读同一份文件，仍然静止
    assert videos.pipeline_paused() is True
    videos.set_pipeline_paused(False)
    assert videos.pipeline_paused() is False
    assert not (tmp_path / ".paused").exists()


def test_stop_all_cancels_rows_and_running_tasks(env):
    _, conn = env
    for course_id, status in (
        ("c-running", "running"),
        ("c-queued", "queued"),
        ("c-failed", "failed"),
        ("c-admin", "needs_admin"),
        ("c-review", "pending_review"),
    ):
        _insert(conn, course_id, status)

    async def scenario():
        task = asyncio.get_running_loop().create_task(asyncio.sleep(60))
        videos._TASKS["c-running"] = task
        out = await videos.stop_all("管理员暂停：等待直接渲染验证")
        await asyncio.sleep(0)
        return out, task

    out, task = _run(scenario())
    assert out["canceled"] == 2
    assert out["tasks_cancelled"] == 1
    assert task.cancelled()
    assert not videos._TASKS
    rows = {
        row["course_id"]: row["status"]
        for row in conn.execute("SELECT course_id,status FROM daily_course_videos")
    }
    assert rows == {
        "c-running": "canceled",
        "c-queued": "canceled",
        "c-failed": "failed",
        "c-admin": "needs_admin",
        "c-review": "pending_review",
    }
    assert videos.pipeline_paused() is True
    state = videos.pause_state()
    assert state["active"]["running"] == 0 and state["active"]["queued"] == 0


def test_automatic_entry_points_stay_stopped_while_paused(env):
    """暂停挡的是后台自动拉起：定时回到队尾、重启恢复、卡片完成后的自动入队。"""
    _, conn = env
    _insert(conn, "c1", "failed")
    videos.set_pipeline_paused(True, "manual render test")
    videos._retry_at_tail("c1", "v-c1")
    videos._requeue("c1", "v-c1", 1)
    videos.start_background()
    assert (
        conn.execute(
            "SELECT status FROM daily_course_videos WHERE course_id='c1'"
        ).fetchone()[0]
        == "failed"
    )
    assert not videos._TASKS


def _resumable_course(env, monkeypatch):
    """一部有可恢复进度、但不需要真实模型/网络的视频。"""
    tmp_path, conn = env
    _insert(conn, "c1", "failed")
    monkeypatch.setattr(
        videos.repo,
        "get_course",
        lambda cid: {"id": cid, "date": "2026-11-17", "status": "ready"},
    )
    monkeypatch.setattr(videos, "_generator_of", lambda v: "legacy")
    monkeypatch.setattr(videos.repo, "add_event", lambda *a, **k: None)
    (tmp_path / "v-c1").mkdir(exist_ok=True)
    (tmp_path / "v-c1" / "materials.json").write_text("{}", encoding="utf-8")

    async def noop(*args, **kwargs):
        return None

    monkeypatch.setattr(videos, "_run", noop)
    return conn


def test_admin_resume_is_not_blocked_by_the_global_pause(env, monkeypatch):
    """11-17：管理员把 s1/s4 都点了接受，自动续跑却被「停止后台生成」挡成 409，
    会话写进去了、数据库没更新，页面还显示旧的失败文案。管理员明确点的按钮必须能生效。
    """
    conn = _resumable_course(env, monkeypatch)
    videos.set_pipeline_paused(True, "manual render test")
    out = _run(_resume_now())
    assert out["status"] == "queued"
    assert (
        conn.execute(
            "SELECT error FROM daily_course_videos WHERE course_id='c1'"
        ).fetchone()[0]
        == ""
    )


async def _resume_now():
    return videos.resume("c1")


@pytest.mark.parametrize("notes", ["旧审核说明", ["旧审核说明"]])
def test_resume_quality_notes_never_leave_a_fake_queue(env, monkeypatch, notes):
    tmp_path, _ = env
    _resumable_course(env, monkeypatch)
    path = tmp_path / "v-c1" / "quality.json"
    path.write_text(json.dumps({"status": "blocked", "notes": notes}), encoding="utf-8")

    async def scenario():
        out = videos.resume("c1")
        assert out["status"] == "queued" and "c1" in videos._TASKS

    _run(scenario())
    assert "旧审核说明" in str(json.loads(path.read_text())["notes"])


@pytest.mark.parametrize("previous_key", ["same-key", "different-key"])
def test_editorial_stall_only_stops_for_the_same_checkpoint(
    env, monkeypatch, previous_key
):
    from services.daily_courses import agent_videos

    _, conn = env
    run_video = videos._run
    _resumable_course(env, monkeypatch)
    # Simulate a queued attempt with this exact block already recorded by its predecessor.
    conn.execute(
        "update daily_course_videos set status='queued', stage='agent_story', result=?",
        (json.dumps({"editorial_stall_key": previous_key}),),
    )
    conn.commit()
    monkeypatch.setattr(videos, "_SEM", None)
    scheduled = []
    monkeypatch.setattr(videos, "_retry_at_tail", lambda *args: scheduled.append(args))
    monkeypatch.setattr(agent_videos, "reports", lambda *args, **kw: None)

    async def blocked(*args):
        raise agent_videos.EditorialStalled("same-key", "镜头 s4：有一个数字不在引文中")

    # _resumable_course replaces _run for queue tests; this case exercises the real scheduler.
    monkeypatch.setattr(videos, "_run", run_video)
    monkeypatch.setattr(videos, "_work", blocked)
    _run(videos._run("c1", "v-c1"))
    video = videos.get("c1")
    assert video["status"] == "failed"
    assert "s4" in video["error"]
    assert video["result"]["editorial_stall_key"] == "same-key"
    if previous_key == "same-key":
        assert video["result"]["editorial_retry_stopped"] is True
        assert "停止自动重试" in video["note"]
        assert not scheduled
    else:
        assert not video["result"].get("editorial_retry_stopped")
        assert scheduled == [("c1", "v-c1")]


def test_stalled_checkpoint_stops_restart_retry_but_allows_manual_resume(
    env, monkeypatch
):
    _, conn = env
    _resumable_course(env, monkeypatch)
    conn.execute(
        "update daily_course_videos set result=?",
        (
            json.dumps(
                {"editorial_stall_key": "same-key", "editorial_retry_stopped": True}
            ),
        ),
    )
    conn.commit()

    async def scenario():
        videos.start_background()
        await asyncio.sleep(0)
        assert not videos._TASKS and videos.get("c1")["status"] == "failed"
        out = videos.resume("c1")
        assert out["status"] == "queued"
        assert "editorial_retry_stopped" not in out["result"]

    _run(scenario())


def test_resume_archives_accepted_blocking_issues(env, monkeypatch):
    """续跑后不能再把管理员已经接受过的 s4/s1 旧审片意见当成当前阻塞项显示。"""
    tmp_path, _ = env
    _resumable_course(env, monkeypatch)
    quality = {
        "status": "blocked",
        "generator": "agent",
        "blocking_issues": ["s4 数字叠压；s1 没有推近"],
        "gates": {},
    }
    (tmp_path / "v-c1" / "quality.json").write_text(
        json.dumps(quality, ensure_ascii=False), encoding="utf-8"
    )
    videos.set_pipeline_paused(True, "manual render test")
    _run(_resume_now())
    data = json.loads((tmp_path / "v-c1" / "quality.json").read_text())
    assert data["blocking_issues"] == []
    assert data["status"] == "checking"
    assert data["accepted_blocking_issues"][0]["issue"] == "s4 数字叠压；s1 没有推近"


def test_card_completion_does_not_log_a_fake_queue_failure_while_paused(
    env, monkeypatch
):
    """暂停时卡片完成会走自动入队；不能把「被拒绝」记成一次生成失败事件。"""
    from services.daily_courses import pipeline

    errors = []
    monkeypatch.setattr(
        pipeline.logger, "exception", lambda *args, **kwargs: errors.append(args)
    )
    monkeypatch.setattr(pipeline.repo, "get_course", lambda course_id: None)
    monkeypatch.setattr(pipeline, "_log", lambda *args, **kwargs: None)

    def boom(course_id):
        raise AssertionError("暂停期间不该调用 videos.queue")

    monkeypatch.setattr(videos, "queue", boom)
    videos.set_pipeline_paused(True, "manual render test")
    pipeline.queue_course_video("c1")
    assert not errors


def test_unpausing_does_not_resurrect_cancelled_videos(env):
    _, conn = env
    _insert(conn, "c1", "running")
    _run(videos.stop_all("pause"))
    videos.set_pipeline_paused(False)
    assert (
        conn.execute(
            "SELECT status FROM daily_course_videos WHERE course_id='c1'"
        ).fetchone()[0]
        == "canceled"
    )
    assert videos.pause_state()["paused"] is False
