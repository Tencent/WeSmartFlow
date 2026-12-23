"""Representative shots get separate native workers without dispatching the full film."""

import asyncio
import json

import pytest

from services.explainer_video.lab.director.stages import parallel
from services.explainer_video.lab.director.stages.visual import VisualSession
from test_visual_agent import (
    art,
    editorial_ready,
    make_preview,
    no_calibration,
    film_ready,
)
from test_parallel_film import FakeAgent
from test_director_film import SOURCE


def test_canvas_parallelism_does_not_starve_the_last_pilot_or_dispatch_non_pilots(
    tmp_path,
):
    ed = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", ed.folder)
    session.select(
        [
            {"shot_id": sid, "reason": "Different observable relationships"}
            for sid in ("beat-0", "beat-2", "beat-4")
        ]
    )
    session.state.update(
        status="style_ready_for_full_production",
        pilot_parallel=True,
        style_gate="pending",
    )
    session.persist()
    author = FakeAgent(delay=0.01)
    _, reviewer, _ = film_ready(tmp_path / "reviewer-fixture")
    reviewer.model_name = session.reviewer_model
    previous_style_calls = sum(
        "独立跨镜一致性审核" in text for text in reviewer.prompts
    )
    result = asyncio.run(
        parallel.canvas(
            session.folder,
            ed.folder,
            raw=author,
            review_raw=reviewer,
            capture_fn=make_preview,
            calibrate_fn=no_calibration,
            concurrency=3,
            export_fn=lambda folder: (_ for _ in ()).throw(
                AssertionError("canvas must not export a full film")
            ),
        )
    )
    assert result["status"] == "canvas_ready"
    assert sorted(set(author.shots)) == ["beat-0", "beat-2", "beat-4"]
    assert author.peak == 3
    state = json.loads((session.folder / "visual-session.json").read_text())
    assert (
        sum("独立跨镜一致性审核" in text for text in reviewer.prompts)
        - previous_style_calls
        == 1
    )
    assert state["accepted_style_key"] and state["style_gate"] == "passed"
    assert state.get("phase") != "film"
    assert not (session.folder / "candidate/film.mp4").exists()
    # The canvas-specific coordinator owns the one final style gate; the film
    # pool's early pilot gate must not also enqueue repairs.
    assert not any(
        json.loads(line).get("kind") == "style_gate_error"
        for line in (session.folder / "visual-events.jsonl").read_text().splitlines()
    )


@pytest.mark.parametrize("version_cap", [1, 15])
def test_coordinator_reviews_advisory_layout_before_the_author_can_rewrite(
    tmp_path, monkeypatch, version_cap
):
    from agent_core.llm.base import LLMResponse, StreamFinishEvent, ToolCallRequest
    from services.explainer_video.lab.director.stages.tools import convergence
    from test_visual_agent import prompt_text, shot_verdict

    session, reviewer, _ = film_ready(tmp_path)
    monkeypatch.setattr(convergence, "VERSION_CAP", version_cap)
    reviewer.model_name = session.reviewer_model
    session.state.update(
        status="style_ready_for_full_production",
        pilot_parallel=True,
        style_gate="pending",
        selected={"beat-2": "pilot"},
    )
    session.persist()
    review = reviewer.async_think

    async def review_waiver(messages, **kwargs):
        text = prompt_text(messages)
        if "stage_sparse" in text:
            answer = shot_verdict(text)
            answer["accepted_issues"] = [
                {"kind": "stage_sparse", "why": "Deliberate empty space."}
            ]
            return LLMResponse(content=json.dumps(answer))
        return await review(messages, **kwargs)

    reviewer.async_think = review_waiver

    def capture(folder, shot, source):
        return make_preview(folder, shot, source) | {
            "technical_pass": False,
            "layout_issues": [
                {"kind": "stage_sparse", "evidence": "Empty space to the right."}
            ],
        }

    class Author:
        model_name = "fixture-author"
        calls = 0

        async def stream_think(self, messages, **kwargs):
            self.calls += 1
            if self.calls == 1:
                tools = [
                    ToolCallRequest(
                        "write", "write_canvas", {"source": SOURCE.replace("50", "81")}
                    )
                ]
            elif self.calls == 2 and version_cap > 1:
                tools = [ToolCallRequest("render", "render_preview", {})]
            else:
                if version_cap > 1:
                    assert "协调器已对本镜当前预演送审" in json.dumps(
                        messages, ensure_ascii=False
                    )
                yield StreamFinishEvent(
                    LLMResponse(content="Done.", finish_reason="stop")
                )
                return
            yield StreamFinishEvent(
                LLMResponse(content="", tool_calls=tools, finish_reason="tool_calls")
            )

    outcome = asyncio.run(
        parallel.canvas(
            session.folder,
            tmp_path / "editorial",
            raw=Author(),
            review_raw=reviewer,
            capture_fn=capture,
            calibrate_fn=no_calibration,
        )
    )
    assert outcome["status"] == "canvas_ready"


def test_cross_shot_findings_reopen_a_passing_pilot_for_a_new_review(tmp_path):
    from agent_core.llm.base import LLMResponse

    session, reviewer, _ = film_ready(tmp_path)
    reviewer.model_name = session.reviewer_model
    session.state.update(pilot_parallel=True, style_gate="pending", style_reviews={})
    session.persist()
    style_reviews = []
    review = reviewer.async_think

    async def review_style_once(messages, **kwargs):
        if "独立跨镜一致性审核" not in json.dumps(messages, ensure_ascii=False):
            return await review(messages, **kwargs)
        style_reviews.append(messages)
        issues = (
            []
            if len(style_reviews) > 1
            else [
                {
                    "shot_id": "beat-1",
                    "severity": "blocker",
                    "rule": "consistency",
                    "evidence": "Match the same object style.",
                }
            ]
        )
        return LLMResponse(content=json.dumps(art(issues=issues)))

    class StyleAuthor(FakeAgent):
        async def stream_think(self, messages, **kwargs):
            assert "跨镜风格审查指出" in json.dumps(messages, ensure_ascii=False)
            async for event in super().stream_think(messages, **kwargs):
                yield event

    reviewer.async_think = review_style_once
    author = StyleAuthor(delay=0)
    result = asyncio.run(
        parallel.canvas(
            session.folder,
            tmp_path / "editorial",
            raw=author,
            review_raw=reviewer,
            capture_fn=make_preview,
            calibrate_fn=no_calibration,
        )
    )
    assert result["status"] == "canvas_ready"
    assert len(style_reviews) == 2
    assert author.shots == ["beat-1"] * 3


def test_production_canvas_entry_routes_to_the_scoped_pool_after_planning(
    tmp_path, monkeypatch
):
    from services.explainer_video.lab.director.stages import visual

    _, reviewer, _ = film_ready(tmp_path / "reviewer-fixture")
    ed = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", ed.folder)
    reviewer.model_name = session.reviewer_model
    session.select(
        [
            {"shot_id": sid, "reason": "Observable relationship"}
            for sid in ("beat-0", "beat-1")
        ]
    )
    session.state.update(
        pilot_parallel=True,
        status="style_ready_for_full_production",
        style_gate="pending",
    )
    session.persist()
    calls = []

    async def pool(folder, editorial, **kwargs):
        calls.append(kwargs)
        return {"status": "canvas_ready"}

    monkeypatch.setattr(parallel, "run_film", pool)
    from services.explainer_video.lab.director.robust import models

    monkeypatch.setattr(
        models,
        "agent_llm",
        lambda: (_ for _ in ()).throw(
            AssertionError("planning must not start in this fixture")
        ),
    )
    result = asyncio.run(
        visual.run(session.folder, ed.folder, review_raw=reviewer, until="canvas")
    )
    assert result["status"] == "canvas_ready" and len(calls) == 1
    assert calls[0]["representatives_only"] and calls[0]["review_raw"] is reviewer
