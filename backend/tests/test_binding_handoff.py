"""The author needs observed model shapes and a usable consumer at the handoff."""

import json
from services.explainer_video.lab.director.checks.model_relations import (
    feedback,
    checks,
)


def test_missing_objects_show_available_models_and_direct_consumer_interfaces():
    requirement = {
        "id": "comparison",
        "relation": "equal",
        "left": {"object": "visible-mark"},
        "right": {"object": "visible-label"},
        "when": [0, 3],
    }
    states = [
        {
            "seconds": 1,
            "calculation_model": "shared",
            "models": {
                "shared": {
                    "values": {
                        "output": 4,
                        "position": [2, 4],
                        "samples": [[1, 2], [2, 4], [3, 6]],
                    },
                    "dependencies": {
                        "output": [],
                        "position": ["output"],
                        "samples": ["output"],
                    },
                }
            },
        }
    ]
    report = feedback([requirement], states)
    assert {row["node"] for row in report["available_nodes"]} == {
        "output",
        "position",
        "samples",
    }
    assert (
        next(row for row in report["available_nodes"] if row["node"] == "output")[
            "shape"
        ]
        == "scalar"
    )
    assert "A.text" in report["consumer_api"]["scalar_text"]
    assert "A.segment" in report["consumer_api"]["scalar_segment"]
    assert report["requirements"][0]["status"] == "unobserved"
    assert len(json.dumps(report)) < 8000


def test_scalar_component_conflict_returns_to_planning_without_changing_the_selector():
    requirement = {
        "id": "comparison",
        "relation": "equal",
        "left": {"object": "mark", "component": 1},
        "right": {"object": "label"},
        "when": [0, 3],
    }
    state = {
        "seconds": 1,
        "model_bindings": {
            "mark": {"model": "one", "node": "value", "value": 4, "alpha": 1},
            "label": {"model": "one", "node": "value", "value": 4, "alpha": 1},
        },
    }
    observations = checks([requirement], state)
    report = feedback([requirement], [state], observations)
    problem = report["requirements"][0]["problems"][0]
    assert (
        problem["code"] == "component_out_of_range"
        and problem["repair_owner"] == "planning"
    )
    assert "component" in problem["repair"] and requirement["left"]["component"] == 1


def test_shot_author_discovers_consumers_in_its_own_brief(tmp_path):
    from test_board_stage import ready_board
    from services.explainer_video.lab.director.stages.parallel import shot_brief

    session, ed = ready_board(tmp_path)
    sid = ed.state["story"]["shots"][0]["id"]
    brief = shot_brief(session, sid)
    assert "A.segment" in brief["model_consumers"]["scalar_segment"]
    assert "A.text" in brief["model_consumers"]["scalar_text"]
    assert brief["shot"]["id"] == sid
