"""Parallel full-film phase: concurrency, per-shot scoping, coordinator rounds."""

import pytest
import asyncio
import json
import math
import re

from agent_core.llm.base import LLMResponse, StreamFinishEvent, ToolCallRequest
from services.explainer_video.lab.director.stages import parallel
from services.explainer_video.lab.director.stages.tools.film import continuity_context
from test_director_film import SOURCE
from test_visual_agent import film_ready, make_preview, no_calibration


def test_parallel_film_runs_share_browser_slots():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    first_started = Event()
    release_first = Event()
    second_waiting = Event()
    second_started = Event()

    def first_capture():
        first_started.set()
        assert release_first.wait(timeout=2)

    def second_capture():
        second_started.set()

    first = parallel.throttled(first_capture, 1)
    second = parallel.throttled(second_capture, 1)

    def other_film():
        second_waiting.set()
        second()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first_result = pool.submit(first)
        assert first_started.wait(timeout=2)
        second_result = pool.submit(other_film)
        try:
            assert second_waiting.wait(timeout=2)
            assert not second_started.wait(timeout=0.15)
        finally:
            release_first.set()
        first_result.result(timeout=2)
        second_result.result(timeout=2)
        assert second_started.is_set()


class FakeAgent:
    """Each worker: write → render → review, then stop. Tracks overlap."""

    model_name = "fixture-agent"

    def __init__(self, delay=0.05, rewrite=()):
        self.active = 0
        self.peak = 0
        self.delay = delay
        self.rewrite = set(rewrite)
        self.shots = []

    async def stream_think(self, messages, **kwargs):
        text = json.dumps(messages, ensure_ascii=False)
        sid = re.findall(r"(?:做镜头|制作) (beat-\d)", text)[-1]
        done = 0
        for message in reversed(messages):
            if message["role"] == "user":
                break
            if message["role"] == "tool":
                done += 1
        self.active += 1
        self.peak = max(self.peak, self.active)
        await asyncio.sleep(self.delay)
        self.active -= 1
        version = (
            60
            + int(sid[-1])
            + (10 if sid in self.rewrite and "整片审查指出" in text else 0)
        )
        plan = [
            (
                "write_canvas",
                {"shot_id": sid, "source": SOURCE.replace("50", str(version))},
            ),
            ("render_preview", {"shot_id": sid}),
            ("review_preview", {"shot_id": sid}),
        ]
        if done < len(plan):
            self.shots.append(sid)
            yield StreamFinishEvent(
                LLMResponse(
                    content="",
                    tool_calls=[
                        ToolCallRequest(f"{sid}-{len(self.shots)}", *plan[done])
                    ],
                    finish_reason="tool_calls",
                    usage={"total_tokens": 5},
                )
            )
        else:
            yield StreamFinishEvent(
                LLMResponse(content=f"{sid} done.", usage={"total_tokens": 5})
            )


def test_length_ratio_feedback_explains_an_already_scaled_segment_being_scaled_twice():
    relation = {
        "id": "display-ratio",
        "relation": "length_ratio",
        "segments": ["first", "second"],
        "ratio": 1 / 3,
        "when": [1, 3],
    }
    frame = {
        "seconds": 2.1,
        "geometry": {
            "first": {
                "type": "segment",
                "alpha": 1,
                "points": [[100, 200], [150, 200]],
                "encoding": {
                    "domain": [0, 4],
                    "range": [[100, 200], [300, 200]],
                    "fraction": 0.25,
                },
            },
            "second": {
                "type": "segment",
                "alpha": 1,
                "points": [[100, 300], [550, 300]],
                "encoding": {
                    "domain": [0, 4],
                    "range": [[100, 300], [700, 300]],
                    "fraction": 0.75,
                },
            },
        },
        "model_bindings": {"first": {"source_line": 9, "node": "short"}},
    }
    preview = {
        "worker": {
            "states": [frame],
            "relation_observations": [
                {"id": "display-ratio", "seconds": 2, "status": "failed"},
            ],
        }
    }
    (row,) = parallel.length_ratio_feedback({"geometry": [relation]}, preview)
    assert row["reference_ratio"] == pytest.approx(1 / 3, rel=1e-4)
    assert row["actual_ratio"] == pytest.approx(1 / 9, rel=1e-4)
    assert [
        (s["drawn_length_px"], s["reference_length_px"], s["fraction"])
        for s in row["segments"]
    ] == [
        (50, 200, 0.25),
        (450, 600, 0.75),
    ]
    assert row["segments"][0]["source_line"] == 9
    assert "参考长度比已经满足" in row["guidance"]
    frame["geometry"]["first"]["points"][1][0] = 250
    assert parallel.length_ratio_feedback({"geometry": [relation]}, preview) == []


def test_segment_fit_feedback_preserves_both_arrows_at_one_scale():
    relation = {
        "id": "force-ratio",
        "relation": "length_ratio",
        "segments": ["small", "large"],
        "ratio": 0.1,
        "when": [1, 3],
    }
    geometry = {
        "small": {"type": "arrow", "alpha": 1, "points": [[250, 400], [250, 422]]},
        "large": {"type": "arrow", "alpha": 1, "points": [[560, 400], [560, 620]]},
    }
    preview = {
        "worker": {
            "states": [{"seconds": 2, "geometry": geometry}],
            "relation_observations": [{"id": "force-ratio", "status": "unobserved"}],
        }
    }
    (fit,) = parallel.segment_fit_feedback({"geometry": [relation]}, preview)
    assert fit["common_scale_at_origins"] == 0.654
    assert fit["segments"][1] == {"id": "large", "start": [560, 400], "tip": [560, 620]}
    geometry["large"]["clipped"] = True
    assert parallel.segment_fit_feedback({"geometry": [relation]}, preview) == []


def test_arc_phase_feedback_uses_points_even_when_arc_leaves_the_stage_and_wraps_angles():
    relations = [
        {
            "id": f"pair-{name}",
            "relation": "coincident",
            "when": [5, 8],
            "anchors": [
                {"object": f"{name}-point", "at": "point"},
                {"object": f"{name}-arc", "at": "end"},
            ],
        }
        for name in ("outer", "inner", "wrapped")
    ]
    center = [430, 340]

    def circle(radius, start, sweep):
        return {
            "type": "arc",
            "center": center,
            "radius": radius,
            "start": start,
            "sweep": sweep,
            "alpha": 1,
            "solid": True,
        }

    def witness(radius, angle):
        return {
            "type": "point",
            "point": [
                center[0] + radius * math.cos(angle),
                center[1] + radius * math.sin(angle),
            ],
            "alpha": 1,
        }

    frame = {
        "seconds": 6.5,
        "geometry": {
            "outer-arc": circle(585, -0.2, -0.2),
            "outer-point": witness(585, 0.2),
            "inner-arc": circle(195, -0.2, -0.2),
            "inner-point": witness(195, math.pi + 0.2),
            "wrapped-arc": circle(100, 2.95, 0.15),
            "wrapped-point": witness(100, -3.10),
        },
    }
    preview = {
        "worker": {
            "states": [frame],
            "relation_observations": [
                {
                    "id": relation["id"],
                    "seconds": 6,
                    "status": "unobserved" if index == 0 else "failed",
                }
                for index, relation in enumerate(relations)
            ],
        }
    }
    outer, inner, wrapped = parallel.arc_phase_feedback(
        {"geometry": relations}, preview
    )
    assert outer["gap_px"] == pytest.approx(345.76)
    assert inner["gap_px"] == pytest.approx(372.58)
    assert (
        outer["arc_anchor_angle_rad"],
        outer["target_angle_rad"],
        outer["angle_delta_rad"],
    ) == (-0.4, 0.2, 0.6)
    assert inner["target_angle_rad"] == pytest.approx(-math.pi + 0.2, abs=1e-5)
    assert wrapped["angle_delta_rad"] == pytest.approx(math.tau - 6.20, abs=1e-5)
    assert outer["arc_anchor_px"][1] < 128 and outer["target_anchor_px"][1] > 128
    assert "角度差造成脱离" in outer["guidance"]
    frame["geometry"]["outer-point"]["alpha"] = 0.5
    assert [
        r["requirement_id"]
        for r in parallel.arc_phase_feedback({"geometry": relations}, preview)
    ] == [
        "pair-inner",
        "pair-wrapped",
    ]


def test_curve_projection_feedback_points_to_the_actual_stroke_and_model_binding():
    relation = {
        "id": "on-graph",
        "relation": "point_on_curve",
        "point": "marker",
        "curve": "graph",
        "when": [1, 3],
    }
    frame = {
        "seconds": 2,
        "geometry": {
            "marker": {"type": "point", "point": [180, 230], "alpha": 1},
            "graph": {
                "type": "curve",
                "points": [[100, 200], [200, 200], [300, 300]],
                "stroke_visible": True,
            },
        },
        "model_bindings": {
            "marker": {
                "model": "example",
                "coordinate_nodes": ["x", "y"],
                "value": [0.8, 0.64],
                "source_line": 56,
            }
        },
    }
    preview = {
        "worker": {
            "states": [frame],
            "relation_observations": [
                {"id": "on-graph", "seconds": 2, "status": "failed"},
            ],
        }
    }
    report = parallel.geometry_repair_feedback({"geometry": [relation]}, preview)
    (sample,) = report["curve_projection_feedback"]
    assert sample["point_px"] == [180, 230]
    assert sample["nearest_curve_point_px"] == [180, 200]
    assert sample["nearest_drawn_segment_px"] == [[100, 200], [200, 200]]
    assert sample["gap_px"] == 30
    assert sample["point_binding"]["coordinate_nodes"] == ["x", "y"]
    assert sample["point_binding"]["source_line"] == 56
    frame["geometry"]["graph"]["stroke_visible"] = False
    assert parallel.geometry_repair_feedback({"geometry": [relation]}, preview) == {}


def test_relation_window_feedback_identifies_late_visibility_and_settling_from_samples():
    from itertools import chain

    shot = {
        "geometry": [
            {"id": "visible", "when": [9, 12]},
            {"id": "recurrent", "when": [9, 12]},
            {"id": "no-opening-sample", "when": [9, 12]},
        ],
        "model_relations": [
            {"id": "settled", "when": [22, 26]},
            {"id": "never-settled", "when": [22, 26]},
        ],
    }
    cases = {
        "visible": [(9, "unobserved"), (9.15, "passed"), (11, "passed")],
        "recurrent": [(9, "failed"), (9.15, "passed"), (11, "failed")],
        "no-opening-sample": [(9.15, "failed"), (11, "passed")],
        "settled": [(22, "failed"), (23, "failed"), (23.25, "passed"), (25, "passed")],
        "never-settled": [(22, "failed"), (25, "failed")],
    }
    observations = list(
        chain.from_iterable(
            [
                {
                    "id": ident,
                    "seconds": seconds,
                    "status": status,
                    "evidence": f"{ident}:{status}",
                }
                for seconds, status in samples
            ]
            for ident, samples in cases.items()
        )
    )
    preview = {"worker": {"relation_observations": observations[::-1]}}

    settled, visible = parallel.relation_window_feedback(shot, preview)["late_openings"]
    assert settled == {
        "requirement_id": "settled",
        "window_seconds": [22, 26],
        "opening_status": "failed",
        "opening_evidence": "settled:failed",
        "last_opening_failure_seconds": 23,
        "first_passing_sample_seconds": 23.25,
    }
    assert (
        visible["requirement_id"],
        visible["opening_status"],
        visible["first_passing_sample_seconds"],
    ) == (
        "visible",
        "unobserved",
        9.15,
    )


def test_film_continuity_repair_uses_current_reviewed_adjacent_frame(tmp_path):
    from types import SimpleNamespace

    story = {
        "shots": [
            {
                "id": "pose",
                "end_image": "Camera fixed on the resting arm",
                "transition_to_next": "Keep the apparatus in place at the cut",
            },
            {
                "id": "motion",
                "start_image": "Same arm at rest",
                "action_timeline": [{"at": 4, "action": "Rotate the arm in plane"}],
            },
        ]
    }
    prompt = continuity_context(story)
    assert (
        "Rotate the arm in plane" in prompt
        and "Keep the apparatus in place at the cut" in prompt
    )
    assert "固定机位限制的是相机" in prompt

    left, right = tmp_path / "left.jpg", tmp_path / "right.jpg"
    left.touch()
    right.touch()

    def preview(key, times, paths):
        return {
            "identity": key,
            "worker": {
                "states": [{"seconds": t} for t in times],
                "pictures": [str(path) for path in paths],
            },
        }

    previews = {
        "pose": preview("pose-key", [1, 8], [right, left]),
        "motion": preview("motion-key", [3, 9], [right, left]),
    }
    review = {"identity": "pose-key", "pass": True, "blockers": []}
    blocker = {"shot_id": "motion", "rule": "consistency"}
    session = SimpleNamespace(
        director=SimpleNamespace(effective_story=lambda: story),
        current_preview=previews.__getitem__,
        state={
            "shot_reviews": {"pose": review},
            "film_review_ledger": [{"blockers": [blocker]}],
        },
    )
    frames = parallel.continuity_reference(session, "motion")
    assert (frames["reference"]["seconds"], frames["reference"]["path"]) == (8, left)
    assert (frames["current"]["seconds"], frames["current"]["path"]) == (3, right)
    review["identity"] = "stale-key"
    assert parallel.continuity_reference(session, "motion") is None
    review["identity"] = "pose-key"
    blocker["rule"] = "viewer"
    assert parallel.continuity_reference(session, "motion") is None


def test_shots_are_made_in_parallel_by_scoped_workers_and_the_film_is_exported(
    tmp_path,
):
    session, reviewer, _ = film_ready(tmp_path)
    reviewer.model_name = (
        session.reviewer_model
    )  # same image reviewer the run was bound to
    agent = FakeAgent()
    result = asyncio.run(
        parallel.run_film(
            tmp_path / "visual",
            tmp_path / "editorial",
            raw=agent,
            review_raw=reviewer,
            capture_fn=make_preview,
            calibrate_fn=no_calibration,
            export_fn=lambda folder: {"video": "film.mp4"},
            concurrency=3,
        )
    )
    assert result["status"] == "film_ready_for_human_review"
    assert agent.peak == 3  # three workers overlapped
    remaining = ["beat-2", "beat-3", "beat-4", "beat-5"]
    assert sorted(set(agent.shots)) == remaining  # style shots were not redone
    for sid in remaining:
        assert (tmp_path / "visual" / f"film-shot-{sid}-history.json").exists()
    state = json.loads((tmp_path / "visual" / "visual-session.json").read_text())
    assert state["parallel"]["concurrency"] == 3 and all(
        w["passed"] for w in state["parallel"]["workers"]
    )
    assert (tmp_path / "visual" / "candidate" / "review-package.json").exists()


def test_a_worker_cannot_touch_another_shot(tmp_path):
    session, reviewer, _ = film_ready(tmp_path)
    reviewer.model_name = (
        session.reviewer_model
    )  # same image reviewer the run was bound to
    session.begin_film()
    from services.explainer_video.lab.director.stages.visual import registry

    base = registry(
        session, reviewer, capture_fn=make_preview, calibrate_fn=no_calibration
    )
    tools = parallel.worker_tools(base, session, "beat-2")

    async def call(name, **kwargs):
        return [
            json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    other = asyncio.run(call("write_canvas", shot_id="beat-3", source=SOURCE))
    assert not other["ok"] and "another worker" in other["error"]
    own = asyncio.run(
        call("write_canvas", shot_id="beat-2", source=SOURCE.replace("50", "81"))
    )
    assert own["ok"]
    brief = asyncio.run(call("inspect_shot"))
    assert (
        brief["shot"]["id"] == "beat-2"
        and brief["previous_shot"]["id"] == "beat-1"
        and "beat-0" in brief["approved_style_shots"]["source_chars"]
    )
    prompt = parallel.worker_system("beat-2")
    assert "关键帧（必须声明）" in prompt and "标签与版面引擎（必须使用）" in prompt
    for section in ("components", "science"):
        reference = asyncio.run(call("read_canvas_reference", section=section))
        assert reference["ok"] and reference["reference"] not in prompt
        assert (
            reference["reference"] in (parallel.DOCS / "component_api.md").read_text()
        )
    invalid = asyncio.run(call("read_canvas_reference", section="other"))
    assert not invalid["ok"]
    assert tools.get("review_film") is None and tools.get("submit_film") is None


def test_flagged_shots_go_back_to_their_workers_and_the_round_limit_submits(tmp_path):
    session, reviewer, _ = film_ready(tmp_path)
    reviewer.model_name = (
        session.reviewer_model
    )  # same image reviewer the run was bound to
    reviewer.wrong = ("beat-3",)  # the viewer test keeps flagging beat-3
    agent = FakeAgent(delay=0, rewrite=("beat-3",))
    result = asyncio.run(
        parallel.run_film(
            tmp_path / "visual",
            tmp_path / "editorial",
            raw=agent,
            review_raw=reviewer,
            capture_fn=make_preview,
            calibrate_fn=no_calibration,
            export_fn=lambda folder: {"video": "film.mp4"},
            concurrency=2,
        )
    )
    assert (
        result["status"] == "film_ready_for_human_review"
        and result["film_review_rounds"] == 3
    )
    assert agent.shots.count("beat-3") > 3  # it was sent back after the first review
    package = json.loads(
        (tmp_path / "visual" / "candidate" / "review-package.json").read_text()
    )
    assert package["admin_attention"][0]["shot_id"] == "beat-3"


def test_renders_are_capped_separately_from_agents(tmp_path, monkeypatch):
    import threading
    import time

    session, reviewer, _ = film_ready(tmp_path)
    reviewer.model_name = session.reviewer_model
    monkeypatch.setenv("EXPLAINER_PARALLEL_RENDERS", "2")
    lock = threading.Lock()
    active = [0]
    peak = [0]

    def slow_capture(folder, shot, source):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.15)
        with lock:
            active[0] -= 1
        return make_preview(folder, shot, source)

    agent = FakeAgent(delay=0.01)
    result = asyncio.run(
        parallel.run_film(
            tmp_path / "visual",
            tmp_path / "editorial",
            raw=agent,
            review_raw=reviewer,
            capture_fn=slow_capture,
            calibrate_fn=no_calibration,
            export_fn=lambda folder: {"video": "film.mp4"},
            concurrency=4,
        )
    )
    assert result["status"] == "film_ready_for_human_review"
    assert (
        agent.peak >= 3 and peak[0] == 2
    )  # more agents than renders, renders capped at 2


def test_pilot_parallel_plans_only_then_draws_every_shot_with_pilots_first_and_a_style_gate(
    tmp_path, monkeypatch
):
    from test_visual_agent import editorial_ready, selected, film_ready
    from services.explainer_video.lab.director.stages.visual import (
        VisualSession,
        registry,
    )

    # The fixture reviewer (shot, style and viewer verdicts) comes from a serial-mode session.
    _, reviewer, _ = film_ready(tmp_path / "other")
    monkeypatch.setenv("EXPLAINER_PILOT_PARALLEL", "1")
    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    assert session.state["pilot_parallel"]
    planning = registry(
        session, None, capture_fn=make_preview, calibrate_fn=no_calibration
    )
    assert (
        planning.get("write_canvas") is None
        and planning.get("review_style") is None
        and planning.get("submit_visual")
    )
    selected(session)
    assert (
        session.submit()["status"] == "style_ready_for_full_production"
        and session.state["style_gate"] == "pending"
    )
    reviewer.model_name = session.reviewer_model
    agent = FakeAgent()
    result = asyncio.run(
        parallel.run_film(
            tmp_path / "visual",
            tmp_path / "editorial",
            raw=agent,
            review_raw=reviewer,
            capture_fn=make_preview,
            calibrate_fn=no_calibration,
            export_fn=lambda folder: {"video": "film.mp4"},
            concurrency=3,
        )
    )
    assert result["status"] == "film_ready_for_human_review"
    assert set(agent.shots[:2]) == {"beat-0", "beat-1"}  # pilots start first
    assert sorted(set(agent.shots)) == [
        "beat-0",
        "beat-1",
        "beat-2",
        "beat-3",
        "beat-4",
        "beat-5",
    ]
    state = json.loads((tmp_path / "visual" / "visual-session.json").read_text())
    assert state["style_gate"] == "passed"


def test_shot_brief_groups_a_huge_issue_list_instead_of_sending_every_sample():
    from types import SimpleNamespace
    from services.explainer_video.lab.director.stages import parallel

    rows = [
        {
            "kind": "text_too_small",
            "text": str(i % 3),
            "seconds": i / 4,
            "effective_size": 12,
            "minimum": 18,
        }
        for i in range(3000)
    ]
    story = {"shots": [{"id": "s1", "duration": 10}]}
    director = SimpleNamespace(
        effective_story=lambda: story,
        shot=lambda sid: story["shots"][0],
        state={
            "components": {},
            "previews": {
                "s1": {"identity": "x", "technical_pass": False, "layout_issues": rows}
            },
        },
    )
    session = SimpleNamespace(
        director=director,
        state={"selected": {}},
        facts={},
        storyboard_entry=lambda sid: None,
    )
    brief = parallel.shot_brief(session, "s1")
    issues = brief["last_preview"]["layout_issues"]
    assert len(issues) == 3 and sum(i["count"] for i in issues) == 3000
    assert len(json.dumps(brief, ensure_ascii=False)) < 20000


def test_only_the_latest_frame_message_is_sent_as_an_image(tmp_path):
    from PIL import Image
    from services.explainer_video.lab.director.perceive.frames import (
        frame_message,
        attach_frames,
    )

    a, b = tmp_path / "a.jpg", tmp_path / "b.jpg"
    Image.new("RGB", (1600, 900), "white").save(a)
    Image.new("RGB", (64, 64), "red").save(b)
    msgs = [
        {"role": "user", "content": "go"},
        frame_message("old frames", [a]),
        {"role": "assistant", "content": "ok"},
        frame_message("new frames", [b]),
    ]
    out = attach_frames(msgs)
    assert out[1]["content"].startswith("old frames") and "省略" in out[1]["content"]
    urls = [
        p["image_url"]["url"] for p in out[3]["content"] if p.get("type") == "image_url"
    ]
    assert len(urls) == 1 and urls[0].startswith("data:image/jpeg;base64,")
    assert msgs[3]["content"][1]["image_url"]["url"].startswith(
        "file://"
    )  # the stored history keeps paths


def test_shot_model_settings(monkeypatch):
    from services.explainer_video.lab.director.robust import models

    monkeypatch.delenv("EXPLAINER_SHOT_SEES_FRAMES", raising=False)
    monkeypatch.setenv("EXPLAINER_AGENT_MODEL", "deepseek-v4-pro-202606")
    monkeypatch.delenv("EXPLAINER_SHOT_MODEL", raising=False)
    assert models.shot_model() == "deepseek-v4-flash" and models.shot_sees_frames()
    monkeypatch.setenv("EXPLAINER_SHOT_MODEL", "deepseek-v4-flash")
    assert models.shot_sees_frames()
    monkeypatch.setenv("EXPLAINER_SHOT_SEES_FRAMES", "0")
    assert not models.shot_sees_frames()


def test_a_blind_author_gets_a_description_of_its_new_preview_once_per_version(
    tmp_path,
):
    import asyncio
    from types import SimpleNamespace
    from PIL import Image
    from agent_core.llm.base import LLMResponse
    from agent_core.memory.strategies import WindowMemory
    from services.explainer_video.lab.director.perceive.eyes import describe_frames

    c = tmp_path / "contact.jpg"
    Image.new("RGB", (64, 36), "white").save(c)
    shot = {"id": "s1", "captions": [{"zh": "动作变成文字"}], "must_see": "机械臂"}
    director = SimpleNamespace(
        state={
            "previews": {
                "s1": {
                    "identity": "abc123",
                    "contact": str(c),
                    "layout_issues": [{"kind": "stage_sparse"}],
                }
            }
        },
        shot=lambda sid: shot,
    )
    session = SimpleNamespace(
        director=director, state={}, log=lambda *a, **k: None, persist=lambda: None
    )

    class Eyes:
        calls = 0

        async def async_think(self, messages, **kw):
            Eyes.calls += 1
            assert (
                sum(1 for p in messages[0]["content"] if p.get("type") == "image_url")
                == 3
            )
            return LLMResponse(
                content="机械臂伸进标题带；右侧 x 700–1200 空着。", finish_reason="stop"
            )

    m = WindowMemory(window=12, messages=[])
    asyncio.run(describe_frames(m, "s1", session, Eyes()))
    asyncio.run(describe_frames(m, "s1", session, Eyes()))
    texts = [x["content"] for x in m.all_messages()]
    assert (
        Eyes.calls == 1
        and len(texts) == 2
        and texts[0].startswith("[看图助手]")
        and "标题带" in texts[0]
    )
    director.state["previews"]["s1"].update(
        identity="def456", layout_issues=[{"kind": "text_collision"}]
    )
    asyncio.run(describe_frames(m, "s1", session, Eyes()))
    assert Eyes.calls == 1  # text errors first: no look yet
    director.state["previews"]["s1"].update(layout_issues=[{"kind": "stage_sparse"}])
    asyncio.run(describe_frames(m, "s1", session, Eyes()))
    assert Eyes.calls == 2
    director.state["previews"]["s1"].update(identity="ghi789", layout_issues=[])
    asyncio.run(describe_frames(m, "s1", session, Eyes()))
    assert Eyes.calls == 2  # a clean preview goes to review, not to the eyes


class GivesUpOnce(FakeAgent):
    """beat-2 gives up in its first conversation (never renders); after the simplified restart it works normally."""

    async def stream_think(self, messages, **kwargs):
        text = json.dumps(messages, ensure_ascii=False)
        if (
            re.findall(r"做镜头 (beat-\d)", text)[-1] == "beat-2"
            and "从头简化重做" not in text
        ):
            self.shots.append("beat-2-gave-up")
            yield StreamFinishEvent(
                LLMResponse(content="cannot do it", usage={"total_tokens": 5})
            )
            return
        async for event in super().stream_think(messages, **kwargs):
            yield event


def test_a_failed_shot_is_restarted_at_once_not_after_the_round(tmp_path):
    # v4 audit T1: harness s3 stopped at 07:52 and was restarted at 08:13, after every other shot had finished.
    session, reviewer, _ = film_ready(tmp_path)
    reviewer.model_name = session.reviewer_model
    agent = GivesUpOnce(delay=0.02)
    result = asyncio.run(
        parallel.run_film(
            tmp_path / "visual",
            tmp_path / "editorial",
            raw=agent,
            review_raw=reviewer,
            capture_fn=make_preview,
            calibrate_fn=no_calibration,
            export_fn=lambda folder: {"video": "film.mp4"},
            concurrency=2,
        )
    )
    assert result["status"] == "film_ready_for_human_review"
    rows = [
        json.loads(lx)
        for lx in (tmp_path / "visual" / "decisions.jsonl").read_text().splitlines()
    ]
    assert [r["shot_id"] for r in rows if r.get("decision") == "restart_now"] == [
        "beat-2"
    ]
    order = [
        w["shot_id"]
        for w in json.loads((tmp_path / "visual" / "visual-session.json").read_text())[
            "parallel"
        ]["workers"]
    ]
    assert (
        order.count("beat-2") == 2
        and order[-1] != "beat-2"
        or order.index("beat-2") < order.index("beat-5")
    )


class RecordsChoice(FakeAgent):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.choices = []

    async def stream_think(self, messages, **kwargs):
        self.choices.append(kwargs.get("tool_choice"))
        async for event in super().stream_think(messages, **kwargs):
            yield event


def test_workers_must_call_a_tool_until_their_shot_passes(tmp_path):
    # v5 determinant: long reasoning prose before the tool call ran past the call deadline repeatedly.
    session, reviewer, _ = film_ready(tmp_path)
    reviewer.model_name = session.reviewer_model
    agent = RecordsChoice(delay=0)
    result = asyncio.run(
        parallel.run_film(
            tmp_path / "visual",
            tmp_path / "editorial",
            raw=agent,
            review_raw=reviewer,
            capture_fn=make_preview,
            calibrate_fn=no_calibration,
            export_fn=lambda folder: {"video": "film.mp4"},
            concurrency=2,
        )
    )
    assert result["status"] == "film_ready_for_human_review"
    # forced while working; once the shot passed the loop's own default ('auto') goes through untouched
    assert "required" in agent.choices and any(c != "required" for c in agent.choices)


def test_a_flagged_shot_with_no_review_left_goes_to_the_admin_without_more_rounds(
    tmp_path, monkeypatch
):
    # Smoke v6 11-06: s2 had used its reviews; the whole-film review flagged it 3 times and each round re-kept the same version.
    session, reviewer, _ = film_ready(tmp_path)
    reviewer.model_name = session.reviewer_model
    reviewer.wrong = ("beat-3",)
    monkeypatch.setattr(parallel, "_budget_used", lambda session, sid: sid == "beat-3")
    agent = FakeAgent(delay=0, rewrite=("beat-3",))
    result = asyncio.run(
        parallel.run_film(
            tmp_path / "visual",
            tmp_path / "editorial",
            raw=agent,
            review_raw=reviewer,
            capture_fn=make_preview,
            calibrate_fn=no_calibration,
            export_fn=lambda folder: {"video": "film.mp4"},
            concurrency=2,
        )
    )
    assert (
        result["status"] == "film_ready_for_human_review"
        and result["film_review_rounds"] == 1
    )
    assert result["film_findings_to_admin"] == ["beat-3"]
    package = json.loads(
        (tmp_path / "visual" / "candidate" / "review-package.json").read_text()
    )
    assert package["admin_attention"][0]["shot_id"] == "beat-3"


def test_a_style_shot_without_a_source_tells_the_worker_not_to_wait(tmp_path):
    # Bench vla 11-06: pilot workers read each other's empty sources 944 times (pilot-parallel: drawn at the same time).
    session, reviewer, _ = film_ready(tmp_path)
    session.begin_film()
    session.state["selected"] = {"beat-2": "pilot", "beat-3": "pilot"}
    from services.explainer_video.lab.director.stages.visual import registry

    base = registry(
        session, reviewer, capture_fn=make_preview, calibrate_fn=no_calibration
    )
    tools = parallel.worker_tools(base, session, "beat-2")

    async def call(name, **kwargs):
        return [
            json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    other = asyncio.run(call("read_style_source", shot_id="beat-3"))
    own = asyncio.run(call("read_style_source", shot_id="beat-2"))
    assert (
        not other["ok"]
        and "Do not wait" in other["error"]
        and not own["ok"]
        and "your own shot" in own["error"]
    )
    brief = asyncio.run(call("inspect_shot"))
    assert (
        "note" in brief["approved_style_shots"]
        and "this shot is one of them" in brief["approved_style_shots"]["note"]
    )


def test_a_shot_that_never_passes_the_checks_is_handed_to_the_admin(tmp_path):
    # Bench determinant v6 11-06: s7 ran out of renders twice; every version had hard findings, and the whole film stopped.
    from pathlib import Path
    from services.explainer_video.lab.director.stages.visual import registry
    from services.explainer_video.lab.director.stages.export import passes

    session, reviewer, _ = film_ready(tmp_path)
    reviewer.model_name = session.reviewer_model
    session.begin_film()

    def failing(folder, shot, source):
        p = make_preview(folder, shot, source)
        (Path(p["directory"]) / "component.js").write_text(source)
        if shot["id"] == "beat-2":
            p.update(
                technical_pass=False,
                layout_issues=[
                    {"kind": "text_collision", "evidence": "two labels overlap"}
                ],
            )
        return p

    base = registry(session, reviewer, capture_fn=failing, calibrate_fn=no_calibration)

    async def call(name, **kwargs):
        return [json.loads(x) async for x in base.get(name).async_stream_run(**kwargs)][
            -1
        ]

    for version in (61, 71):
        asyncio.run(
            call(
                "write_canvas",
                shot_id="beat-2",
                source=SOURCE.replace("50", str(version)),
            )
        )
        assert not asyncio.run(call("render_preview", shot_id="beat-2"))[
            "technical_pass"
        ]
    session.state.setdefault("stuck_shots", {})["beat-2"] = {
        "reason": "technical_failures"
    }
    kept = asyncio.run(base.get("handoff_shot").fn(shot_id="beat-2"))
    assert kept and kept["shot_id"] == "beat-2"
    row = next(r for r in session.film_status()["shots"] if r["shot_id"] == "beat-2")
    assert (
        not row["passed"]
        and session.state["admin_attention"][-1]["kind"] == "technical_handoff"
    )
    assert "beat-2" in session.state["handoff"]
    assert (
        session.state["admin_attention"][-1]["technical_issues"][0]["kind"]
        == "text_collision"
    )
    prior = session.director.state["previews"]["beat-2"]
    assert prior["forced_handoff"] and passes(
        {"technical_pass": False, "worker": {"deterministic": True, "errors": []}},
        prior,
        prior["identity"],
    )
    assert not passes(
        {
            "technical_pass": False,
            "worker": {"deterministic": True, "errors": ["boom"]},
        },
        prior,
        prior["identity"],
    )


def test_a_nan_crash_names_the_shape_of_the_layout_fields():
    # Bench kakeya v6 11-06: s7 read A.layout("timeline").line.x0; line is [x0, x1, y] and every render crashed on NaN.
    from services.explainer_video.lab.director.stages.tools.preview import layout_hint

    src = 'const L = A.layout("timeline", {n: 3.0}); const line = L.line; A.text(ctx, "1917", line.x0, line.y, 18.0);'
    hint = layout_hint(
        'Canvas worker failed: Error: text "1917" was drawn at x=NaN, y=NaN', src
    )
    assert "line[0], line[1], line[2]" in hint and "line.x0" in hint
    assert (
        layout_hint("SyntaxError: Unexpected token", src) == ""
        and layout_hint("x=NaN", 'A.text(ctx,"a",x,y)') == ""
    )


class SlowStraggler(FakeAgent):
    async def stream_think(self, messages, **kwargs):
        if (
            re.findall(r"做镜头 (beat-\d)", json.dumps(messages, ensure_ascii=False))[
                -1
            ]
            == "beat-5"
        ):
            await asyncio.sleep(0.4)
        async for event in super().stream_think(messages, **kwargs):
            yield event


class FlagOnce:
    """viewer_verdict's `wrong`: flags beat-2 in the first whole-film review only."""

    def __init__(self):
        self.round = 0

    def __contains__(self, sid):
        return self.round == 0 and sid == "beat-2"

    def __bool__(self):
        first = self.round == 0
        self.round += 1
        return first


def test_the_whole_film_is_reviewed_early_while_the_last_shot_is_still_drawn(
    tmp_path, monkeypatch
):
    # 11-07 (admin: shorten the film phase): v7 waited for the slowest shot, then reopened shots for another round.
    monkeypatch.setattr(parallel, "EARLY_POLL", 0.02)
    session, reviewer, _ = film_ready(tmp_path)
    reviewer.model_name = session.reviewer_model
    reviewer.wrong = FlagOnce()
    release = asyncio.Event()

    class WaitingStraggler(FakeAgent):
        async def stream_think(self, messages, **kwargs):
            sid = re.findall(
                r"做镜头 (beat-\d)", json.dumps(messages, ensure_ascii=False)
            )[-1]
            if sid == "beat-5" and any(
                m.get("role") == "tool" and '"contact"' in str(m.get("content"))
                for m in messages
            ):
                await release.wait()  # real barrier, not a race against a 0.4s sleep
            async for event in super().stream_think(messages, **kwargs):
                yield event

    agent = WaitingStraggler(delay=0, rewrite=("beat-2",))
    original_review = reviewer.async_think

    async def review_with_release(messages, *a, **k):
        answer = await original_review(messages, *a, **k)
        if "第一次看这部科普短片的观众" in json.dumps(messages, ensure_ascii=False):
            release.set()
        return answer

    reviewer.async_think = review_with_release
    result = asyncio.run(
        asyncio.wait_for(
            parallel.run_film(
                tmp_path / "visual",
                tmp_path / "editorial",
                raw=agent,
                review_raw=reviewer,
                capture_fn=make_preview,
                calibrate_fn=no_calibration,
                export_fn=lambda folder: {"video": "film.mp4"},
                concurrency=4,
            ),
            45,
        )
    )
    assert result["status"] == "film_ready_for_human_review"
    rows = [
        json.loads(lx)
        for lx in (tmp_path / "visual" / "decisions.jsonl").read_text().splitlines()
    ]
    early = [r for r in rows if r.get("decision") == "early_film_review"]
    assert (
        early
        and early[0]["straggler"] == "beat-5"
        and early[0]["reopened"] == ["beat-2"]
    )
    ledger = json.loads((tmp_path / "visual" / "visual-session.json").read_text())[
        "film_review_ledger"
    ]
    assert (
        ledger[0].get("early") and result["film_review_rounds"] == 1
    )  # the early round does not count
    assert agent.shots.count("beat-2") > 3  # beat-2 was reworked


class ReworkForever(FakeAgent):
    """After the whole-film review flags beat-2, its worker keeps rewriting and rendering and never reviews."""

    async def stream_think(self, messages, **kwargs):
        text = json.dumps(messages, ensure_ascii=False)
        sid = re.findall(r"做镜头 (beat-\d)", text)[-1]
        if sid == "beat-2" and "整片审查指出" in text:
            self.shots.append(sid)
            n = len(self.shots)
            name, args = (
                (
                    "write_canvas",
                    {"shot_id": sid, "source": SOURCE.replace("50", str(100 + n))},
                )
                if n % 2
                else ("render_preview", {"shot_id": sid})
            )
            if "rework budget" in text.split("整片审查指出")[-1]:
                yield StreamFinishEvent(
                    LLMResponse(content="stopping", usage={"total_tokens": 5})
                )
                return
            yield StreamFinishEvent(
                LLMResponse(
                    content="",
                    tool_calls=[ToolCallRequest(f"{sid}-{n}", name, args)],
                    finish_reason="tool_calls",
                    usage={"total_tokens": 5},
                )
            )
            return
        async for event in super().stream_think(messages, **kwargs):
            yield event


def test_reopened_shot_stops_when_only_its_higher_layer_rejected_version_remains(
    tmp_path, monkeypatch
):
    # Bench determinant v8 11-07: s5 passed at 13 min, was reopened for a caption nuance and redrawn for 17 more minutes.
    monkeypatch.setenv("EXPLAINER_EARLY_FILM_REVIEW", "0")
    session, reviewer, _ = film_ready(tmp_path)
    reviewer.model_name = session.reviewer_model

    class Always:
        def __contains__(self, sid):
            return sid == "beat-2"

        def __bool__(self):
            return True

    reviewer.wrong = Always()
    agent = ReworkForever(delay=0)
    from pathlib import Path

    def keeps_source(folder, shot, source):
        p = make_preview(folder, shot, source)
        (Path(p["directory"]) / "component.js").write_text(source)
        return p

    result = asyncio.run(
        parallel.run_film(
            tmp_path / "visual",
            tmp_path / "editorial",
            raw=agent,
            review_raw=reviewer,
            capture_fn=keeps_source,
            calibrate_fn=no_calibration,
            export_fn=lambda folder: {"video": "film.mp4"},
            concurrency=4,
        )
    )
    assert result["status"] == "needs_human_visual_judgement"
    rows = [
        json.loads(lx)
        for lx in (tmp_path / "visual" / "decisions.jsonl").read_text().splitlines()
    ]
    assert any(
        r.get("decision") == "reopen_unresolved" and r["shot_id"] == "beat-2"
        for r in rows
    )
    assert not any(r.get("decision") == "reopen_restored" for r in rows)
    from services.explainer_video.lab.director.stages.tools.preview import (
        REOPEN_RENDERS,
    )

    renders = [
        r for r in rows if r.get("plugin") == "checks" and r.get("shot_id") == "beat-2"
    ]
    assert (
        len(renders) <= 1 + REOPEN_RENDERS + 1
    )  # first pass + capped rework + the restore
    state = json.loads((tmp_path / "visual/visual-session.json").read_text())
    assert state["handoff"]["beat-2"]["stop_reason"] == "reopened_review_unresolved"
    assert state["handoff"]["beat-2"]["blockers"]
    assert len(state["versions"]["beat-2"]) < 10


class FixAgent(FakeAgent):
    """Every write of beat-2 is a new version (a fixture worker that edits after a failed review)."""

    async def stream_think(self, messages, **kwargs):
        async for event in super().stream_think(messages, **kwargs):
            calls = event.response.tool_calls or []
            if (
                calls
                and calls[0].name == "write_canvas"
                and calls[0].arguments["shot_id"] == "beat-2"
            ):
                n = sum(1 for x in self.shots if x == "beat-2")
                yield StreamFinishEvent(
                    LLMResponse(
                        content="",
                        tool_calls=[
                            ToolCallRequest(
                                calls[0].id,
                                "write_canvas",
                                {
                                    "shot_id": "beat-2",
                                    "source": SOURCE.replace("50", str(120 + n)),
                                },
                            )
                        ],
                        finish_reason="tool_calls",
                        usage={"total_tokens": 5},
                    )
                )
                continue
            yield event


def _science_reviewer(reviewer, fails):
    state = {"left": fails}

    class Science(type(reviewer)):
        async def async_think(self, messages, *a, **k):
            r = await super().async_think(messages, *a, **k)
            text = json.dumps(messages, ensure_ascii=False)
            data = json.loads(r.content)
            if (
                "must_see" in data
                and "issues" in data
                and "镜头 beat-2" in text
                and state["left"] > 0
            ):
                state["left"] -= 1
                data["issues"] = [
                    {
                        "severity": "blocker",
                        "rule": "science",
                        "seconds": "2",
                        "evidence": "the valley is labelled 极大值",
                    }
                ]
                data["pass"] = False
                return LLMResponse(content=json.dumps(data))
            return r

    out = Science()
    out.model_name = reviewer.model_name
    return out


@pytest.mark.parametrize("fails", [2, 99])
def test_repeated_content_error_stops_before_more_focused_rewrites(
    tmp_path, monkeypatch, fails
):
    # Maths batch 11-07: hs-derivative s6 was kept with 极大值 on a valley and went into the film.
    from services.explainer_video.lab.director.reviews import shot_review

    monkeypatch.setattr(shot_review, "MAX_FRESH_REVIEWS", 1)
    monkeypatch.setenv("EXPLAINER_EARLY_FILM_REVIEW", "0")
    session, reviewer, _ = film_ready(tmp_path)
    reviewer.model_name = session.reviewer_model
    contract, prompt = shot_review.contract, shot_review.prompt
    monkeypatch.setattr(
        shot_review,
        "contract",
        lambda shot, *a, **k: {**contract(shot, *a, **k), "fixture_shot": shot["id"]},
    )
    monkeypatch.setattr(
        shot_review,
        "prompt",
        lambda spec, *a, **k: (
            prompt(spec, *a, **k) + f"\n镜头 {spec.get('fixture_shot')}"
        ),
    )
    from pathlib import Path

    def keeps_source(folder, shot, source):
        p = make_preview(folder, shot, source)
        (Path(p["directory"]) / "component.js").write_text(source)
        return p

    result = asyncio.run(
        parallel.run_film(
            tmp_path / "visual",
            tmp_path / "editorial",
            raw=FixAgent(delay=0),
            review_raw=_science_reviewer(reviewer, fails),
            capture_fn=keeps_source,
            calibrate_fn=no_calibration,
            export_fn=lambda folder: {"video": "film.mp4"},
            concurrency=4,
        )
    )
    # This fixture explicitly caps fresh reviews at one plus the content
    # extension. Its review budget stops before the shared repair-cycle cap;
    # retaining a candidate cannot conceal the unresolved content error.
    assert result["status"] == "needs_human_visual_judgement"
    state = json.loads((tmp_path / "visual" / "visual-session.json").read_text())
    assert state["handoff"]["beat-2"]["stop_reason"] == "review_exhausted"
    assert len(state["review_ledger"]["beat-2"]) == 2
    assert all(not row["pass"] for row in state["review_ledger"]["beat-2"])
    assert any(row.get("directory") for row in state["versions"]["beat-2"])
    assert not (tmp_path / "visual" / "candidate" / "review-package.json").exists()
