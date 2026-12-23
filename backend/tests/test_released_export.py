"""11-18 事故：六镜审片全部放行，却因为渲染宿主升级导致源码指纹整体漂移、
s4 连预演都没有，导出被 `missing()` / `passes()` / `film_review` 三道门禁卡死，
agent 又在 s1 反复预演触发防死循环，整片永远出不来。

管理员放行之后必须有一条**确定性的导出通道**：用当前源码渲染、拼接、发布，
不再回头问 agent、不再调模型、不再拿旧指纹当理由拒绝。
"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

import pytest

from services.explainer_video import VideoError
from services.explainer_video.lab.director.stages import export as export_mod
from services.explainer_video.lab.director.stages import intro as intro_mod


class FakeDirector:
    def __init__(self, folder, state):
        self.folder = Path(folder)
        self.state = state
        self.assert_calls = 0
        self.persisted = False

    def assert_story_reviewed(self):
        self.assert_calls += 1

    def missing(self):
        # 指纹漂移：所有镜头的审片记录都不再绑定当前源码。
        return [shot["id"] for shot in self.effective_story()["shots"]]

    def effective_story(self):
        return self.state["story"]

    def persist(self):
        self.persisted = True


@pytest.fixture
def rig(monkeypatch):
    # 不用 pytest 的 tmp_path：沙箱里它的 basetemp 目录复用会抛 EEXIST，
    # 让一个纯逻辑测试莫名其妙地 error。这里自建唯一目录，跑完清掉。
    temp_root = Path(tempfile.mkdtemp(prefix="wf-released-export-"))
    folder = temp_root / "visual"
    state = {
        "story": {
            "title": "放行测试片",
            "shots": [
                {"id": "s1", "duration": 2.0, "captions": []},
                {"id": "s2", "duration": 2.0, "captions": []},
            ],
        },
        "components": {
            "s1": {"source": "A.line(0,0,1,1)", "identity": "old-one"},
            "s2": {"source": "A.dot(1,1)", "identity": "old-two"},
        },
        # s2 从来没有预演过；s1 的预演是旧版源码。
        "previews": {
            "s1": {
                "identity": "stale",
                "directory": str(folder / "shots" / "s1" / "stale"),
            }
        },
        "reviews": {},
        "story_key": "story-key",
        "policy_key": "policy-key",
        "status": "needs_agent_work",
    }
    director = FakeDirector(folder, state)
    rendered = []

    def fake_capture(where, shot, source, *, video=False):
        key = export_mod.identity(shot, source)
        directory = Path(where) / "shots" / shot["id"] / key[:16]
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "picture.mp4").write_bytes(b"encoded")
        rendered.append((shot["id"], video, source))
        return {
            "identity": key,
            "shot_id": shot["id"],
            "directory": str(directory),
            "contact": str(directory / "contact.jpg"),
            "worker": {
                "states": [
                    {"seconds": 0.0, "labels": []},
                    {"seconds": 1.0, "labels": []},
                ],
                "deterministic": True,
                "errors": [],
            },
            "technical_pass": True,
        }

    class ProbeResult:
        stdout = json.dumps({"streams": [{"duration": "2.0", "nb_frames": "48"}]})

    monkeypatch.setattr(export_mod, "DirectorSession", lambda _folder: director)
    monkeypatch.setattr(export_mod, "capture", fake_capture)
    monkeypatch.setattr(export_mod, "verify_encoding", lambda *a, **k: {"ok": True})
    monkeypatch.setattr(export_mod, "score", lambda *a, **k: {"score": "fallback"})
    monkeypatch.setattr(export_mod, "export_subtitles", lambda *a, **k: "subs.srt")
    monkeypatch.setattr(export_mod.ff, "run", lambda *a, **k: None)
    monkeypatch.setattr(export_mod.subprocess, "run", lambda *a, **k: ProbeResult())
    monkeypatch.setattr(intro_mod, "richest_frame", lambda *a, **k: None)
    monkeypatch.setattr(intro_mod, "attach", lambda *a, **k: {"duration": 0})
    yield {
        "folder": folder,
        "director": director,
        "rendered": rendered,
        "state": state,
    }
    shutil.rmtree(temp_root, ignore_errors=True)


def test_default_export_still_rejects_drifted_reviews(rig):
    """旧通道的门禁不能被动掉：没有管理员放行时，漂移仍然必须被拦。"""
    with pytest.raises(VideoError, match="unreviewed current shots"):
        export_mod.export(rig["folder"])


def test_missing_ffprobe_stops_export_before_first_shot(rig, monkeypatch):
    monkeypatch.delenv("FFPROBE_BIN", raising=False)
    monkeypatch.delenv("FFMPEG_BIN", raising=False)
    monkeypatch.setenv("PATH", str(rig["folder"]))

    with pytest.raises(VideoError, match="后端找不到 ffprobe"):
        export_mod.export(rig["folder"], released=True)

    assert rig["rendered"] == []
    assert not (rig["folder"] / "candidate").exists()


def test_configured_ffprobe_works_outside_backend_path(tmp_path, monkeypatch):
    probe = tmp_path / "ffprobe"
    probe.touch(mode=0o700)
    monkeypatch.setenv("PATH", str(tmp_path / "other"))
    monkeypatch.setenv("FFPROBE_BIN", str(probe))

    assert export_mod.ff.ffprobe_exe() == str(probe)


def test_released_export_ignores_drift_and_missing_previews(rig):
    result = export_mod.export(rig["folder"], released=True)
    assert result["status"] == "pending_human_review"
    assert (rig["folder"] / "candidate" / "segments.txt").is_file()
    assert (rig["folder"] / "candidate" / "preview.html").is_file()
    saved = json.loads((rig["folder"] / "result.json").read_text())
    assert saved["released_without_agent_review"] is True
    assert rig["director"].assert_calls == 0


def test_released_export_renders_every_shot_from_current_source(rig):
    export_mod.export(rig["folder"], released=True)
    assert [row[0] for row in rig["rendered"]] == ["s1", "s2"]
    assert all(row[1] is True for row in rig["rendered"])
    assert set(rig["state"]["previews"]) == {"s1", "s2"}
    assert rig["director"].persisted is True


@pytest.mark.parametrize(
    "daily, draft, composed",
    [
        (True, False, True),
        (True, True, False),
        (False, False, True),
    ],
)
def test_export_uses_music_without_effect_cues_for_daily_courses(
    rig, monkeypatch, daily, draft, composed
):
    from services.explainer_video.lab.director.sound.compose import soundtrack
    from services.explainer_video.lab.director.sound.score import fallback

    visual = rig["folder"]
    folder = visual / "review-drafts" / "snapshot" if draft else visual
    folder.mkdir(parents=True)
    rig["director"].folder = folder
    story = rig["state"]["story"]
    story["sound_design"] = {"music": "ambient"}
    story["shots"][0]["sound_events"] = [{"time": 0.75, "kind": "whoosh"}]
    chosen = fallback(story)
    if daily:
        (visual.parent / "course-video-task.json").write_text("{}")
    if composed:
        chosen["key"] = "E"
        (folder / "sound-score.json").write_text(json.dumps({"score": chosen}))

    monkeypatch.setattr(export_mod, "score", soundtrack)
    export_mod.export(folder, draft=draft, released=not draft)

    design = json.loads((folder / "candidate" / "sound-design.json").read_text())
    expected_score = {**chosen, "cues": []} if daily else chosen
    assert design["score"] == expected_score
    assert [event["kind"] for event in design["events"]] == (
        [] if daily else ["whoosh"]
    )
    assert design["rms"] > 0.001


def test_released_export_never_calls_a_model(rig, monkeypatch):
    """放行导出是纯本地渲染：配乐、片头、导出都不允许再向模型发请求。"""
    import services.explainer_video.lab.director.sound.compose as compose_mod

    def forbidden(*a, **k):
        raise AssertionError("released export must not call an LLM")

    monkeypatch.setattr(compose_mod, "compose", forbidden)
    monkeypatch.setattr(intro_mod, "render", forbidden)
    export_mod.export(rig["folder"], released=True)
    assert len(rig["rendered"]) == 2


def test_inspection_export_keeps_layout_issue_and_fills_failed_shot(rig, monkeypatch):
    original = export_mod.capture

    def capture(where, shot, source, *, video=False):
        if shot["id"] == "s2" and "镜头画面待补" not in source:
            raise export_mod.subprocess.TimeoutExpired(cmd="worker", timeout=180)
        preview = original(where, shot, source, video=video)
        if shot["id"] == "s1":
            preview["layout_issues"] = [
                {
                    "kind": "scene_region_text_collision",
                    "seconds": 1.25,
                    "evidence": "文字重叠",
                    "bounds": [[10, 10, 20, 20]],
                }
            ]
        return preview

    monkeypatch.setattr(export_mod, "capture", capture)
    result = export_mod.export(rig["folder"], draft=True, inspection=True)
    assert result["review_draft"] and not result["released_without_agent_review"]
    assert [row["kind"] for row in result["export_findings"]] == [
        "scene_region_text_collision",
        "placeholder",
    ]
    assert [row[0] for row in rig["rendered"]] == ["s1", "s2"]
    assert "镜头画面待补" in rig["rendered"][1][2]
    findings = rig["folder"] / "candidate" / "export-findings.json"
    assert json.loads(findings.read_text())["findings"] == result["export_findings"]


def test_released_export_names_a_shot_that_has_no_source(rig):
    rig["state"]["components"]["s2"]["source"] = ""
    with pytest.raises(VideoError, match="s2"):
        export_mod.export(rig["folder"], released=True)


def test_released_export_refuses_a_failed_render(rig, monkeypatch):
    original = export_mod.capture

    def broken(where, shot, source, *, video=False):
        result = original(where, shot, source, video=video)
        result["worker"]["errors"] = ["canvas worker crashed"]
        return result

    monkeypatch.setattr(export_mod, "capture", broken)
    with pytest.raises(VideoError, match="s1"):
        export_mod.export(rig["folder"], released=True)


def test_export_released_publishes_and_leaves_a_consistent_state(rig, monkeypatch):
    """放行导出后，制作会话、审核包、成片、DB 不能各说各话（11-17 的教训）。"""
    from services.daily_courses import agent_videos
    from services.explainer_video.lab.director.stages import export as export_mod
    from services.explainer_video.lab.director.stages import review_package
    from services.explainer_video.lab.director.stages import visual as visual_mod

    visual = rig["folder"]
    visual.mkdir(parents=True, exist_ok=True)
    (visual / "candidate").mkdir(exist_ok=True)
    (visual / "candidate" / "film.mp4").write_bytes(b"encoded")
    base = visual.parent
    monkeypatch.setattr(agent_videos, "folder", lambda _root, _vid: base)
    (visual / "director-session.json").write_text("{}")
    session_state = {
        "reviewer_model": "test",
        "status": "needs_agent_work",
        "admin_attention": [],
    }
    (visual / "visual-session.json").write_text(json.dumps(session_state))

    class FakeVisualSession:
        def __init__(self, *a, **k):
            self.state = session_state

        def persist(self):
            (visual / "visual-session.json").write_text(json.dumps(self.state))

    calls = []
    monkeypatch.setattr(visual_mod, "VisualSession", FakeVisualSession)
    monkeypatch.setattr(
        export_mod, "export", lambda _folder, **kw: calls.append(("export", kw))
    )
    monkeypatch.setattr(
        review_package,
        "build",
        lambda _s: (calls.append(("build",)), {"package": {"title": "x"}})[1],
    )
    monkeypatch.setattr(
        agent_videos,
        "publish",
        lambda _root, _vid: (calls.append(("publish",)), {"title": "x"})[1],
    )

    quality = base / "quality.json"
    quality.write_text(
        json.dumps(
            {
                "status": "blocked",
                "film_ready": True,
                "blocking_issues": ["s6 的旧审片意见"],
            }
        )
    )

    meta = agent_videos.export_released(base.parent, base.name, reason="测试放行")
    assert ("export", {"released": True}) in calls
    assert any(call[0] == "build" for call in calls)
    assert any(call[0] == "publish" for call in calls)
    saved = json.loads((visual / "visual-session.json").read_text())
    assert saved["status"] == "film_ready_for_human_review"
    assert saved["admin_attention"][-1]["kind"] == "admin_release_export"
    archived = json.loads(quality.read_text())
    assert archived["status"] == "passed"
    assert archived["blocking_issues"] == []
    assert archived["accepted_blocking_issues"][0]["issue"] == "s6 的旧审片意见"
    assert meta["video"].endswith("final.mp4")
    # 收尾可重跑（中断后补跑）：不能堆重复的放行留痕或重复归档。
    agent_videos.finalize_released_export(base.parent, base.name, reason="测试放行")
    again = json.loads((visual / "visual-session.json").read_text())
    assert (
        sum(
            row.get("kind") == "admin_release_export"
            for row in again["admin_attention"]
        )
        == 1
    )
    assert len(json.loads(quality.read_text())["accepted_blocking_issues"]) == 1
