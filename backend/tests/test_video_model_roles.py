"""Removing the retired side model must not silently create replacement votes."""

import asyncio
import json
import pytest

from services.explainer_video.lab.director.robust import models
from services.explainer_video.lab.director.reviews import shot_review


def test_video_default_does_not_construct_another_review_model(monkeypatch):
    from services import llm_factory
    from services.explainer_video.lab.director.stages import visual

    for key in (
        "EXPLAINER_AGENT_MODEL",
        "EXPLAINER_SHOT_MODEL",
        "EXPLAINER_VISION_MODEL",
        "EXPLAINER_VISION_FALLBACK",
        "EXPLAINER_SECOND_JUDGE",
    ):
        monkeypatch.delenv(key, raising=False)
    calls = []

    def fake_client(*args, model, **kwargs):
        calls.append(model)
        return object()

    monkeypatch.setattr(llm_factory, "create_openai_llm", fake_client)
    models._agent_llm()
    models._agent_llm(models.shot_model())
    visual.get_vision_llm()
    assert models.second_llm() is None
    assert calls == ["deepseek-v4-flash"] * 3


@pytest.mark.parametrize(
    "name", ["claude-haiku-5-5", "anthropic/claude-haiku-5-5", "CLAUDE-HAIKU-5-5"]
)
def test_legacy_haiku_second_judge_never_constructs_a_client(monkeypatch, name):
    monkeypatch.setenv("EXPLAINER_SECOND_JUDGE", name)
    monkeypatch.setattr(
        models,
        "_agent_llm",
        lambda *_: pytest.fail("retired model client was constructed"),
    )
    assert models.second_model() is None and models.second_llm() is None


def test_no_secondary_is_inferred_from_the_eyes_role(monkeypatch):
    monkeypatch.delenv("EXPLAINER_SECOND_JUDGE", raising=False)
    monkeypatch.setenv("EXPLAINER_SHOT_EYES", "gpt-6-luna")
    assert models.second_model() is None and models.eyes_model() == "gpt-6-luna"


def test_legacy_haiku_eyes_are_not_called_and_explicit_other_roles_still_work(
    monkeypatch,
):
    monkeypatch.setenv("EXPLAINER_SHOT_EYES", "claude-haiku-5-5")
    monkeypatch.setattr(
        models,
        "_agent_llm",
        lambda *_: pytest.fail("retired side model was constructed"),
    )
    assert models.eyes_llm() is None
    monkeypatch.setenv("EXPLAINER_SECOND_JUDGE", "gpt-6-luna")
    assert models.second_model() == "gpt-6-luna"
    monkeypatch.setenv("EXPLAINER_AGENT_MODEL", "deepseek-v4-pro-202606")
    monkeypatch.delenv("EXPLAINER_SHOT_MODEL", raising=False)
    assert (
        models.agent_model() == "deepseek-v4-pro-202606"
        and models.shot_model() == "deepseek-v4-flash"
    )


def test_one_primary_vote_is_the_default_without_a_second_model(monkeypatch):
    monkeypatch.delenv("EXPLAINER_REVIEW_JURY", raising=False)
    monkeypatch.setenv("EXPLAINER_SECOND_JUDGE", "claude-haiku-5-5")
    assert shot_review.jury_size() == 1
    monkeypatch.setenv("EXPLAINER_REVIEW_JURY", "2")
    assert shot_review.jury_size() == 2


def test_primary_science_failure_still_blocks_with_no_secondary_model(
    tmp_path, monkeypatch
):
    from agent_core.llm.base import LLMResponse
    from services.explainer_video.lab.director.stages.visual import (
        VisualSession,
        registry,
    )
    from test_visual_agent import (
        editorial_ready,
        selected,
        make_preview,
        no_calibration,
        shot_verdict,
        prompt_text,
    )
    from test_director_film import SOURCE

    monkeypatch.delenv("EXPLAINER_REVIEW_JURY", raising=False)
    monkeypatch.setenv("EXPLAINER_SECOND_JUDGE", "claude-haiku-5-5")
    monkeypatch.setattr(
        models,
        "_agent_llm",
        lambda *_: pytest.fail("retired model client was constructed"),
    )
    ed = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", ed.folder)
    selected(session)

    class Primary:
        model_name = session.reviewer_model
        calls = 0

        async def async_think(self, messages, **kwargs):
            self.calls += 1
            return LLMResponse(
                content=json.dumps(
                    shot_verdict(
                        prompt_text(messages),
                        blocker="The displayed mechanism violates the current contract.",
                    )
                )
            )

    primary = Primary()
    tools = registry(
        session,
        primary,
        capture_fn=make_preview,
        calibrate_fn=no_calibration,
        second_llm=models.second_llm(),
    )

    async def check():
        tools.get("write_canvas").fn(shot_id="beat-0", source=SOURCE)
        await tools.get("render_preview").fn(shot_id="beat-0")
        return await tools.get("review_preview").fn(shot_id="beat-0")

    verdict = asyncio.run(check())
    assert primary.calls == 1 and verdict["pass"] is False and verdict["blockers"]


@pytest.mark.parametrize("primary_status", [200, 572])
def test_streaming_visual_review_tries_the_fallback_before_replaying_primary(
    tmp_path, monkeypatch, primary_status
):
    from agent_core.llm.base import LLMResponse, StreamFinishEvent
    from agent_core.runtime.run_context import new_context
    from services.explainer_video.lab.director.robust import transient
    from services.explainer_video.lab.director.stages import visual
    from test_visual_agent import editorial_ready

    requests = []

    class Reviewer:
        def __init__(self, model_name, status):
            self.model_name = model_name
            self.status = status

        async def stream_think(self, messages, **kwargs):
            requests.append(self.model_name)
            if self.status == 572:
                reply = LLMResponse(
                    content="Error code: 572",
                    finish_reason="error",
                    metadata={"http_status": 572, "error": True},
                )
            else:
                reply = LLMResponse(
                    content="actual image observations", finish_reason="stop"
                )
            yield StreamFinishEvent(reply)

    async def unexpected_retry(*args):
        pytest.fail("retrying primary before trying the alternate reviewer")

    monkeypatch.setenv("EXPLAINER_LLM_STREAM", "true")
    monkeypatch.setattr(transient, "wait", unexpected_retry)
    editorial = editorial_ready(tmp_path / "editorial")
    session = visual.VisualSession(
        tmp_path / "visual", editorial.folder, reviewer_model="primary"
    )
    client = visual.VisionWithFallback(
        Reviewer("primary", primary_status), Reviewer("fallback", 200)
    )
    llm = visual.VisualLLM(client, session, new_context(scope="visual-review"))
    reply = asyncio.run(
        llm.async_think([{"role": "user", "content": "Check actual frames"}])
    )

    assert reply.content == "actual image observations"
    assert requests == (
        ["primary", "fallback"] if primary_status == 572 else ["primary"]
    )
    assert session.state["model_calls"] == 1


def test_visual_review_deadline_stops_an_inflight_provider_call(tmp_path):
    from agent_core.runtime.budget import Budget, BudgetExceeded
    from agent_core.runtime.run_context import new_context
    from services.explainer_video.lab.director.stages import visual
    from test_visual_agent import editorial_ready

    class StalledReviewer:
        model_name = "stalled"
        cancelled = False

        async def async_think(self, messages, **kwargs):
            try:
                await asyncio.sleep(5)
            finally:
                self.cancelled = True

    editorial = editorial_ready(tmp_path / "editorial")
    reviewer = StalledReviewer()
    session = visual.VisualSession(
        tmp_path / "visual", editorial.folder, reviewer_model=reviewer.model_name
    )
    llm = visual.VisualLLM(
        reviewer,
        session,
        new_context(
            scope="visual-review",
            budget=Budget.with_timeout(0.2),
        ),
    )

    with pytest.raises(BudgetExceeded) as failure:
        asyncio.run(
            llm.async_think([{"role": "user", "content": "Check current frames"}])
        )
    assert failure.value.limit_name == "deadline"
    assert reviewer.cancelled
    assert session.state["model_calls"] == 0
