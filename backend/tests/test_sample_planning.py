"""Actual sample runs exposed misplaced gates: identifiers are not readability,
and reviewers must judge the saved production commission, including duration.
"""

import asyncio
import json

from services.explainer_video.lab.director.stages import storyboard
from test_production_gates import plan_board


def test_plan_prose_and_group_names_are_evidence_not_an_exact_name_gate():
    story, board = plan_board()
    state = board["shots"][0]["visual_states"][1]
    state.update(
        focus="观察资源补充后请求进入",
        visible=["资源", "请求", "标签", "必要条件"],
        clear=[],
    )
    assert storyboard.validate(story, board)
    notes = storyboard.planning_notes(board)
    assert {n["kind"] for n in notes} >= {"many_groups", "cleanup_unspecified"}
    assert storyboard.completion_evidence_issues(board["shots"][0], [])


def test_a_long_sequence_description_does_not_claim_the_picture_is_bad():
    story, board = plan_board()
    board["shots"][0]["sequence"][0]["element"] = (
        "带电头基已经在初始画面出现并保持与分子尾部连接的完整结构"
    )
    assert storyboard.validate(story, board)
    assert any(
        n["kind"] == "long_element_name" for n in storyboard.planning_notes(board)
    )


def test_curriculum_reviewer_receives_the_saved_short_sample_limits(tmp_path):
    from services.explainer_video.lab.director.stages.editorial import (
        EditorialSession,
        registry,
    )
    from test_editorial_agent import seed
    from test_editorial_brief import brief

    session = EditorialSession(tmp_path, "A mechanism sample")
    seed(session)
    session.state["production"]["film_seconds"] = [30, 45]
    session.state["production"]["shots"] = [2, 3]
    session.set_brief(brief(genre="other"))
    captured = []

    class Reviewer:
        async def review(self, messages):
            captured.extend(messages)
            return {
                "pass": True,
                "observations": ["The explicit short sample limits are feasible."],
                "issues": [],
            }

    async def run():
        return [
            json.loads(v)
            async for v in registry(session, Reviewer())
            .get("review_brief")
            .async_stream_run()
        ][-1]

    assert asyncio.run(run())["pass"]
    assert "30–45" in captured[0]["content"]
    assert "2–3 分钟" not in captured[0]["content"]
    assert "本次制作边界优先" in captured[-1]["content"]
