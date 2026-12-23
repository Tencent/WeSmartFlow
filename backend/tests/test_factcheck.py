"""Fact binding: on-screen years, percentages and counts must come from cited source text."""

from services.explainer_video.lab.director.checks import factcheck as fc

SOURCES = {
    "rt2": {
        "title": "RT-2: Vision-Language-Action Models",
        "url": "https://arxiv.org/abs/2307.15818",
        "text": "improved performance on previously unseen scenarios by the robot, from RT-1\u2019s 32% to 62%. "
        "The corpus contains approximately 130,000 episodes collected over 17 months.",
    },
    "gr2": {
        "title": "Gemini Robotics 2",
        "url": "https://deepmind.google/models/gemini-robotics/",
        "text": "Our most advanced vision-language-action model (VLA) that converts vision and language input into motor control",
    },
}
FACTS = {
    "f2": {
        "claim": "RT-2 泛化成功率从 32% 提升到 62%",
        "source_id": "rt2",
        "quote": "from RT-1\u2019s 32% to 62%",
    },
    "f4": {
        "claim": "约 13 万次演示",
        "source_id": "rt2",
        "quote": "approximately 130,000 episodes collected over 17 months",
    },
    "f10": {
        "claim": "Gemini Robotics 2 是最先进的 VLA",
        "source_id": "gr2",
        "quote": "Our most advanced vision-language-action model (VLA)",
    },
}
EVIDENCE = fc.numbers(fc.evidence_text(FACTS, SOURCES))


def kinds(text, **kw):
    return [
        (i["kind"], i["why"])
        for i in fc.unsupported(text, EVIDENCE, this_year=2026, **kw)
    ]


def test_a_year_no_cited_source_gives_is_reported_but_arxiv_and_current_years_pass():
    assert kinds("VLA · 2023 → 2025") == [
        ("year", "not_in_evidence")
    ]  # 2023 from arXiv 2307, 2025 from nowhere
    assert kinds("截至 2026 年") == []  # the film's own as-of year


def test_a_difference_of_two_percentages_written_as_a_percent_rise_is_named_as_percentage_points():
    issues = fc.unsupported("+30%", EVIDENCE, this_year=2026)
    assert (
        issues[0]["why"] == "percentage_points"
        and "30 个百分点" in issues[0]["evidence"]
    )
    assert kinds("+30 个百分点") == [] and kinds("成功率从 32% 涨到 62%") == []
    assert kinds("成功率达到 65%") == [("percent", "not_in_evidence")]


def test_latex_escaped_percent_in_source_is_valid_evidence_but_nearby_value_is_not():
    facts = {"f1": {"source_id": "paper", "quote": r"The share was 87.9\%."}}
    story = {"shots": [{"id": "s4", "must_see": "样本占比 87.9%"}]}
    assert fc.story_issues(story, facts) == []
    story["shots"][0]["must_see"] = "样本占比 88.9%"
    assert "s4" in fc.story_issues(story, facts)[0]
    assert fc.unsupported(r"88.9\%", fc.evidence_text(facts))


def test_counts_with_a_magnitude_word_match_digits_in_the_source_and_metres_are_not_counts():
    assert kinds("13 万次演示") == [] and kinds("130K episodes") == []
    assert kinds("20 万次演示") == [("count", "not_in_evidence")]
    assert kinds("the ship was 140 m long") == []


def test_values_marked_as_an_example_only_have_their_years_checked():
    assert kinds("例如占用 60%") == []
    assert kinds("示意：1999 年占用 60%") == [("year", "not_in_evidence")]


def test_screen_check_skips_live_readouts_and_a_mixing_split_but_not_a_signed_delta():
    states = [
        {
            "seconds": 2,
            "labels": [
                {"text": "机器人数据占比", "alpha": 1},
                {"text": "80%", "alpha": 1},
                {"text": "20%", "alpha": 1},
                {"text": "43.3 %", "alpha": 1, "role": "readout"},
                {"text": "+30%", "alpha": 1},
                {"text": "1999", "alpha": 1, "role": "readout"},
            ],
        }
    ]
    captions = [
        {"start": 0, "end": 3, "zh": "从 2023 到 2025", "en": "From 2023 to 2025"}
    ]
    found = fc.screen_issues(states, captions, EVIDENCE)
    texts = sorted(i["text"] for i in found)
    assert texts == ["+30%", "1999", "从 2023 到 2025"]
    assert all(i["kind"] == "unsupported_number" for i in found)


def test_a_fact_claim_may_not_add_a_year_its_source_lacks():
    bad = {**FACTS["f10"], "claim": "截至 2025 年，Gemini Robotics 2 是最先进的 VLA"}
    assert fc.fact_issues(bad, SOURCES["gr2"])
    assert fc.fact_issues(FACTS["f2"], SOURCES["rt2"]) == []


def test_story_check_lists_every_unbacked_figure_with_its_shot_and_place():
    story = {
        "shots": [
            {
                "id": "s6",
                "must_see": "两根柱 32% → 62%",
                "captions": [
                    {
                        "start": 0,
                        "end": 4,
                        "zh": "成功率提升 30%",
                        "en": "Up 30 percentage points",
                    }
                ],
            },
            {
                "id": "s7",
                "must_see": "时间轴 2023→2025",
                "captions": [
                    {
                        "start": 0,
                        "end": 4,
                        "zh": "这条线还在走",
                        "en": "The line continues",
                    }
                ],
            },
        ]
    }
    rows = fc.story_issues(story, FACTS, SOURCES)
    assert any(r.startswith("s6 caption 0 zh") and "百分点" in r for r in rows)
    assert any(r.startswith("s7 must_see") and "2025" in r for r in rows)
    assert len(rows) == 2
