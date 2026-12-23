"""A visual contract rejection must reopen the real writer without erasing prior evidence."""

import asyncio
from copy import deepcopy
import json

import pytest

from agent_core.llm.base import LLMResponse, StreamFinishEvent, ToolCallRequest
from services.explainer_video import VideoError
from services.explainer_video.lab.director.stages import contract_return, editorial
from test_board_stage import ready_board
from test_editorial_agent import verdict


def feedback(tmp_path):
    session, ed = ready_board(tmp_path)
    session.state["storyboard_review"].update(
        contract_followups=[
            {
                "shot_id": ed.state["story"]["shots"][0]["id"],
                "severity": "blocker",
                "rule": "science",
                "evidence": "可见层主张的适用范围与已核实条件不一致",
                "why_here": "contract",
            }
        ]
    )
    session.persist()
    return session, ed


def test_receipt_invalidates_old_completion_and_retains_budget_and_review_history(
    tmp_path,
):
    visual, ed = feedback(tmp_path)
    ed.state["budget"] = {
        "steps": 40,
        "tool_calls": 55,
        "tokens": 90000,
        "credits": 1000,
    }
    ed.state["review_ledger"] = [{"round": 1, "story_key": ed.state["story_key"]}]
    before = deepcopy(ed.state)
    receipt = contract_return.receive(ed, visual.folder)
    assert (
        receipt["status"] == "pending"
        and ed.state["status"] == "contract_revision_required"
    )
    assert ed.state["budget"] == before["budget"]
    assert (
        ed.state["reviews"] == before["reviews"]
        and ed.state["review_ledger"] == before["review_ledger"]
    )
    with pytest.raises(VideoError, match="pending contract return"):
        ed.submit()
    assert contract_return.receive(ed, visual.folder) == receipt
    assert len(ed.state["contract_returns"]) == 1


def test_changed_contract_needs_fresh_dual_reviews_and_closes_idempotently(tmp_path):
    visual, ed = feedback(tmp_path)
    contract_return.receive(ed, visual.folder)
    old = ed.state["story_key"]
    story = deepcopy(ed.state["story"])
    story["logline"] += " Clarify which conditions support the comparison."
    ed.set_story(story)
    assert ed.state["story_key"] != old
    with pytest.raises(VideoError, match="passing science"):
        ed.submit()
    impact = contract_return.revision_impact(ed.state)
    checked = verdict()
    checked["revision_checks"] = [
        {
            "shot_id": sid,
            "status": "consistent",
            "checked_fields": fields,
            "evidence": "Compared current captions, conditions and the evidence used by the related shots.",
        }
        for sid, fields in impact["required_fields"].items()
    ]
    ed.save_review("science", checked)
    with pytest.raises(VideoError, match="passing story"):
        ed.submit()
    ed.save_review("story", verdict())
    ed.submit()
    assert not contract_return.pending(ed.state)
    assert ed.state["contract_returns"][0]["story_key"] == ed.state["story_key"]
    contract_return.receive(ed, visual.folder)
    assert ed.state["status"] == "story_ready_for_visual_development"


def test_unbound_stale_and_non_contract_findings_cannot_reopen_a_story(tmp_path):
    visual, ed = feedback(tmp_path)
    original = deepcopy(visual.state)
    visual.state["storyboard"]["shots"][0]["heading"] = "unreviewed edit"
    visual.persist()
    with pytest.raises(VideoError, match="bound"):
        contract_return.receive(ed, visual.folder)
    visual.state = deepcopy(original)
    visual.persist()
    ed.state["story_key"] = "newer-story"
    with pytest.raises(VideoError, match="different editorial version"):
        contract_return.receive(ed, visual.folder)
    visual.state["storyboard_review"]["contract_followups"] = []
    visual.persist()
    with pytest.raises(VideoError, match="no blocking contract"):
        contract_return.receive(ed, visual.folder)


def test_native_entry_executes_instead_of_returning_its_old_story_ready_status(
    tmp_path,
):
    visual, ed = feedback(tmp_path)

    class Inspect:
        model_name = "fixture"
        calls = 0

        async def stream_think(self, messages, **kwargs):
            self.calls += 1
            if self.calls == 1:
                assert "contract_returns" in str(messages)
                response = LLMResponse(
                    content="",
                    finish_reason="tool_calls",
                    tool_calls=[ToolCallRequest("inspect", "inspect_editorial", {})],
                )
            else:
                assert "适用范围与已核实条件不一致" in str(messages)
                response = LLMResponse(content="Revision still required.")
            yield StreamFinishEvent(response)

    raw = Inspect()
    result = asyncio.run(
        editorial.run(
            ed.folder,
            ed.state["topic"],
            raw=raw,
            revision_from=visual.folder,
            until="contract",
            max_steps=4,
        )
    )
    assert raw.calls == 2 and result["status"] == "needs_agent_work"
    saved = json.loads(ed.path.read_text())
    assert contract_return.pending(saved)


def test_revision_of_an_accepted_old_implementation_remains_resumable(tmp_path):
    visual, ed = feedback(tmp_path)
    ed.state["identity"] = "previous-accepted-implementation"
    ed.persist()
    loaded = editorial.EditorialSession(ed.folder, ed.state["topic"])
    receipt = contract_return.receive(loaded, visual.folder)
    assert receipt["previous_editorial_identity"] == "previous-accepted-implementation"
    resumed = editorial.EditorialSession(ed.folder, ed.state["topic"])
    assert resumed.state["identity"] == editorial.editorial_identity()
    assert contract_return.receive(resumed, visual.folder)["id"] == receipt["id"]


def test_pending_revision_preserves_draft_and_spend_under_new_rules(
    tmp_path, monkeypatch
):
    visual, ed = feedback(tmp_path)
    receipt = contract_return.receive(ed, visual.folder)
    revised = deepcopy(ed.state["story"])
    revised["logline"] += " Clarify the conditions."
    ed.set_story(revised)
    ed.state["budget"] = {"steps": 15, "credits": 900}
    ed.state["reviewed_keys"] = [ed.state["story_key"]]
    ed.persist()
    monkeypatch.setattr(editorial, "editorial_identity", lambda: "new-review-rules")

    resumed = editorial.EditorialSession(ed.folder, ed.state["topic"])

    assert resumed.state["story"] == revised
    assert resumed.state["identity"] == "new-review-rules"
    assert resumed.state["budget"] == {"steps": 15, "credits": 900}
    assert resumed.state["reviews"] == {} and resumed.state["reviewed_keys"] == []
    assert contract_return.pending(resumed.state) == [receipt]
