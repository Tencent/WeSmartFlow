"""A later shot reuses already introduced conditions without repeating a lesson."""

from services.explainer_video.lab.director.reviews import shot_review
from services.explainer_video.lab.director.stages.editorial import aesthetic


def story():
    return {
        "shots": [
            {
                "id": "setup",
                "duration": 10,
                "captions": [
                    {
                        "start": 0,
                        "end": 10,
                        "zh": "本例只讨论保持液态的升温。",
                        "en": "This example stays in the liquid phase.",
                    }
                ],
                "education": {"explanation": "Define the operating range."},
                "private_notes": "a hidden answer",
            },
            {
                "id": "comparison",
                "duration": 10,
                "must_see": "两组实际对照均完整可见",
                "captions": [],
            },
            {
                "id": "later",
                "duration": 10,
                "captions": [
                    {
                        "start": 0,
                        "end": 10,
                        "zh": "这只是后面才说的限制",
                        "en": "A later qualification.",
                    }
                ],
            },
        ],
        "narrative_design": {
            "audience_prior": "观众理解比例",
            "change_in_understanding": "a hidden teaching answer",
        },
    }


def test_only_preceding_visible_script_is_context_not_hidden_notes_or_future_claims():
    data = story()
    spec = shot_review.contract(data["shots"][1], data, aesthetic())
    context = spec["preceding_visible_context"]
    assert len(context["shots"]) == 1 and context["shots"][0]["shot_id"] == "setup"
    assert "保持液态" in context["shots"][0]["captions"][0]["zh"]
    assert "hidden" not in str(context) and "later" not in str(context)
    assert "not proof" in context["scope"]


def test_first_shot_has_no_invented_established_conditions_and_review_considers_applicability():
    data = story()
    data["shots"][0]["must_see"] = "开场实验条件可见"
    spec = shot_review.contract(data["shots"][0], data, aesthetic())
    assert spec["preceding_visible_context"]["shots"] == []
    prompt = shot_review.prompt(spec, [], [])
    assert "不把每条limitations都机械变成每镜必填字幕" in prompt
    assert "前镜尚未实际渲染" in prompt
