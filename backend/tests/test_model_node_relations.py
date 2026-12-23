"""Internal arithmetic checks must not require extra text on the video frame."""

import pytest
from services.explainer_video import VideoError
from services.explainer_video.lab.director.checks.model_relations import (
    checks,
    validate,
)


def state():
    return {
        "seconds": 2,
        "calculation_model": "shared",
        "models": {
            "shared": {
                "values": {"total": 12, "sum": 12, "output": 3},
                "dependencies": {"total": [], "sum": [], "output": ["total"]},
            }
        },
        "model_bindings": {
            "visible-output": {
                "model": "shared",
                "node": "output",
                "value": 3,
                "alpha": 1,
            }
        },
    }


def relation():
    return {
        "id": "sum-preserved",
        "relation": "equal",
        "left": {"node": "total"},
        "right": {"node": "sum"},
        "when": [1, 4],
    }


def test_internal_node_comparison_uses_the_actual_common_calculation_without_extra_readouts():
    row = relation()
    validate([row], 4)
    assert checks([row], state())[0]["status"] == "passed"
    changed = state()
    changed["models"]["shared"]["values"]["sum"] = 13
    assert checks([row], changed)[0]["status"] == "failed"
    assert len(changed["model_bindings"]) == 1


def test_internal_values_without_an_actual_consumer_are_not_visual_evidence():
    frame = state()
    frame["model_bindings"] = {}
    assert checks([relation()], frame)[0]["status"] == "unobserved"
    frame = state()
    frame["model_bindings"]["visible-output"]["model"] = "other"
    assert checks([relation()], frame)[0]["status"] == "unobserved"
    frame = state()
    frame["calculation_model"] = "missing"
    assert checks([relation()], frame)[0]["status"] == "unobserved"


def test_object_relations_keep_their_actual_binding_requirement_and_selectors_are_unambiguous():
    row = relation()
    row["left"] = {"object": "hidden-output"}
    assert checks([row], state())[0]["status"] == "unobserved"
    row = relation()
    row["left"] = {"object": "visible-output", "node": "output"}
    with pytest.raises(VideoError, match="exactly one"):
        validate([row], 4)
