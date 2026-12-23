"""Budget exhaustion must not discard an already independently reviewed contract."""

import asyncio
import json
import pytest
from services.explainer_video.lab.director.stages import editorial
from test_editorial_agent import seed, story, verdict


class NoMoreModelCalls:
    model_name = "unit-no-call"

    async def async_think(self, *args, **kwargs):
        raise AssertionError(
            "deterministic submission must not need another model call"
        )


def prepared(folder):
    session = editorial.EditorialSession(folder, "A question")
    seed(session)
    session.set_story(story())
    return session


def test_resume_rechecks_saved_unapproved_draft_after_rule_change(
    tmp_path, monkeypatch
):
    session = editorial.EditorialSession(tmp_path, "A question")
    seed(session)
    (tmp_path / "editorial-draft.json").write_text(json.dumps(story()))
    session.state.update(status="needs_agent_work", identity="old-rule-identity")
    session.persist()

    async def loop(**kwargs):
        current = kwargs["tools"].get("submit_story").session
        assert current.state["story_key"]
        assert current.state["status"] == "draft"
        assert current.state["facts"] == session.state["facts"]
        assert not current.state["reviews"]
        if False:
            yield None

    monkeypatch.setattr(editorial, "tool_calling_loop", loop)
    result = asyncio.run(editorial.run(tmp_path, "A question", raw=NoMoreModelCalls()))
    assert result["status"] != "story_ready_for_visual_development"


@pytest.mark.parametrize("research_ok", [True, False])
def test_resume_migrates_legacy_teaching_model_stall_without_story(
    tmp_path, monkeypatch, research_ok
):
    session = editorial.EditorialSession(tmp_path, "A question")
    seed(session)
    brief = {"core_question": "What changes?"}
    session.state.update(
        identity="old-rule-identity",
        status="needs_agent_work",
        brief=brief,
        brief_reviews=[{"brief_key": editorial.digest(brief), "pass": True}],
        budget={"steps": 23, "tool_calls": 41},
        last_final={
            "reason": "stuck",
            "detail": "stopped: set_teaching_model failed 6 times",
        },
        tool_failure_streak={
            "record_fact": {"n": 2, "sig": "revision"},
            "set_teaching_model": {
                "n": 5,
                "sig": "set_teaching_model|model relation needs a visible interval inside the shot",
            },
        },
    )
    session.persist()
    monkeypatch.setattr(editorial, "research_gate", lambda _: {"ok": research_ok})
    if not research_ok:
        with pytest.raises(editorial.VideoError, match="editorial inputs changed"):
            editorial.EditorialSession(tmp_path, "A question")
        assert json.loads(session.path.read_text()) == session.state
        return
    resumed = editorial.EditorialSession(tmp_path, "A question")
    assert resumed.state["identity"] == editorial.editorial_identity()
    assert resumed.state["tool_failure_streak"] == {
        "record_fact": {"n": 2, "sig": "revision"}
    }
    assert resumed.state["facts"] == session.state["facts"]
    assert resumed.state["budget"] == session.state["budget"]
    assert resumed.brief_approved() and resumed.state["story"] is None
    assert not (tmp_path / "editorial-draft.json").exists()


def test_repeated_tool_refusal_keeps_original_reason_in_checkpoint(tmp_path):
    session = editorial.EditorialSession(tmp_path, "A question")
    calls = []
    problem = (
        "calculation compound check year-1: actual 11 is not greater than expected 11"
    )

    def reject(model):
        calls.append(model)
        raise editorial.VideoError(problem)

    tool = editorial.EditorialTool(
        "set_teaching_model", "Compute model", {"model": {}}, ["model"], reject, session
    )

    async def run():
        return [
            json.loads(text)
            async for text in tool.async_stream_run(model={"same": True})
        ][0]

    for _ in range(4):
        asyncio.run(run())
    refusal = asyncio.run(run())
    assert len(calls) == 4 and "不再执行" in refusal["error"]
    assert problem in refusal["error"]
    row = json.loads(session.path.read_text())["tool_failure_streak"][
        "set_teaching_model"
    ]
    assert row["error"] == problem and row["n"] == 4


def test_reviewed_contract_finishes_at_entry_without_a_model_call(tmp_path):
    session = prepared(tmp_path)
    for role in ("science", "story"):
        session.save_review(role, verdict())
    result = asyncio.run(editorial.run(tmp_path, "A question", raw=NoMoreModelCalls()))
    status = result if isinstance(result, str) else result["status"]
    assert status == "story_ready_for_visual_development"


def test_last_review_at_the_budget_boundary_finishes_without_an_extra_tool_step(
    tmp_path, monkeypatch
):
    prepared(tmp_path)

    async def loop(**kwargs):
        session = kwargs["tools"].get("submit_story").session
        for role in ("science", "story"):
            session.save_review(role, verdict())
        kwargs["ctx"].budget.steps = 1
        if False:
            yield None

    monkeypatch.setattr(editorial, "tool_calling_loop", loop)
    result = asyncio.run(
        editorial.run(tmp_path, "A question", raw=NoMoreModelCalls(), max_steps=1)
    )
    assert (
        result["status"] == "story_ready_for_visual_development"
        and result["budget"]["steps"] == 1
    )


def test_completion_never_approves_an_unreviewed_latest_draft(tmp_path, monkeypatch):
    prepared(tmp_path)

    async def loop(**kwargs):
        session = kwargs["tools"].get("submit_story").session
        for role in ("science", "story"):
            session.save_review(role, verdict())
        draft = story()
        draft["logline"] = "An unreviewed new claim"
        (session.folder / "editorial-draft.json").write_text(json.dumps(draft))
        if False:
            yield None

    monkeypatch.setattr(editorial, "tool_calling_loop", loop)
    result = asyncio.run(
        editorial.run(tmp_path, "A question", raw=NoMoreModelCalls(), max_steps=1)
    )
    assert result["status"] == "needs_agent_work"


def test_one_editor_alone_cannot_complete_the_contract(tmp_path):
    session = prepared(tmp_path)
    session.save_review("science", verdict())
    assert not editorial.complete_reviewed_contract(session)
    assert session.state["status"] != "story_ready_for_visual_development"


@pytest.mark.parametrize("kind", ["cancelled", "error"])
def test_cancelled_or_error_run_does_not_gain_automatic_acceptance(
    tmp_path, monkeypatch, kind
):
    from agent_core.agent.events import AgentFinalEvent, AgentFinishReason

    prepared(tmp_path)

    async def loop(**kwargs):
        session = kwargs["tools"].get("submit_story").session
        for role in ("science", "story"):
            session.save_review(role, verdict())
        yield AgentFinalEvent(
            content="", finish_reason=AgentFinishReason(kind), detail="stop test"
        )

    monkeypatch.setattr(editorial, "tool_calling_loop", loop)
    result = asyncio.run(
        editorial.run(tmp_path, "A question", raw=NoMoreModelCalls(), max_steps=1)
    )
    assert result["status"] == "needs_agent_work"
