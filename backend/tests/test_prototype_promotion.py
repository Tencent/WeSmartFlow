"""A trial's actual evidence must be rechecked before it can seed production."""

import asyncio
import json
from copy import deepcopy
import pytest
from services.explainer_video import VideoError
from services.explainer_video.lab.director.stages import prototype
from services.explainer_video.lab.director.stages.visual import VisualSession, registry
from test_prototype_stage import failed_board
from test_parallel_film import FakeAgent
from test_visual_agent import film_ready, make_preview, no_calibration


def trial(tmp_path):
    parent, ed, ids = failed_board(tmp_path)
    _, reviewer, _ = film_ready(tmp_path / "reviewer")
    reviewer.model_name = parent.reviewer_model
    out = asyncio.run(
        prototype.run(
            parent.folder,
            ed.folder,
            shot_ids=[ids[0]],
            raw=FakeAgent(delay=0.001),
            review_raw=reviewer,
            capture_fn=make_preview,
            calibrate_fn=no_calibration,
        )
    )
    return parent, ed, ids, out


def test_trial_evidence_does_not_approve_board_and_adoption_requires_current_board_approval(
    tmp_path,
):
    parent, ed, ids, out = trial(tmp_path)
    attached = prototype.attach_evidence(parent.folder, ed.folder, out["folder"])
    assert attached["attached"] == [ids[0]]
    parent = VisualSession(parent.folder, ed.folder)
    assert not parent.storyboard_ready() and not parent.director.state["components"]
    extension = parent.state["storyboard_review_extensions"]
    repeated = prototype.attach_evidence(parent.folder, ed.folder, out["folder"])
    assert not repeated["new_evidence"]
    assert (
        VisualSession(parent.folder, ed.folder).state["storyboard_review_extensions"]
        == extension
    )
    with pytest.raises(VideoError, match="board"):
        prototype.adopt_evidence(parent.folder, ed.folder)
    parent.state["storyboard_review"] = {
        "key": parent.storyboard_key(),
        "pass": True,
        "blockers": [],
        "contract_followups": [],
    }
    parent.state["contract_followups"] = []
    parent.state.pop("planning_handoff", None)
    parent.persist()
    adopted = prototype.adopt_evidence(parent.folder, ed.folder)
    assert adopted["adopted"] == [ids[0]]
    current = VisualSession(parent.folder, ed.folder)
    assert current.director.state["components"][ids[0]]["source"]
    assert current.shot_gate(ids[0])[0] is True
    assert current.state.get("accepted_style_key") is None


def test_changed_contract_or_unreviewed_candidate_cannot_be_promoted(tmp_path):
    parent, ed, ids, out = trial(tmp_path)
    child = VisualSession(out["folder"], ed.folder)
    child.state["shot_reviews"][ids[0]]["pass"] = False
    child.persist()
    assert not prototype.attach_evidence(parent.folder, ed.folder, out["folder"])[
        "attached"
    ]
    child.state["shot_reviews"][ids[0]]["pass"] = True
    child.persist()
    parent.state["storyboard"]["shots"][0]["heading"] = "changed plan"
    parent.persist()
    with pytest.raises(VideoError, match="changed"):
        prototype.attach_evidence(parent.folder, ed.folder, out["folder"])


def test_actual_trial_frames_can_clear_a_planning_stop_only_after_independent_recheck(
    tmp_path,
):
    from agent_core.llm.base import LLMResponse

    parent, ed, ids, out = trial(tmp_path)
    parent.state["storyboard_review"]["contract_followups"] = []
    parent.state["contract_followups"] = []
    parent.persist()
    # Keep the child scoped to exactly the same updated review for this test.
    child = VisualSession(out["folder"], ed.folder)
    child.state["storyboard_review"] = deepcopy(parent.state["storyboard_review"])
    from services.explainer_video.common import digest

    child.state["prototype_scope"]["review_digest"] = digest(
        child.state["storyboard_review"]
    )
    child.persist()
    prototype.attach_evidence(parent.folder, ed.folder, out["folder"])
    parent = VisualSession(parent.folder, ed.folder)

    class Reviewer:
        model_name = parent.reviewer_model

        async def async_think(self, messages, **kwargs):
            assert any(
                isinstance(m.get("content"), list)
                and any(c.get("type") == "image_url" for c in m["content"])
                for m in messages
            )
            raw = {
                "shots": [{"shot_id": sid, "issues": []} for sid in ids],
                "cross_shot": [],
                "previous_findings": [
                    {
                        "id": "board:1",
                        "status": "fixed",
                        "evidence": "Current trial frame shows two separated labels at the comparison.",
                    }
                ],
            }
            return LLMResponse(content=json.dumps(raw), finish_reason="stop")

    tools = registry(parent, Reviewer(), board_only=True)
    result = asyncio.run(tools.get("review_storyboard").fn())
    assert result["pass"] and parent.storyboard_ready()
    assert parent.state.get("planning_handoff") is None


def test_trial_numeric_evidence_stays_bound_to_the_rendered_shot_across_local_plan_edits(
    tmp_path,
):
    from pathlib import Path

    parent, ed, ids, out = trial(tmp_path)
    sid = ids[0]
    contact = Path(
        VisualSession(out["folder"], ed.folder).current_preview(sid)["contact"]
    )
    attached = prototype.attach_evidence(parent.folder, ed.folder, out["folder"])
    identity = attached["evidence"][sid]["identity"]
    frame = {
        "seconds": 17,
        "calculation_model": "actual",
        "state": {"gap": 4},
        "models": {
            "actual": {
                "values": {"gap": 3.7696, "p_y": 4, "q_y": 0.2304},
                "dependencies": {"gap": ["p_y", "q_y"]},
            }
        },
        "model_bindings": {
            "gap-readout": {
                "model": "actual",
                "alpha": 1,
                "node": "gap",
                "value": 3.7696,
                "source_line": 104,
            }
        },
    }
    preview = {"identity": identity, "worker": {"states": [frame]}}
    artifact = contact.with_name("preview.json")
    artifact.write_text(json.dumps(preview))

    parent = VisualSession(parent.folder, ed.folder)
    parent.state["storyboard"]["shots"][1]["heading"] = "Unrelated edit"
    (proof,) = prototype.prototype_review_evidence(parent)
    assert proof["matches_current_shot_plan"] is True
    (rendered,) = proof["rendered_calculation"]
    assert rendered["model"] == "actual" and rendered["seconds"] == 17
    assert rendered["bindings"] == [
        {"object": "gap-readout", "node": "gap", "value": 3.7696, "source_line": 104}
    ]
    assert rendered["nodes"]["gap"] == {"value": 3.7696, "depends_on": ["p_y", "q_y"]}

    parent.state["storyboard"]["shots"][0]["heading"] = "Changed reviewed shot"
    (history,) = prototype.prototype_review_evidence(parent)
    assert history["matches_current_shot_plan"] is False
    assert history["rendered_calculation"] == [rendered]
    artifact.write_text(json.dumps({**preview, "identity": "different-render"}))
    (mismatch,) = prototype.prototype_review_evidence(parent)
    assert "rendered_calculation" not in mismatch


def test_exact_reviewed_trial_replaces_same_shot_frames_and_old_measurements(
    tmp_path, monkeypatch
):
    from types import SimpleNamespace

    from services.explainer_video.lab.director.stages.tools.board import (
        storyboard_frame_evidence,
    )

    trial_evidence = {
        "shot_id": "s1",
        "identity": "fixed",
        "matches_current_shot_plan": True,
        "contact": str(tmp_path / "trial.jpg"),
    }
    monkeypatch.setattr(
        prototype, "prototype_review_evidence", lambda _: [dict(trial_evidence)]
    )
    monkeypatch.setattr(prototype, "rendered_calculation", lambda _: [{"seconds": 3}])
    director = SimpleNamespace(
        state={
            "previews": {
                "s1": {"contact": str(tmp_path / "old-parent.jpg")},
                "s2": {"contact": str(tmp_path / "other-parent.jpg")},
            }
        },
        shot=lambda _: {},
    )
    session = SimpleNamespace(
        state={
            "shot_reviews": {
                "s1": {"identity": "old-parent"},
                "s2": {"identity": "other-parent"},
            },
            "drawing_plan_evidence": {
                "s1-old": {
                    "shot_id": "s1",
                    "status": "pending",
                    "contact": str(tmp_path / "old-return.jpg"),
                },
                "s4-old": {
                    "shot_id": "s4",
                    "status": "pending",
                    "contact": str(tmp_path / "other-return.jpg"),
                },
            },
        },
        shot_gate=lambda _: (True, ""),
        storyboard_entry=lambda _: {},
    )

    evidence = storyboard_frame_evidence(session, director)
    assert [(row["shot_id"], row.get("identity")) for row in evidence] == [
        ("s1", "fixed"),
        ("s2", "other-parent"),
        ("s4", None),
    ]
    assert evidence[0]["origin"] == "reviewed_trial_replacement"
    assert evidence[1]["origin"] == "current_reviewed_drawing"

    trial_evidence["matches_current_shot_plan"] = False
    evidence = storyboard_frame_evidence(session, director)
    assert [row.get("identity") for row in evidence if row["shot_id"] == "s1"] == [
        "fixed",
        "old-parent",
        None,
    ]
