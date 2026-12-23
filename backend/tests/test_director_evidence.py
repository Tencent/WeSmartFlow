"""Step 4 (11-04): scene record, relations and their regressions, evidence pack, versions, escalation ladder, dual diagnosis."""

import asyncio
import json
import os
from types import SimpleNamespace

from services.explainer_video.lab.director.render.canvas import capture
from services.explainer_video.lab.director.checks.relations import (
    objects,
    relations,
    compare_versions,
)
from services.explainer_video.lab.director.perceive.evidence import pack, numbered
from services.explainer_video.lab.director.perceive import eyes
from services.explainer_video.lab.director.core import versions
from services.explainer_video.lab.director.reviews import ladder

SHOT = {
    "id": "rel",
    "duration": 4,
    "theme": "light",
    "captions": [{"start": 0, "end": 4, "zh": "关系。", "en": "Relations."}],
}


def source(held_x):
    """A generic holder (an arrow) and a held object (raw drawing); held_x None = follow the arrow's end point."""
    x = "tip[0]" if held_x is None else f"{held_x:.1f}"
    return (
        'const KEY_FRAMES = [[1.0, "held"], [2.0, "held"], [3.0, "held"]];\n'
        "function draw(ctx, t, d, A) {\n"
        "  A.backdrop(ctx, {grain: false});\n"
        '  const r = A.arrow(ctx, 200.0, 340.0, 520.0 + 20.0 * t, 340.0, {color: "blue", width: 4.0});\n'
        "  const tip = r.end;\n"
        "  // held block\n"
        f"  ctx.fillStyle = A.C.coral; ctx.fillRect({x} - 10.0, 300.0, 120.0, 80.0);\n"
        "  return {};\n}\n"
    )


def test_scene_record_names_lines_boxes_and_points_and_finds_a_lost_relation(tmp_path):
    good = capture(tmp_path / "good", SHOT, source(None))["worker"]["states"]
    bad = capture(tmp_path / "bad", SHOT, source(900.0))["worker"]["states"]
    objs = objects(good[0], source(None))
    arrow = next(o for o in objs if o["component"] == "arrow")
    raw = next(o for o in objs if o["component"] == "raw")
    assert (
        arrow["line"] == 4
        and arrow["points"]["end"][0] >= 520
        and raw["lines"] == [7, 7]
        and raw["label"] == "held block"
    )
    assert any(r["kind"] == "point_at" and r["point"] == "end" for r in relations(objs))
    lost = compare_versions(good, bad, source(None), source(900.0))
    assert (
        len(lost) == 1
        and lost[0]["point"] == "end"
        and lost[0]["now"] > 200
        and len(lost[0]["seconds"]) == 3
    )
    assert (
        compare_versions(good, good, source(None), source(None)) == []
    )  # no change, no report
    text = pack(source(None), good)
    assert (
        "arrow L4" in text
        and "raw drawing L7 (held block)" in text
        and "4|   const r = A.arrow" in text
        and "关系：" in text
    )


def test_numbered_source_caps_length():
    assert numbered("\n".join(["x"] * 500), limit=10).endswith("… (490 more lines)")


def test_versions_number_writes_flag_rewrites_and_pick_the_best():
    state = {}
    a = versions.record_write(state, "s", "id1", "a\nb\nc\nd\ne", None, "write_canvas")
    b = versions.record_write(
        state, "s", "id2", "a\nb\nc\nd\nE", "a\nb\nc\nd\ne", "patch_canvas"
    )
    c = versions.record_write(
        state, "s", "id3", "v\nw\nx\ny\nz", "a\nb\nc\nd\nE", "write_canvas"
    )
    assert (a["n"], b["n"], c["n"]) == (1, 2, 3) and not b["rewrite"] and c["rewrite"]
    assert versions.record_write(state, "s", "id2", "x", "y", "write_canvas")["repeat"]
    versions.note_preview(
        state,
        "s",
        "id1",
        technical_pass=False,
        kinds={"text_collision", "overflow"},
        directory=None,
    )
    versions.note_preview(
        state, "s", "id2", technical_pass=True, kinds=set(), directory=None
    )
    versions.note_preview(
        state,
        "s",
        "id3",
        technical_pass=False,
        kinds={"text_collision"},
        directory=None,
    )
    assert versions.best(state, "s")["n"] == 2
    note = versions.review_note(state, "s", "id1")
    assert (
        note["reviewed_version"] == 1
        and note["versions_since"] == 2
        and "not re-checked" in note["note"]
    )


def test_ladder_escalates_on_the_same_kind_and_resets_when_it_is_gone(tmp_path):
    session = SimpleNamespace(state={}, folder=tmp_path, log=lambda *a, **k: None)
    levels = [
        ladder.observe_checks(session, "s", f"v{i}", ["text_masks_graphics"])["level"]
        for i in range(7)
    ]
    assert levels == [1, 2, 3, 4, 4, 4, 4]
    assert ladder.observe_checks(session, "s", "v7", [])["level"] == 1
    assert ladder.observe_checks(session, "s", "v8", ["text_collision"])["level"] == 1
    assert (
        ladder.observe_checks(session, "s", "v8", ["text_collision"])["changed"]
        is False
    )  # same version: not counted again
    assert (
        ladder.observe_review(session, "r", "x1", ["aesthetic:contact_wrong"])["level"]
        == 1
    )
    assert (
        ladder.observe_review(session, "r", "x2", ["aesthetic:contact_wrong"])["level"]
        == 2
    )
    rows = [
        json.loads(x) for x in (tmp_path / "decisions.jsonl").read_text().splitlines()
    ]
    assert [r["decision"] for r in rows if r["plugin"] == "reviews.ladder"] == [
        "level_2",
        "level_3",
        "level_4",
        "level_1",
        "level_2",
    ]


def test_diagnosis_merges_two_models_and_marks_agreement():
    a = eyes.parse_problems(
        '{"problems":[{"lines":[42,43],"box":[100,100,200,200],"what":"label over the line","fix":"move L42"},'
        '{"lines":["L90"],"box":null,"what":"empty right side","fix":"enlarge"}]}'
    )
    b = eyes.parse_problems(
        '```json\n{"problems":[{"lines":[44],"box":null,"what":"text covers stroke","fix":"use A.label"}]}\n```'
    )
    rows = eyes.merge({"flash": a, "luna": b})
    assert rows[0]["who"] == ["flash", "luna"] and rows[0]["lines"] == [42, 43, 44]
    assert rows[1]["who"] == ["flash"] and rows[1]["lines"] == [90]
    assert eyes.parse_problems("not json") is None


def test_diagnose_mode_runs_both_models_with_the_evidence_pack(tmp_path):
    states = capture(tmp_path / "v", SHOT, source(None))
    calls = []

    class Model:
        def __init__(self, name):
            self.model_name = name

        async def async_think(self, messages, config=None):
            text = " ".join(
                p.get("text", "")
                for m in messages
                for p in (
                    m["content"]
                    if isinstance(m["content"], list)
                    else [{"text": m["content"]}]
                )
            )
            calls.append((self.model_name, "证据包" in text and "arrow L4" in text))
            return SimpleNamespace(
                content='{"problems":[{"lines":[7],"box":null,"what":"block far from arrow end","fix":"use tip"}]}',
                usage={},
                finish_reason="stop",
                metadata={},
                is_error=False,
            )

    director = SimpleNamespace(
        state={
            "previews": {
                "rel": {
                    **states,
                    "layout_issues": [{"kind": "text_collision", "evidence": "x"}],
                }
            },
            "components": {"rel": {"source": source(None)}},
        }
    )
    session = SimpleNamespace(
        state={
            "ladder": {
                "rel": {
                    "level": 2,
                    "streak": {"text_collision": 3},
                    "review_streak": {},
                }
            }
        },
        folder=tmp_path,
        director=director,
        log=lambda *a, **k: None,
        persist=lambda: None,
    )
    memory = SimpleNamespace(rows=[], append=lambda m: memory.rows.append(m))
    asyncio.run(
        eyes.describe_frames(
            memory, "rel", session, Model("flash"), second=Model("luna")
        )
    )
    assert sorted(calls) == [("flash", True), ("luna", True)]
    assert (
        "两位都指出" in memory.rows[-1]["content"]
        and "L7" in memory.rows[-1]["content"]
    )
    assert len(list(tmp_path.glob("visual-eyes-response-*.json"))) == 2


def _look(*present, compare="slightly_worse"):
    from services.explainer_video.lab.director.reviews import aesthetic_review as ar

    return {
        "findings": {
            k: {
                "present": k in present,
                "evidence": f"seen {k} at L12" if k in present else "",
            }
            for k in ar.CHECKS
        },
        "compare": compare,
        "fixes": ["move L12"],
    }


def _gate_run(tmp_path, primary, second, confirm=None):
    from services.explainer_video.lab.director.reviews.gate import aesthetic_gate

    session = SimpleNamespace(
        state={},
        folder=tmp_path,
        log=lambda *a, **k: None,
        storyboard_entry=lambda sid: None,
        director=SimpleNamespace(shot=lambda sid: {"id": sid, "captions": []}),
    )
    asked = []

    def judge(first):
        async def critique(text, images):
            asked.append(("confirm" if "核实" in text else "look", first))
            return {"confirm": confirm or {}} if "核实" in text else first

        return critique

    verdict = {"pass": True, "blockers": []}
    asyncio.run(
        aesthetic_gate(
            session,
            "s1",
            {"identity": "x" * 16, "contact": str(tmp_path / "c.jpg")},
            verdict,
            judge(primary),
            second=judge(second) if second is not None else None,
        )
    )
    return verdict, session, asked


def test_two_judges_block_only_when_agreed_or_confirmed(tmp_path):
    both, _, _ = _gate_run(
        tmp_path, _look("hero_small"), _look("hero_small", "empty_area")
    )
    assert not both["pass"] and both["aesthetic"]["judges"]["agreed"] == ["hero_small"]
    confirmed, _, asked = _gate_run(
        tmp_path,
        _look(),
        _look("contact_wrong", "empty_area"),
        confirm={
            "contact_wrong": {"true": True, "reason": "杆件穿过主体"},
            "empty_area": {"true": False, "reason": "留白合理"},
        },
    )
    assert (
        not confirmed["pass"]
        and [b["check"] for b in confirmed["blockers"]] == ["contact_wrong", "fixes"]
        and ("confirm", _look()) in asked
    )
    disputed, session, _ = _gate_run(
        tmp_path,
        _look("hollow"),
        _look(),
        confirm={"hollow": {"true": False, "reason": "图形展示了该关系"}},
    )
    assert (
        disputed["pass"]
        and session.state["aesthetic_disputed"]["s1"]["failing"] == "primary"
    )
    single, _, asked = _gate_run(tmp_path, _look("duplicated"), None)
    assert not single["pass"] and len(asked) == 1  # one judge: unchanged behaviour


def test_text_at_an_undefined_position_is_an_error_naming_the_line(tmp_path):
    # Smoke 11-05: a layout field that did not exist (L.side.cx) gave NaN positions and a cryptic Python TypeError.
    import pytest
    from services.explainer_video import VideoError

    bad = (
        "function draw(ctx, t, d, A) {\n  A.backdrop(ctx, {grain: false});\n  const L = {};\n"
        '  A.readout(ctx, "宽", "1.00", L.missing, 200.0, A.C.blue, "center");\n  return {};\n}\n'
    )
    with pytest.raises(VideoError) as error:
        capture(tmp_path / "nan", SHOT, bad)
    assert "undefined or NaN" in str(error.value) and "line 4" in str(error.value)


def test_subject_too_small_names_the_plane_drawn_outside_the_subject():
    # Smoke 11-05: 21 of 24 subject_too_small reports had the coordinate plane outside A.subject.
    from services.explainer_video.lab.director.checks.composition import subject_size

    state = {
        "seconds": 2,
        "checks": [
            {
                "kind": "subject",
                "name": "vectors",
                "stage_fraction": 0.01,
                "span": [0.01, 0.02],
                "drawn": [197, 499, 205, 507],
            }
        ],
        "scene": {
            "objects": [
                {
                    "component": "plane",
                    "line": 20,
                    "box": [0, 0, 1280, 720],
                    "points": {"box": [80, 140, 774, 548]},
                },
                {"component": "heading", "line": 18, "box": [80, 53, 414, 121]},
            ]
        },
    }
    issue = subject_size([state, {**state, "seconds": 5}], required=True)[0]
    assert issue["kind"] == "subject_too_small" and issue["outside_subject"] == [
        "A.plane at line 20 (box [80, 140, 774, 548])"
    ]
    assert "inside the A.subject callback" in issue["evidence"]


def test_level_three_hands_only_soft_findings_to_the_reviewers():
    session = SimpleNamespace(state={"ladder": {"s": {"level": 3}}})
    soft = {
        "technical_pass": False,
        "worker": {"deterministic": True, "errors": []},
        "motion": {"pass": True},
        "layout_issues": [
            {"kind": "text_over_graphics"},
            {"kind": "stage_mostly_empty"},
        ],
    }
    assert ladder.waivable(session, "s", soft) == soft["layout_issues"]
    assert (
        ladder.waivable(
            session,
            "s",
            {
                **soft,
                "layout_issues": soft["layout_issues"] + [{"kind": "text_collision"}],
            },
        )
        is None
    )
    assert ladder.waivable(session, "s", {**soft, "caption_issues": [{"x": 1}]}) is None
    assert ladder.waivable(
        SimpleNamespace(state={"ladder": {"s": {"level": 1}}}), "s", soft
    )  # from level 1 since 11-07 (waive_level)


def test_a_figure_running_under_the_subtitles_is_reported(tmp_path):
    low = (
        "function draw(ctx, t, d, A) {\n  A.backdrop(ctx, {grain: false});\n"
        "  ctx.fillStyle = A.C.coral; ctx.fillRect(300.0, 420.0, 200.0, 220.0);\n  return {};\n}\n"
    )
    issues = capture(tmp_path / "low", SHOT, low)["layout_issues"]
    issue = next(i for i in issues if i["kind"] == "graphics_in_caption_band")
    assert issue["source_candidates"][0]["line"] == 3
    assert issue["source_candidates"][0]["component"] == "raw"
    ok = low.replace("220.0", "100.0")
    assert "graphics_in_caption_band" not in {
        i["kind"] for i in capture(tmp_path / "ok", SHOT, ok)["layout_issues"]
    }


def test_caption_band_prioritizes_an_endpoint_within_the_confirmed_ink_span():
    from services.explainer_video.lab.director.checks.layout import (
        attribute_band_ink,
        caption_band,
    )

    (issue,) = caption_band([(1.25, {"edges": 115, "top": 560, "span": [774, 784]})])
    attribute_band_ink(
        issue,
        {
            "objects": [
                {
                    "line": 73,
                    "component": "ring",
                    "box": [119, 149, 782, 720],
                    "points": None,
                },
                {
                    "line": 67,
                    "component": "arrow",
                    "box": [774, 492, 786, 594],
                    "points": {"end": [780, 594]},
                },
                {
                    "line": 51,
                    "component": "line",
                    "box": [300, 562, 410, 605],
                    "points": None,
                },
            ]
        },
    )
    assert [item["line"] for item in issue["source_candidates"]] == [67, 73]
    assert "L67 arrow" in issue["evidence"]


def test_aesthetic_blocks_once_then_hands_off_and_stops_reviewing(tmp_path):
    # v4 audit T2/T3 gave one blocking round; 11-09 raised it to two (half the shots spent one round and were waved
    # through with the findings unread). After the handoff the gate is not called again and the author is told to stop.
    from services.explainer_video.lab.director.reviews import aesthetic_review as ar

    assert ar.MAX_AESTHETIC_ROUNDS == 3
    first, session, _ = _gate_run(tmp_path, _look("hero_small"), None)
    assert not first["pass"]
    from services.explainer_video.lab.director.reviews.gate import aesthetic_gate

    asked = []

    async def critique(text, images):
        asked.append(1)
        return _look("hero_small")

    second = {"pass": True, "blockers": []}
    asyncio.run(
        aesthetic_gate(
            session,
            "s1",
            {"identity": "y" * 16, "contact": str(tmp_path / "c.jpg")},
            second,
            critique,
        )
    )
    assert not second["pass"] and len(asked) == 1  # round 2 of 2 still blocks
    third = {"pass": True, "blockers": []}
    asyncio.run(
        aesthetic_gate(
            session,
            "s1",
            {"identity": "z" * 16, "contact": str(tmp_path / "c.jpg")},
            third,
            critique,
        )
    )
    assert not third["pass"] and third["repair_stage"] == "restructure"
    assert not third["aesthetic"].get("handed_to_admin")
    fourth = {"pass": True, "blockers": []}
    asyncio.run(
        aesthetic_gate(
            session,
            "s1",
            {"identity": "w" * 16, "contact": str(tmp_path / "c.jpg")},
            fourth,
            critique,
        )
    )
    assert (
        not fourth["pass"] and len(asked) == 3
    )  # rewritten picture must receive its own judgement
    assert fourth["aesthetic"]["pass"] is False
    assert fourth["aesthetic"]["handed_to_admin"] and fourth["repair_stage"] == "stop"
    assert "不要再修改" in fourth["aesthetic"]["note"]


def test_a_fact_whose_multiplier_contradicts_its_numbers_is_refused():
    # v4 audit Q1: "相差 70 倍；3,500 vs 292,000 token" (83×) reached the drawing stage and cost 31 renders.
    from services.explainer_video.lab.director.checks.factcheck import ratio_issues

    assert ratio_issues(
        "token 消耗可相差 70 倍；Aider 约 3,500 token/任务，OpenClaw 约 292,000 token/任务"
    )
    assert not ratio_issues("token 差约 83 倍：3.5k token vs 292k token")
    assert not ratio_issues(
        "用少 7 倍的参数（7B 对 55B）"
    )  # the source's own rounding (7.9×) is within tolerance
    assert not ratio_issues(
        "取一个 2×3 矩阵和 3 个向量"
    )  # a dimension, not a multiplier
    assert not ratio_issues(
        "OpenVLA 在 29 个任务上，以少 7 倍参数超越 RT-2-X（55B）"
    )  # different units are never paired


def test_shot_review_routes_caption_blockers_and_keeps_fix_in():
    from services.explainer_video.lab.director.reviews import shot_review

    text = shot_review.prompt({"must_see": ["a"], "hard_failures": ["x"]}, [], [])
    assert (
        "fix_in" in text and "示意图，不适用" in text and "不要求在画面上写出处" in text
    )


def _judge(
    blockers=(), must_visible=(True,), prior=(), learner=True, physics=True, viewer=True
):
    return {
        "perception": {
            k: "x"
            for k in (
                "light_sources",
                "shadows",
                "rays_and_arrows",
                "contacts_and_scale",
            )
        },
        "observations": ["seen"],
        "physical_consistency": {
            "consistent": physics,
            "evidence": "arm passes into the cup",
        },
        "viewer_takeaway": {
            "belief": "b",
            "correct": viewer,
            "evidence": "e",
            "fix_in": "captions",
        },
        "learner": {"can_follow": learner, "missing_step": "step"},
        "must_see": [
            {"index": i, "visible": v, "seconds": "1", "evidence": "ev"}
            for i, v in enumerate(must_visible)
        ],
        "previous_blockers": [
            {"index": i, "status": s, "evidence": "ev"} for i, s in enumerate(prior)
        ],
        "issues": [
            {"severity": "blocker", "rule": r, "evidence": "ev " + r} for r in blockers
        ],
        "pass": not blockers,
    }


def test_review_prompt_rules_from_the_replay():
    # Replay 11-05: a line-drawn arm in a cup passed as a diagram; animated readouts were asked for fact cards;
    # 70× next to 3.5k / 292k passed because 70× matched the fact card.
    from services.explainer_video.lab.director.reviews import shot_review

    text = shot_review.prompt({"must_see": ["a"], "hard_failures": ["x"]}, [], [])
    assert "不按画风" in text and "线稿" in text
    assert "图形自己的演示量" in text and "不需要事实卡" in text
    assert "即使每个数字都与事实卡一致也要核算" in text
    assert '"fix_in":"correct 为 false' in text


def test_a_misleading_viewer_takeaway_keeps_its_fix_in_and_physics_is_marked():
    from services.explainer_video.lab.director.reviews import shot_review

    spec = {"must_see": ["a"], "hard_failures": ["x"]}
    v = shot_review.normalize(_judge(physics=False, viewer=False), spec, [])
    viewer = next(b for b in v["blockers"] if b.get("viewer"))
    assert viewer["fix_in"] == "captions"
    assert any(b.get("physics") and b["fix_in"] == "picture" for b in v["blockers"])


def test_the_jury_decides_by_majority_even_when_judges_name_different_rules():
    # Replay 11-05 vla s1: two of three judges failed the shot, one under timing, one under must_see:0 (same problem).
    from services.explainer_video.lab.director.reviews import shot_review

    spec = {"must_see": ["a"], "hard_failures": ["x", "y"]}
    clean = shot_review.normalize(_judge(), spec, [])
    timing = shot_review.normalize(_judge(["timing"]), spec, [])
    hidden = shot_review.normalize(_judge(must_visible=(False,)), spec, [])
    assert shot_review.needs_tiebreak(
        [clean, timing], spec
    ) and not shot_review.needs_tiebreak([timing, hidden], spec)
    m = shot_review.merge([clean, timing, hidden], spec, [])
    assert not m["pass"] and {b["rule"] for b in m["blockers"]} == {
        "timing",
        "must_see:0",
    }
    assert m["must_see"][0]["visible"] is False and m["jury"]["judges_pass"] == [
        True,
        False,
        False,
    ]
    p = shot_review.merge([clean, timing, clean], spec, [])
    assert (
        p["pass"]
        and not p["blockers"]
        and any(x.get("disputed") and x["rule"] == "timing" for x in p["minor"])
    )
    both = shot_review.merge(
        [timing, shot_review.normalize(_judge(["timing", "hard_failure:1"]), spec, [])],
        spec,
        [],
    )
    assert (
        not both["pass"]
        and both["blockers"][0]["rule"] == "timing"
        and both["blockers"][0]["votes"] == 2
    )


def test_the_jury_merges_previous_blockers_and_the_learner_by_majority():
    from services.explainer_video.lab.director.reviews import shot_review

    spec = {"must_see": ["a"], "hard_failures": ["x"], "teaches": {"explanation": "e"}}
    prior = [{"index": 0, "rule": "must_see:0", "evidence": "not shown"}]
    fixed = shot_review.normalize(_judge(prior=("fixed",), learner=False), spec, prior)
    still = shot_review.normalize(
        _judge(prior=("still_present",), learner=False), spec, prior
    )
    m = shot_review.merge([fixed, still, fixed], spec, prior)
    assert m["pass"] and m["previous_blockers"][0]["status"] == "fixed"
    assert (
        m["learner"]["can_follow"] is False
    )  # all judges could not follow: the learner check stands
    f = shot_review.merge([still, still, fixed], spec, prior)
    assert (
        not f["pass"]
        and f["previous_blockers"][0]["status"] == "still_present"
        and f["blockers"][0]["carried_over"]
    )
    assert shot_review.merge([fixed], spec, prior) is fixed  # one judge: unchanged


def _look(present=(), compare="as_good"):
    from services.explainer_video.lab.director.reviews import aesthetic_review as A

    return A.normalize(
        {
            "findings": {
                k: {"present": k in present, "evidence": f"seen {k} here"}
                for k in A.CHECKS
            },
            "compare": compare,
            "compare_reason": "r",
            "fixes": ["enlarge the main figure"],
        }
    )


def test_aesthetic_prompt_scopes_missing_motion_to_the_approved_visual_beat():
    from services.explainer_video.lab.director.reviews import aesthetic_review

    shot = {
        "id": "s2",
        "captions": [{"zh": "端点权重时两点重合"}],
        "beats": [
            {
                "start": 16,
                "end": 24,
                "see": "滑块从 0.3 移到 0.7",
                "invariant": "P 与 Q 同横坐标",
            },
        ],
    }
    storyboard = {
        "model_relations": [
            {
                "id": "t-final",
                "relation": "equal",
                "left": {"node": "t"},
                "right": {"value": 0.7},
                "when": [22, 24],
            },
        ]
    }
    prompt = aesthetic_review.prompt(shot, storyboard)
    assert "端点权重时两点重合" in prompt and "滑块从 0.3 移到 0.7" in prompt
    assert '"t-final"' in prompt and '"when": [22, 24]' in prompt
    assert "若合同未要求把这项补充画出来，允许用字幕交代" in prompt
    assert "合同要求实际演示该情况时，须核对实际帧" in prompt
    assert "concept_not_drawn" in _look(["concept_not_drawn"])["severe"]


def test_the_aesthetic_jury_blocks_only_on_findings_every_judge_raised():
    from services.explainer_video.lab.director.reviews import aesthetic_review as A

    one = A.merge([_look(["empty_area", "hero_small"]), _look(["empty_area"])])
    assert (
        not one["pass"]
        and one["severe"] == ["empty_area"]
        and one["jury"]["disputed"] == ["hero_small"]
    )
    assert any(b["check"] == "fixes" for b in one["blockers"])
    split = A.merge(
        [_look(["hero_small"]), _look(["contact_wrong"])]
    )  # each judge saw something different
    assert (
        split["pass"]
        and not split["blockers"]
        and split["jury"]["disputed"] == ["contact_wrong", "hero_small"]
    )
    assert A.merge([_look(compare="clearly_worse"), _look(compare="slightly_worse")])[
        "pass"
    ]
    assert not A.merge(
        [_look(compare="clearly_worse"), _look(compare="clearly_worse")]
    )["pass"]
    single = _look(["hero_small"])
    assert A.merge([single]) is single


def test_the_aesthetic_gate_runs_the_jury(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from services.explainer_video.lab.director.reviews import gate

    monkeypatch.setenv("EXPLAINER_REVIEW_JURY", "2")
    answers = iter(
        [
            {
                "findings": {
                    k: {"present": k == "hero_small", "evidence": "tiny figure"}
                    for k in __import__(
                        "services.explainer_video.lab.director.reviews.aesthetic_review",
                        fromlist=["CHECKS"],
                    ).CHECKS
                },
                "compare": "slightly_worse",
                "fixes": ["x"],
            },
            {
                "findings": {
                    k: {"present": False, "evidence": ""}
                    for k in __import__(
                        "services.explainer_video.lab.director.reviews.aesthetic_review",
                        fromlist=["CHECKS"],
                    ).CHECKS
                },
                "compare": "as_good",
                "fixes": [],
            },
        ]
    )
    calls = []

    async def critique(text, images):
        calls.append(text)
        return next(answers)

    session = SimpleNamespace(
        state={},
        folder=tmp_path,
        log=lambda *a, **k: None,
        director=SimpleNamespace(shot=lambda sid: {"id": sid, "captions": []}),
        storyboard_entry=lambda sid: None,
    )
    verdict = {"pass": True, "blockers": []}
    asyncio.run(
        gate.aesthetic_gate(
            session,
            "s1",
            {"contact": tmp_path / "c.jpg", "identity": "abc"},
            verdict,
            critique,
        )
    )
    assert (
        len(calls) == 2
        and verdict["pass"]
        and verdict["aesthetic"]["judges"]["jury"]["disputed"] == ["hero_small"]
    )


def test_on_screen_arithmetic_is_computed_from_the_drawn_text():
    # Jury replay 11-05: judges passed 3.5k / 292k / 70× when it matched the fact card; the review now gets the program's sum.
    from services.explainer_video.lab.director.checks.factcheck import ratio_issues

    assert ratio_issues(" / ".join(["token 消耗能差 70 倍", "≈3.5k", "≈292k"]))
    assert not ratio_issues(" / ".join(["det = 3×2 − 1×1 = 5", "面积 = 5"]))
    import inspect
    from services.explainer_video.lab.director.stages.tools import review

    assert "程序核算了同一帧里画出的文字" in inspect.getsource(review)


def test_export_accepts_a_fresh_render_whose_only_issues_were_waived_on_that_version():
    # Smoke v5 11-05: s3 passed via the level-3 waiver, then export re-checked the video render and refused it.
    from services.explainer_video.lab.director.stages.export import passes

    raw = {
        "technical_pass": False,
        "worker": {"deterministic": True, "errors": []},
        "motion": {"pass": True},
        "overflow": [],
        "caption_issues": [],
        "layout_issues": [{"kind": "text_over_graphics"}],
    }
    prior = {
        "identity": "k",
        "technical_pass": True,
        "waived_issues": [{"kind": "text_over_graphics"}],
    }
    assert passes(raw, prior, "k")
    assert not passes(raw, {**prior, "identity": "other"}, "k")  # another version
    assert not passes(
        {**raw, "layout_issues": [{"kind": "text_collision"}]}, prior, "k"
    )  # a kind that was not waived
    assert not passes(
        {**raw, "worker": {"deterministic": True, "errors": ["boom"]}}, prior, "k"
    )
    assert not passes(
        raw, {"identity": "k", "technical_pass": True}, "k"
    )  # nothing was waived


def _scored(scores, present=()):
    from services.explainer_video.lab.director.reviews import aesthetic_review as A

    return A.normalize(
        {
            "findings": {
                k: {"present": k in present, "evidence": f"seen {k} here"}
                for k in A.CHECKS
            },
            "scores": {
                k: {"score": scores.get(k, 4), "reason": f"why {k}"} for k in A.QUALITY
            },
            "compare": "as_good",
            "fixes": ["make the figure larger"],
        }
    )


def test_quality_scores_are_parsed_averaged_across_judges_and_name_the_weakest():
    from services.explainer_video.lab.director.reviews import aesthetic_review as A

    assert len(A.QUALITY) >= 12 and {g for g, _, _ in A.QUALITY.values()} == {
        "讲解",
        "版面",
        "美感",
        "动态",
        "吸引力",
    }
    a, b = (
        _scored({"readability": 2, "motion": 3}),
        _scored({"readability": 1, "focus": 3}),
    )
    assert (
        a["quality"]["weakest"][0] == "readability"
        and a["quality"]["scores"]["motion"] == 3
    )
    m = A.merge([a, b])
    assert m["quality"]["scores"]["readability"] == 1.5 and m["jury"][
        "judge_means"
    ] == [a["quality"]["mean"], b["quality"]["mean"]]
    assert (
        A.normalize(
            {
                "findings": {k: {"present": False, "evidence": ""} for k in A.CHECKS},
                "compare": "as_good",
            }
        )["quality"]
        is None
    )
    assert A.quality_fails(m["quality"]) and not A.quality_fails(_scored({})["quality"])
    blocker = A.quality_blocker(m["quality"], m["reasons"])
    assert blocker["check"] == "quality" and "文字可读" in blocker["evidence"]


def test_a_blind_comparison_maps_back_to_versions():
    from services.explainer_video.lab.director.reviews import aesthetic_review as A

    r = A.compare_result(
        {"better": "A", "by_dimension": {"focus": "A", "color": "B", "craft": "same"}},
        "other",
    )
    assert r["better"] == "other" and r["wins"] == {"other": 1, "current": 1}
    assert A.compare_result({"better": "same"}, "current")["better"] == "same"


def test_the_gate_records_quality_and_blocks_a_low_score_once(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from services.explainer_video.lab.director.reviews import (
        gate,
        aesthetic_review as A,
    )

    monkeypatch.setenv("EXPLAINER_REVIEW_JURY", "1")
    low = {
        "findings": {k: {"present": False, "evidence": ""} for k in A.CHECKS},
        "compare": "slightly_worse",
        "fixes": ["x"],
        "scores": {
            k: {
                "score": 2 if k == "readability" else 4,
                "reason": "labels sit on lines",
            }
            for k in A.QUALITY
        },
    }

    async def critique(text, images):
        assert "文字可读" in text
        return low

    session = SimpleNamespace(
        state={"versions": {"s1": [{"n": 3, "identity": "abc"}]}},
        folder=tmp_path,
        log=lambda *a, **k: None,
        director=SimpleNamespace(shot=lambda sid: {"id": sid, "captions": []}),
        storyboard_entry=lambda sid: None,
    )
    first = {"pass": True, "blockers": []}
    asyncio.run(
        gate.aesthetic_gate(
            session,
            "s1",
            {"contact": tmp_path / "c.jpg", "identity": "abc"},
            first,
            critique,
        )
    )
    assert not first["pass"] and any(
        b.get("check") == "quality" for b in first["blockers"]
    )
    assert (
        session.state["quality"]["abc"]["version"] == 3
        and session.state["quality"]["abc"]["shot_id"] == "s1"
    )
    second = {"pass": True, "blockers": []}
    asyncio.run(
        gate.aesthetic_gate(
            session,
            "s1",
            {"contact": tmp_path / "c.jpg", "identity": "abd"},
            second,
            critique,
        )
    )
    assert not second["pass"]  # round 2 of 2 still blocks
    third = {"pass": True, "blockers": []}
    asyncio.run(
        gate.aesthetic_gate(
            session,
            "s1",
            {"contact": tmp_path / "c.jpg", "identity": "abe"},
            third,
            critique,
        )
    )
    assert not third["pass"] and third["repair_stage"] == "restructure"
    fourth = {"pass": True, "blockers": []}
    asyncio.run(
        gate.aesthetic_gate(
            session,
            "s1",
            {"contact": tmp_path / "c.jpg", "identity": "abf"},
            fourth,
            critique,
        )
    )
    assert not fourth["pass"] and fourth["aesthetic"]["handed_to_admin"]


def test_soft_findings_waive_level_is_configurable(monkeypatch):
    from types import SimpleNamespace
    from services.explainer_video.lab.director.reviews import ladder

    p = {
        "technical_pass": False,
        "worker": {"deterministic": True, "errors": []},
        "motion": {"pass": True},
        "layout_issues": [{"kind": "text_over_graphics"}],
    }

    def s(level):
        return SimpleNamespace(state={"ladder": {"s1": {"level": level}}})

    assert ladder.waivable(s(1), "s1", p)  # level 1 since 11-07
    monkeypatch.setenv("EXPLAINER_SOFT_WAIVE_LEVEL", "2")
    assert ladder.waivable(s(2), "s1", p) and not ladder.waivable(s(1), "s1", p)
    # 11-11 管理员：真的看不清的两类不再进入放行清单（统计里 1138 次放行 0 次被否决）
    for kind in ("text_masks_graphics", "text_low_contrast"):
        hard = {
            **p,
            "layout_issues": [{"kind": kind}],
        }
        assert ladder.waivable(s(1), "s1", hard) is None


def test_a_science_blocker_about_a_missing_teaching_step_goes_to_the_learner_check():
    # Smoke v5 11-05 s3: "合同的teaches要求观众看到行列式逐项展开…" was filed as science twice.
    from services.explainer_video.lab.director.reviews import shot_review

    spec = {
        "must_see": ["a"],
        "hard_failures": ["x"],
        "teaches": {"explanation": "expand"},
    }
    j = _judge(["science"])
    j["issues"][0]["evidence"] = (
        "合同的teaches要求观众看到行列式逐项展开，但画面只给出结果"
    )
    v = shot_review.normalize(j, spec, [])
    assert (
        v["pass"]
        and v["learner"]["can_follow"] is False
        and "teaches" in v["learner"]["missing_step"]
        and v["rerouted_to_learner"] == 1
    )
    wrong = _judge(["science"], viewer=False)
    wrong["issues"][0]["evidence"] = "teaches 说面积为 5，画面写成 6"
    assert not shot_review.normalize(wrong, spec, [])[
        "pass"
    ]  # the viewer gets a wrong idea: stays science
    assert "不要记成 science" in shot_review.prompt(spec, [], [])


def test_the_supervisor_does_not_kill_a_run_after_the_machine_slept(
    tmp_path, monkeypatch
):
    # 11-05: lid closed; on waking the run log looked hours old and a healthy run was stopped (twice in one day).
    from services.explainer_video.lab.director import supervise
    import services.explainer_video.lab.director.robust.health as health

    clock = {"t": 1_000_000.0, "tick": 0}
    log = tmp_path / "run.log"

    class Proc:
        pid = 1

        def poll(self):
            return None if clock["tick"] < 6 else 0

    stopped = []

    def sleep(seconds):
        clock["tick"] += 1
        clock["t"] += seconds + (
            3 * 3600 if clock["tick"] == 2 else 0
        )  # asleep for three hours during tick 2

    monkeypatch.setattr(supervise.time, "sleep", sleep)
    monkeypatch.setattr(supervise.time, "time", lambda: clock["t"])
    monkeypatch.setattr(
        supervise.subprocess,
        "Popen",
        lambda *a, **k: (os.utime(log, (clock["t"], clock["t"])), Proc())[1],
    )
    monkeypatch.setattr(supervise, "stop", lambda proc: stopped.append(proc))
    monkeypatch.setattr(supervise, "refresh_trace", lambda folder: None)
    monkeypatch.setattr(
        supervise, "status", lambda folder: "film_ready_for_human_review"
    )
    monkeypatch.setattr(health, "wait_until_available", lambda log=None: True)
    assert supervise.main([str(tmp_path)]) == 0
    assert (
        not stopped
        and "machine was asleep" in (tmp_path / "supervisor.log").read_text()
    )


def test_a_version_waived_before_keeps_its_waiver_on_a_re_render(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "EXPLAINER_SOFT_WAIVE_LEVEL", "2"
    )  # the level-1 waiver would hide what this test checks
    # Bench harness v6 11-06: s16's restored best version failed its re-render on the waived text_over_graphics.
    from types import SimpleNamespace
    from services.explainer_video.lab.director.reviews import ladder

    p = {
        "identity": "abc",
        "technical_pass": False,
        "worker": {"deterministic": True, "errors": []},
        "motion": {"pass": True},
        "layout_issues": [{"kind": "text_over_graphics"}],
    }
    (tmp_path / "decisions.jsonl").write_text(
        json.dumps(
            {
                "plugin": "reviews.ladder",
                "identity": "abc",
                "decision": "waive_to_reviewers",
                "kinds": ["text_over_graphics"],
            }
        )
        + "\n"
    )
    s = SimpleNamespace(state={"ladder": {"s1": {"level": 1}}}, folder=tmp_path)
    assert ladder.waivable(s, "s1", p) is None and ladder.waived_before(
        s, p
    )  # from the decision log
    assert not ladder.waived_before(
        s, {**p, "layout_issues": [{"kind": "text_collision"}]}
    )  # a new kind: no
    assert not ladder.waived_before(s, {**p, "identity": "other"})
    s2 = SimpleNamespace(
        state={"waived_identities": {"abc": ["text_over_graphics"]}},
        folder=tmp_path / "none",
    )
    assert ladder.waived_before(s2, p)


def test_composition_is_not_a_correctness_blocker():
    # 11-06 (admin): "subject too small / large empty area" was the most frequent unresolved blocker in the v6 bench.
    from services.explainer_video.lab.director.reviews import shot_review

    spec = {"must_see": ["a"], "hard_failures": ["x"] * 16}
    j = _judge(["hard_failure:15", "hard_failure:13", "hard_failure:1"])
    j["issues"][0]["evidence"] = "主物体明显偏小，右侧大面积空白"
    j["issues"][1]["evidence"] = "三个循环圈集中在上半部，下半部大片空着"
    j["issues"][2]["evidence"] = "标签盖住了向量箭头"
    v = shot_review.normalize(j, spec, [])
    assert [b["rule"] for b in v["blockers"]] == ["hard_failure:1"]
    assert sum(bool(m.get("to_quality")) for m in v["minor"]) == 2
    text = shot_review.prompt({"must_see": ["a"], "hard_failures": ["x"]}, [], [])
    assert "不是硬性失败" in text
    assert not any(
        "主物体太小" in h or "大块空白" in h or "构图松散" in h
        for h in shot_review.EXTRA_HARD_FAILURES
    )
    assert (
        len(shot_review.EXTRA_HARD_FAILURES) == 13
    )  # original 0..9 indexes unchanged, 3 appended
    assert "成对记号画错" in shot_review.EXTRA_HARD_FAILURES[0]
    assert "侧栏读数只是装饰" in shot_review.EXTRA_HARD_FAILURES[9]


def test_one_more_review_only_when_the_budget_ran_out_on_content(tmp_path, monkeypatch):
    # 11-06 (admin): the cap stays at 5; a shot whose last review still fails on science / must_see gets one more, once.
    import sys

    sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
    from test_visual_agent import film_ready, make_preview, no_calibration
    from test_director_film import SOURCE
    from services.explainer_video.lab.director.stages.visual import registry
    from services.explainer_video.lab.director.reviews import shot_review

    monkeypatch.setattr(shot_review, "MAX_FRESH_REVIEWS", 2)
    session, reviewer, _ = film_ready(tmp_path)
    session.begin_film()
    rule = {"r": "science"}

    class Failing(type(reviewer)):
        async def async_think(self, messages, *a, **k):
            r = await super().async_think(messages, *a, **k)
            data = json.loads(r.content)
            if "issues" in data and "must_see" in data:
                data["issues"] = [
                    {
                        "severity": "blocker",
                        "rule": rule["r"],
                        "evidence": "the claim on screen is wrong",
                    }
                ]
                data["pass"] = False
            return type(r)(content=json.dumps(data))

    tools = registry(
        session, Failing(), capture_fn=make_preview, calibrate_fn=no_calibration
    )

    async def call(name, **kwargs):
        return [
            json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    def review(n):
        asyncio.run(
            call(
                "write_canvas",
                shot_id="beat-2",
                source=SOURCE.replace("50", str(60 + n)),
            )
        )
        asyncio.run(call("render_preview", shot_id="beat-2"))
        return asyncio.run(call("review_preview", shot_id="beat-2"))

    review(1)
    second = review(2)
    assert "ONE more review" in second.get("budget_note", "")
    grants = session.state["review_budget_extensions"]["beat-2"]["grants"]
    assert [g["reviewer"] for g in grants] == ["correctness"]
    review(3)  # the extra review happens; no second grant
    assert [
        g["reviewer"]
        for g in session.state["review_budget_extensions"]["beat-2"]["grants"]
    ] == ["correctness"]
    s2, r2, _ = film_ready(tmp_path / "b")
    s2.begin_film()
    rule["r"] = "timing"
    tools = registry(
        s2, Failing(), capture_fn=make_preview, calibrate_fn=no_calibration
    )
    review(1)
    assert "budget_note" not in review(2)  # other rules: no extension


def test_soft_findings_including_repeated_labels_go_to_the_reviewers_from_the_first_version():
    from types import SimpleNamespace
    from services.explainer_video.lab.director.reviews import ladder

    p = {
        "technical_pass": False,
        "worker": {"deterministic": True, "errors": []},
        "motion": {"pass": True},
        "layout_issues": [{"kind": "duplicate_labels"}, {"kind": "text_over_graphics"}],
    }
    assert ladder.waivable(SimpleNamespace(state={}), "s1", p)
    assert not ladder.waivable(
        SimpleNamespace(state={}),
        "s1",
        {**p, "layout_issues": [{"kind": "text_collision"}]},
    )


def test_a_percentage_points_claim_gets_a_direct_rewrite_hint():
    """11-09 daily-course run: the author wrote "5 个百分点" where the source gave a single "5%"; told only that the
    number was "not a percentage stated", it went and read more sources instead of fixing the one number. The hint now
    names which of the two mistakes it is."""
    from services.explainer_video.lab.director.checks.factcheck import unsupported

    evidence = {"percents": [5.0], "counts": [], "years": set(), "plain": [5.0]}
    out = [i["evidence"] for i in unsupported("市场占有率 5 个百分点", evidence)]
    assert out and any(
        "5%" in x and "百分点" in x and "proportion itself" in x for x in out
    ), out


def test_text_straddling_the_stage_top_under_a_title_is_a_hard_layout_issue():
    """11-10 daily course s4/s5: labels at y 116–154 were half erased by the title-band repaint and nothing reported it."""
    from services.explainer_video.lab.director.checks.layout import (
        cut_by_heading,
        inspect_layout,
    )
    from services.explainer_video.lab.director.reviews.ladder import SOFT_KINDS

    title = [
        {"text": "MMLU", "role": "eyebrow", "bounds": [81, 52, 267, 65], "size": 14},
        {"text": "去污染后", "bounds": [81, 90, 554, 121], "size": 32},
    ]
    cut = {"text": "难度", "role": "token", "bounds": [657, 116, 692, 133], "size": 18}
    below = {"text": "80.9%", "bounds": [400, 140, 460, 160], "size": 18}
    assert [i["text"] for i in cut_by_heading(title + [cut, below], seconds=1)] == [
        "难度"
    ]
    assert (
        cut_by_heading([cut], seconds=1) == []
    )  # no title drawn, nothing repaints the band
    assert "text_cut_by_heading_band" not in SOFT_KINDS
    assert any(
        i["kind"] == "text_cut_by_heading_band"
        for i in inspect_layout(
            title + [cut],
            seconds=1,
            standard=__import__("json").loads(
                open("services/explainer_video/lab/director/docs/aesthetic.json").read()
            ),
        )
    )


def test_a_timed_must_see_is_judged_only_on_frames_inside_its_beat():
    """11-10 admin: review per picture, not the whole shot against one image."""
    from services.explainer_video.lab.director.reviews import shot_review
    from services.explainer_video.lab.director.stages.session import contract_view

    shot = contract_view(
        {
            "id": "s4",
            "duration": 12,
            "captions": [],
            "beats": [
                {"start": 0, "end": 3, "see": "一根高柱"},
                {"start": 3, "end": 7, "see": "同一根柱变矮"},
                {"start": 7, "end": 12, "see": "落差箭头出现"},
            ],
        }
    )
    story = {"shots": [shot], "visual_bible": {}}
    spec = shot_review.contract(shot, story, {"hard_failures": []})
    assert spec["must_see_windows"] == [[0, 3], [3, 7], [7, 12]]
    states = [{"seconds": 2.5}, {"seconds": 8.5}, {"seconds": 11.5}]
    assert shot_review.beat_frames(spec, states) == [[2.5], [], [8.5, 11.5]]
    text = (
        "\n".join(shot_review.prompt(spec, [], states))
        if isinstance(shot_review.prompt(spec, [], states), list)
        else str(shot_review.prompt(spec, [], states))
    )
    assert "只用落在这个时段里的帧" in text and "该时段没有抽样帧" in text
    legacy = shot_review.contract(
        {"id": "s1", "duration": 8, "must_see": "A；B", "captions": []},
        {"shots": [], "visual_bible": {}},
        {"hard_failures": []},
    )
    assert legacy["must_see_windows"] is None


def test_a_compound_beat_becomes_one_requirement_per_checkbox():
    """11-14: one beat sentence carried a whole picture, and the reviewer reports ~2 blockers a round, so a
    shot with 20 sub-requirements needed 5–8 reviews. Long items split on their own commas."""
    from services.explainer_video.lab.director.reviews import shot_review

    shot = {
        "id": "s1",
        "duration": 6,
        "captions": [],
        "beats": [
            {
                "start": 0,
                "end": 6,
                "see": "左边一个数独网格，右边一条公式，网格下方出现一行字'每加1，翻一倍'，再出现一个红色问号，问号右侧标注'P=NP？'并保持醒目",
            }
        ],
    }
    from services.explainer_video.lab.director.stages.session import contract_view

    story = {"shots": [shot], "visual_bible": {}}
    spec = shot_review.contract(contract_view(shot), story, {"hard_failures": []})
    assert len(spec["must_see"]) >= 3
    assert all(item.startswith("0–6s：") for item in spec["must_see"])
    assert any("每加1，翻一倍" in item for item in spec["must_see"])
    assert spec["must_see_windows"] == [[0, 6]] * len(spec["must_see"])
    # 短句整条保留，不会被拆成碎片
    short = shot_review.contract(
        contract_view(
            {
                "id": "s2",
                "duration": 4,
                "captions": [],
                "beats": [{"start": 0, "end": 4, "see": "一根高柱"}],
            }
        ),
        {"shots": [], "visual_bible": {}},
        {"hard_failures": []},
    )
    assert short["must_see"] == ["0–4s：一根高柱"]


def test_a_fixed_finding_is_rechecked_in_the_next_review():
    """Fixing B silently broke A: the satisfied items were dropped from the next prompt."""
    from services.explainer_video.lab.director.reviews import shot_review
    from services.explainer_video.lab.director.stages.tools.review import note_hold

    state = {}
    row = {
        "rule": "must_see:2",
        "evidence": "第三框写成合计 n^k+n^m，没有呈现得到原问题答案",
    }
    note_hold(state, "s5", row)
    note_hold(state, "s5", row)
    assert len(state["shot_holds"]["s5"]) == 1
    text = shot_review.prompt(
        {"must_see": ["a"], "hard_failures": []},
        [],
        [],
        held=state["shot_holds"]["s5"],
    )
    assert "必须仍然成立" in text and "第三框" in text


def test_an_oversized_history_is_archived_instead_of_killing_the_run(tmp_path):
    """11-14 pnp2: 27MB of six film runs stopped the next run before its first model call."""
    from services.explainer_video.lab.director.stages.visual import rotate_history

    class Session:
        def __init__(self):
            self.state = {}
            self.persisted = 0

        def persist(self):
            self.persisted += 1

    session = Session()
    small = tmp_path / "visual-history.json"
    small.write_text("[]")
    assert rotate_history(small, session) is None and small.exists()

    big = tmp_path / "film-history.json"
    big.write_text("x" * 2048)
    side = tmp_path / "film-history-memory.json"
    side.write_text("{}")
    rotated = rotate_history(big, session, limit_bytes=1024)
    assert (
        rotated
        and rotated.name.startswith("film-history-")
        and rotated.suffix == ".json"
    )
    assert not big.exists() and rotated.read_text().startswith("x")
    assert (
        not side.exists() and rotated.with_name(rotated.stem + "-memory.json").exists()
    )
    assert session.state["history_rotations"][0]["bytes"] == 2048


def test_a_colour_the_canvas_cannot_paint_is_rejected_before_rendering():
    """11-14 (T1): strokeStyle = "sunlight" is ignored, the previous colour is kept, and the frame is silently wrong.

    A.line/A.dot resolve palette keys (palColor since 11-13); A.text/A.math still take the colour raw, so the
    same key that works in a line is a silent no-op in a label — the check knows which call is which.
    """
    from services.explainer_video.lab.director.stages.tools.colours import colour_error

    junk = colour_error('function draw(ctx,t,d,A){A.line(ctx,0,0,10,10,"sunlight",3);}')
    assert "A.line" in junk and "sunlight" in junk
    raw_key = colour_error(
        'function draw(ctx,t,d,A){A.text(ctx,"x",0,0,20,"ink","center","sans");}'
    )
    assert "A.C.ink" in raw_key
    assert (
        colour_error(
            'function draw(ctx,t,d,A){A.line(ctx,0,0,10,10,A.C.sun,3);A.dot(ctx,5,5,3,"sun");'
            'A.text(ctx,"x",0,0,20,"#203247","center","sans");}'
        )
        == ""
    )
    # const SUN = "sunlight"; A.line(..., SUN) 也要抓到（soap2 就是这种写法）
    via_const = colour_error(
        'function draw(ctx,t,d,A){const SUN="sunlight";A.line(ctx,0,0,1,1,SUN,2);}'
    )
    assert "sunlight" in via_const
    # 引号里的逗号与嵌套括号不能把参数位置读错
    nested = (
        'function draw(ctx,t,d,A){A.text(ctx,"a,b(c)",0,0,20,"XYZ","center","sans");}'
    )
    assert "XYZ" in colour_error(nested)


def test_a_reviewer_that_skips_a_previous_blocker_does_not_kill_the_run():
    """11-15 average: 9 of 10 items answered, normalize refused, review_preview retried six times, run dead.

    A missing answer must not become a pass: the item counts as still_present, so the shot stays blocked and
    the admin note stays open — but a bookkeeping gap no longer costs the whole topic.
    """
    from services.explainer_video.lab.director.reviews import shot_review

    spec = {"must_see": ["a"], "hard_failures": []}
    priors = [
        {"index": 0, "rule": "must_see:0", "evidence": "第一处"},
        {"index": 1, "rule": "science", "evidence": "第二处"},
    ]
    verdict = _judge(prior=("fixed",))
    out = shot_review.normalize(verdict, spec, priors)
    assert [row["status"] for row in out["previous_blockers"]] == [
        "fixed",
        "still_present",
    ]
    assert out["previous_blockers_unanswered"] == [1]
    assert any(b["rule"] == "science" for b in out["blockers"])


def test_one_review_never_gets_more_than_a_dozen_contract_items():
    """11-16 rainbow2: thirteen items pushed the reviewer's JSON past max_tokens, the answer came back
    truncated, and the run was filed as a provider outage. Bound the checklist, fold the tail into the last row."""
    from services.explainer_video.lab.director.reviews.shot_review import (
        MAX_CONTRACT_ITEMS,
        contract,
    )
    from services.explainer_video.lab.director.stages.session import contract_view

    long_beats = [
        {
            "start": i,
            "end": i + 1,
            "see": f"第{i}个物体出现，并在右侧标出它的名字和数值",
        }
        for i in range(20)
    ]
    shot = contract_view(
        {"id": "s1", "duration": 20, "captions": [], "beats": long_beats}
    )
    spec = contract(shot, {"shots": [], "visual_bible": {}}, {"hard_failures": []})
    assert len(spec["must_see"]) == MAX_CONTRACT_ITEMS
    assert len(spec["must_see_windows"]) == MAX_CONTRACT_ITEMS
    assert spec["must_see"][-1].count("第") >= 2  # 折进去的尾部还在这条里


def test_a_reviewer_answering_an_index_that_does_not_exist_does_not_crash():
    """11-16 compound2: the reviewer invented index 9 for a 3-item prior list, the tolerance branch then read
    previous_blockers[9] and review_preview reported "an index points past the end of a list"."""
    from services.explainer_video.lab.director.reviews import shot_review

    spec = {"must_see": ["a"], "hard_failures": []}
    priors = [{"index": 0, "rule": "must_see:0", "evidence": "第一处"}]
    verdict = _judge(prior=("fixed",))
    verdict["previous_blockers"] = [
        {"index": 0, "status": "fixed", "evidence": "ev"},
        {"index": 9, "status": "still_present", "evidence": "invented"},
    ]
    out = shot_review.normalize(verdict, spec, priors)
    assert [row["status"] for row in out["previous_blockers"]] == ["fixed"]
    assert out["previous_blockers_unanswered"] == []
