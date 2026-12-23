"""Expected numbers are contract data, never extra visible comparison objects."""

import pytest
from services.explainer_video import VideoError
from services.explainer_video.lab.director.checks.model_relations import (
    validate,
    checks,
    feedback,
)


def requirement():
    return {
        "id": "actual-equals-expected",
        "relation": "equal",
        "left": {"object": "actual-value"},
        "right": {"value": 12},
        "when": [1, 4],
    }


def state(value=12):
    return {
        "seconds": 2,
        "model_bindings": {
            "actual-value": {
                "model": "shared",
                "node": "amount",
                "value": value,
                "alpha": 1,
                "component": "text",
                "source_line": 10,
            }
        },
        "models": {
            "shared": {"values": {"amount": value}, "dependencies": {"amount": []}}
        },
        "calculation_model": "shared",
    }


def test_one_actual_label_is_checked_against_the_contract_without_a_second_label():
    row = requirement()
    validate([row], 5)
    observation = checks([row], state())[0]
    assert observation["status"] == "passed" and observation["right_value"] == 12
    wrong = checks([row], state(13))[0]
    assert wrong["status"] == "failed" and wrong["left_value"] == 13
    assert feedback([row], [state()])["requirements"][0]["status"] == "passed"


def test_expected_value_never_substitutes_for_a_missing_or_invisible_actual_object():
    row = requirement()
    validate([row], 5)
    current = state()
    current["model_bindings"] = {}
    assert checks([row], current)[0]["status"] == "unobserved"
    current = state()
    current["model_bindings"]["actual-value"]["alpha"] = 0.5
    assert checks([row], current)[0]["status"] == "unobserved"


def test_expected_number_can_check_internal_calculation_without_claiming_visible_proof():
    row = requirement()
    row["left"] = {"node": "amount"}
    validate([row], 5)
    out = checks([row], state(), require_visual=False)[0]
    assert out["status"] == "passed" and out["scope"] == "internal calculation"
    current = state()
    current["model_bindings"] = {}
    assert checks([row], current)[0]["status"] == "unobserved"


@pytest.mark.parametrize(
    "bad",
    [
        {"value": float("inf")},
        {"value": True},
        {"value": None},
        {"value": 12, "node": "amount"},
        {"value": 12, "component": 0},
        {"value": [12]},
    ],
)
def test_only_finite_unambiguous_scalar_expectations_are_accepted(bad):
    row = requirement()
    row["right"] = bad
    with pytest.raises(VideoError):
        validate([row], 5)


def test_two_constants_cannot_fake_an_observation_and_actual_models_still_must_agree():
    row = requirement()
    row["left"] = {"value": 12}
    with pytest.raises(VideoError, match="actual|node|object"):
        validate([row], 5)
    row = requirement()
    row["right"] = {"object": "other-value"}
    current = state()
    current["model_bindings"]["other-value"] = {
        "model": "different",
        "node": "amount",
        "value": 12,
        "alpha": 1,
    }
    assert checks([row], current)[0]["status"] == "unobserved"


def test_pre_story_calculation_rejects_a_wrong_expected_value_without_a_visible_constant():
    from services.explainer_video.lab.director.stages.teaching_model import (
        validate as validate_teaching,
    )

    data = {
        "quantities": [],
        "conditions": [],
        "calculations": [
            {
                "id": "shared",
                "checks": [
                    {
                        "id": "expected",
                        "relation": "equal",
                        "left": {"node": "amount"},
                        "right": {"value": 12},
                    }
                ],
                "source": 'function buildModel(t,d,A){return A.model("shared",{inputs:{amount:12.0}});}',
            }
        ],
    }
    assert validate_teaching(data, {})[0]["checks"][0]["status"] == "passed"
    data["calculations"][0]["checks"][0]["right"]["value"] = 13
    with pytest.raises(VideoError, match="relations failed"):
        validate_teaching(data, {})
