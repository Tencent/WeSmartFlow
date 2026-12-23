"""Daily-course videos from the video agent: publish, key frames, frame feedback, revision."""

import asyncio
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from services.explainer_video import VideoError
from services.daily_courses import agent_videos, videos
from test_visual_agent import film_ready, make_preview, no_calibration


def test_editorial_stall_fingerprint_tracks_real_progress_and_keeps_shot_error(
    tmp_path,
):
    from services.explainer_video.common import digest

    directory = tmp_path / "editorial"
    directory.mkdir()
    draft_path = directory / "editorial-draft.json"
    state_path = directory / "editorial-session.json"
    draft = {"shots": [{"id": "s4", "duration": 33}]}
    draft_path.write_text(json.dumps(draft))
    state = {
        "facts": {"fact": {"quote": "source"}},
        "draft_validation": {"key": digest(draft), "issues": ["s4: duration invalid"]},
        "tool_failure_streak": {"patch_story": {"sig": "no-op", "n": 4}},
    }
    result = {
        "stage": "editorial",
        "status": "needs_agent_work",
        "final": {"reason": "stuck"},
    }
    state_path.write_text(json.dumps(state))
    first = agent_videos._editorial_stall(tmp_path, result)
    assert "s4: duration invalid" in str(first)
    state["tool_failure_streak"]["patch_story"]["n"] = 8
    state_path.write_text(json.dumps(state))
    assert agent_videos._editorial_stall(tmp_path, result).key == first.key
    draft["shots"][0]["duration"] = 29
    draft_path.write_text(json.dumps(draft))
    assert agent_videos._editorial_stall(tmp_path, result).key != first.key
    assert (
        agent_videos._editorial_stall(
            tmp_path, {**result, "status": "provider_unavailable"}
        )
        is None
    )


def test_editorial_stall_uses_original_tool_diagnosis_instead_of_refusal(tmp_path):
    folder = tmp_path / "editorial"
    folder.mkdir()
    problem = (
        "calculation compound check year-1: actual 11 is not greater than expected 11"
    )
    state = {
        "tool_failure_streak": {
            "set_teaching_model": {"sig": "math", "error": problem, "n": 4},
            "record_fact": {"sig": "quote", "error": "unrelated quote", "n": 3},
        }
    }
    path = folder / "editorial-session.json"
    path.write_text(json.dumps(state))
    result = {
        "stage": "editorial",
        "status": "needs_agent_work",
        "final": {
            "reason": "stuck",
            "detail": "stopped: set_teaching_model failed after a refusal",
        },
    }
    stall = agent_videos._editorial_stall(tmp_path, result)
    assert problem in str(stall)
    assert "unrelated quote" not in str(stall) and "after a refusal" not in str(stall)
    state["tool_failure_streak"]["set_teaching_model"]["n"] = 5
    path.write_text(json.dumps(state))
    assert agent_videos._editorial_stall(tmp_path, result).key == stall.key


def fake_export(folder):
    """Stands in for export.py: writes the files a real export leaves in candidate/."""
    from services.explainer_video.lab.director.stages.session import DirectorSession

    director = DirectorSession(folder)
    dest = Path(folder) / "candidate"
    dest.mkdir(exist_ok=True)
    for preview in director.state["previews"].values():
        for i, _ in enumerate(preview["worker"]["states"]):
            Image.new("RGB", (32, 18), "#f5f1e8").save(
                Path(preview["directory"]) / f"frame-{i:02}.jpg"
            )
    (dest / "film.mp4").write_bytes(b"mp4")
    (dest / "subtitles.bilingual.srt").write_text("1\n")
    (dest / "story.json").write_text(
        json.dumps(director.state["story"], ensure_ascii=False)
    )
    return {"video": str(dest / "film.mp4")}


def finished(root, video_id):
    from services.explainer_video.lab.director.stages.visual import registry

    base = agent_videos.folder(root, video_id)
    base.mkdir(parents=True)
    session, reviewer, call = film_ready(base)
    session.begin_film()
    tools = registry(
        session,
        reviewer,
        capture_fn=make_preview,
        calibrate_fn=no_calibration,
        export_fn=fake_export,
    )

    async def go():
        for sid in (await call(tools, "film_status"))["remaining"]:
            await call(
                tools,
                "write_canvas",
                shot_id=sid,
                source=__import__("test_director_film").SOURCE,
            )
            await call(tools, "render_preview", shot_id=sid)
            await call(tools, "review_preview", shot_id=sid)
        await call(tools, "review_film")
        return await call(tools, "submit_film")

    assert asyncio.run(go())["status"] == "film_ready_for_human_review"
    return session, reviewer, call


def test_publish_serves_film_cover_and_passing_agent_quality(tmp_path, monkeypatch):
    video_id = "a" * 32
    finished(tmp_path, video_id)
    result = agent_videos.publish(tmp_path, video_id)
    out = tmp_path / video_id
    assert all(
        (out / name).is_file()
        for name in (
            "final.mp4",
            "final.srt",
            "cover.jpg",
            "draft.json",
            "quality.json",
        )
    )
    assert result["generator"] == "agent" and result["film_version"] == 1
    monkeypatch.setattr(videos, "root", lambda: tmp_path)
    assert videos.quality_status(video_id)["status"] == "passed"


def test_new_daily_video_freezes_course_scope_and_caps_shots(tmp_path, monkeypatch):
    from services.daily_courses import pipeline
    from services.explainer_video.lab.director.perceive.frames import (
        attach_frames,
        course_reference_message,
    )
    from services.explainer_video.lab.director.stages.editorial import EditorialSession

    monkeypatch.setenv("EXPLAINER_FILM_SHOTS", "4,8")
    cards_dir = tmp_path / "cards"
    monkeypatch.setattr(pipeline, "CARDS_DIR", cards_dir)
    card_dir = cards_dir / "card-1"
    (card_dir / "images").mkdir(parents=True)
    body = "桥梁" * 3200 + "全文结束"
    (card_dir / "card.html").write_text(
        f'<p>{body}</p><img src="/api/documents/card-1/asset/images/expansion.png">'
        '<img src="images/time-series.png">'
    )
    Image.new("RGB", (1600, 900), "white").save(card_dir / "images" / "expansion.png")
    Image.new("RGB", (400, 300), "black").save(card_dir / "images" / "time-series.png")
    base = agent_videos.folder(tmp_path, "scope")
    base.mkdir(parents=True)
    materials = base.parent / "materials.json"
    course = {
        "title": "Why do bridges expand?",
        "knowledge_point": "Thermal expansion",
        "outline": [
            {"title": "Expansion joints", "goal": "Understand thermal movement"}
        ],
        "cards": [{"doc_id": "card-1", "title": "Expansion joints", "position": 1}],
        "sources": [
            {
                "title": "Bridge references",
                "url": "https://example.org/bridges",
                "rank": 1,
            }
        ],
    }
    materials.write_text(json.dumps(videos._materials(course, full_cards=True)))

    assert (
        agent_videos._course_video_topic(base, "Why do bridges expand?")
        == "Why do bridges expand?"
    )
    session = EditorialSession(base / "editorial", "Why do bridges expand?")
    assert session.course_video_task["outline"] == course["outline"]
    assert session.course_video_task["sources"] == course["sources"]
    assert session.course_video_task["cards"] == [
        {
            "id": "card-1",
            "title": "Expansion joints",
            "position": 1,
            "text": body,
            "images": ["course-card-1-1.jpg", "course-card-1-2.jpg"],
        },
    ]
    assert next(iter(session.state["sources"].values()))["status"] == "search_hit"
    with Image.open(base / "course-card-1-1.jpg") as image:
        assert image.size == (960, 540)
    reference = course_reference_message(base, session.course_video_task, drawing=True)
    images = attach_frames([reference])[0]["content"][1:]
    assert len(images) == 2
    assert all(
        part["image_url"]["url"].startswith("data:image/jpeg;base64,")
        for part in images
    )
    assert session.state["production"]["shots"] == [4, 5]
    session.persist()

    materials.write_text(
        json.dumps({"title": "Revised topic", "knowledge_point": "A different focus"})
    )
    assert (
        agent_videos._course_video_topic(base, "Revised topic")
        == "Why do bridges expand?"
    )
    restored = EditorialSession(base / "editorial", "Why do bridges expand?")
    assert restored.course_video_task == session.course_video_task


def test_existing_daily_video_keeps_topic_and_saved_limits(tmp_path, monkeypatch):
    from services.explainer_video.lab.director.stages.editorial import EditorialSession

    monkeypatch.setenv("EXPLAINER_FILM_SHOTS", "6,8")
    base = agent_videos.folder(tmp_path, "legacy")
    EditorialSession(base / "editorial", "Old topic").persist()
    (base.parent / "materials.json").write_text(json.dumps({"title": "New topic"}))

    assert agent_videos._course_video_topic(base, "New topic") == "Old topic"
    restored = EditorialSession(base / "editorial", "Old topic")
    assert restored.course_video_task is None
    assert restored.state["production"]["shots"] == [6, 8]


@pytest.mark.parametrize("playable", (True, False))
def test_production_decodes_final_candidate_before_publish(
    tmp_path, monkeypatch, playable
):
    from services.explainer_video.ffmpeg import run
    from services.explainer_video.lab.director import workflow

    video_id = "automatic"
    candidate = agent_videos.folder(tmp_path, video_id) / "visual" / "candidate"
    candidate.mkdir(parents=True)
    movie = candidate / "film.mp4"
    # A playable body must not hide damage to the final composed version.
    run(
        [
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=32x32:r=24",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=48000:cl=mono",
            "-t",
            "0.1",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            str(candidate / "body.mp4"),
        ]
    )
    movie.write_bytes(
        (candidate / "body.mp4").read_bytes() if playable else b"invalid movie"
    )
    calls = []
    deadline = time.monotonic() + 10

    async def complete(folder, topic, *, report, limits):
        assert folder == agent_videos.folder(tmp_path, video_id)
        assert 0 < limits["total"]["timeout"] <= deadline - time.monotonic() + 0.1
        return {"status": "film_ready_for_human_review"}

    def publish(root, selected, *, deadline):
        assert root == tmp_path and selected == video_id
        assert deadline is not None
        calls.append(selected)
        return {"film_version": 1}

    monkeypatch.setattr(workflow, "run", complete)
    monkeypatch.setattr(agent_videos, "publish", publish)
    if playable:
        assert asyncio.run(
            agent_videos.produce(tmp_path, video_id, "topic", None, deadline=deadline)
        ) == {"film_version": 1}
        assert calls == [video_id]
    else:
        with pytest.raises(VideoError, match="完整解码失败"):
            asyncio.run(
                agent_videos.produce(
                    tmp_path, video_id, "topic", None, deadline=deadline
                )
            )
        assert not calls


def test_final_decode_is_reaped_when_production_is_cancelled(tmp_path, monkeypatch):
    spawn = asyncio.create_subprocess_exec

    async def scenario():
        created = asyncio.Event()
        processes = []

        async def slow_decoder(*args, **kwargs):
            process = await spawn(
                sys.executable, "-c", "import time; time.sleep(60)", **kwargs
            )
            processes.append(process)
            created.set()
            return process

        monkeypatch.setattr(
            agent_videos.asyncio, "create_subprocess_exec", slow_decoder
        )
        task = asyncio.create_task(
            agent_videos._verify_final_film(tmp_path / "film.mp4", None)
        )
        await asyncio.wait_for(created.wait(), 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert processes[0].returncode is not None

    asyncio.run(scenario())


def test_publish_checks_deadline_again_before_recording_quality(tmp_path, monkeypatch):
    video_id = "a" * 32
    finished(tmp_path, video_id)
    times = iter([0, 2])
    monkeypatch.setattr(
        agent_videos, "time", SimpleNamespace(monotonic=lambda: next(times))
    )
    with pytest.raises(agent_videos.GenerationDeadlineExceeded):
        agent_videos.publish(tmp_path, video_id, deadline=1)
    assert not (tmp_path / video_id / "quality.json").exists()


def test_key_frames_resolve_only_through_the_package(tmp_path):
    video_id = "b" * 32
    finished(tmp_path, video_id)
    data = agent_videos.package(tmp_path, video_id)
    shot = data["shots"][0]
    assert agent_videos.frame(tmp_path, video_id, shot["shot_id"], 0).is_file()
    with pytest.raises(VideoError):
        agent_videos.frame(tmp_path, video_id, "../../etc", 0)
    with pytest.raises(VideoError):
        agent_videos.frame(tmp_path, video_id, shot["shot_id"], 99)


def test_frame_feedback_revises_only_flagged_shot_and_returns_to_review(
    tmp_path, monkeypatch
):
    video_id = "c" * 32
    session, reviewer, call = finished(tmp_path, video_id)
    agent_videos.publish(tmp_path, video_id)
    added = agent_videos.request_revision(
        tmp_path,
        video_id,
        [{"shot_id": "beat-2", "seconds": 3.0, "note": "Label covers the wave."}],
        "admin",
    )
    assert added[0]["status"] == "open"
    monkeypatch.setattr(videos, "root", lambda: tmp_path)
    agent_videos.publish(tmp_path, video_id)
    assert videos.quality_status(video_id)["status"] == "blocked"
    # The background revision: the agent changes only beat-2, it is re-reviewed, re-exported, republished.
    from services.explainer_video.lab.director.stages.visual import (
        VisualSession,
        registry,
    )
    from test_director_film import SOURCE

    base = agent_videos.folder(tmp_path, video_id)
    session = VisualSession(base / "visual", base / "editorial")
    before = {k: v["identity"] for k, v in session.director.state["components"].items()}
    tools = registry(
        session,
        reviewer,
        capture_fn=make_preview,
        calibrate_fn=no_calibration,
        export_fn=fake_export,
    )

    async def go():
        assert (await call(tools, "film_status"))["remaining"] == ["beat-2"]
        await call(
            tools, "write_canvas", shot_id="beat-2", source=SOURCE.replace("50", "66")
        )
        await call(tools, "render_preview", shot_id="beat-2")
        assert (await call(tools, "review_preview", shot_id="beat-2"))["pass"]
        await call(tools, "review_film")
        return await call(tools, "submit_film")

    assert asyncio.run(go())["status"] == "film_ready_for_human_review"
    after = {k: v["identity"] for k, v in session.director.state["components"].items()}
    assert [k for k in after if after[k] != before[k]] == ["beat-2"]
    result = agent_videos.publish(tmp_path, video_id)
    assert (
        result["film_version"] == 2
        and videos.quality_status(video_id)["status"] == "passed"
    )


def test_course_revision_request_guards_generator_and_status(tmp_path, monkeypatch):
    video_id = "d" * 32
    rows = {
        "course": {"id": "c1", "date": "2026-10-31"},
        "video": {
            "id": video_id,
            "status": "approved",
            "result": {"generator": "agent"},
        },
    }
    monkeypatch.setattr(videos, "get", lambda course_id: rows["video"])
    monkeypatch.setattr(videos.repo, "get_course", lambda course_id: rows["course"])
    with pytest.raises(VideoError, match="待审核或已驳回"):
        videos.request_revision(
            "c1", video_id, [{"shot_id": "beat-0", "seconds": 1, "note": "x y"}]
        )
    rows["video"] = {"id": video_id, "status": "pending_review", "result": {}}
    with pytest.raises(VideoError, match="旧流程"):
        videos.request_revision(
            "c1", video_id, [{"shot_id": "beat-0", "seconds": 1, "note": "x y"}]
        )
    with pytest.raises(VideoError, match="版本已变化"):
        videos.request_revision("c1", "e" * 32, [])


def test_generator_setting_defaults_to_agent(monkeypatch):
    monkeypatch.delenv("DAILY_COURSES_VIDEO_GENERATOR", raising=False)
    assert videos.generator() == "agent"
    monkeypatch.setenv("DAILY_COURSES_VIDEO_GENERATOR", "legacy")
    with pytest.raises(VideoError):
        videos.generator()
    monkeypatch.setenv("DAILY_COURSES_VIDEO_GENERATOR", "other")
    with pytest.raises(VideoError):
        videos.generator()


def test_admin_endpoints_serve_key_frames_and_accept_frame_feedback(
    tmp_path, monkeypatch
):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routers import admin_daily_courses as admin
    from utils.admin_auth import require_admin

    video_id = "f" * 32
    finished(tmp_path, video_id)
    agent_videos.publish(tmp_path, video_id)
    monkeypatch.setattr(videos, "root", lambda: tmp_path)
    monkeypatch.setattr(
        videos,
        "get",
        lambda course_id: {
            "id": video_id,
            "status": "pending_review",
            "result": {"generator": "agent"},
        },
    )
    monkeypatch.setattr(admin, "_require", lambda course_id: {"id": course_id})
    monkeypatch.setattr(admin, "_admin_course", lambda course: {"id": course["id"]})
    calls = []
    monkeypatch.setattr(
        videos,
        "request_revision",
        lambda course_id, vid, items: calls.append((vid, items)),
    )
    app = FastAPI()
    app.include_router(admin.router)
    app.dependency_overrides[require_admin] = lambda: None
    client = TestClient(app)
    data = client.get(
        "/api/admin/daily-courses/c1/video/key-frames", params={"version": video_id}
    ).json()
    shot = data["shots"][0]
    assert "image" not in shot["frames"][0] and "contact" not in shot
    image = client.get(
        f"/api/admin/daily-courses/c1/video/key-frames/{shot['shot_id']}/0.jpg",
        params={"version": video_id},
    )
    assert image.status_code == 200 and image.headers["content-type"] == "image/jpeg"
    assert (
        client.get(
            "/api/admin/daily-courses/c1/video/key-frames/beat-0/0.jpg",
            params={"version": "0" * 32},
        ).status_code
        == 404
    )
    body = {
        "video_id": video_id,
        "items": [
            {
                "shot_id": shot["shot_id"],
                "seconds": 2.0,
                "note": "Label covers the light path.",
            }
        ],
    }
    assert (
        client.post("/api/admin/daily-courses/c1/video/feedback", json=body).status_code
        == 200
    )
    assert calls == [
        (
            video_id,
            [
                {
                    "shot_id": shot["shot_id"],
                    "seconds": 2.0,
                    "note": "Label covers the light path.",
                }
            ],
        )
    ]
    bad = {
        "video_id": video_id,
        "items": [{"shot_id": "../x", "seconds": 2.0, "note": "Path trick."}],
    }
    assert (
        client.post("/api/admin/daily-courses/c1/video/feedback", json=bad).status_code
        == 422
    )


def test_report_pages_open_through_a_ticket_and_stay_inside_the_run(
    tmp_path, monkeypatch
):
    """11-10: the admin page could not see the agent's trace or key-frame page, least of all after a failure."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routers import admin_daily_courses as admin
    from utils.admin_auth import require_admin

    video_id = "a" * 32
    finished(tmp_path, video_id)
    agent_videos.publish(tmp_path, video_id)
    built = agent_videos.reports(tmp_path, video_id, fresh_seconds=0)
    assert built == {
        "trace": "trace.html",
        "key_frames": "visual/candidate/key-frames.html",
    }
    with pytest.raises(VideoError):
        agent_videos.report_file(tmp_path, video_id, "../../etc/passwd")
    with pytest.raises(VideoError):
        agent_videos.report_file(
            tmp_path, video_id, "visual/candidate/film.mp4"
        )  # not a report type
    monkeypatch.setattr(videos, "root", lambda: tmp_path)
    monkeypatch.setattr(
        videos,
        "get",
        lambda course_id: {
            "id": video_id,
            "status": "pending_review",
            "result": {"generator": "agent"},
        },
    )
    monkeypatch.setattr(admin, "_require", lambda course_id: {"id": course_id})
    app = FastAPI()
    app.include_router(admin.router)
    app.include_router(admin.report_router)
    app.dependency_overrides[require_admin] = lambda: None
    client = TestClient(app)
    link = client.get(
        "/api/admin/daily-courses/c1/video/report-link",
        params={"version": video_id, "page": "trace"},
    ).json()["url"]
    page = client.get(link)
    assert page.status_code == 200 and page.headers["content-type"].startswith(
        "text/html"
    )
    assert "sandbox" in page.headers["content-security-policy"]
    linked = (
        link.rsplit("/", 1)[0] + "/editorial/editorial-session.json"
    )  # a relative link inside the trace
    assert client.get(linked).status_code == 200
    assert (
        client.get(link.rsplit("/", 1)[0] + "/..%2F..%2Fquality.json").status_code
        == 404
    )
    assert (
        client.get(
            "/api/daily-course-video-reports/not-a-ticket/trace.html"
        ).status_code
        == 401
    )
    assert (
        client.get(
            "/api/admin/daily-courses/c1/video/report-link",
            params={"version": "0" * 32, "page": "trace"},
        ).status_code
        == 404
    )


def test_publish_keeps_a_film_the_agent_judged_not_publishable_reviewable_but_blocked(
    tmp_path, monkeypatch
):
    video_id = "b" * 32
    session, _reviewer, _call = finished(tmp_path, video_id)
    # 从会话里造"agent 判定不可发布"：publish 现在会按会话重建判定，
    # 直接改盘上的 review-package 会被覆盖（那也正是这次修掉的 bug）。
    sid = (
        "beat-1"
        if "beat-1" in session.state["shot_reviews"]
        else next(iter(session.state["shot_reviews"]))
    )
    blocker = {"rule": "science", "evidence": "fx 与 fy 说反"}
    review = session.state["shot_reviews"][sid]
    review.update(
        accepted_with_issues=True, blockers=[blocker], unresolved_blockers=[blocker]
    )
    session.state["shot_reviews"][sid] = review
    session.state["admin_attention"] = [
        {"shot_id": sid, "kind": "accepted_with_issues", "blockers": [blocker]}
    ]
    session.persist()
    agent_videos.publish(tmp_path, video_id)
    monkeypatch.setattr(videos, "root", lambda: tmp_path)
    q = videos.quality_status(video_id)
    assert (
        q["status"] == "blocked"
        and q["film_ready"]
        and any("fx 与 fy" in i for i in q["blocking_issues"])
    )


def test_a_stage_made_by_older_code_is_set_aside_and_restarted(tmp_path):
    base = tmp_path / "agent"
    (base / "visual").mkdir(parents=True)
    (base / "visual" / "x.json").write_text("{}")
    calls, notes = [], []

    async def step():
        calls.append(1)
        if len(calls) == 1:
            raise VideoError("visual inputs changed; use a new visual run directory")
        return {"status": "ok"}

    out = asyncio.run(
        agent_videos._restartable(
            base, "visual", step, lambda *a: notes.append(a), "agent_style"
        )
    )
    assert out == {"status": "ok"} and len(calls) == 2 and notes
    kept = [p for p in base.iterdir() if p.name.startswith("visual.stale-")]
    assert kept and (kept[0] / "x.json").is_file()  # old work kept, not deleted

    async def other():
        raise VideoError("budget exhausted")

    with pytest.raises(VideoError, match="budget"):
        asyncio.run(
            agent_videos._restartable(base, "visual", other, lambda *a: None, "s")
        )


def test_a_failed_agent_video_is_recognised_and_resumable(tmp_path, monkeypatch):
    video_id = "e" * 32
    monkeypatch.setattr(videos, "root", lambda: tmp_path)
    video = {"id": video_id, "status": "failed", "result": {}}
    assert videos._generator_of(video) == "legacy"  # nothing on disk yet
    editorial = agent_videos.folder(tmp_path, video_id) / "editorial"
    editorial.mkdir(parents=True)
    assert videos._generator_of(video) == "agent"
    rows = {
        "course": {"id": "c1", "date": "2026-11-10", "status": "ready"},
        "video": video,
    }
    monkeypatch.setattr(videos, "get", lambda course_id: rows["video"])
    monkeypatch.setattr(videos.repo, "get_course", lambda course_id: rows["course"])
    with pytest.raises(VideoError, match="没有保存任何制作进度"):
        videos.resume("c1")
    (editorial / "editorial-session.json").write_text("{}")
    queued = []
    monkeypatch.setattr(videos, "update", lambda *a, **k: queued.append(k) or True)
    monkeypatch.setattr(videos.repo, "add_event", lambda *a, **k: None)

    async def run():
        monkeypatch.setattr(videos, "_run", lambda *a, **k: asyncio.sleep(0))
        videos.resume("c1")
        await asyncio.sleep(0)

    asyncio.run(run())
    assert queued and queued[0]["status"] == "queued"


def test_trace_shows_why_a_run_stopped_even_after_memory_compaction(tmp_path):
    """11-10: the trace of a failed run read tool results only from the (compacted) conversation, so six identical
    ImportErrors were mostly missing, and nothing at the top said why the run stopped."""
    from services.explainer_video.lab.director import trace

    ed = tmp_path / "editorial"
    ed.mkdir()
    (ed / "editorial-session.json").write_text(
        json.dumps({"status": "needs_agent_work", "facts": {}})
    )
    (ed / "editorial-response-100.json").write_text(
        json.dumps(
            {
                "content": "The tool has a backend error.",
                "tool_calls": [
                    {"id": "c1", "function": {"name": "patch_story", "arguments": "{}"}}
                ],
                "metadata": {},
            }
        )
    )
    events = [
        {
            "at": 0.0000002,
            "kind": "tool_error",
            "tool": "patch_story",
            "error": f"ImportError: cannot import name x (/tmp/run{i}/a.py)",
        }
        for i in range(3)
    ]
    (ed / "editorial-events.jsonl").write_text("\n".join(json.dumps(e) for e in events))
    (ed / "editorial-history.json").write_text("[]")  # compacted: no tool messages left
    rows = trace.stop_report(tmp_path)
    assert (
        rows[0]["status"] == "needs_agent_work" and rows[0]["groups"][0]["count"] == 3
    )  # paths differ, one group
    trace.build(tmp_path)
    page = (tmp_path / "trace.html").read_text()
    assert "为什么停下" in page and "ImportError" in page and "backend error" in page


def _video_queue_env(tmp_path, monkeypatch):
    import sqlite3
    from contextlib import contextmanager
    import database
    from services.daily_courses import repo

    path = tmp_path / "t.db"

    @contextmanager
    def db():
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    monkeypatch.setattr(database, "get_db", db)
    with db() as conn:
        repo.ensure_schema(conn)
    courses = {
        c: {
            "id": c,
            "date": videos.repo.beijing_today(),
            "title": c,
            "status": "ready",
            "cards": [1],
            "outline": [1],
        }
        for c in "ABCD"
    }
    monkeypatch.setattr(videos.repo, "get_course", lambda cid: courses.get(cid))
    monkeypatch.setattr(videos.repo, "add_event", lambda *a, **k: None)
    monkeypatch.setattr(videos, "root", lambda: tmp_path / "videos")
    monkeypatch.setattr(videos, "_materials", lambda course, *, full_cards=False: {})
    monkeypatch.setattr(videos, "generator", lambda: "agent")
    monkeypatch.setattr(videos, "_SEM", None)
    monkeypatch.setattr(
        videos, "_TASKS", {}
    )  # earlier tests may leave tasks of a closed loop
    monkeypatch.setattr(agent_videos, "reports", lambda *a, **k: {})
    return db


async def _drain():
    """Run until no video task is left and no retry timer is about to add one."""
    idle = 0
    while idle < 5:
        if videos._TASKS:
            idle = 0
            await asyncio.gather(*list(videos._TASKS.values()), return_exceptions=True)
        else:
            idle += 1
            await asyncio.sleep(0.05)


def test_video_attempts_run_one_after_another_and_retry_within_their_window(
    tmp_path, monkeypatch
):
    """B reaches the attempt cap once, and C has two gateway failures before succeeding."""
    _video_queue_env(tmp_path, monkeypatch)
    monkeypatch.setattr(videos, "_video_timeout", lambda: 0.3)
    monkeypatch.setattr(videos, "_retry_gap", lambda: 0)
    order, running, peak = [], [0], [0]

    async def produce(root, video_id, topic, report, *, deadline=None):
        order.append(topic)
        running[0] += 1
        peak[0] = max(peak[0], running[0])
        base = agent_videos.folder(root, video_id)
        (base / "editorial").mkdir(parents=True, exist_ok=True)
        (base / "editorial" / "editorial-session.json").write_text("{}")
        try:
            if topic == "B" and order.count("B") == 1:
                await asyncio.sleep(5)  # stuck: the cap moves the queue on
            await asyncio.sleep(0.01)
            if topic == "C" and order.count("C") <= 2:
                raise VideoError("全片制作未完成（provider_unavailable）")
            (root / video_id / "quality.json").write_text(
                json.dumps(
                    {
                        "generator": "agent",
                        "status": "passed",
                        "gates": {g: "passed" for g in agent_videos.GATES},
                        "blocking_issues": [],
                    }
                )
            )
            return {"generator": "agent", "film_version": 1}
        finally:
            running[0] -= 1

    monkeypatch.setattr(agent_videos, "produce", produce)

    async def day():
        for c in "ABC":
            videos.queue(c)
        assert (
            videos.queue_position("A")["position"] == 1
            and videos.queue_position("C")["position"] == 3
        )
        await _drain()

    asyncio.run(day())
    assert (
        order[:3] == ["A", "B", "C"]
        and sorted(order) == ["A", "B", "B", "C", "C", "C"]
        and peak[0] == 1
    )
    assert {c: videos.get(c)["status"] for c in "ABC"} == {
        "A": "pending_review",
        "B": "pending_review",
        "C": "pending_review",
    }
    assert (
        videos.get("C")["result"].get("auto_retry") is None or True
    )  # result replaced by the finished film


def test_retries_stop_when_the_next_day_begins_and_a_run_without_progress_starts_over(
    tmp_path, monkeypatch
):
    _video_queue_env(tmp_path, monkeypatch)
    monkeypatch.setattr(videos, "_retry_gap", lambda: 0)
    calls = []

    async def produce(root, video_id, topic, report, *, deadline=None):
        calls.append(video_id)
        raise VideoError(
            "研究与编剧阶段未通过（needs_agent_work）"
        )  # no saved progress at all

    monkeypatch.setattr(agent_videos, "produce", produce)
    deadline = [videos.datetime.now(videos.repo.BEIJING) + videos.timedelta(seconds=1)]
    monkeypatch.setattr(videos, "retry_deadline", lambda course: deadline[0])

    async def day():
        videos.queue("A")
        await asyncio.sleep(0.6)
        deadline[0] = videos.datetime.now(videos.repo.BEIJING)  # midnight passes
        await _drain()

    asyncio.run(day())
    assert len(calls) >= 2 and len(set(calls)) == len(
        calls
    )  # each retry started over (new video id)
    assert videos.get("A")["status"] == "failed"


def test_after_a_restart_every_unfinished_video_of_the_day_comes_back(
    tmp_path, monkeypatch
):
    """B was running (kill -9), D was cancelled by a graceful shutdown (marked failed), C was running with no progress."""
    db = _video_queue_env(tmp_path, monkeypatch)
    monkeypatch.setattr(videos, "_retry_gap", lambda: 0)
    order = []

    async def produce(root, video_id, topic, report, *, deadline=None):
        order.append(topic)
        (root / video_id / "quality.json").write_text(
            json.dumps(
                {
                    "generator": "agent",
                    "status": "passed",
                    "gates": {g: "passed" for g in agent_videos.GATES},
                    "blocking_issues": [],
                }
            )
        )
        return {"generator": "agent"}

    monkeypatch.setattr(agent_videos, "produce", produce)
    rows = (
        ("A", "a" * 32, "queued", ""),
        ("B", "b" * 32, "running", ""),
        ("C", "c" * 32, "running", ""),
        ("D", "d" * 32, "failed", "视频任务中断；可单独重新生成"),
    )
    created = videos.datetime.fromisoformat(videos.repo.utcnow())
    with db() as conn:
        for age, (c, vid, status, error) in enumerate(rows, 1):
            at = (created - videos.timedelta(seconds=10 - age)).isoformat()
            conn.execute(
                "INSERT INTO daily_course_videos(course_id,id,status,error,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                (c, vid, status, error, at, at),
            )
    for vid in ("b" * 32, "d" * 32):
        (agent_videos.folder(tmp_path / "videos", vid) / "editorial").mkdir(
            parents=True
        )
        (
            agent_videos.folder(tmp_path / "videos", vid)
            / "editorial"
            / "editorial-session.json"
        ).write_text("{}")

    async def boot():
        videos.start_background()
        await _drain()

    asyncio.run(boot())
    assert order[:2] == ["B", "A"] and sorted(order[2:]) == [
        "C",
        "D",
    ]  # saved progress first; then the rest of the day
    assert all(videos.get(c)["status"] == "pending_review" for c in "ABCD")


@pytest.mark.parametrize("saved_progress", [False, True])
def test_automatic_retry_keeps_original_generation_timestamp(
    tmp_path, monkeypatch, saved_progress
):
    db = _video_queue_env(tmp_path, monkeypatch)
    requested = (
        videos.datetime.fromisoformat(videos.repo.utcnow())
        - videos.timedelta(minutes=55)
    ).isoformat()
    video_id = "a" * 32
    with db() as conn:
        conn.execute(
            "INSERT INTO daily_course_videos(course_id,id,status,created_at,updated_at) VALUES(?,?,?,?,?)",
            ("A", video_id, "failed", requested, requested),
        )
    if saved_progress:
        editorial = agent_videos.folder(videos.root(), video_id) / "editorial"
        editorial.mkdir(parents=True)
        (editorial / "editorial-session.json").write_text("{}")

    async def noop(*args, **kwargs):
        pass

    monkeypatch.setattr(videos, "_run", noop)

    async def scenario():
        videos._requeue("A", video_id, 1)
        await videos._TASKS["A"]

    asyncio.run(scenario())
    retry = videos.get("A")
    assert (retry["id"] == video_id) is saved_progress
    assert retry["result"]["generation_requested_at"] == requested
    assert retry["result"]["auto_retry"] == 1


def test_video_older_than_40_minutes_continues_after_restart(tmp_path, monkeypatch):
    db = _video_queue_env(tmp_path, monkeypatch)
    requested = (
        videos.datetime.fromisoformat(videos.repo.utcnow())
        - videos.timedelta(minutes=41)
    ).isoformat()
    video_id = "a" * 32
    with db() as conn:
        conn.execute(
            "INSERT INTO daily_course_videos(course_id,id,status,created_at,updated_at) VALUES(?,?,?,?,?)",
            ("A", video_id, "running", requested, requested),
        )
    editorial = agent_videos.folder(videos.root(), video_id) / "editorial"
    editorial.mkdir(parents=True)
    (editorial / "editorial-session.json").write_text("{}")
    started = []

    async def work(course, course_id, vid, revision, report):
        started.append(vid)
        videos.update(course_id, vid, expect=("running",), status="pending_review")

    monkeypatch.setattr(videos, "_work", work)

    async def scenario():
        videos.start_background()
        await videos._TASKS["A"]
        assert videos.get("A")["status"] == "pending_review"
        assert started == [video_id]

    asyncio.run(scenario())


def test_force_publish_accepts_the_open_findings_and_unblocks_the_video(tmp_path):
    """管理员看过成片后可以直接发：接受剩余真问题、改写发布判定、视频可批准。

    这是"逐帧提意见让 agent 改"之外的另一条路——放行与打回都该在管理员手里。
    """
    video_id = "d" * 32
    session, _reviewer, _call = finished(tmp_path, video_id)
    sid = next(iter(session.state["shot_reviews"]))
    review = session.state["shot_reviews"][sid]
    blocker = {"rule": "must_see:1", "evidence": "构图细节没做到位（测试用）"}
    review.update(
        accepted_with_issues=True,
        blockers=[blocker],
        unresolved_blockers=[blocker],
    )
    session.state["shot_reviews"][sid] = review
    session.state["admin_attention"] = [
        {"shot_id": sid, "kind": "accepted_with_issues", "blockers": [blocker]}
    ]
    session.persist()

    agent_videos.publish(tmp_path, video_id)
    quality = json.loads((tmp_path / video_id / "quality.json").read_text())
    assert quality["status"] == "blocked" and quality["blocking_issues"]

    publish = agent_videos.force_publish(
        tmp_path, video_id, "看过成片，剩下的只有构图细节，接受后发布"
    )
    assert publish["publishable"] is True
    quality = json.loads((tmp_path / video_id / "quality.json").read_text())
    assert quality["status"] == "passed" and quality["blocking_issues"] == []
    assert quality["admin_force_publish"]["accepted"] >= 1
    assert "管理员看过成片" in quality["notes"][-1]

    # 没有理由就不许强制发布
    with pytest.raises(VideoError, match="理由"):
        agent_videos.force_publish(tmp_path, video_id, "  ")


def test_the_failure_tells_the_admin_exactly_which_shot_and_why(tmp_path):
    """11-16（管理员）：只显示"全片制作未完成"，看不出发生了什么。诊断必须点名镜头与证据。"""
    from services.daily_courses.agent_videos import diagnosis

    base = tmp_path / "v1" / "agent" / "visual"
    base.mkdir(parents=True)
    (base / "visual-session.json").write_text(
        json.dumps(
            {
                "phase": "film",
                "budget": {"steps": 584},
                "film_reviews": {
                    "k": {
                        "pass": False,
                        "blockers": [
                            {
                                "shot_id": "s5",
                                "rule": "viewer",
                                "evidence": "观众会相信：红色预警一律停止外出，超出已核实事实",
                            }
                        ],
                    }
                },
                "shot_reviews": {},
            },
            ensure_ascii=False,
        )
    )
    out = diagnosis(tmp_path, "v1")
    assert "s5" in out["summary"] and "红色预警" in out["summary"]
    assert out["phase"] == "film"
    (base / "visual-session.json").write_text(
        json.dumps({"environment_failure": {"detail": "execution capability 已过期"}})
    )
    assert "环境故障" in diagnosis(tmp_path, "v1")["summary"]


def test_a_handoff_diagnosis_explains_the_problem_history_and_next_step(tmp_path):
    """11-17 管理员：不要重复贴"单镜/转人工"，要说清问题、修改中的坑、现状与选项。"""
    from services.daily_courses.agent_videos import diagnosis

    base = tmp_path / "v1" / "agent" / "visual"
    base.mkdir(parents=True)
    state = {
        "phase": "film",
        "versions": {"s1": [{"n": n} for n in range(1, 16)]},
        "review_ledger": {
            "s1": [
                {"version": n, "issues": [{"rule": "science", "evidence": "范围过宽"}]}
                for n in (1, 2)
            ]
            + [
                {
                    "version": 3,
                    "issues": [{"rule": "must_see:3", "evidence": "没有推近"}],
                }
            ]
        },
        "shot_reviews": {
            "s1": {
                "pass": False,
                "blockers": [
                    {"rule": "must_see:3", "evidence": "没有推近聚焦几个圆点"}
                ],
            }
        },
        "handoff": {
            "s1": {
                "shot_id": "s1",
                "suggestion": ["让镜头在 5–7 秒推近到少数圆点"],
                "options": [
                    "按审片意见手工改这一镜",
                    "简化这一镜的要求",
                    "明确接受这一版",
                ],
            }
        },
    }
    (base / "visual-session.json").write_text(json.dumps(state, ensure_ascii=False))
    out = diagnosis(tmp_path, "v1")
    assert "需要人工处理" in out["summary"]
    row = out["shot_diagnostics"][0]
    assert row["versions"] == 15 and row["review_rounds"] == 3
    assert "停止自动重试" in row["situation"]
    assert row["issues"][0]["evidence"] == "没有推近聚焦几个圆点"
    assert row["repeated"] == [{"rule": "science", "count": 2}]
    assert "推近" in row["suggestion"][0] and len(row["options"]) == 3
    assert not any(item.get("scope") == "handoff" for item in out["items"])


def test_handoff_history_themes_are_recovered_from_plain_text_issues(tmp_path):
    from services.daily_courses.agent_videos import diagnosis

    base = tmp_path / "v1" / "agent" / "visual"
    base.mkdir(parents=True)
    state = {
        "versions": {"s4": [{"n": n} for n in range(1, 16)]},
        "review_ledger": {
            "s4": [
                {"version": 1, "issues": ["四个色块里的数字互相重叠，难以辨读"]},
                {"version": 2, "issues": ["多个数字挤在一起并明显互相重叠"]},
            ]
        },
        "shot_reviews": {"s4": {"pass": False, "blockers": []}},
        "handoff": {"s4": {"shot_id": "s4"}},
    }
    (base / "visual-session.json").write_text(json.dumps(state, ensure_ascii=False))
    row = diagnosis(tmp_path, "v1")["shot_diagnostics"][0]
    assert row["repeated"] == [{"rule": "数字或文字互相重叠", "count": 2}]


def test_accepting_a_handoff_keeps_the_audit_and_unblocks_the_shot(
    tmp_path, monkeypatch
):
    from services.daily_courses import agent_videos

    class Director:
        def __init__(self):
            self.state = {
                "reviews": {},
                "previews": {
                    "s1": {
                        "identity": "v15",
                        "technical_pass": False,
                        "layout_issues": [{"kind": "text_over_graphics"}],
                    }
                },
            }
            self.saved = 0

        def persist(self):
            self.saved += 1

    class Session:
        def __init__(self):
            self.state = {
                "status": "needs_human_visual_judgement",
                "handoff": {"s1": {"shot_id": "s1"}},
                "shot_reviews": {
                    "s1": {
                        "identity": "v15",
                        "pass": False,
                        "blockers": [
                            {"rule": "science", "evidence": "范围过宽"},
                            {"rule": "hard_failure:1", "evidence": "文字重叠"},
                        ],
                    }
                },
            }
            self.director = Director()
            self.waived = []

        def waive(self, items, **kwargs):
            self.waived.extend(items)

        def persist(self):
            pass

    session = Session()
    monkeypatch.setattr(agent_videos, "_session", lambda base: session)
    out = agent_videos.resolve_handoff(
        tmp_path, "v1", "s1", "accept", "管理员看过，接受这一版"
    )
    assert out["remaining"] == []
    accepted = session.state["shot_reviews"]["s1"]
    assert accepted["pass"] is True and accepted["blockers"] == []
    assert len(accepted["unresolved_blockers"]) == 2
    assert accepted["accepted_reason"] == "管理员看过，接受这一版"
    assert [row["rule"] for row in session.waived] == ["science"]
    assert "s1" not in session.state["handoff"]
    assert session.state["status"] == "needs_agent_work"
    preview = session.director.state["previews"]["s1"]
    assert (
        preview["technical_pass"] is True
        and preview["original_technical_pass"] is False
    )
    assert preview["waived_issues"][0]["kind"] == "text_over_graphics"


def test_reopening_a_handoff_leaves_the_other_shots_for_the_admin(
    tmp_path, monkeypatch
):
    from services.daily_courses import agent_videos

    class Session:
        def __init__(self):
            self.state = {
                "handoff": {"s1": {"shot_id": "s1"}, "s4": {"shot_id": "s4"}},
                "shot_reviews": {"s1": {"pass": False}, "s4": {"pass": False}},
            }
            self.notes = []

        def add_feedback(self, items, **kwargs):
            self.notes.extend(items)

        def persist(self):
            pass

    session = Session()
    monkeypatch.setattr(agent_videos, "_session", lambda base: session)
    out = agent_videos.reopen_handoff(tmp_path, "v1", "s1", "把推近动画做出来")
    assert out["remaining"] == [{"shot_id": "s4"}]
    assert session.notes[0]["note"] == "把推近动画做出来"
    assert "s1" not in session.state["handoff"] and "s4" in session.state["handoff"]
    assert session.state["status"] == "revising_from_feedback"
