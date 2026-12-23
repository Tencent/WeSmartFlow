"""11-18 事故：管理员点了「直接导出成片」，同步请求跑了 4 分 35 秒，
页面全程只有一个转圈按钮，既看不到渲染到哪一镜，也无法判断是卡住还是慢。

放行导出必须后台化：请求立即返回，磁盘上有一份可读的进度快照，
逐镜、拼接、校验、片头、收尾每一步都能被轮询到；失败要留下原因，
且不能把 DB 状态改成 failed（那会让管理员误以为整部片子废了）。
"""

from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
from pathlib import Path

import pytest


def _jobs():
    from services.daily_courses import export_jobs

    return export_jobs


@pytest.fixture
def workdir():
    temp_root = Path(tempfile.mkdtemp(prefix="wf-export-progress-"))
    video_id = "vp" * 16  # 路由要求 32 字符
    (temp_root / video_id).mkdir()
    yield temp_root, video_id
    shutil.rmtree(temp_root, ignore_errors=True)


def test_begin_writes_a_readable_running_job(workdir):
    jobs = _jobs()
    root, video_id = workdir
    job = jobs.begin(root, video_id, shots_total=9, reason="管理员放行")
    assert job["state"] == "running"
    assert job["percent"] == 0
    assert job["shots_total"] == 9
    assert jobs.read(root, video_id) == job


def test_missing_progress_file_returns_none(workdir):
    root, video_id = workdir
    assert _jobs().read(root, video_id) is None


def test_shot_progress_is_visible_and_never_goes_backwards(workdir):
    jobs = _jobs()
    root, video_id = workdir
    jobs.begin(root, video_id, shots_total=9)
    third = jobs.mark(
        root, video_id, "render_shots", shot="s4", shots_done=3, shots_total=9
    )
    assert third["percent"] > 0
    assert third["shots_done"] == 3
    assert "3/9" in third["note"]
    assert third["current_shot"] == "s4"
    # 乱序回调（并发或重试）不能让进度条倒退。
    back = jobs.mark(
        root, video_id, "render_shots", shot="s2", shots_done=2, shots_total=9
    )
    assert back["percent"] >= third["percent"]
    assert back["shots_done"] == 3


def test_percent_reaches_100_only_when_finished(workdir):
    jobs = _jobs()
    root, video_id = workdir
    jobs.begin(root, video_id, shots_total=9)
    seen = []
    for stage in ("concat", "sound", "verify", "composed", "finalize"):
        seen.append(jobs.mark(root, video_id, stage)["percent"])
    assert seen == sorted(seen)
    assert all(0 < p < 100 for p in seen)
    done = jobs.finish(root, video_id)
    assert done["state"] == "done"
    assert done["percent"] == 100
    assert done["finished_at"]


def test_failure_keeps_the_last_percent_and_names_the_error(workdir):
    jobs = _jobs()
    root, video_id = workdir
    jobs.begin(root, video_id, shots_total=9)
    before = jobs.mark(root, video_id, "render_shots", shots_done=4, shots_total=9)
    failed = jobs.fail(root, video_id, "镜头 s5 渲染失败：canvas worker crashed")
    assert failed["state"] == "failed"
    assert "s5" in failed["error"]
    assert failed["percent"] == before["percent"]
    assert failed["finished_at"]


def test_stale_running_job_is_reported_as_interrupted(workdir):
    """服务重启会丢掉内存里的 task；磁盘上停在 running 的进度不能骗人。"""
    jobs = _jobs()
    root, video_id = workdir
    jobs.begin(root, video_id, shots_total=9)
    path = jobs.progress_path(root, video_id)
    saved = json.loads(path.read_text())
    saved["updated_at"] = "2020-01-01T00:00:00+00:00"
    path.write_text(json.dumps(saved))
    job = jobs.read(root, video_id)
    assert job["state"] == "interrupted"
    assert json.loads(path.read_text())["state"] == "interrupted"


def test_start_returns_immediately_and_refuses_a_second_job(workdir, monkeypatch):
    jobs = _jobs()
    root, video_id = workdir
    from services.daily_courses import agent_videos, videos

    calls = []

    def fake_export(_root, _vid, *, reason="", on_progress=None):
        calls.append(("export", reason))
        if on_progress:
            on_progress("render_shots", shot="s1", shots_done=1, shots_total=9)
        return {"video": "final.mp4"}

    monkeypatch.setattr(videos, "root", lambda: root)
    monkeypatch.setattr(agent_videos, "export_released", fake_export)
    monkeypatch.setattr(
        videos, "get", lambda _cid: {"id": video_id, "status": "needs_admin"}
    )
    monkeypatch.setattr(videos, "update", lambda *a, **k: True)

    async def go():
        first = await jobs.start("course-1", video_id, "放行")
        assert first["state"] == "running"
        # 请求返回时后台任务还没开始干活：这就是「不阻塞」。
        assert calls == []
        second = await jobs.start("course-1", video_id, "放行")
        assert second["state"] == "running"
        await jobs.wait_for("course-1", video_id)

    asyncio.run(go())
    assert [row[0] for row in calls] == ["export"]
    assert jobs.read(root, video_id)["state"] == "done"


def test_execute_updates_the_db_only_after_the_film_exists(workdir, monkeypatch):
    jobs = _jobs()
    root, video_id = workdir
    from services.daily_courses import agent_videos, videos

    order = []
    monkeypatch.setattr(videos, "root", lambda: root)
    monkeypatch.setattr(
        agent_videos,
        "export_released",
        lambda _root, _vid, **kw: order.append("render") or {"video": "final.mp4"},
    )
    monkeypatch.setattr(
        videos, "get", lambda _cid: {"id": video_id, "status": "needs_admin"}
    )
    monkeypatch.setattr(
        videos,
        "update",
        lambda *a, **k: order.append("db") or True,
    )
    jobs.begin(root, video_id, shots_total=9)
    jobs.execute(root, "course-1", video_id, "放行")
    assert order == ["render", "db"]
    assert jobs.read(root, video_id)["state"] == "done"


def test_execute_failure_leaves_the_db_status_alone(workdir, monkeypatch):
    jobs = _jobs()
    root, video_id = workdir
    from services.daily_courses import agent_videos, videos

    def broken(*a, **k):
        raise RuntimeError("镜头 s5 渲染失败")

    updated = []
    monkeypatch.setattr(videos, "root", lambda: root)
    monkeypatch.setattr(agent_videos, "export_released", broken)
    monkeypatch.setattr(
        videos, "get", lambda _cid: {"id": video_id, "status": "needs_admin"}
    )
    monkeypatch.setattr(videos, "update", lambda *a, **k: updated.append(k))
    jobs.begin(root, video_id, shots_total=9)
    jobs.execute(root, "course-1", video_id, "放行")
    assert updated == []
    job = jobs.read(root, video_id)
    assert job["state"] == "failed"
    assert "s5" in job["error"]


class FakeDirector:
    def __init__(self, folder, state):
        self.folder = Path(folder)
        self.state = state
        self.persisted = False

    def effective_story(self):
        return self.state["story"]

    def persist(self):
        self.persisted = True


@pytest.fixture
def export_rig(monkeypatch):
    from services.explainer_video.lab.director.stages import export as export_mod
    from services.explainer_video.lab.director.stages import intro as intro_mod

    temp_root = Path(tempfile.mkdtemp(prefix="wf-export-callback-"))
    folder = temp_root / "visual"
    state = {
        "story": {
            "title": "进度回调测试片",
            "shots": [
                {"id": "s1", "duration": 2.0, "captions": []},
                {"id": "s2", "duration": 2.0, "captions": []},
            ],
        },
        "components": {
            "s1": {"source": "A.line(0,0,1,1)", "identity": "one"},
            "s2": {"source": "A.dot(1,1)", "identity": "two"},
        },
        "previews": {},
        "reviews": {},
        "story_key": "k",
        "policy_key": "p",
        "status": "needs_agent_work",
    }
    director = FakeDirector(folder, state)

    def fake_capture(where, shot, source, *, video=False):
        key = export_mod.identity(shot, source)
        directory = Path(where) / "shots" / shot["id"] / key[:16]
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "picture.mp4").write_bytes(b"encoded")
        return {
            "identity": key,
            "shot_id": shot["id"],
            "directory": str(directory),
            "contact": str(directory / "contact.jpg"),
            "worker": {"states": [], "deterministic": True, "errors": []},
            "technical_pass": True,
        }

    class ProbeResult:
        stdout = json.dumps({"streams": [{"duration": "2.0", "nb_frames": "48"}]})

    monkeypatch.setattr(export_mod, "DirectorSession", lambda _f: director)
    monkeypatch.setattr(export_mod, "capture", fake_capture)
    monkeypatch.setattr(export_mod, "verify_encoding", lambda *a, **k: {"ok": True})
    monkeypatch.setattr(export_mod, "score", lambda *a, **k: {"score": "fallback"})
    monkeypatch.setattr(export_mod, "export_subtitles", lambda *a, **k: "subs.srt")
    monkeypatch.setattr(export_mod.ff, "run", lambda *a, **k: None)
    monkeypatch.setattr(export_mod.subprocess, "run", lambda *a, **k: ProbeResult())
    monkeypatch.setattr(intro_mod, "richest_frame", lambda *a, **k: None)
    monkeypatch.setattr(intro_mod, "attach", lambda *a, **k: {"duration": 0})
    yield folder
    shutil.rmtree(temp_root, ignore_errors=True)


def test_released_export_reports_each_shot_and_stage(export_rig, monkeypatch):
    from services.explainer_video.lab.director.stages import export as export_mod

    events = []

    def progress(stage, **detail):
        events.append((stage, detail.get("shot"), detail.get("shots_done")))

    export_mod.export(export_rig, released=True, on_progress=progress)
    shots = [row for row in events if row[0] == "render_shots"]
    assert [row[1] for row in shots] == ["s1", "s1", "s2", "s2"]
    assert shots[-1][2] == 2
    assert [row[0] for row in events if row[0] != "render_shots"] == [
        "concat",
        "sound",
        "verify",
        "composed",
    ]


def test_default_export_never_touches_progress(export_rig, monkeypatch):
    """旧通道没传回调时行为完全不变，不能因为加了进度就改变导出结果。"""
    from services.explainer_video.lab.director.stages import export as export_mod

    result = export_mod.export(export_rig, released=True)
    assert result["status"] == "pending_human_review"


def _client(monkeypatch, root, video_id, *, with_source=True):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routers import admin_daily_courses as routes
    from utils.admin_auth import require_admin

    visual = root / video_id / "agent" / "visual"
    if with_source:
        visual.mkdir(parents=True, exist_ok=True)
        (visual / "director-session.json").write_text("{}")
    course = {"id": "course-1", "cards": [], "outline": [], "cover_file": ""}
    monkeypatch.setattr(routes, "_require", lambda _cid: course)
    monkeypatch.setattr(
        routes.videos, "get", lambda _cid: {"id": video_id, "status": "needs_admin"}
    )
    monkeypatch.setattr(routes.videos, "root", lambda: root)
    monkeypatch.setattr(routes.videos, "present", lambda _cid: None)
    monkeypatch.setattr(
        routes.agent_videos,
        "folder",
        lambda _root, _vid: root / _vid / "agent",
    )
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[require_admin] = lambda: "admin"
    return TestClient(app)


def test_export_route_returns_immediately_and_progress_is_readable(
    workdir, monkeypatch
):
    jobs = _jobs()
    root, video_id = workdir
    from routers import admin_daily_courses as routes

    client = _client(monkeypatch, root, video_id)
    started = []

    async def fake_start(course_id, vid, reason="", *, inspection=False):
        started.append((course_id, vid, reason, inspection))
        return jobs.begin(root, vid, shots_total=9)

    monkeypatch.setattr(routes.export_jobs, "start", fake_start)
    monkeypatch.setattr(
        routes.export_jobs, "current", lambda _cid, _vid: jobs.read(root, _vid)
    )
    response = client.post(
        "/api/admin/daily-courses/course-1/video/export-released",
        json={"video_id": video_id, "reason": "放行"},
    )
    assert response.status_code == 200
    assert started == [("course-1", video_id, "放行", True)]
    progress = client.get(
        "/api/admin/daily-courses/course-1/video/export-progress",
        params={"video_id": video_id},
    )
    assert progress.status_code == 200
    assert progress.json()["job"]["state"] == "running"


def test_export_route_rejects_a_film_without_sources(workdir, monkeypatch):
    root, video_id = workdir
    client = _client(monkeypatch, root, video_id, with_source=False)
    response = client.post(
        "/api/admin/daily-courses/course-1/video/export-released",
        json={"video_id": video_id, "reason": "放行"},
    )
    assert response.status_code == 409
    assert "画面源码" in response.json()["detail"]


def test_progress_route_returns_the_course_when_the_job_finishes(workdir, monkeypatch):
    jobs = _jobs()
    root, video_id = workdir
    from routers import admin_daily_courses as routes

    client = _client(monkeypatch, root, video_id)
    jobs.begin(root, video_id, shots_total=9)
    jobs.finish(root, video_id)
    monkeypatch.setattr(
        routes.export_jobs, "current", lambda _cid, _vid: jobs.read(root, _vid)
    )
    payload = client.get(
        "/api/admin/daily-courses/course-1/video/export-progress",
        params={"video_id": video_id},
    ).json()
    assert payload["job"]["state"] == "done"
    assert payload["course"]["id"] == "course-1"
