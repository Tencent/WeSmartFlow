"""Measured drawing/selector conflicts have an upstream exit, never an approval."""

from copy import deepcopy
import pytest
from services.explainer_video import VideoError
from services.explainer_video.lab.director.stages.tools.board import request_replan
from test_board_stage import ready_board


def measured(tmp_path):
    session, ed = ready_board(tmp_path)
    sid = ed.state["story"]["shots"][0]["id"]
    session.director.state["components"][sid] = {
        "identity": "current",
        "source": "actual source",
    }
    session.director.state["calculation_contracts"] = {
        sid: {
            "source": 'function buildModel(t,d,A){return A.model("shared",{inputs:{amount:4}});}'
        }
    }
    session.director.state["previews"][sid] = {
        "identity": "current",
        "contact": "contact.jpg",
        "binding_feedback": {
            "available_nodes": [
                {
                    "model": "shared",
                    "node": "amount",
                    "shape": "scalar",
                    "sample_value": 4,
                }
            ],
            "requirements": [
                {
                    "id": "quantity",
                    "status": "unobserved",
                    "problems": [
                        {
                            "code": "component_out_of_range",
                            "repair_owner": "planning",
                            "evidence": "The planned selector uses a vector component of a scalar.",
                            "selector": {"object": "amount", "component": 1},
                            "actual": {"shape": "scalar"},
                        }
                    ],
                }
            ],
        },
    }
    session.director.persist()
    session.persist()
    return session, sid


def test_replan_request_preserves_the_current_failed_evidence_and_stops_only_its_shot(
    tmp_path,
):
    session, sid = measured(tmp_path)
    before = deepcopy(session.state["storyboard_review"])
    out = request_replan(
        session,
        sid,
        ["quantity"],
        "The scalar selector conflicts with the planned vector comparison.",
    )
    assert out["status"] == "needs_planning_revision" and out["approved"] is False
    assert session.state["drawing_plan_returns"][sid]["identity"] == "current"
    assert (
        session.state["drawing_plan_returns"][sid]["requirements"][0]["id"]
        == "quantity"
    )
    assert (
        session.state["drawing_plan_returns"][sid]["available_nodes"][0]["shape"]
        == "scalar"
    )
    assert (
        session.state["drawing_plan_returns"][sid]["calculation_evidence"][0]["values"][
            "amount"
        ]
        == 4
    )
    assert session.state["handoff"][sid]["scope"] == "drawing_plan"
    assert session.state["storyboard_review"] == before
    assert set(session.state["handoff"]) == {sid}


def test_stale_evidence_and_ordinary_layout_errors_cannot_invent_a_plan_conflict(
    tmp_path,
):
    session, sid = measured(tmp_path)
    session.director.state["previews"][sid]["identity"] = "old"
    with pytest.raises(VideoError, match="current"):
        request_replan(session, sid, ["quantity"], "A concrete reason")
    session.director.state["previews"][sid]["identity"] = "current"
    session.director.state["previews"][sid]["binding_feedback"]["requirements"][0][
        "problems"
    ][0]["repair_owner"] = "drawing"
    with pytest.raises(VideoError, match="planning"):
        request_replan(session, sid, ["quantity"], "A concrete reason")
    assert not session.state.get("drawing_plan_returns")


def test_collapsed_segment_handoff_requires_visible_endpoints_and_verified_equality(
    tmp_path,
):
    from services.explainer_video.lab.director.checks.scene_geometry import check
    from services.explainer_video.lab.director.stages.parallel import (
        geometry_repair_feedback,
    )

    session, sid = measured(tmp_path)
    incidence = {
        "id": "point-on-line",
        "relation": "point_on_segment",
        "point": "marker",
        "segment": "line",
        "when": [1, 3],
    }
    equality = {
        "id": "ends-equal",
        "relation": "equal",
        "when": [1, 3],
        "left": {"object": "endpoint-a", "component": 0},
        "right": {"object": "endpoint-b", "component": 0},
    }
    session.director.state["geometry_contracts"] = {sid: [incidence]}
    session.director.state["model_contracts"] = {sid: [equality]}
    pixel = [460, 350]
    frame = {
        "seconds": 2,
        "geometry": {
            "marker": {"type": "point", "point": pixel, "alpha": 1},
            "endpoint-a": {"type": "point", "point": pixel, "alpha": 1},
            "endpoint-b": {"type": "point", "point": pixel, "alpha": 1},
            "line": {
                "type": "segment",
                "points": [pixel, pixel],
                "alpha": 1,
                "anchor_visible": True,
            },
        },
        "model_bindings": {
            "endpoint-a": {
                "model": "shared",
                "node": "left",
                "value": [2, 4],
                "alpha": 1,
            },
            "endpoint-b": {
                "model": "shared",
                "node": "right",
                "value": [2, 4],
                "alpha": 1,
            },
        },
    }
    preview = session.director.state["previews"][sid]
    preview["worker"] = {
        "states": [frame],
        "relation_observations": [
            {"id": "point-on-line", "seconds": 2, "status": "unobserved"},
        ],
    }
    assert check([incidence], frame)[0]["kind"] == "geometry_unobserved"
    shot = session.director.shot(sid)
    assert (
        geometry_repair_feedback(shot, preview)["planning_conflicts"][0]["id"]
        == "point-on-line"
    )

    reason = "The terminal segment collapses at a visible point."
    endpoint = frame["geometry"]["endpoint-b"]
    endpoint["alpha"] = 0.5
    with pytest.raises(VideoError, match="no current measured planning conflict"):
        request_replan(session, sid, ["point-on-line"], reason)
    endpoint["alpha"] = 1
    binding = frame["model_bindings"]["endpoint-b"]
    binding["value"] = [2, 5]
    with pytest.raises(VideoError, match="no current measured planning conflict"):
        request_replan(session, sid, ["point-on-line"], reason)
    binding["value"] = [2, 4]

    result = request_replan(session, sid, ["point-on-line"], reason)
    problem = result["receipt"]["requirements"][0]["problems"][0]
    assert result["status"] == "needs_planning_revision" and result["approved"] is False
    assert (
        problem["verified_relation"] == "ends-equal"
        and problem["coordinate_px"] == pixel
    )
    assert set(session.state["handoff"]) == {sid}


def test_worker_has_a_scoped_exit_and_cannot_return_another_shot(tmp_path):
    from services.explainer_video.lab.director.stages.visual import registry
    from services.explainer_video.lab.director.stages.parallel import worker_tools
    import asyncio
    import json

    session, sid = measured(tmp_path)
    session.state.update(selected={sid: "A measured conflict"}, pilot_parallel=False)
    tools = worker_tools(registry(session, None), session, sid)
    assert tools.get("return_to_planning")

    async def call(**kwargs):
        return [
            json.loads(x)
            async for x in tools.get("return_to_planning").async_stream_run(**kwargs)
        ][-1]

    wrong = asyncio.run(
        call(
            shot_id="someone-else",
            requirement_ids=["quantity"],
            reason="A concrete reason",
        )
    )
    assert not wrong["ok"] and not session.state.get("drawing_plan_returns")
    right = asyncio.run(
        call(
            requirement_ids=["quantity"],
            reason="The selector conflicts with the actual numeric shape.",
        )
    )
    assert right["ok"] and right["status"] == "needs_planning_revision"


def test_parent_receives_current_trial_measurements_once_without_inheriting_approval(
    tmp_path,
):
    import shutil
    from services.explainer_video.lab.director.stages.visual import VisualSession
    from services.explainer_video.lab.director.stages.prototype import (
        forward_plan_return,
    )

    parent, sid = measured(tmp_path)
    ed = parent.state["editorial_folder"]
    folder = parent.folder / "trial"
    folder.mkdir()
    for name in ("visual-session.json", "director-session.json"):
        shutil.copy2(parent.folder / name, folder / name)
    child = VisualSession(folder, ed)
    child.state["prototype_scope"] = {"parent": str(parent.folder)}
    child.persist()
    request_replan(
        child,
        sid,
        ["quantity"],
        "The scalar and the required vector component disagree.",
    )
    before = deepcopy(parent.state["storyboard_review"])
    out = forward_plan_return(parent.folder, ed, folder)
    parent = VisualSession(parent.folder, ed)
    assert len(out["attached"]) == 1 and not out["approved"]
    assert parent.state["storyboard_review"] == before and not parent.state.get(
        "accepted_style_key"
    )
    assert len(parent.state["drawing_plan_evidence"]) == 1
    extra = parent.state["storyboard_review_extensions"]
    assert not forward_plan_return(parent.folder, ed, folder)["attached"]
    assert (
        VisualSession(parent.folder, ed).state["storyboard_review_extensions"] == extra
    )
    child.director.state["components"][sid]["identity"] = "different"
    child.director.persist()
    assert not forward_plan_return(parent.folder, ed, folder)["attached"]


@pytest.mark.parametrize("saved_phase", ["canvas", "film"])
def test_resumed_planner_sees_its_stage_and_original_model_in_the_current_state(
    tmp_path, saved_phase
):
    import asyncio
    import json
    from agent_core.llm.base import LLMResponse, StreamFinishEvent
    from services.explainer_video.lab.director.stages import visual

    session, sid = measured(tmp_path)
    ed = session.state["editorial_folder"]
    session.state.update(
        phase=saved_phase,
        status="needs_planning_revision",
        planning_review_requested="receipt",
        storyboard_review_extensions=1,
        drawing_plan_evidence={
            "receipt": {
                "shot_id": sid,
                "available_nodes": [{"node": "amount", "shape": "scalar"}],
            }
        },
        selected={sid: "old drawing stage"},
    )
    session.persist()

    class Planner:
        model_name = session.reviewer_model
        seen = []

        async def stream_think(self, messages, **kwargs):
            self.seen.append((messages, kwargs.get("tools", [])))
            yield StreamFinishEvent(
                LLMResponse(content="Current plan still requires review.")
            )

    raw = Planner()
    asyncio.run(
        visual.run(
            session.folder, ed, raw=raw, review_raw=raw, until="board", max_steps=1
        )
    )
    assert raw.seen
    messages, tools = raw.seen[0]
    assert {tool["function"]["name"] for tool in tools} == {
        "inspect_visual",
        "write_storyboard",
        "patch_storyboard",
        "review_storyboard",
        "finish_board",
    }
    state = json.loads(
        next(
            m["content"].split("：", 1)[1]
            for m in messages
            if m.get("role") == "user"
            and str(m.get("content", "")).startswith("[State]")
        )
    )
    assert (
        "规划回交" in state["next_step"]["do"]
        and "本轮不画图" in state["next_step"]["do"]
    )


def test_board_inspect_defaults_to_pending_plan_returns_and_allows_full_context(
    tmp_path,
):
    from services.explainer_video.lab.director.stages.visual import registry

    session, sid = measured(tmp_path)
    other = next(
        shot["id"]
        for shot in session.director.effective_story()["shots"]
        if shot["id"] != sid
    )
    session.state.update(
        phase="canvas",
        drawing_plan_evidence={
            "new": {
                "key": "new",
                "shot_id": sid,
                "status": "pending",
                "identity": "current",
                "requirements": [{"id": "quantity", "evidence": "Measured scalar."}],
                "calculation_evidence": [{"values": {"quantity": 4}}],
            },
            "closed": {
                "key": "closed",
                "shot_id": other,
                "status": "resolved_by_independent_plan_review",
            },
        },
    )
    inspect_visual = registry(session, None, board_only=True).get("inspect_visual").fn
    focused = inspect_visual()
    assert list(focused["shots"]) == [sid]
    assert focused["storyboard_key"] == session.storyboard_key()[:16]
    assert focused["shots"][sid]["storyboard"] == session.storyboard_entry(sid)
    assert "duration" in focused["shots"][sid]["contract"]
    assert "source" not in focused["shots"][sid]
    assert focused["drawing_plan_evidence"] == [
        {
            "key": "new",
            "shot_id": sid,
            "status": "pending",
            "identity": "current",
            "requirements": [{"id": "quantity", "evidence": "Measured scalar."}],
        }
    ]
    assert list(inspect_visual(shots=[other])["shots"]) == [other]
    full = inspect_visual(full=True)
    assert other in {shot["id"] for shot in full["story"]["shots"]}
    assert "calculation_evidence" in full["drawing_plan_evidence"]["new"]


def test_pending_ledger_replan_only_changes_affected_entries(tmp_path):
    from services.explainer_video.lab.director.stages.visual import registry

    session, sid = measured(tmp_path)
    before = deepcopy(session.state["storyboard"])
    director_before = deepcopy(session.director.state)
    session.state.update(
        storyboard_required=True,
        drawing_plan_return_ledger=["valid"],
        drawing_plan_evidence={
            "valid": {"key": "valid", "status": "pending", "shot_id": sid},
            "unverified": {
                "key": "unverified",
                "status": "pending",
                "shot_id": before["shots"][1]["shot_id"],
            },
        },
    )
    tools = registry(session, None, board_only=True)
    patch = tools.get("patch_storyboard").fn
    write = tools.get("write_storyboard").fn
    changed = deepcopy(before["shots"])
    changed[0]["heading"] = "Revise the measured conflict"
    changed[1]["heading"] = "Unrelated edit"

    with pytest.raises(VideoError, match="Restore unrelated shots"):
        patch(shots=changed[:2], expected_key=session.storyboard_key())
    with pytest.raises(VideoError, match="theme and theme reason"):
        write(shots=before["shots"], theme="dark", theme_reason="New theme")
    with pytest.raises(VideoError, match="shot order"):
        write(
            shots=before["shots"][::-1],
            theme=before["theme"],
            theme_reason=before["theme_reason"],
        )
    assert session.state["storyboard"] == before
    assert session.director.state == director_before

    result = patch(shots=[changed[0]], expected_key=session.storyboard_key())
    assert result["changed_shots"] == [sid]
    assert session.state["storyboard"]["shots"][1:] == before["shots"][1:]
    assert not session.storyboard_ready()

    session.state["drawing_plan_evidence"]["valid"]["status"] = (
        "resolved_by_independent_plan_review"
    )
    patch(shots=[changed[1]], expected_key=session.storyboard_key())


def test_independent_current_board_review_expands_scope_without_reopening_accepted_shots(
    tmp_path,
):
    import asyncio

    from services.explainer_video.lab.director.render.canvas import identity
    from services.explainer_video.lab.director.stages.visual import registry
    from test_director_film import SOURCE
    from test_storyboard import Editor

    session, returned = measured(tmp_path)
    rows = deepcopy(session.state["storyboard"]["shots"])
    ids = [row["shot_id"] for row in rows]
    unfinished, approved = ids[1:3]
    approved_identity = identity(session.director.shot(approved), SOURCE)
    session.director.state["components"][approved] = {
        "source": SOURCE,
        "identity": approved_identity,
    }
    session.director.state["previews"][approved] = {
        "identity": approved_identity,
        "technical_pass": True,
    }
    accepted = {"identity": approved_identity, "pass": True, "blockers": []}
    session.director.state["reviews"][approved] = accepted
    session.state["shot_reviews"][approved] = accepted
    session.state.update(
        storyboard_required=True,
        drawing_plan_return_ledger=["receipt"],
        drawing_plan_evidence={
            "receipt": {"key": "receipt", "status": "pending", "shot_id": returned},
        },
    )
    assert session.shot_gate(approved)[0]
    assert session.drawing_plan_shots() == {returned}

    response = {
        "shots": [
            {
                "shot_id": sid,
                "issues": [
                    {
                        "severity": "blocker",
                        "rule": "link",
                        "evidence": "The point position does not follow the weight.",
                    }
                ]
                if sid in {unfinished, approved}
                else [],
            }
            for sid in ids
        ]
    }
    reviewer = Editor([response])
    reviewer.model_name = session.reviewer_model
    tools = registry(session, reviewer, board_only=True)
    result = asyncio.run(tools.get("review_storyboard").fn())
    assert not result["pass"]
    assert session.state["drawing_plan_review_scope"] == {
        "receipt_keys": ["receipt"],
        "shots": [unfinished],
    }

    patch = tools.get("patch_storyboard").fn
    rows[0]["heading"] = "Repair the measured return"
    patch(shots=[rows[0]], expected_key=session.storyboard_key())
    assert session.drawing_plan_shots() == {returned, unfinished}
    rows[1]["heading"] = "Use the actuating weight for the point"
    patch(shots=[rows[1]], expected_key=session.storyboard_key())
    rows[2]["heading"] = "Rebuild the already approved drawing"
    with pytest.raises(VideoError, match="Restore unrelated shots"):
        patch(shots=[rows[2]], expected_key=session.storyboard_key())
    assert session.shot_gate(approved)[0]
    assert not session.storyboard_ready()

    session.state["drawing_plan_evidence"]["receipt"]["status"] = (
        "resolved_by_independent_plan_review"
    )
    session.state["drawing_plan_return_ledger"].append("other-receipt")
    session.state["drawing_plan_evidence"]["other-receipt"] = {
        "key": "other-receipt",
        "status": "pending",
        "shot_id": returned,
    }
    assert session.drawing_plan_shots() == {returned}
