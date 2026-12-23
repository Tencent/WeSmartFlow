"""All entry points share stage decisions; media and quality are separate axes."""

import asyncio
import json
from pathlib import Path
import pytest

from services.explainer_video.lab.director import workflow


@pytest.mark.parametrize(
    "status,stop,next_stage",
    [
        ("research_ready", "research", "stop"),
        ("research_ready", "cut", "contract"),
        ("story_ready_for_visual_development", "contract", "stop"),
        ("story_ready_for_visual_development", "cut", "board"),
        ("board_ready", "board", "stop"),
        ("style_ready_for_full_production", "cut", "canvas"),
        ("canvas_ready", "canvas", "stop"),
        ("canvas_ready", "cut", "film"),
        ("film_ready_for_human_review", "cut", "stop"),
        ("prototype_needs_work", "cut", "stop"),
        ("provider_unavailable", "cut", "stop"),
    ],
)
def test_one_transition_policy(status, stop, next_stage):
    assert workflow.transition(status, stop)["next"] == next_stage


def test_development_and_business_call_the_same_workflow_without_publishing_trials(
    tmp_path, monkeypatch
):
    from services.explainer_video.lab.director import develop
    from services.daily_courses import agent_videos

    calls = []

    async def run(folder, topic, **kwargs):
        calls.append((Path(folder), topic, kwargs))
        return {
            "status": "prototype_needs_work",
            "stage": "canvas",
            "media": {"film_generated": False},
            "quality": {"verdict": "failed"},
            "prototype": {"status": "prototype_needs_work"},
        }

    monkeypatch.setattr(workflow, "run", run)
    monkeypatch.setattr(develop, "record", lambda _: None)
    monkeypatch.setattr(
        agent_videos, "publish", lambda *_: pytest.fail("trial cannot publish")
    )
    a = asyncio.run(develop.run(tmp_path / "dev", "Topic"))
    with pytest.raises(Exception, match="prototype_needs_work"):
        asyncio.run(
            agent_videos.produce(
                tmp_path / "business", "video", "Topic", lambda *_: None
            )
        )
    assert len(calls) == 2 and a["status"] == "prototype_needs_work"
    assert not a["film_generated"]


def test_shared_runner_executes_canvas_before_film_and_honors_stop(tmp_path):
    order = []

    async def contract(**kwargs):
        order.append("contract")
        return {"status": "story_ready_for_visual_development"}

    async def board(**kwargs):
        order.append("board")
        return {"status": "style_ready_for_full_production"}

    async def canvas(**kwargs):
        order.append("canvas")
        return {"status": "canvas_ready"}

    async def film(**kwargs):
        order.append("film")
        return {"status": "film_ready_for_human_review", "video": "candidate.mp4"}

    runners = {"contract": contract, "board": board, "canvas": canvas, "film": film}
    value = asyncio.run(
        workflow.run(tmp_path / "first", "Topic", runners=runners, until="canvas")
    )
    assert (
        order == ["contract", "board", "canvas"] and value["status"] == "canvas_ready"
    )
    assert value["media"]["film_generated"] is False
    order.clear()
    value = asyncio.run(
        workflow.run(tmp_path / "second", "Topic", runners=runners, until="cut")
    )
    assert order == ["contract", "board", "canvas", "film"]
    assert value["status"] == "film_ready_for_human_review"
    assert value["quality"]["verdict"] == "unknown"  # file is not a quality verdict


def test_a_stopped_plan_is_not_approved_and_trials_do_not_loop_forever(tmp_path):
    calls = []

    async def contract(**kwargs):
        return {"status": "story_ready_for_visual_development"}

    async def board(**kwargs):
        calls.append("board")
        return {"status": "needs_human_visual_judgement"}

    async def trial(**kwargs):
        calls.append("prototype")
        return {"status": "prototype_needs_work"}

    async def film(**kwargs):
        pytest.fail("unapproved plan reached film")

    result = asyncio.run(
        workflow.run(
            tmp_path,
            "Topic",
            runners={
                "contract": contract,
                "board": board,
                "prototype": trial,
                "film": film,
            },
        )
    )
    assert calls == ["board", "prototype"]
    assert (
        result["status"] == "prototype_needs_work"
        and not result["media"]["film_generated"]
    )


def test_global_allowance_is_not_refreshed_by_crossing_a_stage_boundary(tmp_path):
    order = []

    async def contract(**kwargs):
        return {
            "status": "story_ready_for_visual_development",
            "budget": {"steps": 3, "credits": 90},
        }

    async def board(**kwargs):
        order.append("board")
        return {
            "status": "style_ready_for_full_production",
            "budget": {"steps": 2, "credits": 20},
        }

    async def canvas(**kwargs):
        pytest.fail("global allowance refreshed at canvas")

    result = asyncio.run(
        workflow.run(
            tmp_path,
            "Topic",
            runners={"contract": contract, "board": board, "canvas": canvas},
            limits={"total": {"max_steps": 5, "max_credits": 100}},
        )
    )
    assert order == ["board"] and result["status"] == "needs_agent_work"
    assert result["execution"]["new_usage"]["credits"] == 110
    assert not result["film_generated"]


def test_resume_in_film_does_not_return_to_planning_and_completion_does_not_imply_quality(
    tmp_path,
):
    visual = tmp_path / "visual"
    visual.mkdir()
    (visual / "visual-session.json").write_text(
        json.dumps({"phase": "film", "status": "producing_film"})
    )
    calls = []

    async def contract(**kwargs):
        return {"status": "story_ready_for_visual_development"}

    async def board(**kwargs):
        pytest.fail("completed plan resumed as new planning")

    async def film(**kwargs):
        calls.append("film")
        return {"status": "film_ready_for_human_review"}

    result = asyncio.run(
        workflow.run(
            tmp_path,
            "Topic",
            runners={"contract": contract, "board": board, "film": film},
        )
    )
    assert calls == ["film"] and result["execution"]["state"] == "completed"
    assert (
        result["quality"]["verdict"] == "unknown"
        and result["media"]["film_generated"] is False
    )


@pytest.mark.parametrize("phase", ["canvas", "film"])
@pytest.mark.parametrize("stop", ["canvas", "cut"])
def test_resume_interrupted_pilots_before_full_film(tmp_path, phase, stop):
    visual = tmp_path / "visual"
    visual.mkdir()
    (visual / "visual-session.json").write_text(
        json.dumps(
            {
                "phase": phase,
                "status": "needs_agent_work",
                "pilot_parallel": True,
                "parallel": {"scope": "representative_canvas"},
            }
        )
    )
    calls = []

    async def contract(**kwargs):
        return {"status": "story_ready_for_visual_development"}

    async def board(**kwargs):
        pytest.fail("resume discarded the saved representative drawing stage")

    async def canvas(**kwargs):
        calls.append("canvas")
        return {"status": "needs_agent_work", "stuck_shots": ["s1"]}

    async def film(**kwargs):
        pytest.fail("unfinished representative shots reached full-film production")

    result = asyncio.run(workflow.run(tmp_path, "Topic", runners=locals(), until=stop))
    assert calls == ["canvas"]
    assert result["stage"] == "canvas" and result["stuck_shots"] == ["s1"]


def test_film_handoff_keeps_its_owner_for_the_business_draft(tmp_path):
    async def contract(**kwargs):
        return {"status": "story_ready_for_visual_development"}

    async def board(**kwargs):
        return {"status": "style_ready_for_full_production"}

    async def canvas(**kwargs):
        return {"status": "canvas_ready"}

    async def film(**kwargs):
        return {
            "status": "needs_human_visual_judgement",
            "reason": "current film findings",
        }

    value = asyncio.run(workflow.run(tmp_path, "Topic", runners=locals()))
    assert value["stage"] == "film" and value["execution"]["state"] == "stopped"
    assert not value["film_generated"] and value["quality"]["verdict"] == "unknown"


def test_contract_failure_returns_upstream_and_preserves_the_failed_plan(tmp_path):
    order = []
    vis = tmp_path / "visual"
    ed = tmp_path / "editorial"

    async def contract(**kwargs):
        ed.mkdir()
        (ed / "editorial-session.json").write_text(json.dumps({"story_key": "v1"}))
        return {"status": "story_ready_for_visual_development"}

    async def board(**kwargs):
        order.append("board")
        vis.mkdir(exist_ok=True)
        if len(order) == 1:
            (vis / "visual-session.json").write_text(
                json.dumps(
                    {
                        "binding": "old",
                        "storyboard_review": {"pass": False},
                        "contract_followups": [
                            {"target_id": "s1", "severity": "blocker"}
                        ],
                    }
                )
            )
            return {"status": "needs_agent_work"}
        return {"status": "style_ready_for_full_production"}

    async def revision(**kwargs):
        order.append("revision")
        assert (vis / "visual-session.json").is_file()
        (ed / "editorial-session.json").write_text(json.dumps({"story_key": "v2"}))
        return {"status": "story_ready_for_visual_development"}

    async def canvas(**kwargs):
        order.append("canvas")
        return {"status": "canvas_ready"}

    async def prototype(**kwargs):
        pytest.fail("contract error was sent to drawing")

    value = asyncio.run(
        workflow.run(tmp_path, "Topic", runners=locals(), until="canvas")
    )
    assert order == ["board", "revision", "board", "canvas"]
    archives = list(tmp_path.glob("visual.contract-*"))
    assert (
        len(archives) == 1
        and json.loads((archives[0] / "visual-session.json").read_text())[
            "storyboard_review"
        ]["pass"]
        is False
    )
    assert (
        len(
            json.loads((tmp_path / "workflow-session.json").read_text())[
                "contract_returns"
            ]
        )
        == 1
    )
    assert value["status"] == "canvas_ready"


@pytest.mark.parametrize("blocking_reviews", [2, 3])
def test_distinct_contract_returns_use_the_existing_two_repair_limit(
    tmp_path, blocking_reviews
):
    calls = []
    visual = tmp_path / "visual"
    editorial = tmp_path / "editorial"
    findings = [
        "The planned moving point goes in the wrong direction.",
        "The two equal distances contradict the accepted numerical claim.",
        "A new claim lacks its required experimental condition.",
    ]

    def save_story(version):
        editorial.mkdir(exist_ok=True)
        (editorial / "editorial-session.json").write_text(
            json.dumps(
                {
                    "story_key": f"v{version}",
                    "story": {"version": version},
                }
            )
        )

    async def contract(**kwargs):
        save_story(0)
        return {"status": "story_ready_for_visual_development"}

    async def board(**kwargs):
        index = calls.count("board")
        calls.append("board")
        if index >= blocking_reviews:
            return {"status": "style_ready_for_full_production"}
        visual.mkdir()
        finding = {"shot_id": "s2", "severity": "blocker", "evidence": findings[index]}
        (visual / "visual-session.json").write_text(
            json.dumps(
                {
                    "binding": f"plan-{index}",
                    "storyboard_review": {
                        "pass": True,
                        "contract_followups": [finding],
                    },
                    "contract_followups": [finding],
                }
            )
        )
        return {"status": "needs_human_visual_judgement"}

    async def revision(**kwargs):
        index = calls.count("revision")
        calls.append("revision")
        current = json.loads((visual / "visual-session.json").read_text())
        assert current["contract_followups"][0]["evidence"] == findings[index]
        save_story(index + 1)
        return {"status": "story_ready_for_visual_development"}

    async def canvas(**kwargs):
        calls.append("canvas")
        return {"status": "canvas_ready"}

    async def prototype(**kwargs):
        calls.append("prototype")
        return {"status": "prototype_needs_work"}

    result = asyncio.run(
        workflow.run(tmp_path, "Topic", runners=locals(), until="canvas")
    )
    expected = ["board", "revision", "board", "revision", "board"]
    if blocking_reviews == 2:
        expected.append("canvas")
    assert calls == expected
    assert result["status"] == (
        "canvas_ready" if blocking_reviews == 2 else "needs_human_visual_judgement"
    )
    if blocking_reviews == 3:
        assert result["stage"] == "contract"
    assert len(list(tmp_path.glob("visual.contract-*"))) == 2


def test_measured_calculation_error_returns_after_two_semantic_repairs(tmp_path):
    calls = []
    (tmp_path / "workflow-session.json").write_text(
        json.dumps(
            {
                "topic": "Topic",
                "events": [],
                "contract_returns": ["semantic-1", "semantic-2"],
            }
        )
    )
    visual = tmp_path / "visual"

    async def contract(**kwargs):
        return {"status": "story_ready_for_visual_development"}

    async def board(**kwargs):
        calls.append("board")
        if len(calls) == 3:
            return {"status": "style_ready_for_full_production"}
        visual.mkdir()
        row = {
            "shot_id": "s1",
            "rule": "calculation_preflight",
            "severity": "blocker",
            "evidence": "The model receives seconds, but normalizes only over one second.",
        }
        (visual / "visual-session.json").write_text(
            json.dumps(
                {
                    "binding": "plan-with-measured-error",
                    "storyboard_review": {"pass": False, "contract_followups": [row]},
                    "contract_followups": [row],
                }
            )
        )
        return {"status": "needs_agent_work"}

    async def revision(**kwargs):
        calls.append("revision")
        return {"status": "story_ready_for_visual_development"}

    async def canvas(**kwargs):
        calls.append("canvas")
        return {"status": "canvas_ready"}

    result = asyncio.run(
        workflow.run(tmp_path, "Topic", runners=locals(), until="canvas")
    )
    assert result["status"] == "canvas_ready"
    assert calls == ["board", "revision", "board", "canvas"]
    state = json.loads((tmp_path / "workflow-session.json").read_text())
    assert (
        len(state["contract_returns"]) == 2 and len(state["calculation_returns"]) == 1
    )


def test_stale_visual_inputs_preserve_the_old_run_and_replan_with_the_remaining_budget(
    tmp_path,
):
    from services.explainer_video import VideoError

    vis = tmp_path / "visual"
    vis.mkdir()
    (vis / "visual-session.json").write_text(
        json.dumps({"budget": {"steps": 900}, "phase": "style"})
    )
    (vis / "source.js").write_text("retained original source")
    calls = []

    async def contract(**kwargs):
        return {"status": "story_ready_for_visual_development", "budget": {"steps": 1}}

    async def board(**kwargs):
        calls.append("board")
        if (vis / "source.js").exists():
            raise VideoError("visual inputs changed; use a new visual run directory")
        return {"status": "style_ready_for_full_production", "budget": {"steps": 2}}

    async def canvas(**kwargs):
        pytest.fail("recovery granted a fresh global allowance")

    value = asyncio.run(
        workflow.run(
            tmp_path, "Topic", runners=locals(), limits={"total": {"max_steps": 3}}
        )
    )
    assert calls == ["board", "board"] and value["status"] == "needs_agent_work"
    assert value["execution"]["new_usage"]["steps"] == 3
    kept = list(tmp_path.glob("visual.stale-*"))
    assert (
        len(kept) == 1
        and (kept[0] / "source.js").read_text() == "retained original source"
    )


def test_unrelated_stage_errors_are_not_archived_or_retried(tmp_path):
    from services.explainer_video import VideoError

    vis = tmp_path / "visual"
    vis.mkdir()

    async def contract(**kwargs):
        return {"status": "story_ready_for_visual_development"}

    async def board(**kwargs):
        raise VideoError("invalid scientific claim")

    with pytest.raises(VideoError, match="invalid scientific claim"):
        asyncio.run(workflow.run(tmp_path, "Topic", runners=locals()))
    assert vis.is_dir() and not list(tmp_path.glob("visual.stale-*"))


def test_editorial_restart_counts_new_usage_after_archiving_old_counters(tmp_path):
    from services.explainer_video import VideoError

    ed = tmp_path / "editorial"
    ed.mkdir()
    (ed / "editorial-session.json").write_text(json.dumps({"budget": {"steps": 900}}))
    calls = []

    async def contract(**kwargs):
        calls.append("contract")
        if ed.exists():
            raise VideoError("editorial inputs changed; use a new run directory")
        return {"status": "story_ready_for_visual_development", "budget": {"steps": 2}}

    value = asyncio.run(
        workflow.run(
            tmp_path,
            "Topic",
            runners=locals(),
            until="contract",
            limits={"total": {"max_steps": 3}},
        )
    )
    assert calls == ["contract", "contract"] and value["status"] == "contract_ready"
    assert (
        value["execution"]["new_usage"]["steps"] == 2
        and len(list(tmp_path.glob("editorial.stale-*"))) == 1
    )


def test_pending_upstream_baseline_is_never_discarded_by_generic_restart(tmp_path):
    from services.explainer_video import VideoError

    ed = tmp_path / "editorial"
    ed.mkdir()
    (ed / "editorial-session.json").write_text(
        json.dumps(
            {
                "contract_returns": [
                    {
                        "id": "receipt",
                        "status": "pending",
                        "baseline_story": {"title": "original"},
                    }
                ]
            }
        )
    )
    assert (
        workflow.archive_stale_inputs(
            tmp_path, "editorial", VideoError("editorial inputs changed")
        )
        is None
    )
    assert (
        json.loads((ed / "editorial-session.json").read_text())["contract_returns"][0][
            "baseline_story"
        ]["title"]
        == "original"
    )
    assert not list(tmp_path.glob("editorial.stale-*"))


def test_research_stop_reports_its_deliverable_stage(tmp_path):
    async def contract(**kwargs):
        return {"status": "research_ready"}

    value = asyncio.run(
        workflow.run(tmp_path, "Topic", runners=locals(), until="research")
    )
    assert value["stage"] == "research" and value["execution"]["state"] == "completed"
    assert not value["visual_started"] and not value["film_generated"]


def test_measured_trial_conflict_returns_to_planning_once_before_drawing(
    tmp_path, monkeypatch
):
    from services.explainer_video.lab.director.stages import prototype

    order = []

    async def contract(**kwargs):
        return {"status": "story_ready_for_visual_development"}

    async def board(**kwargs):
        order.append("board")
        return {"status": "needs_human_visual_judgement"}

    async def trial(**kwargs):
        order.append("prototype")
        return {"status": "needs_planning_revision", "folder": str(tmp_path / "trial")}

    async def replan(**kwargs):
        order.append("replan")
        return {"status": "board_ready"}

    async def canvas(**kwargs):
        order.append("canvas")
        return {"status": "canvas_ready"}

    def forward(*args):
        order.append("return")
        return {"attached": ["receipt"], "approved": False}

    monkeypatch.setattr(prototype, "forward_plan_return", forward)
    value = asyncio.run(
        workflow.run(
            tmp_path,
            "Topic",
            runners={
                "contract": contract,
                "board": board,
                "prototype": trial,
                "replan": replan,
                "canvas": canvas,
            },
            until="canvas",
        )
    )
    assert (
        order == ["board", "prototype", "return", "replan", "canvas"]
        and value["status"] == "canvas_ready"
    )
    assert not value["film_generated"]


def test_resumes_forwarded_drawing_evidence_before_a_saved_canvas(
    tmp_path, monkeypatch
):
    from services.explainer_video.lab.director.stages import prototype

    editorial = tmp_path / "editorial"
    visual = tmp_path / "visual"
    editorial.mkdir()
    visual.mkdir()
    (editorial / "editorial-session.json").write_text(
        json.dumps({"story_key": "accepted-story"})
    )
    (visual / "visual-session.json").write_text(
        json.dumps(
            {
                "phase": "canvas",
                "binding_parts": {"editorial_key": "accepted-story"},
                "drawing_plan_return_ledger": ["receipt"],
                "drawing_plan_evidence": {"receipt": {"status": "pending"}},
                "storyboard_review_extensions": 1,
            }
        )
    )
    order = []

    async def contract(**kwargs):
        return {"status": "story_ready_for_visual_development"}

    async def replan(**kwargs):
        order.append("replan")
        return {"status": "board_ready"}

    async def canvas(**kwargs):
        order.append("canvas")
        return {"status": "canvas_ready"}

    def already_forwarded(*args):
        pytest.fail("A forwarded planning receipt should not be forwarded again")

    monkeypatch.setattr(prototype, "forward_plan_return", already_forwarded)
    result = asyncio.run(
        workflow.run(tmp_path, "Topic", runners=locals(), until="canvas")
    )
    assert result["status"] == "canvas_ready"
    assert order == ["replan", "canvas"]


def test_resumes_attached_prototype_through_independent_board_recheck(
    tmp_path, monkeypatch
):
    from services.explainer_video.lab.director.stages import prototype

    editorial = tmp_path / "editorial"
    visual = tmp_path / "visual"
    editorial.mkdir()
    visual.mkdir()
    (editorial / "editorial-session.json").write_text(
        json.dumps({"story_key": "accepted-story"})
    )
    (visual / "visual-session.json").write_text(
        json.dumps(
            {
                "phase": "canvas",
                "binding_parts": {"editorial_key": "accepted-story"},
                "selected": {"s1": "motion"},
                "prototype_review_requested": "receipt",
                "prototype_evidence": {"s1": {"identity": "revised-preview"}},
            }
        )
    )
    order = []

    async def contract(**kwargs):
        return {"status": "story_ready_for_visual_development"}

    async def reconcile(**kwargs):
        assert kwargs["preserved_pilots"]
        order.append("independent board review")
        return {"status": "board_ready"}

    async def canvas(**kwargs):
        order.append("canvas")
        return {"status": "canvas_ready"}

    monkeypatch.setattr(
        prototype, "adopt_evidence", lambda *args: order.append("adopt current preview")
    )
    result = asyncio.run(
        workflow.run(tmp_path, "Topic", runners=locals(), until="canvas")
    )
    assert result["status"] == "canvas_ready"
    assert order == ["independent board review", "adopt current preview", "canvas"]
