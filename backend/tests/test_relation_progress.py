from services.explainer_video.lab.director.core.relation_progress import observe


def test_one_relation_can_be_fixed_while_a_second_regresses_and_neither_is_hidden():
    requirements = [
        {"id": "inside", "when": [1, 4]},
        {"id": "comparison", "when": [1, 4]},
    ]
    state = {}
    observe(
        state,
        "s1",
        "v1",
        requirements,
        [
            {"id": "inside", "status": "passed", "seconds": 2},
            {"id": "comparison", "status": "failed", "seconds": 2},
        ],
    )
    result = observe(
        state,
        "s1",
        "v2",
        requirements,
        [
            {
                "id": "inside",
                "status": "unobserved",
                "seconds": 2,
                "evidence": "域消失",
            },
            {"id": "comparison", "status": "passed", "seconds": 2},
        ],
    )
    assert {row["id"]: row["status"] for row in result["current"]} == {
        "inside": "unobserved",
        "comparison": "passed",
    }
    assert result["regressions"][0]["requirement_id"] == "inside"
    assert state["relation_progress"]["s1"]["inside"]["passed"]["identity"] == "v1"
    assert state["relation_progress"]["s1"]["comparison"]["passed"]["identity"] == "v2"
