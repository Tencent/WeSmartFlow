"""Explicit geometry is measured from components that actually draw the objects."""

import pytest

from services.explainer_video import VideoError
from services.explainer_video.lab.director.checks import scene_geometry as geometry


def entity(kind, **values):
    return {"type": kind, "alpha": 1, **values}


def test_point_on_segment_uses_the_drawn_segment_and_its_visibility():
    relation = {
        "id": "point-on-line",
        "relation": "point_on_segment",
        "point": "marker",
        "segment": "line",
        "when": [1, 3],
    }
    segment = entity("segment", points=[[100, 200], [200, 250]])
    marker = entity("point", point=[160, 230])
    state = {"seconds": 2, "geometry": {"line": segment, "marker": marker}}
    geometry.validate([relation], 4)
    assert geometry.check([relation], state) == []

    segment["points"][1] = [140, 220]
    (error,) = geometry.check([relation], state)
    assert error["problem_code"] == "point_off_segment"
    assert error["gap_px"] == pytest.approx(500**0.5)

    segment["anchor_visible"] = False
    (error,) = geometry.check([relation], state)
    assert error["kind"] == "geometry_unobserved"

    state["seconds"] = 3
    assert geometry.check([relation], state) == []
    with pytest.raises(VideoError, match="distinct stable point and segment IDs"):
        geometry.validate([{**relation, "point": "line"}], 4)


def test_point_on_curve_measures_adjacent_drawn_samples():
    relation = {
        "id": "point-on-graph",
        "relation": "point_on_curve",
        "point": "marker",
        "curve": "graph",
        "when": [1, 3],
    }
    curve = entity(
        "curve", points=[[100, 300], [200, 200], [300, 300]], stroke_visible=True
    )
    marker = entity("point", point=[150, 250])
    state = {"seconds": 2, "geometry": {"graph": curve, "marker": marker}}
    geometry.validate([relation], 4)
    assert geometry.check([relation], state) == []

    marker["point"] = [200, 300]
    (error,) = geometry.check([relation], state)
    assert error["problem_code"] == "point_off_curve"
    assert error["gap_px"] == pytest.approx(5000**0.5)

    curve["stroke_visible"] = False
    (error,) = geometry.check([relation], state)
    assert error["problem_code"] == "curve_unobserved"
    with pytest.raises(VideoError, match="distinct stable point and curve IDs"):
        geometry.validate([{**relation, "point": "graph"}], 4)


def test_two_sample_model_curve_is_a_segment_for_incidence():
    relation = {
        "id": "marker-on-chord",
        "relation": "point_on_segment",
        "point": "marker",
        "segment": "chord",
        "when": [1, 3],
    }
    chord = entity("curve", points=[[100, 200], [300, 300]], stroke_visible=True)
    marker = entity("point", point=[200, 250])
    state = {"seconds": 2, "geometry": {"chord": chord, "marker": marker}}
    assert geometry.check([relation], state) == []
    chord["stroke_visible"] = False
    assert geometry.check([relation], state)[0]["kind"] == "geometry_unobserved"
    chord.update(stroke_visible=True, points=[[100, 200], [200, 250], [300, 200]])
    assert geometry.check([relation], state)[0]["kind"] == "geometry_unobserved"


def test_point_inside_polygon_is_not_the_bounding_box_test():
    polygon = [[0, 0], [10, 0], [0, 10]]
    assert geometry.contains([2, 2], polygon)
    assert geometry.contains([5, 5], polygon)  # boundary included
    assert not geometry.contains([8, 8], polygon)  # inside bbox, outside triangle


def test_declared_region_uses_actual_drawn_coordinates_and_rejects_missing_ids():
    requirements = [
        {
            "id": "containment",
            "relation": "inside",
            "region": "domain",
            "points": ["input"],
            "when": [2, 6],
            "convex": True,
        }
    ]
    state = {
        "seconds": 3,
        "geometry": {
            "domain": entity("region", vertices=[[0, 0], [10, 0], [0, 10]]),
            "input": entity("point", point=[8, 8]),
        },
    }
    bad = geometry.check(requirements, state)
    assert (
        bad[0]["kind"] == "geometry_violation"
        and bad[0]["requirement_id"] == "containment"
    )
    state["geometry"]["input"]["point"] = [2, 2]
    assert geometry.check(requirements, state) == []
    state["geometry"].pop("input")
    assert geometry.check(requirements, state)[0]["kind"] == "geometry_unobserved"
    state["seconds"] = 1
    assert geometry.check(requirements, state) == []


def test_nonconvex_declared_domain_and_invisible_evidence_do_not_pass():
    decl = [
        {
            "id": "relation",
            "relation": "inside",
            "region": "r",
            "points": ["p"],
            "when": [0, 4],
            "convex": True,
        }
    ]
    state = {
        "seconds": 2,
        "geometry": {
            "r": entity(
                "region", vertices=[[0, 0], [10, 0], [4, 4], [10, 10], [0, 10]]
            ),
            "p": entity("point", point=[2, 2]),
        },
    }
    assert any(r["kind"] == "geometry_violation" for r in geometry.check(decl, state))
    state["geometry"]["r"] = entity(
        "region", vertices=[[0, 0], [10, 0], [10, 10], [0, 10]], alpha=0.3
    )
    assert geometry.check(decl, state)[0]["kind"] == "geometry_unobserved"


def test_plan_rejects_invalid_ranges_and_duplicate_relation_ids():
    row = {
        "id": "relation",
        "relation": "inside",
        "region": "r",
        "points": ["p"],
        "when": [1, 4],
    }
    geometry.validate([row], 5)
    with pytest.raises(VideoError):
        geometry.validate([row, row], 5)
    with pytest.raises(VideoError):
        geometry.validate([{**row, "when": [4, 1]}], 5)
    with pytest.raises(VideoError):
        geometry.validate([{**row, "points": ["p", "p"]}], 5)


@pytest.mark.parametrize(
    "vertices",
    [
        [[0, 0], [4, 0], [8, 0]],
        [[0, 0], [10, 10], [0, 10], [10, 0]],
    ],
)
def test_degenerate_and_self_intersecting_domains_cannot_support_containment(vertices):
    row = [
        {
            "id": "inside",
            "relation": "inside",
            "region": "r",
            "points": ["p"],
            "when": [0, 4],
        }
    ]
    state = {
        "seconds": 2,
        "geometry": {
            "r": entity("region", vertices=vertices),
            "p": entity("point", point=[1, 1]),
        },
    }
    assert geometry.check(row, state)[0]["kind"] == "geometry_violation"


def test_ratio_matches_rendered_lengths_without_trusting_labels():
    requirement = {
        "id": "distance-ratio",
        "relation": "length_ratio",
        "segments": ["short", "long"],
        "ratio": 0.25,
        "when": [1, 4],
    }
    geometry.validate([requirement], 5)
    for invalid in (0, float("inf"), True):
        with pytest.raises(VideoError, match="positive finite ratio"):
            geometry.validate([{**requirement, "ratio": invalid}], 5)

    state = {
        "seconds": 2,
        "geometry": {
            "short": entity("dimension", points=[[100, 300], [180, 300]]),
            "long": entity("segment", points=[[180, 300], [500, 300]]),
        },
    }
    assert geometry.check([requirement], state) == []
    state["geometry"]["short"]["points"][1] = [420, 300]
    (issue,) = geometry.check([requirement], state)
    assert issue["kind"] == "geometry_violation" and issue["actual_ratio"] == 1
    state["geometry"]["long"]["clipped"] = True
    assert geometry.check([requirement], state)[0]["kind"] == "geometry_unobserved"


def test_the_saved_jensen_domain_failure_is_detected_by_the_generic_checker():
    import math

    vertices = [
        [
            1.55
            + 1.25 * math.cos(k / 28 * math.tau)
            + 0.18 * math.cos(2 * k / 28 * math.tau),
            1.45
            + 1.05 * math.sin(k / 28 * math.tau)
            + 0.12 * math.sin(2 * k / 28 * math.tau),
        ]
        for k in range(28)
    ]
    # Apply the same affine pixel conversion as a renderer, so the half-pixel
    # tolerance cannot turn a data-space violation into an accepted point.
    pixel = lambda p: [150 + 120 * p[0], 500 - 80 * p[1]]  # noqa: E731
    state = {
        "seconds": 6,
        "geometry": {"domain": entity("region", vertices=[pixel(p) for p in vertices])},
    }
    for ident, p in zip(("a", "b", "c"), ((0.5, 0.6), (2.6, 1.2), (1.6, 2.2))):
        state["geometry"][ident] = entity("point", point=pixel(p))
    rows = [
        {
            "id": "inputs",
            "relation": "inside",
            "region": "domain",
            "points": ["a", "b", "c"],
            "when": [5, 10],
            "convex": True,
        }
    ]
    issues = geometry.check(rows, state)
    assert len(issues) == 1 and issues[0]["point_id"] == "a"


def test_board_geometry_is_in_the_rendered_contract_and_changes_the_render_identity(
    tmp_path,
):
    from copy import deepcopy
    from test_board_stage import ready_board
    from services.explainer_video.lab.director.stages.session import DirectorSession
    from services.explainer_video.lab.director.render.canvas import identity
    from test_director_film import SOURCE

    session, _ = ready_board(tmp_path)
    original = deepcopy(session.state["storyboard"])
    sid = original["shots"][0]["shot_id"]
    before = identity(session.director.shot(sid), SOURCE)
    original["shots"][0]["geometry"] = [
        {
            "id": "containment",
            "relation": "inside",
            "region": "domain",
            "points": ["input"],
            "when": [2, 4],
            "convex": True,
        }
    ]
    session.set_storyboard(
        original["shots"],
        theme=original["theme"],
        theme_reason=original["theme_reason"],
    )
    reloaded = DirectorSession(session.folder)
    assert reloaded.shot(sid)["geometry"][0]["region"] == "domain"
    assert identity(reloaded.shot(sid), SOURCE) != before
    assert not session.storyboard_ready() or not session.state.get(
        "storyboard_required"
    )
