"""Sound plugin (11-05): the agent's score after the pictures, validation, deterministic synthesis, checks, composer loop."""

import asyncio
import json
from types import SimpleNamespace

import numpy as np

from services.explainer_video.lab.director.sound import score as S, synth, checks
from services.explainer_video.lab.director.sound.compose import compose, soundtrack

STORY = {
    "title": "t",
    "sound_design": {"music": "ambient", "gain": 0.1, "bpm": 70},
    "shots": [
        {
            "id": "a",
            "duration": 6,
            "action_timeline": [
                {"at": 0, "action": "start"},
                {"at": 3, "action": "box appears"},
            ],
            "captions": [
                {"start": 0, "end": 3, "zh": "一"},
                {"start": 3, "end": 6, "zh": "二"},
            ],
        },
        {
            "id": "b",
            "duration": 5,
            "action_timeline": [{"at": 1.5, "action": "arrow grows"}],
            "captions": [{"start": 0, "end": 5, "zh": "三"}],
        },
    ],
}


def good(**over):
    raw = {
        "rationale": "light",
        "key": "E",
        "mode": "major",
        "tempo": 104,
        "master": 0.12,
        "sections": [
            {
                "shot_id": "a",
                "chords": ["I", "vi"],
                "energy": [0.3, 0.4],
                "layers": ["keys", "bass", "melody", "shaker"],
                "pattern": "bounce",
            },
            {
                "shot_id": "b",
                "chords": ["IV", "I"],
                "energy": [0.4, 0.45],
                "layers": ["keys", "melody", "pluck"],
                "pattern": "arpeggio",
            },
        ],
        "theme": [[3, 0.5], [5, 0.5], [6, 1], [5, 1], [1, 1]],
        "cues": [
            {"shot_id": "a", "time": 3.1, "sound": "reveal", "event": "box appears"},
            {"shot_id": "b", "time": 1.5, "sound": "whoosh", "event": "arrow grows"},
        ],
        "intro": {"motif": "rise"},
        "outro": {"motif": "fall"},
    }
    raw.update(over)
    return raw


def test_validation_explains_what_to_fix_and_ties_cues_to_visible_events():
    score, errors = S.validate(good(), STORY)
    assert (
        errors == []
        and [c["at"] for c in score["cues"]] == [3.1, 7.5]
        and score["cues"][0]["event"] == "box appears"
    )
    _, errors = S.validate(
        good(
            key="H",
            tempo=300,
            cues=[
                {"shot_id": "a", "time": 1.4, "sound": "tick"},
                {"shot_id": "b", "time": 1.5, "sound": "boom"},
            ],
            sections=[
                {
                    "shot_id": "a",
                    "chords": ["IX"],
                    "energy": [2, 0],
                    "layers": ["drums"],
                    "pattern": "x",
                }
            ],
        ),
        STORY,
    )
    text = " | ".join(errors)
    for part in (
        "key",
        "tempo",
        "没有 sections：b",
        "chords",
        "energy",
        "layers",
        "pattern",
        "没有可见事件",
        "sound",
    ):
        assert part in text, part


def test_house_style_light_cheerful_is_enforced():
    # Admin 11-05: light, cheerful easy-listening for every film (docs/sound_style.json)
    _, errors = S.validate(
        good(
            mode="dorian",
            tempo=70,
            theme=[[1, 3], [2, 3]],
            sections=[
                {
                    "shot_id": "a",
                    "chords": ["I"],
                    "energy": [0.3, 0.3],
                    "layers": ["pad"],
                    "pattern": "sustain",
                },
                {
                    "shot_id": "b",
                    "chords": ["I"],
                    "energy": [0.3, 0.3],
                    "layers": ["pad"],
                    "pattern": "sustain",
                },
            ],
        ),
        STORY,
    )
    text = " | ".join(errors)
    for part in ("mode", "tempo", "theme", "melody 只覆盖", "律动声部"):
        assert part in text, part
    assert (
        "轻松愉快" in S.prompt(STORY)
        and "dorian" not in S.prompt(STORY).split("可选值")[1].split("\n")[0]
    )


def test_prompt_gives_ranges_and_events_but_no_values_to_copy():
    text = S.prompt(STORY)
    assert "box appears" in text and "92–120" in text and '"tempo":…' in text
    assert (
        "70" not in text.split("可选值")[0]
    )  # the script's bpm/gain are not shown as numbers to copy


def test_synthesis_is_deterministic_and_checks_flag_an_abrupt_change():
    score, _ = S.validate(good(), STORY)
    a, cues = synth.render_body(score, STORY)
    b, _ = synth.render_body(score, STORY)
    assert (
        np.array_equal(a, b)
        and a.shape == (round(11 * synth.RATE), 2)
        and np.max(np.abs(a)) <= synth.PEAK + 1e-6
    )
    stats = checks.measure(a, STORY, cues)
    assert checks.problems(stats) == [] and stats["cues"] == 2
    loud, _ = S.validate(
        good(
            sections=[
                {
                    "shot_id": "a",
                    "chords": ["i"],
                    "energy": [0.05, 0.05],
                    "layers": ["pad"],
                    "pattern": "sustain",
                },
                {
                    "shot_id": "b",
                    "chords": ["i"],
                    "energy": [1, 1],
                    "layers": ["keys", "bass", "melody", "pluck", "pulse", "shaker"],
                    "pattern": "arpeggio",
                },
            ],
            cues=[],
        ),
        STORY,
    )
    samples, cues = synth.render_body(loud, STORY)
    assert any(
        "音量突变" in p for p in checks.problems(checks.measure(samples, STORY, cues))
    )


def test_a_score_without_music_or_cues_is_silence_and_idents_follow_the_key(tmp_path):
    quiet = {**STORY, "sound_design": {"music": "none"}}
    record = soundtrack(quiet, tmp_path / "s.wav")
    assert (
        record["peak"] < 1e-6
        and record["score"]["fallback"]
        and record["sound_identity"]
    )
    score, _ = S.validate(good(), STORY)
    intro = synth.render_ident(score, 3.0, "intro")
    assert intro.shape == (3 * synth.RATE, 2) and np.max(np.abs(intro)) > 0.01


class Composer:
    def __init__(self, answers):
        self.answers, self.prompts, self.model_name = list(answers), [], "fake-composer"

    async def async_think(self, messages, config=None):
        self.prompts.append(messages[-1]["content"])
        content = self.answers.pop(0)
        return SimpleNamespace(
            content=content,
            usage={"prompt_tokens": 10},
            finish_reason="stop",
            metadata={},
            is_error=False,
        )


def test_composer_revises_from_the_errors_then_accepts(tmp_path):
    llm = Composer(
        [
            json.dumps(
                good(
                    cues=[{"shot_id": "a", "time": 1.4, "sound": "tick", "event": "x"}]
                )
            ),
            json.dumps(good()),
        ]
    )
    score, report = asyncio.run(compose(tmp_path, STORY, {}, llm))
    assert (
        len(llm.prompts) == 2
        and "没有可见事件" in llm.prompts[1]
        and score["key"] == "E"
        and not report.get("fallback")
    )
    saved = json.loads((tmp_path / "sound-score.json").read_text())
    assert (
        saved["score"]["mode"] == "major"
        and len(list(tmp_path.glob("sound-review-response-*.json"))) == 2
    )
    decisions = [
        json.loads(x) for x in (tmp_path / "decisions.jsonl").read_text().splitlines()
    ]
    assert [d["decision"] for d in decisions] == ["revise", "accept"]


def test_composer_falls_back_when_it_never_returns_a_valid_score(tmp_path):
    score, report = asyncio.run(
        compose(tmp_path, STORY, {}, Composer(["not json", "{}", "[]"]))
    )
    assert (
        report["fallback"]
        and score["fallback"]
        and "melody" in score["sections"][0]["layers"]
        and score["theme"]
    )


def test_theme_length_is_fitted_not_refused():
    # Smoke 11-05: three composer rounds failed only on summing the beats (6 and 4.5 instead of 4 or 8).
    six, errors = S._theme([[1, 1], [2, 1], [3, 1], [5, 1], [3, 1], [1, 1]])
    assert not errors and sum(b for _, b in six) == 8 and six[-1] == [0, 2]
    short, _ = S._theme([[1, 0.5], [3, 0.5], [5, 1], [0, 0], [6, 1.4]])
    assert sum(b for _, b in short) == 4 and [0, 0] not in short
    long_, _ = S._theme([[1, 2], [3, 2], [5, 2], [6, 2], [5, 2]])
    assert sum(b for _, b in long_) == 8 and len(long_) == 4
    assert S._theme([[1, 1], [0, 3]])[1]


def test_script_sound_hints_are_not_validated_and_the_story_is_not_changed():
    # v4 audit T6 + v5 smoke: refuse nothing, and never change the story (its key is the reviewed one).
    import copy
    from services.explainer_video.lab.director.stages.session import validate_story
    import sys
    import pathlib

    sys.path.insert(0, str(pathlib.Path(__file__).parent))
    from test_director_film import story as make_story

    story = make_story()
    story["sound_design"] = {"music": "jazz", "gain": "loud"}
    story["shots"][0]["sound_events"] = [{"time": 1, "kind": "chime", "gain": 0.1}]
    before = copy.deepcopy(story)
    validate_story(story)
    assert story == before
    assert S.fallback(story)["tempo"] >= S.STYLE["tempo"][0]
