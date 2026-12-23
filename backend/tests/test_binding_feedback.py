"""Feedback must preserve distinct relationships and locate the actual mismatch."""

import json

from services.explainer_video.lab.director.checks.findings import normalize
from services.explainer_video.lab.director.checks.model_relations import (
    checks,
    issues,
    feedback,
)
from services.explainer_video.lab.director.stages.tools.common import compact_issues


def requirement(rid="comparison", left=None, right=None):
    return {
        "id": rid,
        "relation": "equal",
        "left": left or {"object": "left"},
        "right": right or {"object": "right"},
        "when": [1, 4],
    }


def test_distinct_missing_relations_survive_normalization_and_compaction():
    rows = [
        {
            "kind": "model_binding_missing",
            "requirement_id": rid,
            "seconds": t,
            "evidence": rid + " missing",
            "problem_code": "object_missing",
        }
        for rid in ("relation-a", "relation-b")
        for t in (1, 2)
    ]
    result = compact_issues(normalize(rows))
    assert {r["requirement_id"] for r in result} == {"relation-a", "relation-b"}
    assert all(
        r["count"] == 2 and r["first_seconds"] == 1 and r["last_seconds"] == 2
        for r in result
    )
    assert all("measurements" not in r for r in result)


def test_vector_selector_error_explains_component_and_reports_both_missing_operands():
    state = {
        "seconds": 2,
        "model_bindings": {
            "left": {
                "model": "one",
                "node": "point",
                "value": [3, 4],
                "alpha": 1,
                "source_line": 17,
                "component": "point",
            }
        },
    }
    result = checks([requirement()], state)[0]
    assert result["status"] == "unobserved"
    assert {e["side"] for e in result["operand_errors"]} == {"left", "right"}
    error = result["operand_errors"][0]
    assert (
        error["code"] == "component_required"
        and error["actual"]["shape"] == "vector[2]"
    )
    assert "component" in error["repair"] and error["actual"]["source_line"] == 17
    assert issues([result])[0]["problem_code"] == "component_required+object_missing"
    selected = requirement(
        left={"object": "left", "component": 0},
        right={"object": "left", "component": 0},
    )
    assert checks([selected], state)[0]["status"] == "passed"


def test_binding_feedback_distinguishes_fade_from_id_mismatch_without_approving_a_repair():
    req = requirement()
    states = [
        {
            "seconds": t,
            "model_bindings": {
                "left": {
                    "model": "one",
                    "node": "value",
                    "value": 5,
                    "alpha": alpha,
                    "component": "readout",
                    "source_line": 12,
                },
                "right-renamed": {
                    "model": "one",
                    "node": "value",
                    "value": 5,
                    "alpha": 1,
                    "component": "readout",
                    "source_line": 20,
                },
            },
            "models": {"one": {"values": {"value": 5}, "dependencies": {"value": []}}},
        }
        for t, alpha in ((1, 1), (2, 0.5), (3, 0))
    ]
    observations = [r for s in states for r in checks([req], s)]
    report = feedback([req], states, observations)
    row = report["requirements"][0]
    assert row["id"] == "comparison" and row["status"] == "unobserved"
    assert {"object_not_visible", "object_missing"} <= {
        r["code"] for r in row["problems"]
    }
    missing = next(e for e in row["problems"] if e["code"] == "object_missing")
    assert missing["matching_objects"][0]["id"] == "right-renamed"
    assert missing["matching_objects"][0]["source_line"] == 20
    fade = next(e for e in row["problems"] if e["code"] == "object_not_visible")
    assert fade["first_seconds"] == 2 and fade["last_seconds"] == 3
    assert report["scope"].startswith("diagnostic")
    assert len(json.dumps(report)) < 6000


def test_value_mismatch_is_measured_instead_of_returning_generic_binding_advice():
    req = requirement()
    state = {
        "seconds": 2,
        "model_bindings": {
            "left": {"model": "one", "node": "a", "value": 3, "alpha": 1},
            "right": {"model": "one", "node": "b", "value": 4, "alpha": 1},
        },
    }
    row = checks([req], state)[0]
    assert (
        row["status"] == "failed" and row["left_value"] == 3 and row["right_value"] == 4
    )
    assert issues([row])[0]["problem_code"] == "value_mismatch"
    report = feedback([req], [state], [row])
    assert report["requirements"][0]["status"] == "failed"
