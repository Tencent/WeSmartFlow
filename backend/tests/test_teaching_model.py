"""Definitions and calculations are authored once, before the visible story."""

from copy import deepcopy
import pytest
from services.explainer_video import VideoError
from services.explainer_video.lab.director.stages import teaching_model
from services.explainer_video.lab.director.stages.editorial import EditorialSession
from test_editorial_agent import seed, story
from test_calculation_stage import MODEL


def model():
    return {
        "quantities": [
            {"id": "output", "meaning": "The computed response", "unit": "unit"}
        ],
        "conditions": [
            {
                "id": "linear-range",
                "statement": "The response is evaluated only in its declared range.",
                "fact_ids": ["f0"],
            }
        ],
        "calculations": [
            {
                "id": "response",
                "source": MODEL,
                "duration": 4,
                "checks": [
                    {
                        "id": "matches",
                        "relation": "equal",
                        "left": {"node": "position", "component": 1},
                        "right": {"node": "output"},
                        "when": [0, 4],
                    }
                ],
            }
        ],
    }


@pytest.mark.parametrize(
    "when, times, expected",
    [
        ([0, 0], [0], 0),
        ([1, 1], [1], 2),
        ([4, 4], [4], 8),
        ([1, 4], [1, 2, 2.5], None),
        (None, [0, 2, 4], None),
    ],
)
def test_preflight_checks_points_ranges_and_omitted_window(when, times, expected):
    calculation = model()["calculations"][0]
    check = calculation["checks"][0]
    if when is None:
        del check["when"]
    else:
        check["when"] = when
    if expected is not None:
        check["right"] = {"value": expected}
    (result,) = teaching_model.validate(
        {"quantities": [], "conditions": [], "calculations": [calculation]}
    )
    assert [r["seconds"] for r in result["checks"]] == times
    assert all(r["status"] == "passed" for r in result["checks"])
    if expected is not None:
        check["right"]["value"] += 1
        with pytest.raises(VideoError, match=r"response.*matches"):
            teaching_model.validate(
                {"quantities": [], "conditions": [], "calculations": [calculation]}
            )


@pytest.mark.parametrize("when", [[5, 5], [2, 1], [-1, -1], [1], [True, True], None])
def test_malformed_preflight_window_names_calculation_and_check(when):
    proposed = model()
    proposed["calculations"][0]["checks"][0]["when"] = when
    with pytest.raises(VideoError, match=r"response.*matches.*when"):
        teaching_model.validate(proposed)


def test_zero_duration_preflight_checks_its_single_sample():
    proposed = model()
    calculation = proposed["calculations"][0]
    calculation["duration"] = 0
    calculation["checks"][0]["when"] = [0, 0]
    (result,) = teaching_model.validate(proposed)
    assert [(row["seconds"], row["status"]) for row in result["checks"]] == [
        (0, "passed")
    ]


def test_a_check_with_no_sample_is_not_silently_accepted(monkeypatch):
    proposed = model()
    proposed["calculations"][0]["checks"][0]["when"] = [4, 4]
    evaluate = teaching_model.evaluate
    monkeypatch.setattr(
        teaching_model,
        "evaluate",
        lambda source, duration, times: evaluate(source, duration, [0]),
    )
    with pytest.raises(VideoError, match=r"response.*matches.*did not produce"):
        teaching_model.validate(proposed)


def test_visual_relations_still_require_a_nonzero_visible_interval():
    from services.explainer_video.lab.director.checks import model_relations

    check = model()["calculations"][0]["checks"][0]
    check["when"] = [1, 1]
    with pytest.raises(VideoError, match="visible interval"):
        model_relations.validate([check], 4)
    with pytest.raises(VideoError, match="visible interval"):
        model_relations.validate([{k: v for k, v in check.items() if k != "when"}], 4)


def test_model_is_computed_before_story_and_the_same_source_reaches_the_host(tmp_path):
    ed = EditorialSession(tmp_path, "A topic")
    seed(ed)
    teaching_model.set_model(ed, model())
    data = story()
    for s in data["shots"]:
        s["teaching_refs"] = {
            "conditions": ["linear-range"],
            "quantities": ["output"],
            "calculation": "response",
        }
    ed.set_story(data)
    assert ed.state["story"]["teaching_model"] == ed.state["teaching_model"]
    view = teaching_model.shot_view(ed.state["story"], ed.state["story"]["shots"][0])
    assert view["calculation_source"] == MODEL
    assert view["teaching_contract"]["conditions"][0]["id"] == "linear-range"
    changed = model()
    changed["calculations"][0]["source"] = MODEL.replace("gain:2.0", "gain:3.0")
    before = ed.state["story_key"]
    teaching_model.set_model(ed, changed)
    assert ed.state["story_key"] != before and not ed.state["reviews"]
    assert (
        teaching_model.shot_view(ed.state["story"], ed.state["story"]["shots"][0])[
            "calculation_source"
        ]
        != MODEL
    )


def test_bad_calculation_and_unknown_condition_do_not_replace_the_valid_model(tmp_path):
    ed = EditorialSession(tmp_path, "A topic")
    seed(ed)
    teaching_model.set_model(ed, model())
    before = deepcopy(ed.state["teaching_model"])
    invalid = model()
    invalid["calculations"][0]["source"] = MODEL.replace("[t,y]", "[t,y+1.0]")
    with pytest.raises(VideoError, match="matches"):
        teaching_model.set_model(ed, invalid)
    assert ed.state["teaching_model"] == before
    data = story()
    data["shots"][0]["teaching_refs"] = {"conditions": ["unknown"], "quantities": []}
    with pytest.raises(VideoError, match="unknown"):
        ed.set_story(data)


def test_new_runs_require_the_model_legacy_inputs_remain_revisable(tmp_path):
    ed = EditorialSession(tmp_path, "A topic")
    seed(ed)
    ed.state["production"]["teaching_model_required"] = True
    with pytest.raises(VideoError, match="set_teaching_model"):
        ed.set_story(story())
    ed.state["production"].pop("teaching_model_required")
    assert ed.set_story(story())


def test_qualitative_model_has_no_forced_numbers_and_fact_references_stay_known(
    tmp_path,
):
    ed = EditorialSession(tmp_path, "A topic")
    seed(ed)
    qualitative = {
        "quantities": [],
        "conditions": [
            {
                "id": "scope",
                "statement": "The explanation applies under these conditions.",
                "fact_ids": ["f0"],
            }
        ],
        "calculations": [],
    }
    assert teaching_model.set_model(ed, qualitative)["numeric_checks"] == []
    bad = deepcopy(qualitative)
    bad["conditions"][0]["fact_ids"] = ["missing"]
    with pytest.raises(VideoError, match="fact"):
        teaching_model.set_model(ed, bad)


def test_science_sees_execution_evidence_for_the_referenced_story_model(tmp_path):
    ed = EditorialSession(tmp_path, "A topic")
    seed(ed)
    teaching_model.set_model(ed, model())
    draft = story()
    for shot in draft["shots"]:
        shot["teaching_refs"] = {"conditions": [], "quantities": []}
    draft["shots"][0]["teaching_refs"]["calculation"] = "response"
    ed.set_story(draft)
    (calculation,) = teaching_model.science_evidence(ed.state)
    assert calculation["shot_ids"] == [draft["shots"][0]["id"]]
    assert (
        calculation["samples"][0]["values"]["output"]
        == ed.state["teaching_model_evidence"][0]["samples"][0]["values"]["output"]
    )
    assert calculation["declared_checks"][0]["id"] == "matches"
    ed.state["story"]["teaching_model"]["calculations"][0]["source"] += " "
    assert not teaching_model.science_evidence(ed.state)
