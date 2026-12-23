"""Storyboard: the agent plans the whole film, an independent editor reviews it, drawing follows it."""

import asyncio
import json

import pytest

from agent_core.llm.base import LLMResponse
from services.explainer_video import VideoError
from services.explainer_video.lab.director.stages import storyboard
from services.explainer_video.lab.director.stages.tools import board as board_tools
from services.explainer_video.lab.director.stages.visual import VisualSession, registry
from test_visual_agent import editorial_ready, selected
from test_director_film import SOURCE


def entry(shot, **changes):
    d = shot["duration"]
    row = {
        "shot_id": shot["id"],
        "heading": "A heading",
        "regions": {"stage": ["the wave"], "side": ["the formula"]},
        "formulas": ["N(\\varepsilon) \\approx \\varepsilon^{-d}"],
        "sequence": [
            {"at": 0.5, "action": "introduce", "element": "wave"},
            {"at": 2.0, "action": "introduce", "element": "formula"},
            {"at": d - 1, "action": "hold", "element": "all"},
        ],
        "color_links": [{"term": "N", "object": "balls", "color": "blue"}],
        "live_values": [{"name": "N", "unit": "balls"}],
        "key_frames": [[1.0, "wave"], [3.0, "formula"], [d - 1, "all"]],
    }
    row.update(changes)
    return row


def test_program_checks_name_the_shot_and_the_fix():
    story = {"shots": [{"id": "a", "duration": 10}, {"id": "b", "duration": 10}]}
    with pytest.raises(VideoError, match="missing: \\['b'\\]"):
        storyboard.validate(
            story,
            {
                "theme": "dark",
                "theme_reason": "light and motion lead",
                "shots": [entry(story["shots"][0])],
            },
        )
    crowded = entry(
        story["shots"][0],
        sequence=[
            {"at": 1.0, "action": "introduce", "element": "base"},
            {"at": 1.4, "action": "introduce", "element": "height"},
        ],
    )
    with pytest.raises(VideoError, match="one new element at a time"):
        storyboard.validate(
            story,
            {
                "theme": "dark",
                "theme_reason": "light and motion lead",
                "shots": [crowded, entry(story["shots"][1])],
            },
        )
    pixels = entry(story["shots"][0], live_values=[{"name": "S", "unit": "px"}])
    with pytest.raises(VideoError, match="never pixels"):
        storyboard.validate(
            story,
            {
                "theme": "dark",
                "theme_reason": "light and motion lead",
                "shots": [pixels, entry(story["shots"][1])],
            },
        )
    with pytest.raises(VideoError, match="theme must be one of"):
        storyboard.validate(story, {"shots": [entry(s) for s in story["shots"]]})
    assert storyboard.validate(
        story,
        {
            "theme": "light",
            "theme_reason": "diagrams of objects lead",
            "shots": [entry(s) for s in story["shots"]],
        },
    )


def test_verdict_is_derived_from_blockers_and_every_shot_must_be_answered():
    story = {"shots": [{"id": "a"}, {"id": "b"}]}
    with pytest.raises(VideoError, match="missing: b"):
        storyboard.verdict({"shots": [{"shot_id": "a", "issues": []}]}, story)
    v = storyboard.verdict(
        {
            "shots": [
                {
                    "shot_id": "a",
                    "issues": [
                        {
                            "severity": "blocker",
                            "rule": "feasibility",
                            "evidence": "needle cannot turn in the ring",
                        }
                    ],
                },
                {
                    "shot_id": "b",
                    "issues": [{"severity": "minor", "evidence": "tighten"}],
                },
            ]
        },
        story,
    )
    assert not v["pass"] and v["blockers"][0]["rule"] == "feasibility" and v["minor"]


class Editor:
    model_name = "fake-editor"

    def __init__(self, answers):
        self.answers = list(answers)
        self.prompts = []

    async def async_think(self, messages, config=None, **kwargs):
        self.prompts.append(
            messages[-1]["content"] if isinstance(messages[-1]["content"], str) else ""
        )
        return LLMResponse(content=json.dumps(self.answers.pop(0)))


def test_board_preflight_returns_authored_time_domain_and_keeps_plan(tmp_path):
    from types import SimpleNamespace

    authored_check = {
        "id": "parameter-range",
        "relation": "less_or_equal",
        "left": {"node": "u"},
        "right": {"value": 1},
    }
    planned_check = {
        **authored_check,
        "id": "missing-reference",
        "when": [8, 24],
        "left": {"node": "unused_node"},
    }
    visible_check = {
        **planned_check,
        "id": "later-visible",
        "left": {"object": "visible-value"},
    }
    story = {
        "teaching_model": {
            "calculations": [
                {
                    "id": "demo",
                    "duration": 1,
                    "checks": [authored_check],
                    "source": 'function buildModel(t,d,A){return A.model("demo",{inputs:{u:t}});}',
                }
            ]
        },
        "shots": [
            {
                "id": "sample",
                "duration": 30,
                "teaching_calculation_id": "demo",
                "model_relations": [planned_check, visible_check],
            }
        ],
    }
    draft = {"shots": [{"shot_id": "sample"}]}
    state = {"storyboard": draft}

    def finish_board():
        state["status"] = "needs_human_visual_judgement"
        return {"next": "return to editorial"}

    session = SimpleNamespace(
        state=state,
        storyboard_key=lambda: "current-draft",
        folder=tmp_path,
        finish_board=finish_board,
        persist=lambda: None,
    )
    reviewer = Editor([])
    context = SimpleNamespace(
        session=session,
        director=SimpleNamespace(effective_story=lambda: story),
        llm=reviewer,
    )
    verdict = asyncio.run(board_tools.build(context)["review_board"]())
    assert verdict["stopped"] and not verdict["pass"]
    assert (
        state["storyboard"] == draft
        and state["storyboard_review"]["key"] == "current-draft"
    )
    (upstream,) = verdict["contract_followups"]
    assert upstream["rule"] == "calculation_preflight" and upstream["seconds"] == 8
    assert "u=8" in upstream["evidence"]
    (planned,) = verdict["blockers"]
    assert (
        planned["rule"] == "feasibility"
        and planned["requirement_id"] == "missing-reference"
    )
    assert not reviewer.prompts and not state["storyboard_reviews"]

    story["teaching_model"]["calculations"][0]["source"] = (
        'function buildModel(t,d,A){return A.model("demo",{inputs:{u:d?t/d:0}});}'
    )
    followups, blockers = board_tools.calculation_preflight(story)
    assert not followups and [row["requirement_id"] for row in blockers] == [
        "missing-reference"
    ]


def test_reviewer_calculation_conflict_needs_measured_value_and_exact_contract_quote():
    quote = "Move the input from 0.3 to 0.7."
    story = {"shots": [{"id": "s2", "beats": [{"see": quote}]}]}
    measured = [
        {"shot_id": "s2", "samples": [{"seconds": 24, "values": {"weight": 0.3}}]}
    ]
    claim = {"node": "weight", "seconds": 24, "expected": 0.7, "quote": quote}
    review = {
        "shots": [
            {
                "shot_id": "s2",
                "calculation_conflicts": [
                    claim,
                    {**claim, "expected": 0.5},
                    {**claim, "quote": "Fresh evidence 0.7"},
                    {**claim, "node": "missing"},
                    {**claim, "seconds": 12},
                ],
            }
        ]
    }
    (finding,) = board_tools.measured_contract_findings(review, measured, story)
    assert finding["rule"] == "calculation_preflight"
    assert finding["actual"] == 0.3 and finding["expected"] == 0.7


def test_drawing_waits_for_an_approved_storyboard_and_the_shot_contract_carries_it(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("EXPLAINER_REQUIRE_STORYBOARD", "1")
    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    story = session.director.effective_story()
    clean = {"shots": [{"shot_id": s["id"], "issues": []} for s in story["shots"]]}
    blocked = {
        "shots": [
            {
                "shot_id": s["id"],
                "issues": [
                    {
                        "severity": "blocker",
                        "rule": "feasibility",
                        "evidence": "impossible motion",
                    }
                ]
                if i == 0
                else [],
            }
            for i, s in enumerate(story["shots"])
        ]
    }
    clean["previous_findings"] = [
        {
            "id": "board:1",
            "status": "fixed",
            "evidence": "The revised plan shows the feasible motion.",
        }
    ]
    editor = Editor([blocked, clean])
    tools = registry(session, editor)

    async def call(name, **kwargs):
        return [
            json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    selected(session)
    refused = asyncio.run(call("write_canvas", shot_id="beat-0", source=SOURCE))
    assert not refused["ok"] and "write_storyboard" in refused["error"]
    board = [entry(s) for s in story["shots"]]
    assert asyncio.run(
        call(
            "write_storyboard",
            theme="dark",
            theme_reason="a glowing needle is the hero",
            shots=board,
        )
    )["ok"]
    first = asyncio.run(call("review_storyboard"))
    assert (
        first["ok"]
        and not first["pass"]
        and first["blockers"][0]["rule"] == "feasibility"
    )
    assert "可行性" in editor.prompts[0] and "beat-0" in editor.prompts[0]
    again = asyncio.run(call("review_storyboard"))
    assert not again["ok"] and "did NOT pass" in again["error"]
    board[0]["heading"] = "A possible motion"
    assert asyncio.run(
        call(
            "write_storyboard",
            theme="dark",
            theme_reason="a glowing needle is the hero",
            shots=board,
        )
    )["ok"]
    assert asyncio.run(call("review_storyboard"))["pass"]
    assert (
        "上轮阻塞项" in editor.prompts[1] and "impossible motion" in editor.prompts[1]
    )
    assert asyncio.run(call("write_canvas", shot_id="beat-0", source=SOURCE))["ok"]
    assert session.storyboard_entry("beat-0")["heading"] == "A possible motion"
    # the chosen theme travels with every shot, so it is part of each render's identity
    assert session.director.shot("beat-0")["theme"] == "dark"
    from services.explainer_video.lab.director.render.canvas import themed

    assert (
        themed("dark")["palette"]["paper"] == themed()["themes"]["dark"]["paper"]
        and themed()["theme"] == "light"
    )
    from services.explainer_video.lab.director.stages.parallel import shot_brief

    assert shot_brief(session, "beat-0")["storyboard"]["heading"] == "A possible motion"


def test_runs_without_the_setting_keep_drawing_directly(tmp_path, monkeypatch):
    monkeypatch.setenv("EXPLAINER_REQUIRE_STORYBOARD", "0")
    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    assert session.storyboard_ready()


def test_older_tool_results_are_shortened_before_sending():
    from services.explainer_video.lab.director.robust.waf import (
        sanitize,
        KEEP_RESULTS,
        RESULT_CHARS,
    )

    messages = [{"role": "user", "content": "go"}]
    for i in range(KEEP_RESULTS + 3):
        messages += [
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": f"c{i}",
                        "function": {"name": "inspect_visual", "arguments": "{}"},
                    }
                ],
            },
            {"role": "tool", "tool_call_id": f"c{i}", "content": "x" * 5000},
        ]
    out = sanitize(messages)
    tools = [m["content"] for m in out if m["role"] == "tool"]
    assert all(len(t) < RESULT_CHARS + 120 for t in tools[:-KEEP_RESULTS]) and all(
        len(t) == 5000 for t in tools[-KEEP_RESULTS:]
    )


def test_timing_problems_are_reported_together_with_the_room_left():
    from services.explainer_video.lab.director.stages.produce import timing_plan

    story = {
        "shots": [
            {
                "id": "a",
                "duration": 75,
                "captions": [{"start": 0, "end": 5, "zh": "一" * 27, "en": "a b c"}],
            },
            {
                "id": "b",
                "duration": 74,
                "captions": [
                    {"start": 0, "end": 5, "zh": "二" * 26, "en": "a b"},
                    {"start": 70, "end": 80, "zh": "短", "en": "short"},
                ],
            },
        ]
    }
    plan = timing_plan(story, {"film_seconds": [90, 150]})
    assert (
        "a caption 0" in plan
        and "b caption 0" in plan
        and "b caption 1" in plan
        and "does not fit" in plan
    )
    assert "not enough room: cut words" in plan
    assert (
        timing_plan(
            {
                "shots": [
                    {
                        "id": "a",
                        "duration": 100,
                        "captions": [{"start": 0, "end": 5, "zh": "短句", "en": "ok"}],
                    }
                ]
            },
            {"film_seconds": [90, 150]},
        )
        == ""
    )


def test_whole_film_why_check_skips_definition_and_status_points():
    from services.explainer_video.lab.director.reviews import shot_review

    story = {"coverage": {"mc1": ["s1"], "mc2": ["s2"], "mc4": ["s5", "s6"]}}
    assert shot_review.explained_shots(story) == ["s1", "s2", "s5", "s6"]
    assert shot_review.explained_shots(
        story, {"mc1": "definition", "mc2": "claim", "mc4": "status"}
    ) == ["s2"]


def test_a_dark_theme_shot_renders_with_the_premium_helpers(tmp_path):
    from services.explainer_video.lab.director.render.canvas import capture

    source = (
        'const KEY_FRAMES = [[1.0, "needle turning"], [2.0, "area reading"], [3.0, "whole sweep"]];\n'
        "function draw(ctx, t, d, A) {\n"
        "  A.backdrop(ctx, {grain: true});\n"
        '  A.heading(ctx, "一根针，要转遍所有方向", "Kakeya · 1917");\n'
        "  const a = Math.PI * A.ease(A.clamp(t / d));\n"
        "  A.light(ctx, c => { c.moveTo(380.0, 340.0); c.arc(380.0, 340.0, 150.0, Math.PI, Math.PI + a); c.closePath(); }, A.C.sun, 0.25);\n"
        "  A.glowLine(ctx, 380.0 - 150.0 * Math.cos(a), 340.0 - 150.0 * Math.sin(a), 380.0 + 150.0 * Math.cos(a), 340.0 + 150.0 * Math.sin(a), A.C.sun, 3.2);\n"
        "  A.hairline(ctx, 760.0, 180.0, 760.0, 500.0);\n"
        '  A.readout(ctx, "扫过面积", (a / 4.0).toFixed(3), 790.0, 220.0, A.C.sun);\n'
        "  return {angle: a};\n"
        "}\n"
    )
    shot = {
        "id": "needle",
        "duration": 4,
        "theme": "dark",
        "captions": [
            {
                "start": 0,
                "end": 4,
                "zh": "针转过半圈。",
                "en": "The needle turns half a circle.",
            }
        ],
    }
    result = capture(tmp_path, shot, source)
    assert result["technical_pass"], (
        result["layout_issues"],
        result["overflow"],
        result["caption_issues"],
    )
    roles = {lx.get("role") for s in result["worker"]["states"] for lx in s["labels"]}
    assert {"eyebrow", "readout_label"} <= roles


def test_math_knows_common_symbols_and_reports_unknown_commands(tmp_path):
    from services.explainer_video.lab.director.render.canvas import capture

    def source(formula):
        return (
            'const KEY_FRAMES = [[1.0, "formula shown"], [2.0, "formula held"], [3.0, "formula final"]];\n'
            "function draw(ctx, t, d, A) {\n  A.backdrop(ctx, {grain: false});\n"
            f"  A.line(ctx, 200.0, 360.0, 200.0 + 400.0 * A.ramp(t, 0.0, 4.0), 360.0, A.C.blue, 3.0);\n"
            f'  A.math(ctx, "{formula}", 200.0, 300.0, 34.0, A.C.ink, "left");\n  return {{t: t}};\n}}\n'
        )

    shot = {
        "id": "mathcheck",
        "duration": 4,
        "captions": [{"start": 0, "end": 4, "zh": "公式。", "en": "A formula."}],
    }
    good = capture(
        tmp_path / "good",
        shot,
        source(
            "\\\\text{种群} \\\\gg 1,\\\\; \\\\bar{f} \\\\propto g_1, g_2, \\\\dots"
        ),
    )
    assert good["technical_pass"], good["layout_issues"]
    texts = [
        lx["text"]
        for s in good["worker"]["states"]
        for lx in s["labels"]
        if lx.get("role") == "math"
    ]
    assert any("≫" in x and "f̄" in x and "…" in x for x in texts), texts[:1]
    bad = capture(tmp_path / "bad", shot, source("a \\\\frobnicate b"))
    assert not bad["technical_pass"] and any(
        i["kind"] == "math_unknown_command" and "frobnicate" in i["commands"]
        for i in bad["layout_issues"]
    )


def test_labels_place_themselves_and_layout_assertions_are_checked(tmp_path):
    from services.explainer_video.lab.director.render.canvas import capture

    shot = {
        "id": "le",
        "duration": 4,
        "theme": "light",
        "captions": [
            {
                "start": 0,
                "end": 4,
                "zh": "标签自动避让。",
                "en": "Labels place themselves.",
            }
        ],
    }
    base = (
        'const KEY_FRAMES = [[1.0, "lines and labels"], [2.0, "labels hold"], [3.0, "labels final"]];\n'
        'function draw(ctx, t, d, A) {\n  A.backdrop(ctx, {grain: false});\n  A.heading(ctx, "标签引擎", "Layout · Test");\n'
        "  const k = A.ramp(t, 0.0, 4.0);\n"
        "  for (let i = 0; i < 6; i++) { A.line(ctx, 160.0, 200.0 + i * 50.0, 620.0 + 40.0 * k, 220.0 + i * 50.0, A.C.blue, 2.0); }\n"
        "  A.dot(ctx, 400.0, 300.0, 6.0, A.C.coral);\n"
        '  A.label(ctx, "这个点", 400.0, 300.0, {side: "right"});\n'
        '  A.label(ctx, "第二个标签", 400.0, 300.0, {side: "right"});\n'
        '  A.label(ctx, "第三个标签", 402.0, 302.0, {side: "above"});\n'
        "EXTRA  return {k: k};\n}\n"
    )
    clean = capture(tmp_path / "clean", shot, base.replace("EXTRA", ""))
    assert clean["technical_pass"], clean["layout_issues"]
    placed = [
        lx for lx in clean["worker"]["states"][1]["labels"] if lx.get("role") == "label"
    ]
    assert len(placed) == 3 and all(lx["placed"]["clear"] for lx in placed)
    assert clean["motion_strip"] and len(clean["worker"]["motion_times"]) == 8
    bad = capture(
        tmp_path / "bad",
        shot,
        base.replace(
            "EXTRA",
            "  A.line(ctx, 900.0, 60.0, 1100.0, 110.0, A.C.ink, 3.0);\n"
            '  A.within(ctx, "card in box", [700.0, 300.0, 820.0, 360.0], [690.0, 290.0, 800.0, 370.0]);\n',
        ),
    )
    kinds = {i["kind"] for i in bad["layout_issues"]}
    assert {"graphics_in_heading_band", "not_within"} <= kinds


def test_timeline_report_names_a_subtitle_that_speaks_before_the_drawing():
    """11-09: the animatic check. It only compares labels the board itself writes, so it cannot fire on wording."""
    story = {
        "shots": [
            {
                "id": "s1",
                "duration": 10,
                "captions": [
                    {"start": 1.0, "end": 4.0, "zh": "看这条切线。"},
                    {"start": 6.0, "end": 9.0, "zh": "再看这个波峰。"},
                ],
            }
        ]
    }
    board = {
        "shots": [
            {
                "shot_id": "s1",
                "sequence": [
                    {"at": 5.0, "action": "introduce", "element": "切线"},
                    {"at": 8.0, "action": "introduce", "element": "波峰"},
                ],
                "key_frames": [[4.5, "切线完整呈现"], [9.5, "波峰完整呈现"]],
                "color_links": [],
            }
        ]
    }
    rows = storyboard.timeline_report(story, board)
    notes = [n for r in rows for n in r["notes"]]
    assert any("字幕 1s" in n and "切线" in n and "晚 4.0s" in n for n in notes)
    assert any("关键帧 4.5s" in n and "切线" in n for n in notes)
    # A sentence spans 6–9s: the wave appearing at 8s still leaves observation
    # time. Its start alone is not the spoken timing of every noun.
    assert not any("字幕 6s" in n and "波峰" in n for n in notes)

    # A name written as a sentence is not matched at all: the check never guesses at wording.
    board["shots"][0]["sequence"][0]["element"] = "侧栏公式 f'(x₀)=切线斜率"
    assert not any(
        "切线斜率" in n
        for r in storyboard.timeline_report(story, board)
        for n in r["notes"]
    )


def test_unchanged_patches_are_reported_with_the_text_they_copy():
    from services.explainer_video.lab.director.stages.editorial import (
        unchanged_patch_report,
    )

    draft = {
        "shots": [
            {
                "id": "s1",
                "duration": 12,
                "captions": [
                    {
                        "start": 9,
                        "end": 12,
                        "zh": "一个缺陷，从造出到召回，中间发生了什么？",
                        "en": "…",
                    }
                ],
            }
        ]
    }
    report = unchanged_patch_report(
        draft,
        [
            {
                "op": "replace",
                "path": "/shots/0/captions/0/zh",
                "value": "一个缺陷，从造出到召回，中间发生了什么？",
            },
            {
                "op": "replace",
                "path": "/shots/0/captions/0/en",
                "value": "something new",
            },
        ],
    )
    assert len(report) == 1 and "/shots/0/captions/0/zh" in report[0]
    assert "最多 14 字" in report[0] and "删掉至少" in report[0]
