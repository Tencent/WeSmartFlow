"""Native first-use failures must return an actionable shared model contract."""

import pytest
from services.explainer_video import VideoError
from services.explainer_video.lab.director.stages import teaching_model
from services.explainer_video.lab.director.render.calculation import evaluate


def definition():
    return {
        "quantities": [
            {"id": "Q_total", "meaning": "The measured total", "unit": "unit"}
        ],
        "conditions": [
            {
                "id": "sameInput",
                "statement": "The same input is used in the comparison.",
                "fact_ids": ["f0"],
            }
        ],
        "calculations": [
            {
                "id": "calc_shared",
                "duration": 4,
                "checks": [
                    {
                        "id": "reconstructed_Q",
                        "relation": "equal",
                        "left": {"node": "reconstructed"},
                        "right": {"node": "Q_total"},
                        "when": [0, 4],
                    }
                ],
                "source": "function buildModel(t,d,A){return A.model('shared',{inputs:{Q_total:6,n:3},derived:{per_unit:{deps:['Q_total','n'],compute:(Q,n)=>Q/n},reconstructed:{deps:['per_unit','n'],compute:(x,n)=>x*n}}});}",
            }
        ],
    }


def test_definition_references_accept_regular_scientific_identifiers():
    data = definition()
    measurements = teaching_model.validate(data, {"f0": {}})
    assert measurements[0]["samples"][0]["values"]["per_unit"] == 2
    teaching_model.validate_story_refs(
        {
            "teaching_model": data,
            "shots": [
                {
                    "id": "s1",
                    "teaching_refs": {
                        "quantities": ["Q_total"],
                        "conditions": ["sameInput"],
                        "calculation": "calc_shared",
                    },
                }
            ],
        },
        required=True,
    )


def test_identifier_error_names_the_value_and_the_available_syntax():
    data = definition()
    data["quantities"][0]["id"] = "bad id"
    with pytest.raises(VideoError, match="bad id.*letters"):
        teaching_model.validate(data, {"f0": {}})


def test_plain_object_return_identifies_the_model_contract_instead_of_an_internal_method():
    with pytest.raises(VideoError, match="return A.model"):
        evaluate("function buildModel(t,d,A){return {value:2};}", 4)


def test_editorial_can_discover_an_executable_model_example(tmp_path):
    from services.explainer_video.lab.director.stages.editorial import (
        EditorialSession,
        registry,
    )

    ed = EditorialSession(tmp_path, "A topic")
    guide = registry(ed, None).get("inspect_editorial").fn()["calculation_guide"]
    samples = evaluate(guide["example"], 4)
    assert samples[0]["values"]["output"] == 4
    assert "return A.model" in guide["example"] and "snapshot" not in guide["example"]


def test_duplicate_relation_keeps_its_specific_diagnostic():
    data = definition()
    data["calculations"][0]["checks"] *= 2
    with pytest.raises(VideoError, match="duplicate.*reconstructed_Q"):
        teaching_model.validate(data, {"f0": {}})


def test_story_cannot_inject_an_uncomputed_model_or_override_the_owned_formula(
    tmp_path,
):
    from services.explainer_video.lab.director.stages.editorial import EditorialSession
    from test_editorial_agent import seed, story

    ed = EditorialSession(tmp_path, "A topic")
    seed(ed)
    data = story()
    data["teaching_model"] = definition()
    for shot in data["shots"]:
        shot["teaching_refs"] = {
            "quantities": ["Q_total"],
            "conditions": ["sameInput"],
            "calculation": "calc_shared",
        }
    with pytest.raises(VideoError, match="set_teaching_model"):
        ed.set_story(data)
    teaching_model.set_model(ed, definition())
    data["teaching_model"]["calculations"][0]["source"] = data["teaching_model"][
        "calculations"
    ][0]["source"].replace("Q_total:6", "Q_total:9")
    with pytest.raises(VideoError, match="set_teaching_model"):
        ed.set_story(data)


def test_static_pre_story_calculation_does_not_require_a_future_visible_interval():
    data = definition()
    calc = data["calculations"][0]
    calc.pop("duration")
    calc["checks"][0].pop("when")
    assert (
        teaching_model.validate(data, {"f0": {}})[0]["checks"][0]["status"] == "passed"
    )
    calc["duration"] = 0
    assert teaching_model.validate(data, {"f0": {}})[0]["samples"][0]["seconds"] == 0


def test_malformed_pre_story_interval_names_the_check_and_how_to_omit_it():
    data = definition()
    data["calculations"][0]["checks"][0]["when"] = [0]
    with pytest.raises(VideoError, match="reconstructed_Q.*omit"):
        teaching_model.validate(data, {"f0": {}})
