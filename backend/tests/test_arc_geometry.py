"""Screen-space circular arc length uses the visible sweep, including transforms."""

import math

import pytest

from services.explainer_video import VideoError
from services.explainer_video.lab.director.checks import scene_geometry


def requirement():
    return {
        "id": "travel-ratio",
        "relation": "arc_length_ratio",
        "arcs": ["outer", "inner"],
        "ratio": 3,
        "when": [1, 3],
    }


def arc(radius, start, sweep):
    return {
        "type": "arc",
        "center": [640, 360],
        "radius": radius,
        "start": start,
        "sweep": sweep,
        "alpha": 1,
        "solid": True,
    }


def test_angle_and_radius_both_determine_arc_length():
    row = requirement()
    scene_geometry.validate([row], 4)
    inner = arc(60, 0.2, -0.4)
    outer = arc(90, -0.7, 0.8)
    state = {"seconds": 1, "geometry": {"outer": outer, "inner": inner}}
    assert scene_geometry.check([row], state) == []
    outer["sweep"] = 0.4
    (error,) = scene_geometry.check([row], state)
    assert error["kind"] == "geometry_violation"
    assert error["expected_ratio"] == 3 and error["actual_ratio"] == pytest.approx(1.5)
    state["seconds"] = 3
    assert scene_geometry.check([row], state) == []


@pytest.mark.parametrize(
    "change",
    [
        {"type": "segment"},
        {"radius": 0},
        {"alpha": 0.5},
        {"sweep": 0},
        {"clipped": True},
        {"solid": False},
        # Both endpoints are visible; the top of the arc crosses the title band.
        {"center": [300, 175], "radius": 80, "start": math.pi, "sweep": math.pi},
    ],
)
def test_unobservable_arcs_cannot_confirm_the_ratio(change):
    state = {
        "seconds": 2,
        "geometry": {"outer": {**arc(90, 0, 0.8), **change}, "inner": arc(30, 0, 0.8)},
    }
    assert (
        scene_geometry.check([requirement()], state)[0]["kind"] == "geometry_unobserved"
    )


def test_offstage_arc_reports_drawn_bounds_and_overflow():
    outer = {**arc(600, -math.pi / 2, 0.2), "center": [430, 470]}
    inner = {**outer, "radius": 200}
    state = {"seconds": 2, "geometry": {"outer": outer, "inner": inner}}
    (row,) = scene_geometry.check([requirement()], state)
    assert row["kind"] == "geometry_unobserved"
    assert row["object_id"] == "outer"
    assert row["problem_code"] == "arc_outside_stage"
    assert row["stage_bounds"] == [0, 128, 1280, 560]
    assert row["drawn_bounds"] == pytest.approx(
        [430, -130, 549.2016, -118.040], abs=0.001
    )
    assert row["overflow_px"] == {"top": 258}
    assert "258" in row["evidence"]
    fit = row["arc_pair_fit"]
    assert fit["anchor_px"] == [430, 470]
    assert fit["object_ids"] == ["outer", "inner"]
    assert fit["scale_at_anchor"] == pytest.approx(0.565)  # inset by 3 px
    assert fit["translation_px"] is None
    assert "0.565" in row["evidence"]
    outer["radius"], inner["radius"] = 240, 80
    assert scene_geometry.check([requirement()], state) == []


def test_pair_fit_accounts_for_both_arcs_and_keeps_the_expected_ratio():
    # One arc spills above the stage while the other reaches below it.
    # The longer radius alone does not determine the allowed common scale.
    outer = {**arc(400, -math.pi / 2, 0.2), "center": [430, 390], "stroke_width_px": 8}
    inner = {**arc(300, math.pi / 2, 0.2), "center": [430, 500], "stroke_width_px": 8}
    row = {**requirement(), "ratio": 4 / 3}
    state = {"seconds": 2, "geometry": {"outer": outer, "inner": inner}}
    (issue,) = scene_geometry.check([row], state)
    hint = issue["arc_pair_fit"]
    assert hint["inset_px"] == 5
    scale = hint["scale_at_anchor"]
    assert 0 < scale <= (560 - 5 - 390) / (800 - 390)
    cx, cy = hint["anchor_px"]
    for item in state["geometry"].values():
        x, y = item["center"]
        item.update(
            center=[cx + scale * (x - cx), cy + scale * (y - cy)],
            radius=item["radius"] * scale,
        )
    assert scene_geometry.check([row], state) == []


def test_pair_can_instead_translate_both_arcs_and_an_incomplete_pair_has_no_hint():
    outer = {**arc(40, math.pi, math.pi), "center": [640, 150]}
    inner = {**arc(20, math.pi, math.pi), "center": [640, 150]}
    row = {**requirement(), "ratio": 2}
    state = {"seconds": 2, "geometry": {"outer": outer, "inner": inner}}
    (issue,) = scene_geometry.check([row], state)
    dx, dy = issue["arc_pair_fit"]["translation_px"]
    assert dx == 0 and dy >= 18
    for item in state["geometry"].values():
        item["center"] = [640 + dx, 150 + dy]
    assert scene_geometry.check([row], state) == []
    outer["center"] = [640, 150]
    state["geometry"].pop("inner")
    (error,) = scene_geometry.check([row], state)
    assert "arc_pair_fit" not in error


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"type": "ellipse"}, "arc_wrong_type"),
        ({"clipped": True}, "arc_clipped"),
        ({"alpha": 0.4}, "arc_faded"),
        ({"solid": False}, "arc_stroke_unsupported"),
    ],
)
def test_arc_feedback_distinguishes_unobservable_causes(change, code):
    state = {
        "seconds": 2,
        "geometry": {"outer": {**arc(90, 0, 0.8), **change}, "inner": arc(30, 0, 0.8)},
    }
    (row,) = scene_geometry.check([requirement()], state)
    assert (row["kind"], row["problem_code"], row["object_id"]) == (
        "geometry_unobserved",
        code,
        "outer",
    )
    state["geometry"].pop("outer")
    assert (
        scene_geometry.check([requirement()], state)[0]["problem_code"] == "arc_missing"
    )


@pytest.mark.parametrize(
    "fields",
    [
        {"arcs": ["outer", "outer"]},
        {"arcs": ["outer"]},
        {"ratio": 0},
        {"ratio": math.inf},
        {"ratio": False},
    ],
)
def test_invalid_arc_contract_is_rejected(fields):
    with pytest.raises(VideoError, match="arc_length_ratio"):
        scene_geometry.validate([{**requirement(), **fields}], 4)
