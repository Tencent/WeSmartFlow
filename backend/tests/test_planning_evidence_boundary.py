"""Planning validates numerical evidence without requiring duplicate declarations."""

import pytest

from services.explainer_video.lab.director.stages.storyboard import (
    planning_notes,
    prompt,
)
from services.explainer_video.lab.director.stages.editorial import aesthetic


def test_planning_separates_calculated_quantities_from_yet_unrendered_consumers():
    messages = prompt(
        {"shots": []},
        {"theme": "light", "theme_reason": "clear comparison", "shots": []},
        {},
        aesthetic(),
    )
    text = "\n".join(m["content"] for m in messages)
    assert "真实求值证据" in text and "重复的内部等式" in text
    assert "实际数值错误" in text and "仍应阻塞" in text
    assert "不要求重复常量图元" in text


def test_ratio_window_during_a_transition_is_flagged_for_plan_review():
    shot = {
        "shot_id": "s2",
        "visual_states": [
            {
                "start": 16,
                "end": 22,
                "complete_at": 20,
                "focus": "支点与两段新距离",
                "visible": ["两条尺寸线"],
            },
        ],
        "geometry": [
            {"id": "settled-ratio", "relation": "length_ratio", "when": [16, 22]},
        ],
    }
    notes = planning_notes({"shots": [shot]})
    assert len(notes) == 1 and notes[0]["kind"] == "ratio_before_state_complete"
    assert notes[0]["shot_id"] == "s2" and notes[0]["requirement_id"] == "settled-ratio"
    shot["geometry"][0]["when"] = [20, 22]
    assert planning_notes({"shots": [shot]}) == []


@pytest.mark.parametrize(
    ("relation", "ids"),
    [
        ("length_ratio", "segments"),
        ("arc_length_ratio", "arcs"),
    ],
)
def test_ratio_window_covers_the_stable_state_until_exit(relation, ids):
    shot = {
        "shot_id": "s2",
        "visual_states": [
            {
                "start": 16,
                "end": 22,
                "complete_at": 20,
                "focus": "两段力臂比例",
                "visible": ["两条尺寸线 short / long"],
            },
        ],
        "geometry": [
            {
                "id": "settled-ratio",
                "relation": relation,
                ids: ["short", "long"],
                "when": [20, 21],
            },
        ],
    }
    context_kinds = ["arc_attachment_review"] if relation == "arc_length_ratio" else []
    assert [row["kind"] for row in planning_notes({"shots": [shot]})] == [
        *context_kinds,
        "ratio_ends_before_state",
    ]
    shot["visual_states"][0]["visible"] = ["另一组尺寸线 short-next / long-next"]
    assert [row["kind"] for row in planning_notes({"shots": [shot]})] == context_kinds
    shot["visual_states"][0]["visible"] = ["两条尺寸线 short / long"]
    shot["geometry"][0]["when"] = [20, 22]
    assert [row["kind"] for row in planning_notes({"shots": [shot]})] == context_kinds


def test_planner_and_drawing_worker_can_find_the_same_arc_length_contract():
    from services.explainer_video.lab.director.stages.parallel import worker_system
    from services.explainer_video.lab.director.paths import DOCS

    review = prompt(
        {"shots": []},
        {"theme": "light", "theme_reason": "clear", "shots": []},
        {},
        aesthetic(),
    )
    for instructions in (
        (DOCS / "visual_commission.md").read_text(),
        "\n".join(m["content"] for m in review),
        worker_system("example"),
    ):
        assert "arc_length_ratio" in instructions and "A.ring" in instructions
