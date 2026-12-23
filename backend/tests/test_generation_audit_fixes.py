"""Real sample gaps: learner prerequisites and a technical-only handoff need
their actual evidence preserved; changing the budget cannot fix instruction.
"""

import asyncio
from types import SimpleNamespace

import pytest

from services.explainer_video.lab.director.stages import understanding
from services.explainer_video.lab.director.stages.tools.convergence import (
    mark_churn_handoff,
)


def test_learner_receives_declared_prior_knowledge_without_hidden_intent():
    brief = {
        "audience": "students",
        "must_cover": [{"id": "core", "point": "shear keeps area"}],
    }
    story = {
        "narrative_design": {
            "audience_prior": "已知平行四边形面积=底×垂直高",
            "ending_answer": "HIDDEN_EXPECTED_ANSWER",
        },
        "shots": [{"id": "s1", "captions": [{"zh": "底高不变"}]}],
    }
    messages = understanding.learner_prompt(story, brief)
    assert "已知平行四边形面积=底×垂直高" in messages[0]["content"]
    assert "HIDDEN_EXPECTED_ANSWER" not in str(messages)
    assert "不能据此认定片中已经教会" in messages[0]["content"]


def test_technical_handoff_preserves_current_measured_findings():
    session = SimpleNamespace(
        state={
            "versions": {
                "s3": [{"n": 3, "identity": "current", "technical_pass": False}]
            },
            "shot_reviews": {},
            "handoff": {},
        },
        director=SimpleNamespace(
            state={
                "previews": {
                    "s3": {
                        "identity": "current",
                        "technical_pass": False,
                        "layout_issues": [
                            {
                                "kind": "text_low_contrast",
                                "evidence": "12s 的数字6对比度2.06:1",
                            },
                            {"kind": "hollow", "evidence": "主体内部密度0.031"},
                        ],
                    }
                }
            }
        ),
        persist=lambda: None,
        log=lambda *a, **k: None,
    )
    assert mark_churn_handoff(session, "s3", "same_review_rule")
    row = session.state["handoff"]["s3"]
    assert row["blockers"] and any("2.06" in b["evidence"] for b in row["blockers"])
    assert row["suggestion"] and any("2.06" in x for x in row["suggestion"])


def test_old_content_review_does_not_replace_current_render_failure():
    session = SimpleNamespace(
        state={
            "versions": {
                "s1": [{"n": 4, "identity": "current", "technical_pass": False}]
            },
            "shot_reviews": {
                "s1": {
                    "identity": "old",
                    "blockers": [{"rule": "science", "evidence": "旧稿错误"}],
                }
            },
            "last_render_error": {"s1": "unsupported syntax WhileStatement"},
            "handoff": {},
        },
        persist=lambda: None,
        log=lambda *a, **k: None,
    )
    mark_churn_handoff(session, "s1", "technical_failures")
    blockers = session.state["handoff"]["s1"]["blockers"]
    assert any("WhileStatement" in b["evidence"] for b in blockers)
    assert not any("旧稿错误" in b["evidence"] for b in blockers)


def test_handoff_does_not_promote_waived_preview_notes_into_blockers():
    session = SimpleNamespace(
        state={
            "versions": {
                "s1": [
                    {
                        "n": 2,
                        "identity": "current",
                        "technical_pass": True,
                        "kinds": ["stage_sparse"],
                    }
                ]
            },
            "shot_reviews": {},
            "handoff": {},
        },
        director=SimpleNamespace(
            state={
                "previews": {
                    "s1": {
                        "identity": "current",
                        "technical_pass": True,
                        "layout_issues": [
                            {"kind": "stage_sparse", "evidence": "waived proxy note"}
                        ],
                    }
                }
            }
        ),
        persist=lambda: None,
    )
    mark_churn_handoff(session, "s1", "budget")
    assert session.state["handoff"]["s1"]["blockers"] == []


def test_an_old_pass_cannot_disable_the_iteration_limit_after_source_changes():
    from services.explainer_video.lab.director.stages.tools.convergence import (
        checkpoint_shot,
    )

    state = {
        "versions": {"s1": [{"n": i + 1, "identity": f"v{i + 1}"} for i in range(15)]},
        "shot_reviews": {"s1": {"identity": "v1", "pass": True}},
        "handoff": {},
    }
    session = SimpleNamespace(state=state, persist=lambda: None)
    assert checkpoint_shot(session, "s1") == "version_cap"
    assert session.state["handoff"]["s1"]["identity"] == "v15"


def test_a_pass_on_the_current_version_does_not_reopen_historical_failures():
    from services.explainer_video.lab.director.stages.tools.convergence import (
        checkpoint_shot,
    )

    session = SimpleNamespace(
        state={
            "versions": {
                "s1": [{"n": i + 1, "identity": f"v{i + 1}"} for i in range(15)]
            },
            "shot_reviews": {"s1": {"identity": "v15", "pass": True}},
            "handoff": {},
        },
        persist=lambda: None,
    )
    assert checkpoint_shot(session, "s1") is None
    assert not session.state["handoff"]


def test_parallel_tool_environment_failure_stops_next_call_without_blame():
    from services.explainer_video.lab.director.stages.tools.convergence import (
        observe_tool_failure,
        checkpoint_shot,
    )
    from agent_core.runtime.budget import CancelledByCaller

    session = SimpleNamespace(
        state={"versions": {}, "handoff": {}}, persist=lambda: None
    )
    observe_tool_failure(
        session,
        "s2",
        "render_preview",
        "_BrokerProtocolError: execution attempt 不存在或已关闭",
    )
    assert session.state.get("environment_failure")
    assert session.state["handoff"] == {}
    with pytest.raises(CancelledByCaller, match="环境"):
        checkpoint_shot(session, "s1")  # same broken environment affects every worker


def test_visual_adapter_never_asks_another_model_to_fix_a_dead_environment(tmp_path):
    from services.explainer_video.lab.director.stages.visual import VisualLLM
    from agent_core.runtime import new_context
    from agent_core.runtime.budget import CancelledByCaller

    class Raw:
        model_name = "fixture"
        calls = 0

        async def stream_think(self, *a, **k):
            self.calls += 1
            if False:
                yield None

    raw = Raw()
    session = SimpleNamespace(
        state={"environment_failure": {"detail": "execution attempt 已关闭"}},
        failed_response=None,
        folder=tmp_path,
        persist=lambda: None,
    )
    llm = VisualLLM(raw, session, new_context(scope="environment-test"))

    async def run():
        return [
            event
            async for event in llm.stream_think(
                [{"role": "user", "content": "continue"}]
            )
        ]

    with pytest.raises(CancelledByCaller):
        asyncio.run(run())
    assert raw.calls == 0


def test_parallel_coordinator_reports_environment_interrupted_and_does_not_redispatch(
    tmp_path,
):
    import json
    from test_visual_agent import film_ready, no_calibration
    from test_parallel_film import FakeAgent
    from services.explainer_video.lab.director.stages import parallel

    session, reviewer, _ = film_ready(tmp_path)
    reviewer.model_name = session.reviewer_model
    captures = []

    def closed_environment(folder, shot, source):
        captures.append(shot["id"])
        raise RuntimeError("_BrokerProtocolError: execution attempt 不存在或已关闭")

    result = asyncio.run(
        parallel.run_film(
            tmp_path / "visual",
            tmp_path / "editorial",
            raw=FakeAgent(),
            review_raw=reviewer,
            capture_fn=closed_environment,
            calibrate_fn=no_calibration,
            concurrency=2,
            export_fn=lambda folder: {"video": "must-not-export.mp4"},
        )
    )
    assert result["status"] == "environment_interrupted"
    assert 1 <= len(captures) <= 2  # only calls already in flight can finish
    state = json.loads((tmp_path / "visual/visual-session.json").read_text())
    assert state["environment_failure"] and state["status"] == "environment_interrupted"
    assert not state.get("handoff")
