"""The same arc-length ratio can hold with or without a physically attached trace."""

import math

import pytest

from services.explainer_video import VideoError
from services.explainer_video.lab.director.checks import scene_geometry


def coincidence(first, second):
    return {
        "id": "trace-attachment",
        "relation": "coincident",
        "anchors": [
            {"object": first[0], "at": first[1]},
            {"object": second[0], "at": second[1]},
        ],
        "when": [1, 3],
    }


def circular_arc(radius, start, sweep):
    return {
        "type": "arc",
        "center": [640, 360],
        "radius": radius,
        "start": start,
        "sweep": sweep,
        "alpha": 1,
        "solid": True,
    }


def test_detached_traces_fail_attachment_even_when_lengths_keep_their_ratio():
    ratio = {
        "id": "length-compare",
        "relation": "arc_length_ratio",
        "arcs": ["outer", "inner"],
        "ratio": 3,
        "when": [1, 3],
    }
    attach = coincidence(("outer", "end"), ("pointer", "start"))
    tip = [640 + 90 * math.cos(-0.2), 360 + 90 * math.sin(-0.2)]
    objects = {
        "outer": circular_arc(90, -math.pi / 2, 0.2),
        "inner": circular_arc(30, -math.pi / 2, 0.2),
        "pointer": {"type": "segment", "points": [tip, [640, 360]], "alpha": 1},
    }
    state = {"seconds": 2, "geometry": objects}
    scene_geometry.validate([ratio, attach], 4)
    assert scene_geometry.check([ratio], state) == []
    (issue,) = scene_geometry.check([ratio, attach], state)
    assert issue["problem_code"] == "anchors_apart"
    assert issue["requirement_id"] == "trace-attachment"
    assert issue["positions_px"][1] == tip
    assert issue["gap_px"] == pytest.approx(90 * math.sqrt(2 - 2 * math.sin(0.4)))

    objects["outer"]["start"], objects["outer"]["sweep"] = 0, -0.2
    objects["inner"]["start"], objects["inner"]["sweep"] = math.pi, -0.2
    assert scene_geometry.check([ratio, attach], state) == []


def test_arc_start_uses_visible_origin_and_respects_window():
    attach = coincidence(("trace", "start"), ("marker", "point"))
    objects = {
        "trace": circular_arc(90, 0, -0.4),
        "marker": {"type": "point", "point": [730, 360], "alpha": 1},
    }
    state = {"seconds": 2, "geometry": objects}
    assert scene_geometry.check([attach], state) == []
    objects["marker"]["alpha"] = 0.5
    (issue,) = scene_geometry.check([attach], state)
    assert (issue["kind"], issue["object_id"], issue["anchor_at"]) == (
        "geometry_unobserved",
        "marker",
        "point",
    )
    objects["marker"]["alpha"] = 1
    objects["marker"]["anchor_visible"] = False
    assert (
        scene_geometry.check([attach], state)[0]["problem_code"] == "anchor_unobserved"
    )
    state["seconds"] = 3
    assert scene_geometry.check([attach], state) == []


@pytest.mark.parametrize(
    "invalid",
    [
        {"anchors": [{"object": "trace", "at": "end"}]},
        {
            "anchors": [
                {"object": "trace", "at": "end"},
                {"object": "trace", "at": "start"},
            ]
        },
        {
            "anchors": [
                {"object": "trace", "at": "center"},
                {"object": "marker", "at": "point"},
            ]
        },
        {
            "anchors": [
                {"object": "trace", "at": "end", "optional": True},
                {"object": "marker", "at": "point"},
            ]
        },
        {
            "anchors": [
                {"object": "Trace", "at": "end"},
                {"object": "marker", "at": "point"},
            ]
        },
        {"ratio": 1},
    ],
)
def test_coincidence_contract_rejects_missing_or_ambiguous_anchors(invalid):
    attach = coincidence(("trace", "start"), ("marker", "point"))
    with pytest.raises(VideoError, match="geometry.coincident"):
        scene_geometry.validate([{**attach, **invalid}], 4)
