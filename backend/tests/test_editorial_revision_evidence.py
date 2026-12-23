"""Semantic repairs retain their baseline and review the affected dependencies."""

from copy import deepcopy
import pytest

from services.explainer_video import VideoError
from services.explainer_video.lab.director.stages import contract_return, understanding
from test_contract_return import feedback
from test_editorial_agent import EditorialSession, seed, story, verdict


@pytest.mark.parametrize("dispatch", [None, "science"])
def test_a_missing_or_role_named_dispatch_label_does_not_discard_a_real_negative_review(
    tmp_path, dispatch
):
    ed = EditorialSession(tmp_path, "A question")
    seed(ed)
    ed.set_story(story())
    result = ed.save_review(
        "science",
        {
            "pass": False,
            "observations": ["Compared the actual contract."],
            "issues": [
                {
                    "target_id": ed.state["story"]["shots"][0]["id"],
                    "route": dispatch,
                    "evidence": "The stated quantity and its visible comparison disagree.",
                }
            ],
        },
    )
    assert result["pass"] is False
    assert result["issues"][0]["route"] == "story"
    assert result["issues"][0]["route_inferred"] is True
    assert result["issues"][0]["route_original"] == dispatch
    assert "quantity" in result["issues"][0]["evidence"]
    raw = {
        "pass": False,
        "observations": ["Checked source correspondence."],
        "issues": [
            {"target_id": "f0", "evidence": "Claim and quoted quantity disagree."}
        ],
    }
    assert ed.save_review("science", raw)["issues"][0]["route"] == "research"
    assert "route" not in raw["issues"][0]
    raw["issues"][0]["target_id"] = "unknown-target"
    with pytest.raises(VideoError, match="route"):
        ed.save_review("science", raw)


def test_numeric_verification_can_depend_on_a_reasoned_point_but_cannot_replace_it():
    brief = {"genre": "math", "must_cover": [{"id": "mechanism"}, {"id": "verify"}]}
    check = {
        "why_check": [
            {"id": "mechanism", "kind": "derivation"},
            {"id": "verify", "kind": "example_check", "relies_on": "mechanism"},
        ]
    }
    assert understanding.brief_issues(check, brief) == []
    check["why_check"][1].pop("relies_on")
    assert understanding.brief_issues(check, brief)[0]["target_id"] == "verify"
    check["why_check"][0]["kind"] = "example_check"
    check["why_check"][1]["relies_on"] = "mechanism"
    assert len(understanding.brief_issues(check, brief)) == 2


def test_return_preserves_prior_contract_and_exposes_related_fields_after_each_patch(
    tmp_path,
):
    visual, ed = feedback(tmp_path)
    original = deepcopy(ed.state["story"])
    receipt = contract_return.receive(ed, visual.folder)
    assert receipt["baseline_story"] == original
    candidate = deepcopy(original)
    candidate["shots"][0]["captions"][0]["zh"] += " 改变输入数量。"
    # Use the same evidence dependency in two shots, as happens when one
    # calculated example is reused for a later conclusion.
    candidate["shots"][1]["fact_ids"] = candidate["shots"][0]["fact_ids"]
    impact = contract_return.revision_impact(ed.state, candidate)
    assert original["shots"][0]["id"] in impact["changed_shots"]
    assert candidate["shots"][1]["id"] in impact["affected_shots"]
    assert "captions" in impact["changed_fields"][candidate["shots"][0]["id"]]
    assert ed.state["contract_returns"][0]["baseline_story"] == original


def test_contract_revision_cannot_close_without_current_cross_field_evidence(tmp_path):
    visual, ed = feedback(tmp_path)
    contract_return.receive(ed, visual.folder)
    candidate = deepcopy(ed.state["story"])
    candidate["logline"] += " Updated conditions."
    ed.set_story(candidate)
    with pytest.raises(VideoError, match="revision_checks"):
        ed.save_review("science", verdict())
    impact = contract_return.revision_impact(ed.state)
    evidence = [
        {
            "shot_id": sid,
            "status": "consistent",
            "checked_fields": fields,
            "evidence": "Compared the changed quantity, its definition, conditions and all visible uses in the current draft.",
        }
        for sid, fields in impact["required_fields"].items()
    ]
    checked = verdict()
    checked["revision_checks"] = evidence
    assert ed.save_review("science", checked)["pass"]
    ed.save_review("story", verdict())
    assert ed.submit()["submitted"]


def test_a_new_conflict_survives_an_editor_pass_flag(tmp_path):
    visual, ed = feedback(tmp_path)
    contract_return.receive(ed, visual.folder)
    candidate = deepcopy(ed.state["story"])
    candidate["logline"] += " Updated conditions."
    ed.set_story(candidate)
    impact = contract_return.revision_impact(ed.state)
    checks = [
        {
            "shot_id": sid,
            "status": "conflict",
            "checked_fields": fields,
            "evidence": "The caption still asserts the old condition while the invariant now uses a different quantity.",
        }
        for sid, fields in impact["required_fields"].items()
    ]
    saved = ed.save_review("science", {**verdict(), "revision_checks": checks})
    assert not saved["pass"] and all(
        i["rule"] == "contract_revision" for i in saved["issues"]
    )
    assert saved["revision_checks"] == checks


def test_a_real_rejection_survives_incomplete_revision_audit_coverage(tmp_path):
    visual, ed = feedback(tmp_path)
    contract_return.receive(ed, visual.folder)
    candidate = deepcopy(ed.state["story"])
    candidate["logline"] += " Updated."
    ed.set_story(candidate)
    negative = {
        "pass": False,
        "observations": ["Found an actual conflicting definition."],
        "issues": [
            {
                "target_id": candidate["shots"][0]["id"],
                "evidence": "The new sample size and the unchanged definition conflict.",
            }
        ],
    }
    saved = ed.save_review("science", negative)
    assert saved["pass"] is False and len(saved["issues"]) == 1
    assert saved["revision_checks_incomplete"]
    with pytest.raises(VideoError, match="passing science"):
        ed.submit()


def test_schema_repair_keeps_the_failed_verdict_and_a_valid_negative_is_not_rerolled(
    tmp_path,
):
    import asyncio
    import json
    from services.explainer_video.lab.director.stages.editorial import registry

    ed = EditorialSession(tmp_path, "A question")
    seed(ed)
    ed.set_story(story())
    calls = []

    class Reviewer:
        async def review(self, messages):
            calls.append(messages)
            if len(calls) == 1:
                return {
                    "pass": False,
                    "observations": ["Actual mismatch."],
                    "issues": [
                        {
                            "evidence": "The current comparison disagrees with the stated condition."
                        }
                    ],
                }
            if len(calls) == 2:
                assert messages[-2]["role"] == "assistant"
                assert "Actual mismatch." in messages[-2]["content"]
                assert "route" in messages[-1]["content"]
                return {
                    "pass": False,
                    "observations": ["Actual mismatch."],
                    "issues": [
                        {
                            "target_id": "beat-0",
                            "evidence": "The comparison still disagrees.",
                        }
                    ],
                }
            return verdict()

    tools = registry(ed, Reviewer())

    async def run():
        return [
            json.loads(row)
            async for row in tools.get("review_story").async_stream_run()
        ][-1]

    result = asyncio.run(run())
    assert result["science"]["pass"] is False
    assert result["science"]["issues"][0]["route_inferred"]
    assert len(calls) == 3
