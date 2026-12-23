"""Stopped runs retain an inspection candidate without granting quality approval."""

import json
from pathlib import Path

import pytest
from PIL import Image

from services.explainer_video import VideoError
from services.daily_courses import agent_videos, videos


def make_run(tmp_path):
    visual = tmp_path / "visual"
    visual.mkdir()
    good = visual / "shots" / "s1" / "good"
    good.mkdir(parents=True)
    (good / "component.js").write_text('const saved = "good";')
    state = {
        "story": {
            "title": "候选片",
            "shots": [{"id": "s1", "duration": 2, "captions": []}],
        },
        "components": {"s1": {"source": 'const current = "bad";', "identity": "bad"}},
        "previews": {},
        "reviews": {},
        "status": "crafting",
        "story_key": "story",
    }
    visual_state = {
        "status": "needs_human_visual_judgement",
        "handoff": {"s1": {"shot_id": "s1", "stop_reason": "version_cap"}},
        "shot_reviews": {
            "s1": {
                "identity": "bad",
                "pass": False,
                "blockers": [{"rule": "science", "evidence": "数量不一致"}],
            }
        },
        "versions": {
            "s1": [
                {
                    "n": 1,
                    "identity": "good",
                    "technical_pass": True,
                    "directory": str(good),
                },
                {"n": 15, "identity": "bad", "technical_pass": False},
            ]
        },
    }
    (visual / "director-session.json").write_text(json.dumps(state))
    (visual / "visual-session.json").write_text(json.dumps(visual_state))
    return visual


def fake_export(folder, **kwargs):
    assert kwargs == {"draft": True}, "must not claim admin release"
    data = json.loads((folder / "director-session.json").read_text())
    assert data["components"]["s1"]["source"] == 'const saved = "good";'
    dest = folder / "candidate"
    dest.mkdir()
    (dest / "film.mp4").write_bytes(b"fixture-video")
    (dest / "story.json").write_text(json.dumps(data["story"]))
    (dest / "subtitles.bilingual.srt").write_text("1\n")
    Image.new("RGB", (32, 18), "white").save(dest / "cover.jpg")
    return {
        "video": str(dest / "film.mp4"),
        "duration": 2,
        "title": "候选片",
        "technical_verification": {"technical_pass": True},
        "review_draft": True,
    }


def test_saved_best_source_is_exported_in_an_isolated_snapshot(tmp_path):
    from services.explainer_video.lab.director.stages.candidate import (
        build_review_draft,
    )

    visual = make_run(tmp_path)
    before = {p.name: p.read_bytes() for p in visual.glob("*session.json")}
    result = build_review_draft(visual, export_fn=fake_export)
    assert Path(result["video"]).is_file()
    assert result["review_draft"] and result["quality_status"] == "blocked"
    assert result["shots"][0]["source_version"] == 1
    assert result["shots"][0]["content_status"] == "unverified"
    assert result["shots"][0]["open_findings"]
    assert before == {p.name: p.read_bytes() for p in visual.glob("*session.json")}
    result2 = build_review_draft(
        visual, export_fn=lambda *a, **k: pytest.fail("duplicate render")
    )
    assert result2["video"] == result["video"]


def test_missing_source_names_the_shot_and_does_not_skip_it(tmp_path):
    from services.explainer_video.lab.director.stages.candidate import (
        build_review_draft,
    )

    visual = make_run(tmp_path)
    path = visual / "director-session.json"
    data = json.loads(path.read_text())
    data["story"]["shots"].append({"id": "s2", "duration": 2, "captions": []})
    path.write_text(json.dumps(data))
    with pytest.raises(VideoError, match="s2"):
        build_review_draft(
            visual, export_fn=lambda *a, **k: pytest.fail("must preflight")
        )


def test_workbench_edits_follow_source_version_and_apply_in_inspection(tmp_path):
    from services.explainer_video.lab.director.stages import (
        candidate,
        layout_adjustment,
    )

    visual = make_run(tmp_path)
    path = visual / "director-session.json"
    state = json.loads(path.read_text())
    source = (
        'function draw(ctx,t,d,A) { A.graphic(ctx,"chart",()=>{'
        'A.text(ctx,"标签",300+t*20,230,24,A.C.ink); }); return {}; }'
    )
    state["components"]["s1"]["source"] = source
    state["previews"]["s1"] = {
        "identity": "bad",
        "layout_issues": [
            {
                "kind": "scene_region_text_obstruction",
                "elements": ["标签"],
                "bounds": [[300, 218, 350, 241]],
                "seconds": 1,
            },
            {
                "kind": "scene_region_box_violation",
                "elements": ["chart"],
                "bounds": [[300, 218, 350, 241]],
                "seconds": 1,
            },
        ],
    }
    path.write_text(json.dumps(state))
    available = layout_adjustment.targets(visual)
    assert [(row["label"], row["kind"]) for row in available] == [
        ("标签", "text"),
        ("chart", "graphic"),
    ]
    key = available[0]["source_key"]
    change = {"dx": -15, "dy": 40, "scale": 1.2}
    layout_adjustment.save(visual, "s1", "标签", "text", key, change)
    layout_adjustment.save(visual, "s1", "chart", "graphic", key, change)
    with pytest.raises(VideoError, match="版本"):
        layout_adjustment.save(visual, "s1", "标签", "text", "stale", change)

    def fake_inspection(folder, **kwargs):
        assert kwargs["draft"] and kwargs["inspection"]
        snapshot = json.loads((folder / "director-session.json").read_text())
        edited = snapshot["components"]["s1"]["source"]
        assert (
            "300+t*20" in edited
            and "ctx.setTransform" in edited
            and "y + (40)" in edited
        )
        movie = folder / "film.mp4"
        movie.write_bytes(b"fixture")
        return {"video": str(movie)}

    candidate.build_review_draft(visual, export_fn=fake_inspection, inspection=True)
    assert json.loads(path.read_text())["components"]["s1"]["source"] == source
    assert (
        layout_adjustment.inspection_source(visual, "s1", source + "\n")
        == source + "\n"
    )


def test_render_failure_does_not_create_a_ready_draft(tmp_path):
    from services.explainer_video.lab.director.stages.candidate import (
        build_review_draft,
    )

    visual = make_run(tmp_path)

    def fail(*args, **kwargs):
        raise VideoError("s1 render crashed")

    with pytest.raises(VideoError, match="s1"):
        build_review_draft(visual, export_fn=fail)
    assert not (visual / "review-draft.json").exists()


def test_stopped_draft_is_blocked_and_cannot_be_force_published(tmp_path, monkeypatch):
    visual = make_run(tmp_path)
    monkeypatch.setattr(agent_videos, "folder", lambda root, vid: visual.parent)
    from services.explainer_video.lab.director.stages import candidate

    real = candidate.build_review_draft
    monkeypatch.setattr(
        candidate,
        "build_review_draft",
        lambda folder: real(folder, export_fn=fake_export),
    )
    result = agent_videos.review_draft(tmp_path, "v1")
    assert result["review_draft"] and (tmp_path / "v1" / "final.mp4").is_file()
    quality = json.loads((tmp_path / "v1" / "quality.json").read_text())
    assert quality["status"] == "blocked" and quality["film_ready"]
    assert quality["blocking_issues"] and quality["gates"]["visual"] == "blocked"
    with pytest.raises(VideoError, match="预览片"):
        agent_videos.force_publish(tmp_path, "v1", "test reason")


def test_admin_can_watch_stopped_draft_but_public_cannot(tmp_path, monkeypatch):
    root = tmp_path / "v1"
    root.mkdir()
    (root / "final.mp4").write_bytes(b"mp4")
    monkeypatch.setattr(videos, "root", lambda: tmp_path)
    video = {"id": "v1", "status": "needs_admin", "result": {"review_draft": True}}
    monkeypatch.setattr(videos, "get", lambda cid: video)
    assert videos.file("c1", "video")[0] == root / "final.mp4"
    with pytest.raises(VideoError):
        videos.file("c1", "video", public=True)


def test_admin_can_publish_the_exact_technically_verified_export(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routers import admin_daily_courses as admin
    from services.explainer_video.common import digest, file_digest

    video_id, key = "a" * 32, "b" * 64
    snapshot = tmp_path / video_id / "agent" / "visual" / "review-drafts" / key[:20]
    snapshot.mkdir(parents=True)
    movie = tmp_path / video_id / "final.mp4"
    movie.write_bytes(b"export-from-workbench")
    export = {
        "snapshot_key": key,
        "video_sha256": file_digest(movie),
        "technical_verification": {"technical_pass": True},
    }
    report = snapshot / "draft-result.json"
    report.write_text(json.dumps(export))
    course = {"id": "c1", "status": "published", "date": "2026-11-26"}
    video = {
        "id": video_id,
        "status": "needs_admin",
        "result": {
            "generator": "agent",
            "review_draft": True,
            "snapshot_key": key,
            "duration": 4,
        },
    }
    monkeypatch.setattr(videos, "root", lambda: tmp_path)
    monkeypatch.setattr(videos, "get", lambda _: video)
    monkeypatch.setattr(videos, "quality_status", lambda _: {"status": "blocked"})
    monkeypatch.setattr(videos.repo, "get_course", lambda _: course)
    monkeypatch.setattr(videos.repo, "add_event", lambda *args, **kwargs: None)
    monkeypatch.setattr(admin, "_admin_course", lambda _: video)

    def update(_, version, *, expect=(), **fields):
        assert version == video_id and video["status"] in expect
        video.update(fields)
        return True

    monkeypatch.setattr(videos, "update", update)
    app = FastAPI()
    app.include_router(admin.router)
    route = "/api/admin/daily-courses/c1/video/force-publish"
    body = {"video_id": video_id, "snapshot_key": key, "reason": "已观看并确认可以发布"}
    with TestClient(app) as client:
        assert client.post(route, json=body).status_code in (401, 403)
        app.dependency_overrides[admin.require_admin] = lambda: None
        assert client.post(route, json=body).status_code == 409
        report.write_text(
            json.dumps({**export, "export_findings": [{"kind": "layout"}]})
        )
        assert (
            client.post(route, json={**body, "snapshot_key": "c" * 64}).status_code
            == 409
        )
        movie.write_bytes(b"different-render")
        assert client.post(route, json=body).status_code == 409
        movie.write_bytes(b"export-from-workbench")
        assert videos.present("c1", public=True) is None
        report.write_text(
            json.dumps(
                {
                    **export,
                    "export_findings": [
                        {"kind": "placeholder", "shot_id": "s1", "evidence": "渲染超时"}
                    ],
                }
            )
        )
        blocked = client.post(route, json=body)
        assert blocked.status_code == 409
        assert "s1 仍是占位画面" in blocked.json()["detail"]
        report.write_text(
            json.dumps({**export, "export_findings": [{"kind": "layout"}]})
        )
        layout_route = "/api/admin/daily-courses/c1/video/layout"
        visual = snapshot.parent.parent
        source = (
            "function draw(c,t,d,A) { A.text(c, 'label', 100, 200, 22, '#111111'); }"
        )
        (visual / "director-session.json").write_text(
            json.dumps(
                {
                    "components": {"s1": {"source": source}},
                }
            )
        )
        adjustment = {"dx": 10, "dy": 0, "scale": 1, "anchor": [100, 200]}
        saved = client.post(
            layout_route,
            json={
                "video_id": video_id,
                "shot_id": "s1",
                "source_key": digest(source),
                "changes": {f"{source.index('A.text')}:1": adjustment},
            },
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["course"]["result"]["layout_pending_export"]
        stale = client.post(route, json=body)
        assert stale.status_code == 409
        assert "重新导出" in stale.json()["detail"]
        video["result"].pop(
            "layout_pending_export"
        )  # Successful export replaces result.
        for action in ("resume", "generate"):
            stale = client.post(
                route.rsplit("/", 1)[0] + "/" + action, json={"video_id": "c" * 32}
            )
            assert stale.status_code == 409
            assert "版本已变化" in stale.json()["detail"]
        assert client.post(route, json=body).status_code == 200
        assert video["result"]["admin_publication"]["video_sha256"] == file_digest(
            movie
        )
        assert videos.present("c1", public=True)["id"] == video_id
        assert videos.file("c1", "video", public=True)[0] == movie
        videos.review("c1", video_id, "unpublish")
        assert videos.present("c1", public=True) is None


@pytest.mark.parametrize(
    "stage,status",
    [
        ("canvas", "needs_agent_work"),
        ("canvas", "needs_human_visual_judgement"),
        ("film", "needs_agent_work"),
        ("film", "needs_human_visual_judgement"),
    ],
)
def test_production_stop_uses_draft_delivery_not_publish(
    tmp_path, monkeypatch, stage, status
):
    import asyncio
    from services.explainer_video.lab.director import workflow

    async def stop(*args, **kwargs):
        make_run(args[0])
        return {"status": status, "stage": stage}

    def inspection(root, video_id, *, inspection=False):
        assert inspection is True
        return {"review_draft": True, "quality_status": "blocked"}

    monkeypatch.setattr(workflow, "run", stop)
    monkeypatch.setattr(
        agent_videos,
        "review_draft",
        inspection,
    )
    monkeypatch.setattr(
        agent_videos, "publish", lambda *args: pytest.fail("no approval")
    )
    result = asyncio.run(
        agent_videos.produce(tmp_path, "v1", "topic", lambda *args: None)
    )
    assert result["review_draft"] and result["quality_status"] == "blocked"


def test_draft_encoding_is_distinct_from_admin_release(rig):  # noqa: F811
    from services.explainer_video.lab.director.stages import export as exporter

    result = exporter.export(rig["folder"], draft=True)
    assert result["review_draft"] and not result["released_without_agent_review"]
    assert result["status"] == "review_draft_unapproved"
    assert len(rig["rendered"]) == 2


def test_queue_keeps_delivered_draft_needs_admin(tmp_path, monkeypatch):
    import asyncio

    async def draft(*args, **kwargs):
        (tmp_path / "v1").mkdir(exist_ok=True)
        (tmp_path / "v1" / "final.mp4").write_bytes(b"mp4")
        return {"generator": "agent", "review_draft": True}

    saved = []
    monkeypatch.setattr(videos, "root", lambda: tmp_path)
    monkeypatch.setattr(videos, "generator", lambda: "agent")
    monkeypatch.setattr(videos, "_materials", lambda course, *, full_cards=False: {})
    monkeypatch.setattr(
        videos,
        "quality_status",
        lambda vid: {
            "status": "blocked",
            "film_ready": True,
            "blocking_issues": ["s1 未审"],
        },
    )
    monkeypatch.setattr(videos, "update", lambda *args, **kwargs: saved.append(kwargs))
    monkeypatch.setattr(agent_videos, "produce", draft)
    monkeypatch.setattr(agent_videos, "reports", lambda *args, **kwargs: {})
    monkeypatch.setattr(videos.repo, "add_event", lambda *args, **kwargs: None)
    asyncio.run(
        videos._work(
            {"title": "topic", "date": "2026-11-18"},
            "c1",
            "v1",
            False,
            lambda *args: None,
        )
    )
    assert saved[-1]["status"] == "needs_admin"
    assert saved[-1]["result"]["review_draft"]
    assert "未通过" in saved[-1]["error"]


# Exercise the existing export fixture without inventing another encoder.
from test_released_export import rig  # noqa: E402,F401
