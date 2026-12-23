import pytest

from services.explainer_video.lab.director.checks.model_relations import (
    checks,
    issues,
    validate,
    SCHEMA,
)
from services.explainer_video.lab.director.core.relation_progress import observe


def requirement():
    return {
        "id": "comparison",
        "relation": "less_or_equal",
        "left": {"object": "curve-point", "component": 1},
        "right": {"object": "line-point", "component": 1},
        "when": [1, 4],
    }


def test_actual_model_consumers_are_compared_in_data_space():
    state = {
        "seconds": 2,
        "model_bindings": {
            "curve-point": {
                "model": "one",
                "node": "curve",
                "value": [2, 4],
                "alpha": 1,
            },
            "line-point": {"model": "one", "node": "line", "value": [2, 5], "alpha": 1},
        },
    }
    assert checks([requirement()], state)[0]["status"] == "passed"
    state["model_bindings"]["line-point"]["alpha"] = 0.8
    assert "alpha=0.8<0.95" in checks([requirement()], state)[0]["evidence"]
    state["model_bindings"]["line-point"]["alpha"] = 1
    state["model_bindings"]["line-point"]["value"][1] = 3
    result = checks([requirement()], state)
    assert (
        result[0]["status"] == "failed"
        and issues(result)[0]["kind"] == "model_relation_violation"
    )
    state["model_bindings"]["line-point"]["model"] = "other"
    assert checks([requirement()], state)[0]["status"] == "unobserved"
    state["model_bindings"].pop("curve-point")
    assert issues(checks([requirement()], state))[0]["kind"] == "model_binding_missing"


def test_repair_reports_regression_without_restoring_a_stale_pass():
    state = {}
    row = requirement()
    observe(
        state,
        "s1",
        "before",
        [row],
        [{"id": row["id"], "status": "passed", "seconds": 2}],
    )
    result = observe(
        state,
        "s1",
        "after",
        [row],
        [
            {
                "id": row["id"],
                "status": "failed",
                "seconds": 2,
                "evidence": "数值方向反了",
            }
        ],
    )
    assert (
        result["current"][0]["status"] == "failed"
        and result["regressions"][0]["previous_identity"] == "before"
    )
    assert state["relation_progress"]["s1"][row["id"]]["passed"]["identity"] == "before"
    fixed = observe(
        state,
        "s1",
        "fixed",
        [row],
        [{"id": row["id"], "status": "passed", "seconds": 2}],
    )
    assert not fixed["regressions"] and fixed["current"][0]["identity"] == "fixed"
    changed = {**row, "when": [2, 5]}
    result = observe(state, "s1", "new-contract", [changed], [])
    assert result["current"][0]["status"] == "unobserved" and not result["regressions"]


@pytest.mark.parametrize("relation,sign", [("greater_than", 1), ("less_than", -1)])
def test_strict_order_requires_a_difference_beyond_equality_tolerance(relation, sign):
    row = {**requirement(), "relation": relation}
    validate([row], 4)
    assert relation in SCHEMA["items"]["properties"]["relation"]["enum"]
    state = {
        "seconds": 2,
        "model_bindings": {
            "curve-point": {"model": "shared", "value": [0, 0], "alpha": 1},
            "line-point": {"model": "shared", "value": [0, 100], "alpha": 1},
        },
    }
    for difference, expected in [
        (0, "failed"),
        (5e-7, "failed"),
        (-1e-3, "failed"),
        (1e-3, "passed"),
    ]:
        state["model_bindings"]["curve-point"]["value"][1] = 100 + sign * difference
        assert checks([row], state)[0]["status"] == expected
    del state["model_bindings"]["curve-point"]
    assert checks([row], state)[0]["status"] == "unobserved"
