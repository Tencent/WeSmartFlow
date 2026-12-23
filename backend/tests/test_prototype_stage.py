"""Trial rendering has local eligibility and cannot approve or export a film."""

import asyncio
import json
from copy import deepcopy
import pytest

from services.explainer_video import VideoError
from services.explainer_video.lab.director.stages import prototype, parallel
from services.explainer_video.lab.director.stages.visual import VisualSession, registry
from test_board_stage import ready_board
from test_parallel_film import FakeAgent
from test_visual_agent import film_ready, make_preview, no_calibration


def failed_board(tmp_path):
    session, ed = ready_board(tmp_path)
    ids = [r["id"] for r in ed.state["story"]["shots"]]
    review = {
        "key": session.storyboard_key(),
        "pass": False,
        "budget_exhausted": True,
        "blockers": [
            {
                "shot_id": ids[0],
                "rule": "layout",
                "severity": "blocker",
                "evidence": "The two labels may crowd the comparison.",
            }
        ],
        "contract_followups": [
            {
                "shot_id": ids[1],
                "rule": "science",
                "severity": "blocker",
                "evidence": "The stated unit disagrees with the quantity.",
            }
        ],
    }
    session.state.update(
        storyboard_review=review,
        contract_followups=review["contract_followups"],
        storyboard_reviews=[review],
    )
    session.finish_board()
    return session, ed, ids


def test_eligibility_distinguishes_design_hypotheses_from_contract_and_physics_errors(
    tmp_path,
):
    session, ed, ids = failed_board(tmp_path)
    row = prototype.eligibility(session)
    assert ids[0] in row["eligible"] and ids[1] in row["blocked"]
    assert row["eligible"][ids[0]]["open_findings"]
    session.state["storyboard_review"]["blockers"].append(
        {
            "shot_id": ids[2],
            "rule": "feasibility",
            "evidence": "The proposed change violates its stated equation.",
        }
    )
    assert ids[2] in prototype.eligibility(session)["blocked"]
    session.state["storyboard_review"]["blockers"].append(
        {
            "shot_id": ids[0],
            "rule": "plan_timing",
            "severity": "blocker",
            "evidence": "The 1.5s frame claims an object first introduced at 2s.",
        }
    )
    assert ids[0] in prototype.eligibility(session)["blocked"]
    session.state["storyboard_review"]["key"] = "stale"
    assert not prototype.eligibility(session)["eligible"]


def test_native_workers_render_only_eligible_trials_and_never_export_or_approve_the_parent(
    tmp_path,
):
    session, ed, ids = failed_board(tmp_path)
    before = json.loads(session.path.read_text())
    director_before = json.loads(session.director.path.read_text())
    _, reviewer, _ = film_ready(tmp_path / "reviewer")
    reviewer.model_name = session.reviewer_model
    author = FakeAgent(delay=0.001)
    result = asyncio.run(
        prototype.run(
            session.folder,
            ed.folder,
            shot_ids=[ids[0]],
            raw=author,
            review_raw=reviewer,
            capture_fn=make_preview,
            calibrate_fn=no_calibration,
            concurrency=1,
            export_fn=lambda _: (_ for _ in ()).throw(
                AssertionError("trial must not export")
            ),
        )
    )
    assert (
        result["status"] == "prototype_reviewed"
        and result["full_film_generated"] is False
    )
    assert set(author.shots) == {ids[0]}
    assert json.loads(session.path.read_text()) == before
    assert json.loads(session.director.path.read_text()) == director_before
    child = VisualSession(result["folder"], ed.folder)
    assert not child.storyboard_ready()
    assert child.state.get("accepted_style_key") is None
    for action in (child.begin_film, child.submit, child.film_key):
        with pytest.raises(VideoError, match="prototype"):
            action()
    names = {t.name for t in registry(child, None).list_tools()}
    assert (
        "write_canvas" in names
        and "submit_film" not in names
        and "submit_visual" not in names
    )
    with pytest.raises(VideoError, match="prototype"):
        child.selected_shot(ids[1])
    child.state["storyboard_review"]["key"] = "different"
    assert not child.drawing_allowed(ids[0])


def test_a_local_contract_error_does_not_stop_an_unrelated_trial_and_cannot_be_requested(
    tmp_path,
):
    session, ed, ids = failed_board(tmp_path)
    with pytest.raises(VideoError, match="blocked"):
        asyncio.run(prototype.run(session.folder, ed.folder, shot_ids=[ids[1]]))
    session.state["storyboard_review"]["contract_followups"].append(
        {"shot_id": None, "rule": "science", "evidence": "The core premise is false."}
    )
    session.persist()
    assert not prototype.eligibility(session)["eligible"]


def test_focused_trial_dispatches_only_the_eligible_shot_with_a_local_blocker(
    tmp_path, monkeypatch
):
    parent, editorial, ids = failed_board(tmp_path)
    review = parent.state["storyboard_review"]
    review["blockers"] = [
        {
            "shot_id": ids[-1],
            "rule": "link",
            "severity": "blocker",
            "evidence": "Verify the label against the actual object.",
        },
        {
            "shot_id": ids[2],
            "rule": "science",
            "evidence": "The pictured change contradicts its governing equation.",
        },
        {
            "shot_id": None,
            "rule": "consistency",
            "evidence": "A global style observation.",
        },
    ]
    parent.persist()
    dispatched = []

    async def inspect_trial(folder, editorial_folder, **kwargs):
        session = VisualSession(folder, editorial_folder)
        dispatched.append(session.state["prototype_scope"]["shot_ids"])
        return {"status": "prototype_needs_work"}

    monkeypatch.setattr(parallel, "run_film", inspect_trial)
    focused = asyncio.run(
        prototype.run(parent.folder, editorial.folder, focus_open_findings=True)
    )
    assert focused["status"] == "prototype_needs_work"
    assert dispatched == [[ids[-1]]]

    review["blockers"].pop(0)
    parent.persist()
    stopped = asyncio.run(
        prototype.run(parent.folder, editorial.folder, focus_open_findings=True)
    )
    assert stopped["status"] == "prototype_blocked"
    assert stopped["reason"]
    assert dispatched == [[ids[-1]]]

    asyncio.run(prototype.run(parent.folder, editorial.folder))
    assert dispatched[-1] == [ids[0], ids[3]]


def test_focused_repair_seeds_exact_local_artifacts_and_reviews_only_the_revision(
    tmp_path, monkeypatch
):
    from pathlib import Path
    from test_director_film import SOURCE

    parent, editorial, ids = failed_board(tmp_path)
    sid = ids[0]
    calculation = {
        "source": 'function buildModel(t,d,A) {return A.model("seed",{inputs:{x:1}});}'
    }
    parent.director.state["calculation_contracts"] = {sid: calculation}
    preview = make_preview(parent.folder, parent.director.shot(sid), SOURCE)
    key = preview["identity"]
    preview["visual_review"] = "passed"
    prior_verdict = {"identity": key, "pass": True, "blockers": []}
    parent.director.state["components"][sid] = {"identity": key, "source": SOURCE}
    parent.director.state["previews"][sid] = preview
    parent.director.state["reviews"][sid] = prior_verdict
    parent.state["shot_reviews"][sid] = prior_verdict
    parent.state["shot_review_history"][key] = prior_verdict
    parent_preview = Path(preview["directory"])
    prior_file = parent_preview / "visual-review.json"
    prior_file.write_text(json.dumps(prior_verdict))
    parent.director.persist()
    parent.persist()
    assert parent.shot_gate(sid)[0]

    _, reviewer, _ = film_ready(tmp_path / "reviewer")
    reviewer.model_name = parent.reviewer_model

    async def inspect_and_repair(folder, editorial_folder, **kwargs):
        child = VisualSession(folder, editorial_folder)
        saved = child.current_preview(sid)
        assert child.director.state["components"][sid]["source"] == SOURCE
        assert child.director.state["calculation_contracts"][sid] == calculation
        assert child.state["prototype_scope"]["seeded_previews"] == {sid: key}
        assert saved["identity"] == key and saved["technical_pass"]
        assert child.folder in Path(saved["contact"]).parents
        assert (
            Path(saved["contact"]).read_bytes() == Path(preview["contact"]).read_bytes()
        )
        assert not (Path(saved["directory"]) / "visual-review.json").exists()
        assert (
            not child.director.state["reviews"]
            and not child.state["shot_review_history"]
        )
        assert not child.shot_gate(sid)[0]
        tools = registry(
            child, reviewer, capture_fn=make_preview, calibrate_fn=no_calibration
        )
        review = tools.get("review_preview").fn
        with pytest.raises(VideoError, match="Revise the seeded drawing"):
            await review(shot_id=sid)
        tools.get("write_canvas").fn(shot_id=sid, source=SOURCE.replace("50", "51"))
        await tools.get("render_preview").fn(shot_id=sid)
        assert (await review(shot_id=sid))["pass"]
        assert any(
            "The two labels may crowd the comparison." in prompt
            for prompt in reviewer.prompts
        )
        return {"status": "prototype_reviewed"}

    monkeypatch.setattr(parallel, "run_film", inspect_and_repair)
    result = asyncio.run(
        prototype.run(
            parent.folder,
            editorial.folder,
            focus_open_findings=True,
            review_raw=reviewer,
        )
    )
    assert result["status"] == "prototype_reviewed"
    assert json.loads(prior_file.read_text()) == prior_verdict
    assert VisualSession(parent.folder, editorial.folder).shot_gate(sid)[0]
    evidence = prototype.attach_evidence(
        parent.folder, editorial.folder, result["folder"]
    )
    assert evidence["evidence"][sid]["identity"] != key
    assert evidence["parent_approved"] is False


@pytest.mark.parametrize("extra", [0, 1])
def test_explicit_planning_extension_can_resume_a_planning_stop_without_granting_drawing(
    tmp_path, extra
):
    from agent_core.llm.base import LLMResponse, StreamFinishEvent, ToolCallRequest
    from services.explainer_video.lab.director.stages import visual

    session, ed, ids = failed_board(tmp_path)
    session.state["contract_followups"] = []
    session.state["storyboard_review"]["contract_followups"] = []
    session.state["storyboard_review_extensions"] = extra
    session.persist()
    board = deepcopy(session.state["storyboard"])
    before = deepcopy(session.state["storyboard_reviews"])

    class Planner:
        model_name = session.reviewer_model
        calls = 0

        async def stream_think(self, messages, **kwargs):
            self.calls += 1
            if self.calls == 1:
                response = LLMResponse(
                    content="",
                    finish_reason="tool_calls",
                    tool_calls=[ToolCallRequest("inspect", "inspect_visual", {})],
                )
            elif self.calls == 2:
                response = LLMResponse(
                    content="",
                    finish_reason="tool_calls",
                    tool_calls=[
                        ToolCallRequest(
                            "write",
                            "write_storyboard",
                            {
                                "shots": board["shots"],
                                "theme": board["theme"],
                                "theme_reason": board["theme_reason"],
                            },
                        )
                    ],
                )
            else:
                response = LLMResponse(content="Plan still needs independent review.")
            yield StreamFinishEvent(response)

    raw = Planner()
    result = asyncio.run(
        visual.run(
            session.folder, ed.folder, raw=raw, review_raw=raw, until="cut", max_steps=4
        )
    )
    saved = json.loads(session.path.read_text())
    assert raw.calls == (3 if extra else 0)
    assert saved["storyboard_reviews"] == before
    assert result["status"] != "style_ready_for_full_production"
    assert not VisualSession(session.folder, ed.folder).storyboard_ready()


def test_unchanged_failed_source_feedback_points_at_current_measurements_instead_of_review(
    tmp_path,
):
    from test_director_film import SOURCE

    session, ed = ready_board(tmp_path)
    sid = ed.state["story"]["shots"][0]["id"]
    session.state.update(
        pilot_parallel=False, selected={sid: "Test current failure feedback"}
    )
    tools = registry(session, None)

    async def call(name, **kwargs):
        return [
            json.loads(r) async for r in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    first = asyncio.run(call("write_canvas", shot_id=sid, source=SOURCE))
    session.director.state["previews"][sid] = {
        "identity": first["identity"],
        "technical_pass": False,
        "layout_issues": [
            {
                "kind": "text_over_graphics",
                "evidence": "At 2s a line crosses the label at x=440.",
            }
        ],
    }
    second = asyncio.run(call("write_canvas", shot_id=sid, source=SOURCE))
    assert "text_over_graphics" in second["error"] and "x=440" in second["error"]
    assert "call review_preview" not in second["error"]


def test_repair_trial_reuses_its_own_artifacts_without_reusing_approval_or_erasing_the_budget(
    tmp_path,
):
    session, ed, ids = failed_board(tmp_path)
    _, reviewer, _ = film_ready(tmp_path / "reviewer")
    reviewer.model_name = session.reviewer_model
    first = asyncio.run(
        prototype.run(
            session.folder,
            ed.folder,
            shot_ids=[ids[0]],
            raw=FakeAgent(delay=0.001),
            review_raw=reviewer,
            capture_fn=make_preview,
            calibrate_fn=no_calibration,
        )
    )
    child = VisualSession(first["folder"], ed.folder)
    child.state["budget"] = {"steps": 9, "tool_calls": 8, "tokens": 100, "credits": 20}
    child.state["handoff"] = {ids[0]: {"stop_reason": "technical_failures"}}
    child.state["repair_baseline"] = {
        ids[0]: {"identity": "baseline-from-an-older-cycle", "technical_pass": False}
    }
    child.persist()
    before = deepcopy(child.state)
    # The parent has already migrated the unchanged board/review to the current
    # implementation. The saved failure still carries the old review key.
    stale = deepcopy(before)
    stale["storyboard_review"]["key"] = "previous-implementation-review-key"
    __import__("pathlib").Path(child.path).write_text(json.dumps(stale))
    second = asyncio.run(
        prototype.run(
            session.folder,
            ed.folder,
            shot_ids=[ids[0]],
            repair_from=child.folder,
            raw=FakeAgent(delay=0.001),
            review_raw=reviewer,
            capture_fn=make_preview,
            calibrate_fn=no_calibration,
        )
    )
    assert second["folder"] != first["folder"]
    saved = json.loads(
        (
            __import__("pathlib").Path(second["folder"]) / "visual-session.json"
        ).read_text()
    )
    assert saved["budget"]["steps"] >= 9 and saved["prototype_scope"][
        "repair_from"
    ] == str(child.folder)
    assert saved["prototype_scope"]["repair_reason"]
    assert saved["repair_cycles"][ids[0]]["n"] == 1
    assert len(saved["versions"][ids[0]]) >= len(before["versions"][ids[0]])
    assert json.loads(child.path.read_text()) == stale
    assert saved["accepted_style_key"] is None and not saved.get("film_review_ledger")
    assert (
        saved["repair_baseline"][ids[0]]["identity"] != "baseline-from-an-older-cycle"
    )
    assert (
        saved["repair_baseline_history"][-1]["measurements"][ids[0]]["identity"]
        == "baseline-from-an-older-cycle"
    )


def test_replanned_trial_renders_the_original_source_under_current_checks(
    tmp_path, monkeypatch
):
    from test_director_film import SOURCE

    parent, editorial, ids = failed_board(tmp_path)
    sid = ids[0]
    previous = tmp_path / "previous"
    previous.mkdir()
    old_state = deepcopy(parent.state)
    old_state["storyboard"]["theme_reason"] = "Previously reviewed design"
    old_state["shot_reviews"] = {sid: {"pass": True, "identity": "old"}}
    old_director = deepcopy(parent.director.state)
    old_director["components"] = {sid: {"source": SOURCE, "identity": "old"}}
    old_director["previews"] = {sid: {"technical_pass": True, "identity": "old"}}
    (previous / "visual-session.json").write_text(json.dumps(old_state))
    (previous / "director-session.json").write_text(json.dumps(old_director))

    with pytest.raises(VideoError, match="unchanged storyboard"):
        asyncio.run(
            prototype.run(
                parent.folder, editorial.folder, shot_ids=[sid], repair_from=previous
            )
        )

    async def confirm_trial(folder, editorial_folder, **kwargs):
        session = VisualSession(folder, editorial_folder)
        assert session.state["storyboard"] == parent.state["storyboard"]
        assert session.director.state["components"][sid]["source"] == SOURCE
        preview = session.current_preview(sid)
        assert preview["identity"] != "old"
        assert session.state["repair_baseline"][sid]["identity"] == preview["identity"]
        assert not session.state["shot_reviews"]
        return {"status": "prototype_needs_work"}

    monkeypatch.setattr(parallel, "run_film", confirm_trial)
    result = asyncio.run(
        prototype.run(
            parent.folder,
            editorial.folder,
            shot_ids=[sid],
            repair_from=previous,
            allow_replanned_board=True,
            capture_fn=make_preview,
        )
    )
    assert result["production_approved"] is False
    assert json.loads((previous / "director-session.json").read_text()) == old_director
