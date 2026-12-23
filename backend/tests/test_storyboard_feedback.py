"""Planning regressions: observable timing and continuity across independent reviews."""

import asyncio
import json
from copy import deepcopy

import pytest

from services.explainer_video import VideoError
from services.explainer_video.lab.director.stages import storyboard


@pytest.mark.parametrize(
    "element,alias",
    [
        ("输入点（二维向量）", "输入点"),
        ("光传感器上的读数", "传感器"),
    ],
)
def test_declared_alias_exposes_late_objects_without_guessing_synonyms(element, alias):
    story = {
        "shots": [
            {
                "id": "s1",
                "duration": 10,
                "captions": [{"start": 0, "zh": f"观察{alias}。"}],
            }
        ]
    }
    event = {"at": 5, "action": "introduce", "element": element, "aliases": [alias]}
    board = {
        "shots": [
            {
                "shot_id": "s1",
                "sequence": [event],
                "key_frames": [[4, f"{alias}已完整呈现"]],
            }
        ]
    }
    notes = storyboard.timeline_report(story, board)[0]["notes"]
    assert any("字幕 0s" in row and "晚 5.0s" in row for row in notes)
    assert any("关键帧 4s" in row and "5s 才出场" in row for row in notes)
    event["at"] = 0
    assert storyboard.timeline_report(story, board) == []
    event.update(at=5, aliases=[])
    assert storyboard.timeline_report(story, board) == []


def test_all_shots_receive_structural_feedback_in_the_same_attempt():
    story = {
        "shots": [{"id": "math", "duration": 10}, {"id": "science", "duration": 10}]
    }
    board = {
        "theme": "light",
        "theme_reason": "清楚展示对象与关系",
        "shots": [{"shot_id": shot["id"], "heading": ""} for shot in story["shots"]],
    }
    with pytest.raises(VideoError) as error:
        storyboard.validate(story, board)
    assert "math: heading is missing" in str(error.value)
    assert "science: heading is missing" in str(error.value)


def test_failed_completion_evidence_reports_the_usable_time_interval():
    entry = {
        "visual_states": [
            {
                "start": 0,
                "end": 5,
                "complete_at": 4,
                "focus": "对象关系完整出现",
                "visible": ["主体"],
                "clear": [],
            },
            {
                "start": 5,
                "end": 10,
                "complete_at": 8,
                "focus": "结果对照",
                "visible": ["结果"],
                "clear": ["主体"],
            },
        ],
        "key_frames": [[1, "未完成"], [3, "还未完成"], [9, "结果"]],
    }
    with pytest.raises(VideoError) as error:
        storyboard.validate_visual_states("s1", 10, entry)
    assert "state 0" in str(error.value) and "[4, 4.7]s" in str(error.value)
    assert "[1, 3, 9]" in str(error.value) and "对象关系完整出现" in str(error.value)
    entry["key_frames"][1][0] = 4.5
    storyboard.validate_visual_states("s1", 10, entry)


def test_sentence_timing_allows_sequential_explanation_but_flags_a_missing_result():
    story = {
        "shots": [
            {
                "id": "s1",
                "duration": 10,
                "captions": [{"start": 0, "end": 6, "zh": "先看曲线，再看输入点。"}],
            }
        ]
    }
    event = {"at": 2, "action": "introduce", "element": "输入点"}
    board = {
        "shots": [{"shot_id": "s1", "sequence": [event], "key_frames": [[4, "输入点"]]}]
    }
    assert storyboard.timeline_report(story, board) == []
    event["at"] = 7
    notes = storyboard.timeline_report(story, board)[0]["notes"]
    assert any("字幕 0s–6s" in note and "7s 才出场" in note for note in notes)
    assert any("关键帧 4s" in note for note in notes)


def test_opening_context_is_distinct_from_new_quantities_and_does_not_remove_the_gap_rule():
    from test_storyboard import entry

    shot = {"id": "s1", "duration": 10}
    row = entry(
        shot,
        sequence=[
            {"at": 0, "action": "present", "element": "背景上下文"},
            {"at": 0, "action": "present", "element": "承接对象"},
            {"at": 1, "action": "introduce", "element": "新量一"},
            {"at": 2, "action": "introduce", "element": "新量二"},
        ],
    )
    board = {"theme": "light", "theme_reason": "对象与关系的清晰示意", "shots": [row]}
    assert storyboard.validate({"shots": [shot]}, board)
    row["sequence"][-1]["at"] = 1.5
    with pytest.raises(VideoError, match="one new element at a time"):
        storyboard.validate({"shots": [shot]}, board)
    row["sequence"][-1]["at"] = 2
    row["sequence"][1]["at"] = 0.5
    with pytest.raises(VideoError, match="already visible at 0s"):
        storyboard.validate({"shots": [shot]}, board)


STORY = {"shots": [{"id": "s1"}]}


def test_review_checks_nominated_trajectory_against_current_board_anchor_pair_and_time():
    ratio = {
        "id": "distance",
        "relation": "arc_length_ratio",
        "arcs": ["inner", "outer"],
        "ratio": 0.5,
        "when": [2, 5],
    }
    anchors = [{"object": "outer", "at": "end"}, {"object": "beam", "at": "start"}]
    entry = {"shot_id": "s1", "geometry": [ratio]}
    board = {"shots": [entry]}
    raw = {"shots": [{"shot_id": "s1", "issues": []}]}
    assert storyboard.verdict(raw, STORY, board=board)[
        "pass"
    ]  # separate length diagrams
    raw["shots"][0]["physical_traces"] = [
        {
            "ratio_id": "distance",
            "anchors": anchors,
            "seconds": 3,
            "evidence": "分镜要求弧尖在3秒随梁的起点。",
        }
    ]
    assert not storyboard.verdict(raw, STORY, board=board)["pass"]
    contact = {
        "id": "contact",
        "relation": "coincident",
        "anchors": anchors[::-1],
        "when": [1, 3],
    }
    entry["geometry"].append(contact)
    assert not storyboard.verdict(raw, STORY, board=board)["pass"]  # half-open interval
    contact["when"][1] = 5
    assert storyboard.verdict(raw, STORY, board=board)["pass"]
    contact["anchors"] = [{"object": "beam", "at": "end"}, anchors[0]]
    assert not storyboard.verdict(raw, STORY, board=board)["pass"]


PREVIOUS = {
    "key": "old-board",
    "pass": False,
    "blockers": [
        {
            "shot_id": "s1",
            "severity": "blocker",
            "rule": "pacing",
            "evidence": "0秒已讲到对象，5秒才出场",
        }
    ],
}


def answer(status):
    return {
        "shots": [{"shot_id": "s1", "issues": []}],
        "previous_findings": [
            {
                "id": "board:1",
                "status": status,
                "evidence": "当前分镜出场表与字幕逐项核对",
            }
        ],
    }


def test_a_clean_current_list_cannot_silently_drop_an_unresolved_finding():
    verdict = storyboard.verdict(answer("still_present"), STORY, previous=PREVIOUS)
    assert not verdict["pass"]
    assert (
        verdict["blockers"][0]["evidence"]
        == answer("still_present")["previous_findings"][0]["evidence"]
    )
    with pytest.raises(VideoError, match="recheck previous_findings"):
        storyboard.verdict(
            {"shots": [{"shot_id": "s1", "issues": []}]}, STORY, previous=PREVIOUS
        )


def test_recheck_uses_current_evidence_and_does_not_duplicate_the_same_finding():
    raw = answer("still_present")
    current = "对象已改在3秒出场，但6秒的关键帧已经找不到它"
    raw["previous_findings"][0]["evidence"] = current
    raw["shots"][0]["issues"] = [
        {"severity": "blocker", "owner": "board", "rule": "pacing", "evidence": current}
    ]
    verdict = storyboard.verdict(raw, STORY, previous=PREVIOUS)
    assert [issue["evidence"] for issue in verdict["blockers"]] == [current]
    assert verdict["previous_findings"][0]["status"] == "still_present"


@pytest.mark.parametrize("resolution", ["fixed", "misread"])
def test_resolved_or_misread_findings_can_close_with_current_evidence(resolution):
    verdict = storyboard.verdict(answer(resolution), STORY, previous=PREVIOUS)
    assert verdict["pass"] and verdict["previous_findings"][0]["status"] == resolution
    assert not verdict["blockers"]


@pytest.mark.parametrize(
    "changes",
    [
        {"id": "unknown"},
        {"status": "maybe"},
        {"evidence": ""},
    ],
)
def test_invalid_rechecks_are_not_quality_verdicts(changes):
    raw = answer("fixed")
    raw["previous_findings"][0].update(changes)
    with pytest.raises(VideoError, match="previous_findings"):
        storyboard.verdict(raw, STORY, previous=PREVIOUS)


def test_a_fixed_old_issue_does_not_hide_a_new_error():
    raw = answer("fixed")
    raw["shots"][0]["issues"] = [
        {
            "severity": "blocker",
            "owner": "board",
            "rule": "science",
            "evidence": "新公式不成立",
        }
    ]
    verdict = storyboard.verdict(raw, STORY, previous=PREVIOUS)
    assert not verdict["pass"] and verdict["blockers"][0]["rule"] == "science"


def test_contract_findings_keep_their_owner_while_minor_advice_is_optional():
    previous = {
        "blockers": [],
        "minor": [{"evidence": "留白偏多"}],
        "contract_followups": [
            {
                "shot_id": "s1",
                "severity": "blocker",
                "rule": "science",
                "evidence": "字幕条件不完整",
                "why_here": "contract",
            }
        ],
    }
    raw = {
        "shots": [{"shot_id": "s1", "issues": []}],
        "previous_findings": [
            {
                "id": "contract:1",
                "status": "still_present",
                "evidence": "当前字幕仍未补条件",
            }
        ],
    }
    verdict = storyboard.verdict(raw, STORY, previous=previous)
    assert verdict["pass"] and not verdict["blockers"]
    assert verdict["contract_followups"][0]["why_here"] == "contract"
    previous["contract_followups"] = []
    assert storyboard.verdict(
        {"shots": [{"shot_id": "s1", "issues": []}]}, STORY, previous=previous
    )["pass"]


def test_native_patch_preserves_other_shots_and_rejects_stale_or_invalid_updates(
    tmp_path, monkeypatch
):
    from services.explainer_video.lab.director.stages.visual import (
        VisualSession,
        registry,
    )
    from test_visual_agent import editorial_ready
    from test_board_stage import board

    monkeypatch.setenv("EXPLAINER_REQUIRE_STORYBOARD", "1")
    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    original = board(editorial.state["story"])
    session.set_storyboard(original, theme="light", theme_reason="对象和关系的清晰示意")
    before = deepcopy(session.state["storyboard"])
    old_key = session.storyboard_key()
    session.state["storyboard_review"] = {"key": old_key, "pass": True}
    tools = registry(session, None, board_only=True)

    async def call(name, **kwargs):
        return [
            json.loads(row) async for row in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    patch = deepcopy(original[0])
    patch["heading"] = "修复后的标题"
    result = asyncio.run(
        call("patch_storyboard", shots=[patch], expected_key=old_key[:16])
    )
    assert result["ok"] and result["changed_shots"] == [patch["shot_id"]]
    after = deepcopy(session.state["storyboard"])
    assert after["shots"][1:] == before["shots"][1:]
    assert after["theme"] == before["theme"]
    assert not session.storyboard_ready()  # approval belongs to the old board
    stale = asyncio.run(call("patch_storyboard", shots=[patch], expected_key=old_key))
    assert not stale["ok"] and "storyboard changed" in stale["error"]
    patch["heading"] = ""
    invalid = asyncio.run(
        call("patch_storyboard", shots=[patch], expected_key=session.storyboard_key())
    )
    assert not invalid["ok"] and "heading" in invalid["error"]
    assert session.state["storyboard"] == after
    inspected = asyncio.run(call("inspect_visual"))
    assert inspected["storyboard_key"] == session.storyboard_key()[:16]
    session.state["storyboard_reviews"] = [
        {"key": f"old-{i}", "pass": False, "budget_exhausted": i == 3} for i in range(4)
    ]
    patch["heading"] = "another revision"
    frozen = asyncio.run(
        call("patch_storyboard", shots=[patch], expected_key=session.storyboard_key())
    )
    assert not frozen["ok"] and "frozen" in frozen["error"]
    assert session.state["storyboard"] == after

    session.state["review_again_after_migration"] = session.state["binding"][:16]
    patch["heading"] = "revised for the current review protocol"
    migrated = asyncio.run(
        call("patch_storyboard", shots=[patch], expected_key=session.storyboard_key())
    )
    assert migrated["ok"]
    assert not session.storyboard_ready()
    assert len(session.state["storyboard_reviews"]) == 4


def test_malformed_tool_arguments_return_to_the_agent_instead_of_crashing_save(
    tmp_path,
):
    from agent_core.llm.base import LLMResponse, StreamFinishEvent, ToolCallRequest
    from services.explainer_video.lab.director.stages.visual import run
    from test_visual_agent import editorial_ready

    class ArrayThenInspect:
        model_name = "fixture"
        calls = 0

        async def stream_think(self, messages, **kwargs):
            self.calls += 1
            if self.calls == 1:
                response = LLMResponse(
                    content="",
                    finish_reason="tool_calls",
                    tool_calls=[
                        ToolCallRequest(
                            "bad-args", "write_storyboard", [{"heading": "bad wrapper"}]
                        )
                    ],
                )
            elif self.calls == 2:
                assert any(
                    "must be one JSON object" in str(row.get("content"))
                    for row in messages
                )
                response = LLMResponse(
                    content="",
                    finish_reason="tool_calls",
                    tool_calls=[ToolCallRequest("valid-inspect", "inspect_visual", {})],
                )
            else:
                response = LLMResponse(
                    content="Stopped after observing the valid tool result."
                )
            yield StreamFinishEvent(response)

    ed = editorial_ready(tmp_path / "editorial")
    model = ArrayThenInspect()
    result = asyncio.run(
        run(tmp_path / "visual", ed.folder, raw=model, max_steps=4, until="board")
    )
    assert model.calls == 3 and result["status"] == "needs_agent_work"


def test_contract_handoff_stops_with_a_report_even_when_the_board_also_failed(tmp_path):
    from services.explainer_video.lab.director.stages.visual import registry
    from test_board_stage import ready_board
    from test_storyboard import Editor

    session, _ = ready_board(tmp_path)
    session.state.pop("storyboard_review")
    shots = session.director.effective_story()["shots"]
    verdict = {"shots": [{"shot_id": row["id"], "issues": []} for row in shots]}
    verdict["shots"][0]["issues"] = [
        {
            "severity": "blocker",
            "owner": "board",
            "rule": "coverage",
            "evidence": "结果对象缺失",
        },
        {
            "severity": "blocker",
            "owner": "contract",
            "rule": "science",
            "evidence": "合同把非严格关系写为严格关系",
        },
    ]
    tools = registry(session, Editor([verdict]), board_only=True)

    async def call():
        return [
            json.loads(row)
            async for row in tools.get("review_storyboard").async_stream_run()
        ][-1]

    result = asyncio.run(call())
    assert result["ok"] and result["stopped"]
    assert not result["pass"] and result["status"] == "needs_human_visual_judgement"
    assert result["reviews_left"] == 3
    assert session.state["planning_handoff"]["reason"] == "contract_revision"
    report = json.loads((session.folder / "board-report.json").read_text())
    assert report["review"]["contract_blockers"] and report["review"]["blockers"]
    decisions = [
        json.loads(line)
        for line in (session.folder / "decisions.jsonl").read_text().splitlines()
    ]
    assert decisions[-1]["decision"] == "contract_revision" and decisions[-1]["stopped"]


def test_inspection_can_read_a_planned_shot_before_canvas_source_exists(tmp_path):
    from test_board_stage import ready_board
    from services.explainer_video.lab.director.stages.visual import registry

    session, _ = ready_board(tmp_path)
    sid = session.director.effective_story()["shots"][0]["id"]
    assert sid not in session.director.state["components"]
    tools = registry(session, None)

    async def inspect(ids):
        return [
            json.loads(row)
            async for row in tools.get("inspect_visual").async_stream_run(shots=ids)
        ][-1]

    result = asyncio.run(inspect([sid]))
    assert result["ok"] and result["shots"][sid]["source"] == ""
    assert result["shots"][sid]["contract"]["id"] == sid
    assert result["shots"][sid]["storyboard"]["shot_id"] == sid
    wrong = asyncio.run(inspect(["unknown-shot"]))
    assert not wrong["ok"] and "unknown shot id" in wrong["error"]
