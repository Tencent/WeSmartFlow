"""A missing judgement and a spent budget are not evidence of a good picture."""

import asyncio
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from services.explainer_video import VideoError
from services.explainer_video.lab.director.reviews import aesthetic_review as art, gate
from services.explainer_video.lab.director.stages import storyboard
from services.explainer_video.lab.director.stages.review_package import art_not_met
from test_board_stage import ready_board


def session_at(path):
    return SimpleNamespace(
        state={},
        folder=path,
        log=lambda *a, **k: None,
        director=SimpleNamespace(shot=lambda sid: {"id": sid, "captions": []}),
        storyboard_entry=lambda sid: None,
    )


def look(**findings):
    return {
        "findings": {
            k: {
                "present": findings.get(k, False),
                "evidence": "5s 下方连线穿过标签" if findings.get(k) else "",
            }
            for k in art.CHECKS
        },
        "compare": "slightly_worse",
        "fixes": ["拆分同时显示的关系"],
    }


def judge(session, path, critique, identity="v1", **kwargs):
    verdict = {"pass": True, "blockers": []}
    asyncio.run(
        gate.aesthetic_gate(
            session,
            "s1",
            {"identity": identity, "contact": path / "c.jpg"},
            verdict,
            critique,
            **kwargs,
        )
    )
    return verdict


def test_unavailable_art_review_cannot_reuse_correctness_pass(tmp_path):
    async def unavailable(*args):
        raise VideoError("reviewer unavailable")

    with pytest.raises(VideoError, match="unavailable"):
        judge(session_at(tmp_path), tmp_path, unavailable)


def test_art_retry_uses_saved_content_without_approving_an_incomplete_review(
    tmp_path, monkeypatch
):
    from agent_core.llm.base import LLMResponse
    from services.explainer_video.lab.director.stages.visual import registry
    from test_director_film import SOURCE
    from test_visual_agent import (
        make_preview,
        no_calibration,
        prompt_text,
        shot_verdict,
    )

    session, _ = ready_board(tmp_path)
    sid = session.director.state["story"]["shots"][0]["id"]
    session.state["selected"] = {sid: "Study the layout"}
    session.director.state["subject_required"] = True
    monkeypatch.setenv("EXPLAINER_PARALLEL_LOOK", "0")
    art_calls = []

    async def review_art(*args, **kwargs):
        art_calls.append(1)
        if len(art_calls) == 1:
            raise VideoError("aesthetic reviewer unavailable")

    monkeypatch.setattr(gate, "aesthetic_gate", review_art)

    class Reviewer:
        model_name = "fixture-reviewer"
        calls = 0

        async def async_think(self, messages, **kwargs):
            self.calls += 1
            return LLMResponse(content=json.dumps(shot_verdict(prompt_text(messages))))

    reviewer = Reviewer()
    tools = registry(
        session, reviewer, capture_fn=make_preview, calibrate_fn=no_calibration
    )

    async def run_review():
        tools.get("write_canvas").fn(shot_id=sid, source=SOURCE)
        await tools.get("render_preview").fn(shot_id=sid)
        with pytest.raises(VideoError, match="aesthetic reviewer unavailable"):
            await tools.get("review_preview").fn(shot_id=sid)
        assert session.state["pending_aesthetic_reviews"][sid]["content_verdict"][
            "pass"
        ]
        assert sid not in session.state["shot_reviews"]
        assert sid not in session.director.state["reviews"]
        assert (await tools.get("review_preview").fn(shot_id=sid))["pass"]

    asyncio.run(run_review())
    assert reviewer.calls == 1
    assert len(art_calls) == 2
    assert not session.state["pending_aesthetic_reviews"]


def test_missing_confirmation_cannot_become_a_disputed_pass(tmp_path):
    async def primary(text, images):
        return {"confirm": {}} if "另一位美术" in text else look()

    async def secondary(*args):
        return look(line_tangle=True)

    with pytest.raises(VideoError, match="confirmation"):
        judge(session_at(tmp_path), tmp_path, primary, second=secondary)


def test_a_handoff_applies_only_to_the_picture_that_was_judged(tmp_path):
    session = session_at(tmp_path)
    session.state["aesthetic_rounds"] = {"s1": art.MAX_AESTHETIC_ROUNDS}
    calls = []

    async def critique(*args):
        calls.append(1)
        return look(line_tangle=True) if len(calls) == 1 else look()

    first = judge(session, tmp_path, critique)
    assert first["aesthetic"]["handed_to_admin"]
    assert first["aesthetic"]["pass"] is False
    again = judge(session, tmp_path, critique)
    assert again["aesthetic"]["handed_to_admin"] and len(calls) == 1
    new = judge(session, tmp_path, critique, identity="v2")
    assert len(calls) == 2 and new["aesthetic"]["pass"] is True
    assert "s1" not in session.state.get("aesthetic_attention", {})


def test_a_high_average_never_hides_a_severe_handed_off_defect(tmp_path):
    session = session_at(tmp_path)
    session.state.update(
        aesthetic_attention={
            "s1": [
                {"rule": "aesthetic", "check": "line_tangle", "evidence": "连线穿字"}
            ]
        },
        aesthetic_handoff_identities={"s1": "v1"},
        quality={
            "v1": {
                "shot_id": "s1",
                "version": 1,
                "mean": 4.8,
                "scores": {k: 4.8 for k in art.QUALITY},
            }
        },
    )
    rows = art_not_met(session)
    assert len(rows) == 1 and rows[0]["within_noise"] is False


def test_exhausted_board_is_saved_but_not_ready_to_paint(tmp_path):
    session, _ = ready_board(tmp_path)
    session.state["storyboard_required"] = True
    session.state["storyboard_review"].update(
        {
            "pass": False,
            "budget_exhausted": True,
            "blockers": [{"rule": "layout", "evidence": "四组图文挤在下方"}],
        }
    )
    assert session.storyboard_ready() is False
    result = session.finish_board()
    assert result["status"] == "needs_human_visual_judgement"
    assert result["open_blockers"] == 1
    assert session.state["planning_handoff"]["scope"] == "storyboard"
    from services.daily_courses.video_state import project

    assert project({"status": "running"}, visual=session.state)["needs_admin"]


def test_a_contract_error_must_be_resolved_before_painting(tmp_path):
    session, _ = ready_board(tmp_path)
    session.state["storyboard_required"] = True
    session.state["contract_followups"] = [
        {
            "shot_id": "s1",
            "severity": "blocker",
            "rule": "science",
            "evidence": "并发数公式实际算的是词元容量",
        }
    ]
    assert session.storyboard_ready() is False
    result = session.finish_board()
    assert result["status"] == "needs_human_visual_judgement"
    assert result["open_contract_blockers"] == 1


@pytest.mark.parametrize("owner,failed_rounds", [("board", 3), ("contract", 0)])
def test_the_review_tool_itself_stops_before_dispatching_bad_plans(
    tmp_path, owner, failed_rounds
):
    from agent_core.llm.base import LLMResponse
    from services.explainer_video.lab.director.stages.tools.board import build

    session, _ = ready_board(tmp_path)
    session.state["storyboard_required"] = True
    session.state["storyboard_reviews"] = [
        {"key": f"old-{i}", "pass": False} for i in range(failed_rounds)
    ]
    raw = {
        "shots": [
            {
                "shot_id": s["id"],
                "issues": [
                    {
                        "severity": "blocker",
                        "owner": owner,
                        "rule": "layout" if owner == "board" else "science",
                        "evidence": "旧图未退出，需重排",
                    }
                ],
            }
            for s in session.director.effective_story()["shots"]
        ]
    }

    class Reviewer:
        model_name = "test-reviewer"

        async def async_think(self, *args, **kwargs):
            return LLMResponse(content=json.dumps(raw))

    context = SimpleNamespace(
        session=session, director=session.director, llm=Reviewer()
    )
    result = asyncio.run(build(context)["review_board"]())
    assert result["stopped"] and result["status"] == "needs_human_visual_judgement"
    assert not session.storyboard_ready()
    report = json.loads((session.folder / "board-report.json").read_text())
    assert report["ok"] is False


def test_a_structural_response_reports_independent_plan_errors_together():
    story, board = plan_board()
    entry = board["shots"][0]
    entry["sequence"][1]["at"] = 0.5
    entry["sequence"][1]["action"] = "introduce"
    entry["visual_states"][0]["focus"] = ""
    entry["visual_states"][1]["clear"] = "不是数组"
    with pytest.raises(VideoError) as error:
        storyboard.validate(story, board)
    assert all(part in str(error.value) for part in ("introduced", "focus", "clear"))


def plan_board():
    story = {"shots": [{"id": "s1", "duration": 10}]}
    from test_board_stage import board

    entry = board(story)[0]
    entry["visual_states"] = [
        {
            "start": 0,
            "end": 5,
            "focus": "请求与令牌",
            "visible": ["请求与令牌"],
            "clear": [],
            "complete_at": 3,
        },
        {
            "start": 5,
            "end": 10,
            "focus": "补充与容量",
            "visible": ["补充与容量"],
            "clear": ["请求与令牌"],
            "complete_at": 8,
        },
    ]
    entry["key_frames"] = [[3.5, "请求完成"], [7, "补充中"], [8.5, "容量关系完成"]]
    return story, {
        "theme": "light",
        "theme_reason": "纸面示意更清楚",
        "visual_plan_required": True,
        "shots": [entry],
    }


def test_visual_plan_requires_cleanup_and_a_visible_completion_frame():
    story, board = plan_board()
    assert storyboard.validate(story, board)
    dirty = deepcopy(board)
    dirty["shots"][0]["visual_states"][1]["clear"] = []
    assert storyboard.validate(story, dirty)
    assert any(
        n["kind"] == "cleanup_unspecified" for n in storyboard.planning_notes(dirty)
    )
    late = deepcopy(board)
    late["shots"][0]["visual_states"][1]["complete_at"] = 9.8
    with pytest.raises(VideoError, match="complete"):
        storyboard.validate(story, late)


def test_missing_plan_blocks_but_group_count_is_only_evidence():
    story, board = plan_board()
    missing = deepcopy(board)
    missing["shots"][0].pop("visual_states")
    with pytest.raises(VideoError, match="visual_states"):
        storyboard.validate(story, missing)
    crowded = deepcopy(board)
    crowded["shots"][0]["visual_states"][0]["visible"] = [
        "请求与令牌",
        "队列",
        "补充",
        "边界条件",
    ]
    assert storyboard.validate(story, crowded)
    assert any(n["kind"] == "many_groups" for n in storyboard.planning_notes(crowded))


def test_actual_sampling_must_include_the_planned_completion_states():
    _, board = plan_board()
    entry = board["shots"][0]
    states = [{"seconds": 1, "key_frame": "过程"}, {"seconds": 6, "key_frame": "过程"}]
    assert len(storyboard.completion_evidence_issues(entry, states)) == 2
    states += [
        {"seconds": 3.5, "key_frame": "第一状态完成"},
        {"seconds": 8.5, "key_frame": "第二状态完成"},
    ]
    assert storyboard.completion_evidence_issues(entry, states) == []


def test_legacy_boards_do_not_acquire_a_new_plan_requirement():
    story, board = plan_board()
    board.pop("visual_plan_required")
    board["shots"][0].pop("visual_states")
    assert storyboard.validate(story, board)


def test_punctuation_in_one_picture_does_not_create_an_untimed_contract():
    from services.explainer_video.lab.director.stages.session import (
        contract_view,
        validate_beats,
        must_see_windows,
    )

    beats = [
        {"start": 0, "end": 5, "see": "显存已满；请求停在有界队列外"},
        {"start": 5, "end": 10, "see": "空间释放，请求获准进入"},
    ]
    validate_beats("s1", beats, 10)
    shot = contract_view({"id": "s1", "beats": beats})
    assert shot["beats"][0]["see"] == "显存已满；请求停在有界队列外"
    windows = must_see_windows(shot["must_see"])
    assert windows == [(0, 5), (5, 10)]
    assert "有界队列" in shot["must_see"]


def test_explicit_teaching_invariants_do_not_freeze_incidental_placement():
    from services.explainer_video.lab.director.stages.session import contract_view

    shot = {
        "id": "s1",
        "beats": [
            {
                "start": 0,
                "end": 5,
                "see": "左边画显存，右边画队列",
                "invariant": "显存已满时，新请求在有界队列外等待",
            },
            {
                "start": 5,
                "end": 10,
                "see": "令牌桶图标在右侧围圈",
                "invariant": "令牌可用时才允许请求进入，图中速率限制关系可见",
            },
        ],
    }
    view = contract_view(shot)
    assert "围圈" not in view["must_see"] and "右边" not in view["must_see"]
    assert "显存已满" in view["start_image"] and "速率限制" in view["end_image"]
    assert view["beats"] == shot["beats"]
    assert (
        "右侧围圈" in view["beats"][1]["see"]
    )  # design is preserved, not silently rewritten


def test_a_partial_invariant_contract_is_rejected():
    from services.explainer_video.lab.director.stages.session import validate_beats

    with pytest.raises(VideoError, match="invariant"):
        validate_beats(
            "s1",
            [
                {"start": 0, "end": 5, "see": "左边画显存", "invariant": "内存已满"},
                {"start": 5, "end": 10, "see": "右边请求等待"},
            ],
            10,
        )


def test_invariant_requirement_uses_the_saved_production_contract():
    from test_editorial_agent import story
    from services.explainer_video.lab.director.stages.session import story_shape_issues
    from services.explainer_video.lab.director.stages.production import LEGACY

    script = story()
    for shot in script["shots"]:
        half = shot["duration"] / 2
        shot["beats"] = [
            {"start": 0, "end": half, "see": "波从源头向外传播"},
            {"start": half, "end": shot["duration"], "see": "波传播到接收器"},
        ]
    assert not any("invariant" in x for x in story_shape_issues(script, LEGACY))
    assert any(
        "invariant" in x
        for x in story_shape_issues(
            script, {**LEGACY, "beat_invariants_required": True}
        )
    )


def test_write_story_schema_preserves_legacy_runs_and_enforces_new_contract():
    from services.explainer_video.lab.director.stages.editorial import story_schema

    def beat(schema):
        return schema["properties"]["shots"]["items"]["properties"]["beats"]["items"]

    assert "invariant" not in beat(story_schema())["required"]
    assert "invariant" in beat(story_schema(require_invariants=True))["required"]


def test_a_missing_board_answer_or_untyped_finding_cannot_mean_pass():
    story = {"shots": [{"id": "s1"}]}
    for raw in (
        {"shots": [{"shot_id": "s1"}]},
        {"shots": [{"shot_id": "s1", "issues": [{"evidence": "曲线比例错误"}]}]},
    ):
        with pytest.raises(VideoError):
            storyboard.verdict(raw, story)
