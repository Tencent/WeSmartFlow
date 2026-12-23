"""Visual-stage failure paths. Fake reviewers cannot establish actual taste."""

import asyncio
import copy
import json

import pytest
from PIL import Image

from agent_core.llm.base import LLMResponse, StreamFinishEvent, ToolCallRequest
from services.explainer_video import VideoError
from services.explainer_video.lab.director.render.canvas import identity
from services.explainer_video.lab.director.stages.editorial import (
    EditorialSession,
    aesthetic,
)
from services.explainer_video.lab.director.checks.layout import inspect_layout
from services.explainer_video.lab.director.stages.session import DirectorSession
from services.explainer_video.lab.director.reviews import shot_review
from services.explainer_video.lab.director.stages.visual import VisualSession, run
from test_director_film import SOURCE, review
from test_editorial_agent import seed, story, verdict


def editorial_ready(folder):
    editorial = EditorialSession(folder, "A question")
    seed(editorial)
    editorial.set_story(story())
    editorial.save_review("science", verdict())
    editorial.save_review("story", verdict())
    editorial.submit()
    return editorial


def art(**changes):
    result = {
        "pass": True,
        "observations": ["Warm paper, consistent outlines and readable type."],
        "issues": [],
    }
    result.update(changes)
    return result


def prompt_text(messages):
    parts = []

    def walk(value):
        if isinstance(value, str):
            parts.append(value)
        elif isinstance(value, dict):
            [walk(v) for v in value.values()]
        elif isinstance(value, list):
            [walk(v) for v in value]

    walk(messages)
    return "\n".join(parts)


def shot_verdict(text, blocker=None):
    """Fixture reviewer answering the contract protocol, re-checking prior blockers."""
    import re

    match = re.search(r"需要复查的 blocker（[^）]*）：(.*)", text)
    previous = len(json.loads(match.group(1))) if match else 0
    count = re.search(r"must_see 共 (\d+) 条", text)
    count = int(count.group(1)) if count else 1
    data = {
        "perception": {
            "light_sources": "Sun upper right.",
            "shadows": "Shadow lower left, attached.",
            "rays_and_arrows": "None.",
            "contacts_and_scale": "Tree on ground.",
        },
        "observations": ["The wave reaches the observer."],
        "physical_consistency": {
            "consistent": True,
            "evidence": "Source, path and observer agree.",
        },
        "viewer_takeaway": {
            "belief": "The wave reaches the eye.",
            "correct": True,
            "evidence": "Matches the fact.",
        },
        "must_see": [
            {
                "index": i,
                "visible": True,
                "seconds": "2",
                "evidence": "The wave meets the eye.",
            }
            for i in range(count)
        ],
        "previous_blockers": [
            {
                "index": i,
                "status": "fixed",
                "evidence": "Resolved in the current frame.",
            }
            for i in range(previous)
        ],
        "issues": [],
        "pass": True,
    }
    if blocker:
        data.update(
            issues=[
                {
                    "severity": "blocker",
                    "rule": "hard_failure:1",
                    "seconds": "2",
                    "evidence": blocker,
                }
            ],
            **{"pass": False},
        )
    return data


def viewer_verdict(text, wrong=()):
    import re

    ids = list(dict.fromkeys(re.findall(r'"shot_id": "([a-z0-9-]+)"', text)))
    return {
        "takeaways": [
            {
                "shot_id": sid,
                "belief": "A viewer sees the wave reach the eye.",
                "correct": sid not in wrong,
                "evidence": "Fact f0.",
            }
            for sid in ids
        ],
        "pass": not wrong,
    }


def selected(session):
    session.select(
        [
            {"shot_id": sid, "reason": "Compare spatial arrangements."}
            for sid in ("beat-0", "beat-1")
        ]
    )


def make_preview(folder, shot, source):
    key = identity(shot, source)
    directory = folder / "shots" / shot["id"] / key[:16]
    directory.mkdir(parents=True, exist_ok=True)
    contact = directory / "contact.jpg"
    Image.new("RGB", (16, 16), "#f5f1e8").save(contact)
    return {
        "identity": key,
        "directory": str(directory),
        "contact": str(contact),
        "technical_pass": True,
        "worker": {"states": [{"seconds": 2, "state": {"x": 200}}]},
        "layout_issues": [],
        "motion": {"pass": True},
        "overflow": [],
        "caption_issues": [],
    }


async def no_calibration(*_):
    pass


def test_handover_rechecks_dual_review_evidence_when_facts_change(tmp_path):
    editorial = editorial_ready(tmp_path / "editorial")
    director = DirectorSession(tmp_path / "visual")
    director.accept_editorial_story(editorial)
    director.assert_story_reviewed()
    assert director.state["story_review"]["kind"] == "research_editorial"
    assert "taste_score" not in director.state["story_review"]
    fact = copy.deepcopy(editorial.state["facts"]["f0"])
    fact["limitations"] = "A narrower condition."
    editorial.add_fact(fact)
    with pytest.raises(VideoError, match="science"):
        director.assert_story_reviewed()
    with pytest.raises(VideoError, match="science"):
        director.accept_editorial_story(editorial)


def test_selection_cannot_drop_hero_or_swap_failed_test_set(tmp_path):
    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    with pytest.raises(VideoError, match="hero"):
        session.select(
            [
                {"shot_id": sid, "reason": "Different objects"}
                for sid in ("beat-1", "beat-2")
            ]
        )
    selected(session)
    with pytest.raises(VideoError, match="fixed"):
        session.select(
            [
                {"shot_id": sid, "reason": "Different objects"}
                for sid in ("beat-0", "beat-2")
            ]
        )
    with pytest.raises(VideoError, match="not a selected representative shot"):
        session.selected_shot("beat-5")


def test_contract_review_derives_pass_from_cited_blockers():
    shot = {
        "id": "beat-0",
        "duration": 10,
        "must_see": "Warm sunlit ground; faint blue shadow beside it",
        "captions": [],
    }
    spec = shot_review.contract(
        shot, {"shots": [shot], "visual_bible": {}}, aesthetic()
    )
    assert spec["must_see"] == ["Warm sunlit ground", "faint blue shadow beside it"]

    def seen(v=True):
        return [
            {"index": i, "visible": v, "seconds": "3", "evidence": "Seen."}
            for i in range(2)
        ]

    base = {
        "perception": {
            "light_sources": "Sun upper right.",
            "shadows": "Shadow lower left, attached.",
            "rays_and_arrows": "None.",
            "contacts_and_scale": "Tree on ground.",
        },
        "observations": ["Ground and shadow side by side."],
        "physical_consistency": {
            "consistent": True,
            "evidence": "Shadow falls away from the sun.",
        },
        "viewer_takeaway": {
            "belief": "Shadows are lit by the blue sky.",
            "correct": True,
            "evidence": "Matches f0.",
        },
        "must_see": seen(),
        "previous_blockers": [],
        "pass": True,
    }
    with pytest.raises(VideoError, match="perception"):
        shot_review.normalize(
            {**base, "perception": {"light_sources": "Sun right."}}, spec, []
        )
    with pytest.raises(VideoError, match="physical_consistency"):
        shot_review.normalize({**base, "physical_consistency": None}, spec, [])
    wrong = shot_review.normalize(
        {
            **base,
            "physical_consistency": {
                "consistent": False,
                "evidence": "Shadow lies between the tree and the sun.",
            },
        },
        spec,
        [],
    )
    assert (
        not wrong["pass"]
        and wrong["blockers"][0]["rule"] == "science"
        and wrong["reviewer_pass_claim"] is True
    )
    with pytest.raises(VideoError, match="observations"):
        shot_review.normalize({**base, "observations": []}, spec, [])
    with pytest.raises(VideoError, match="every must_see"):
        shot_review.normalize({**base, "must_see": seen()[:1]}, spec, [])
    taste = shot_review.normalize(
        {
            **base,
            "issues": [
                {
                    "severity": "blocker",
                    "rule": "composition",
                    "evidence": "Hierarchy is a little busy.",
                }
            ],
        },
        spec,
        [],
    )
    assert taste["pass"] and taste["downgraded_blockers"] == 1 and taste["minor"]
    hidden = shot_review.normalize({**base, "must_see": seen(False)}, spec, [])
    assert not hidden["pass"] and {b["rule"] for b in hidden["blockers"]} == {
        "must_see:0",
        "must_see:1",
    }
    prior = [
        {
            "index": 0,
            "rule": "hard_failure:1",
            "evidence": "Label covers the light path.",
        }
    ]
    # 11-15: an unanswered previous blocker is no longer a hard error (it killed a whole topic); it counts as
    # still present, so the shot stays blocked and the note stays open.
    unanswered = shot_review.normalize(base, spec, prior)
    assert unanswered["previous_blockers"][0]["status"] == "still_present"
    assert unanswered["previous_blockers_unanswered"] == [0]
    assert not unanswered["pass"]
    kept = shot_review.normalize(
        {
            **base,
            "previous_blockers": [
                {"index": 0, "status": "still_present", "evidence": "Still covered."}
            ],
        },
        spec,
        prior,
    )
    assert (
        not kept["pass"]
        and kept["blockers"][0]["carried_over"]
        and kept["reviewer_pass_claim"] is True
    )
    fixed = shot_review.normalize(
        {
            **base,
            "previous_blockers": [
                {"index": 0, "status": "fixed", "evidence": "Moved."}
            ],
        },
        spec,
        prior,
    )
    restated = shot_review.normalize(
        {
            **base,
            "previous_blockers": [
                {"index": 0, "status": "still_present", "evidence": "Still covered."}
            ],
            "issues": [
                {
                    "severity": "blocker",
                    "rule": "hard_failure:1",
                    "evidence": "Label still covers the light path.",
                }
            ],
        },
        spec,
        prior,
    )
    assert len(restated["blockers"]) == 1
    assert fixed["pass"]
    style = shot_review.normalize_style(
        art(
            issues=[
                {
                    "shot_id": "beat-0",
                    "severity": "blocker",
                    "rule": "taste",
                    "evidence": "Prefer softer colours.",
                },
                {
                    "shot_id": "beat-1",
                    "severity": "blocker",
                    "rule": "consistency",
                    "evidence": "Outline weight differs.",
                },
            ]
        ),
        ["beat-0", "beat-1"],
        aesthetic(),
    )
    assert (
        not style["pass"] and len(style["blockers"]) == 1 and len(style["minor"]) == 1
    )
    with pytest.raises(VideoError, match="older protocol"):
        shot_review.check_style(art())


def test_transformed_small_or_out_of_bounds_text_fails_without_collision():
    labels = [
        {
            "text": "Small transformed text",
            "bounds": [80, 80, 180, 90],
            "alpha": 1,
            "size": 24,
            "scale": 0.4,
        },
        {
            "text": "Transient overflow",
            "bounds": [1100, 570, 1260, 590],
            "alpha": 1,
            "size": 22,
            "scale": 1,
        },
    ]
    issues = inspect_layout(labels, seconds=3.125, standard=aesthetic())
    assert {x["kind"] for x in issues} == {"text_too_small", "text_out_of_bounds"}
    assert all(x["seconds"] == 3.125 for x in issues)


def test_palette_key_reaches_line_and_dot_colour(tmp_path):
    """11-13 soap2: the oil chain was drawn with the palette key "sun" and came out black.

    A.line/A.dot took the colour literally, so strokeStyle="sun" was rejected by the canvas and kept the
    previous colour; 49 versions and three film reviews went into chasing that. A.label already resolved keys
    through col(); line/dot must too.
    """
    import os
    import subprocess
    import sys

    if os.getenv("RUN_VIZ_BROWSER_TESTS") != "1":
        pytest.skip("set RUN_VIZ_BROWSER_TESTS=1")
    from PIL import Image

    from services.explainer_video.lab.director.render.canvas import HERE
    from services.explainer_video.common import brand_svg

    shot = {
        "id": "colour-probe",
        "duration": 2,
        "captions": [{"start": 0, "end": 2, "zh": "配色检查", "en": "Colour check."}],
    }
    source = (
        'function draw(ctx,t,d,A){A.line(ctx,120,300,520,300,"sun",18);'
        'A.dot(ctx,600,300,60,"sun");return {x:0};}'
    )
    payload = {
        "payload": {"shot": shot, "source": source, "brand_sprite": brand_svg()},
        "directory": str(tmp_path),
        "video": False,
    }
    result = subprocess.run(
        [sys.executable, str(HERE / "worker.py")],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=90,
        env={"PATH": "/usr/bin:/bin:/usr/local/bin"},
    )
    assert result.returncode == 0, result.stderr[-1000:]
    frames = sorted(p for p in tmp_path.glob("*.jpg"))
    assert frames, "the worker produced no frames"
    sun = (154, 114, 22)  # docs/aesthetic.json palette.sun
    warm = 0
    for frame in frames:
        for pixel in Image.open(frame).convert("RGB").getdata():
            if all(abs(a - b) <= 26 for a, b in zip(pixel, sun)):
                warm += 1
    assert warm > 500, (
        f"palette key 'sun' did not reach the canvas (warm pixels: {warm})"
    )


def test_real_worker_uses_warm_standard_and_catches_transient_text(tmp_path):
    import os
    import subprocess
    import sys

    if os.getenv("RUN_VIZ_BROWSER_TESTS") != "1":
        pytest.skip("set RUN_VIZ_BROWSER_TESTS=1")
    from services.explainer_video.lab.director.render.canvas import HERE
    from services.explainer_video.common import brand_svg

    shot = {
        "id": "style-probe",
        "duration": 4,
        "captions": [
            {
                "start": 0,
                "end": 4,
                "zh": "实际字幕版面检查",
                "en": "An actual subtitle layout check.",
            }
        ],
    }
    source = 'function draw(ctx,t,d,A){A.dot(ctx,100+t*20,200,30,"#2E78BB");if(t>.5&&t<.8){A.text(ctx,"Transient overflow",1200,560,10,"#203247");}return {x:100+t*20};}'
    payload = {
        "payload": {"shot": shot, "source": source, "brand_sprite": brand_svg()},
        "directory": str(tmp_path),
        "video": False,
    }
    result = subprocess.run(
        [sys.executable, str(HERE / "worker.py")],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=50,
        env={"PATH": "/usr/bin:/bin:/usr/local/bin"},
    )
    assert result.returncode == 0, result.stderr[-1000:]
    observed = json.loads(result.stdout)
    assert not any(
        label["text"] == "Transient overflow"
        for state in observed["states"]
        for label in state["labels"]
    )
    # Since the v5 auto-fit (11-05) text crossing the safe area is moved inside, so only the size problem remains.
    assert "text_too_small" in {x["kind"] for x in observed["layout_issues"]}
    assert any(x["seconds"] == 0.75 for x in observed["layout_issues"])
    assert all(state["caption_layout"]["en_size"] == 20 for state in observed["states"])
    pixel = Image.open(tmp_path / "frame-01.jpg").convert("RGB").getpixel((40, 620))
    from services.explainer_video.lab.director.stages.editorial import aesthetic

    deep = aesthetic()["palette"]["paper_deep"].lstrip(
        "#"
    )  # the caption band's colour (was a hard-coded older palette)
    assert all(abs(a - int(deep[i : i + 2], 16)) < 4 for a, i in zip(pixel, (0, 2, 4)))


def test_source_edit_revokes_cross_shot_approval_and_external_notes_block(tmp_path):
    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    selected(session)
    for sid in session.state["selected"]:
        key = session.director.write_component(sid, SOURCE)
        session.director.state["previews"][sid] = make_preview(
            session.folder, session.director.shot(sid), SOURCE
        )
        session.director.accept_review(sid, review())
        session.state["shot_reviews"][sid] = {**art(), "identity": key}
    key = session.style_key()
    session.state["style_reviews"][key] = shot_review.normalize_style(
        art(), list(session.state["selected"]), aesthetic()
    )
    assert session.submit()["status"] == "style_ready_for_full_production"
    session.director.write_component("beat-1", SOURCE.replace("50", "70"))
    with pytest.raises(VideoError, match="render"):
        session.submit()
    (session.folder / "director-note-beat-0.md").write_text(
        "Operator supplies a shot answer"
    )
    with pytest.raises(VideoError, match="external"):
        session.submit()


def test_returning_to_failed_source_does_not_reroll_review(tmp_path):
    from services.explainer_video.lab.director.stages.visual import registry

    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    selected(session)

    class Reviewer:
        def __init__(self):
            self.calls = 0

        async def async_think(self, messages, *args, **kwargs):
            self.calls += 1
            return LLMResponse(
                content=json.dumps(
                    shot_verdict(
                        prompt_text(messages), blocker="Label covers the comparison."
                    )
                )
            )

    reviewer = Reviewer()
    tools = registry(
        session, reviewer, capture_fn=make_preview, calibrate_fn=no_calibration
    )

    async def call(name, **kwargs):
        return [
            json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    async def trial():
        for source in (SOURCE, SOURCE.replace("50", "70"), SOURCE):
            assert (await call("write_canvas", shot_id="beat-0", source=source))["ok"]
            assert (await call("render_preview", shot_id="beat-0"))["ok"]
            r = await call("review_preview", shot_id="beat-0")
            assert r["ok"] and not r["pass"]
            seen.append(r["review_provenance"])

    seen = []
    asyncio.run(trial())
    assert [row["reused_existing_verdict"] for row in seen] == [False, False, True]
    assert seen[1]["previous_review_identity"] == seen[0]["reviewed_identity"]
    assert reviewer.calls == 2 and len(session.state["shot_review_history"]) == 2


def test_agent_owns_failed_review_revision_and_cross_shot_recheck(tmp_path):
    editorial = editorial_ready(tmp_path / "editorial")
    folder = tmp_path / "visual"

    class Model:
        model_name = "fixture-visual"
        base_url = "fixture://visual"

        def __init__(self):
            self.step = 0
            self.reviews = 0

        async def stream_think(self, messages, **kwargs):
            if not kwargs.get("tools"):
                self.reviews += 1
                text = prompt_text(messages)
                if self.reviews == 1:
                    data = shot_verdict(text, blocker="Label covers the comparison.")
                elif self.reviews == 4:
                    data = art(
                        **{
                            "pass": False,
                            "issues": [
                                {
                                    "shot_id": "beat-1",
                                    "severity": "blocker",
                                    "rule": "consistency",
                                    "evidence": "Outline style differs.",
                                }
                            ],
                        }
                    )
                elif "第一次看这部科普短片的观众" in text:
                    data = viewer_verdict(text)
                elif "独立跨镜一致性审核" in text:
                    data = art()
                else:
                    data = shot_verdict(text)
                yield StreamFinishEvent(
                    LLMResponse(content=json.dumps(data), usage={"total_tokens": 10})
                )
                return
            plan = [
                (
                    "select_style_shots",
                    {
                        "shots": [
                            {"shot_id": sid, "reason": "Different visual risks."}
                            for sid in ("beat-0", "beat-1")
                        ]
                    },
                ),
                ("write_canvas", {"shot_id": "beat-0", "source": SOURCE}),
                ("render_preview", {"shot_id": "beat-0"}),
                ("review_preview", {"shot_id": "beat-0"}),
                ("submit_visual", {}),
                (
                    "write_canvas",
                    {"shot_id": "beat-0", "source": SOURCE.replace("50", "60")},
                ),
                ("render_preview", {"shot_id": "beat-0"}),
                ("review_preview", {"shot_id": "beat-0"}),
                ("write_canvas", {"shot_id": "beat-1", "source": SOURCE}),
                ("render_preview", {"shot_id": "beat-1"}),
                ("review_preview", {"shot_id": "beat-1"}),
                ("review_style", {}),
                ("review_style", {}),
                ("submit_visual", {}),
                (
                    "write_canvas",
                    {"shot_id": "beat-1", "source": SOURCE.replace("50", "70")},
                ),
                ("render_preview", {"shot_id": "beat-1"}),
                ("review_preview", {"shot_id": "beat-1"}),
                ("review_style", {}),
                ("submit_visual", {}),
            ]
            index = self.step
            self.step += 1
            if index >= len(plan):
                yield StreamFinishEvent(
                    LLMResponse(content="Submitted.", usage={"total_tokens": 5})
                )
                return
            name, args = plan[index]
            yield StreamFinishEvent(
                LLMResponse(
                    content="",
                    tool_calls=[ToolCallRequest(str(index), name, args)],
                    finish_reason="tool_calls",
                    usage={"total_tokens": 10},
                )
            )

    model = Model()
    result = asyncio.run(
        run(
            folder,
            editorial.folder,
            raw=model,
            capture_fn=make_preview,
            calibrate_fn=no_calibration,
            max_steps=24,
        )
    )
    assert result["status"] == "style_ready_for_full_production"
    assert model.reviews == 6  # repeated style request reuses the failed verdict
    state = json.loads((folder / "visual-session.json").read_text())
    assert (
        not state["interventions"]
        and state["budget"]["tokens"] > 0
        and len(state["style_reviews"]) == 2
    )
    events = [
        json.loads(x) for x in (folder / "visual-events.jsonl").read_text().splitlines()
    ]
    assert (
        len(
            [
                x
                for x in events
                if x["kind"] == "tool_error" and x["tool"] == "submit_visual"
            ]
        )
        == 2
    )
    assert len(list(folder.glob("visual-review-response-*.json"))) == 6


def test_provider_failure_inside_review_stops_before_next_request(tmp_path):
    editorial = editorial_ready(tmp_path / "editorial")

    class Model:
        model_name = "fixture-visual"
        base_url = "fixture://visual"

        def __init__(self):
            self.calls = 0

        async def stream_think(self, messages, **kwargs):
            self.calls += 1
            if self.calls == 1:
                name, args = (
                    "select_style_shots",
                    {
                        "shots": [
                            {"shot_id": sid, "reason": "Different risks"}
                            for sid in ("beat-0", "beat-1")
                        ]
                    },
                )
            elif self.calls == 2:
                name, args = "write_canvas", {"shot_id": "beat-0", "source": SOURCE}
            elif self.calls == 3:
                name, args = "render_preview", {"shot_id": "beat-0"}
            elif self.calls == 4:
                name, args = "review_preview", {"shot_id": "beat-0"}
            else:
                yield StreamFinishEvent(
                    LLMResponse(
                        content="",
                        finish_reason="error",
                        metadata={
                            "error": True,
                            "error_message": "https://waf.tencent.com/501page.html?id=trace",
                        },
                    )
                )
                return
            yield StreamFinishEvent(
                LLMResponse(
                    content="",
                    tool_calls=[ToolCallRequest(str(self.calls), name, args)],
                    finish_reason="tool_calls",
                )
            )

    model = Model()
    result = asyncio.run(
        run(
            tmp_path / "visual",
            editorial.folder,
            raw=model,
            capture_fn=make_preview,
            calibrate_fn=no_calibration,
        )
    )
    assert result["status"] == "provider_unavailable" and model.calls == 5
    assert (
        json.loads((tmp_path / "visual" / "visual-session.json").read_text())[
            "shot_reviews"
        ]
        == {}
    )


def test_development_does_not_start_visual_on_failed_editorial(tmp_path, monkeypatch):
    from services.explainer_video.lab.director import develop

    async def unavailable(*args, **kwargs):
        return {"status": "provider_unavailable"}

    async def must_not_run(*args, **kwargs):
        raise AssertionError("unreviewed script reached visual")

    monkeypatch.setattr(develop.editorial, "run", unavailable)
    monkeypatch.setattr(develop.visual, "run", must_not_run)
    result = asyncio.run(develop.run(tmp_path, "A question"))
    assert (
        result["stage"] == "editorial"
        and not result["visual_started"]
        and not result["film_generated"]
    )


def test_resending_the_current_source_is_reported_not_silently_reused(tmp_path):
    from services.explainer_video.lab.director.stages.visual import registry

    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    selected(session)
    tools = registry(
        session, None, capture_fn=make_preview, calibrate_fn=no_calibration
    )

    async def call(name, **kwargs):
        return [
            json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    async def trial():
        assert (await call("write_canvas", shot_id="beat-0", source=SOURCE))["ok"]
        again = await call("write_canvas", shot_id="beat-0", source=SOURCE)
        assert (
            not again["ok"]
            and "source unchanged" in again["error"]
            and 'render_preview("beat-0")' in again["error"]
        )
        assert "1 time(s)" in again["error"]
        assert (
            "2 time(s)"
            in (await call("write_canvas", shot_id="beat-0", source=SOURCE))["error"]
        )
        assert (await call("render_preview", shot_id="beat-0"))["ok"]
        assert (
            'review_preview("beat-0")'
            in (await call("write_canvas", shot_id="beat-0", source=SOURCE))["error"]
        )
        assert (
            await call(
                "write_canvas", shot_id="beat-0", source=SOURCE.replace("50", "70")
            )
        )["ok"]
        assert (await call("write_canvas", shot_id="beat-0", source=SOURCE))["ok"]

    asyncio.run(trial())


def test_review_ledger_keeps_every_fresh_review_for_the_author():
    from services.explainer_video.lab.director.stages.visual import record_review

    state = {}
    record_review(
        state,
        "beat-0",
        "a" * 64,
        {
            "pass": False,
            "blockers": [
                {"rule": "hard_failure:1", "evidence": "Label covers the tree."}
            ],
        },
    )
    record_review(
        state,
        "beat-0",
        "b" * 64,
        {
            "pass": False,
            "blockers": [{"rule": "science", "evidence": "Arrow starts at a label."}],
        },
    )
    record_review(state, "beat-0", "c" * 64, {"pass": True, "blockers": []})
    ledger = state["review_ledger"]["beat-0"]
    assert [row["version"] for row in ledger] == [1, 2, 3] and ledger[0]["issues"] == [
        "Label covers the tree."
    ]
    assert ledger[-1]["pass"] and ledger[1]["identity"] == "b" * 16
    for i in range(10):
        record_review(state, "beat-1", str(i) * 64, {"pass": False, "blockers": []})
    assert len(state["review_ledger"]["beat-1"]) == 8 and [
        row["version"] for row in state["review_ledger"]["beat-1"]
    ] == list(range(3, 11))


def test_identical_consecutive_tool_turns_are_sent_once():
    from services.explainer_video.lab.director.stages.visual import collapse_repeats

    def call(i, args):
        return {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": i,
                    "type": "function",
                    "function": {"name": "write_canvas", "arguments": args},
                }
            ],
        }

    def result(i, text):
        return {"role": "tool", "tool_call_id": i, "content": text}

    history = [
        {"role": "user", "content": "start"},
        call("a", '{"s":1}'),
        result("a", "ok"),
        call("b", '{"s":2}'),
        result("b", "unchanged 1"),
        call("c", '{"s":2}'),
        result("c", "unchanged 2"),
        call("d", '{"s":2}'),
        result("d", "unchanged 3"),
    ]
    sent = collapse_repeats(history)
    assert sent == history[:3] + history[-2:]
    assert collapse_repeats(history[:5]) == history[:5]


def test_review_budget_stops_for_a_human_decision(tmp_path, monkeypatch):
    monkeypatch.setenv("EXPLAINER_ACCEPT_WITH_ISSUES", "0")
    from services.explainer_video.lab.director.stages.visual import registry

    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    selected(session)

    class Reviewer:
        def __init__(self):
            self.calls = 0

        async def async_think(self, messages, *args, **kwargs):
            self.calls += 1
            return LLMResponse(
                content=json.dumps(
                    shot_verdict(
                        prompt_text(messages), blocker=f"Problem {self.calls}."
                    )
                )
            )

    reviewer = Reviewer()
    tools = registry(
        session, reviewer, capture_fn=make_preview, calibrate_fn=no_calibration
    )

    async def call(name, **kwargs):
        return [
            json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    async def trial():
        for i in range(shot_review.MAX_FRESH_REVIEWS):
            assert (
                await call(
                    "write_canvas",
                    shot_id="beat-0",
                    source=SOURCE.replace("50", str(51 + i)),
                )
            )["ok"]
            assert (await call("render_preview", shot_id="beat-0"))["ok"]
            assert not (await call("review_preview", shot_id="beat-0"))["pass"]
        assert (
            await call(
                "write_canvas", shot_id="beat-0", source=SOURCE.replace("50", "99")
            )
        )["ok"]
        assert (await call("render_preview", shot_id="beat-0"))["ok"]
        last = await call("review_preview", shot_id="beat-0")
        assert not last["ok"] and "human visual decision" in last["error"]

    asyncio.run(trial())
    assert (
        reviewer.calls == shot_review.MAX_FRESH_REVIEWS
        and session.state["status"] == "needs_human_visual_judgement"
    )


def test_reviewer_model_is_separate_and_bound_into_the_visual_run(
    tmp_path, monkeypatch
):
    from services.explainer_video.lab.director.stages import visual

    monkeypatch.delenv(visual.VISION_MODEL_ENV, raising=False)
    assert visual.vision_model() == "deepseek-v4-flash"
    monkeypatch.setenv(visual.VISION_MODEL_ENV, "another-vision-model")
    assert visual.vision_model() == "another-vision-model"
    editorial = editorial_ready(tmp_path / "editorial")
    first = VisualSession(
        tmp_path / "visual", editorial.folder, reviewer_model="gpt-5.6-luna"
    )
    assert first.state["reviewer_model"] == "gpt-5.6-luna"
    with pytest.raises(VideoError, match="visual inputs changed"):
        VisualSession(
            tmp_path / "visual", editorial.folder, reviewer_model="deepseek-v4-flash"
        )


def test_review_prompt_states_recorded_on_screen_text_per_frame():
    states = [
        {
            "seconds": 12.6,
            "labels": [
                {"text": "Remove the air.", "role": "caption", "alpha": 1},
                {"text": "Moon", "alpha": 1},
                {"text": "faded", "alpha": 0.05},
            ],
        },
        {"seconds": 13.8, "labels": [{"text": "Moon", "alpha": 1}]},
    ]
    rows = shot_review.text_by_frame(states)
    assert rows == [
        {"seconds": 12.6, "caption": "Remove the air.", "scene_labels": ["Moon"]},
        {"seconds": 13.8, "caption": None, "scene_labels": ["Moon"]},
    ]
    shot = {
        "id": "beat-0",
        "duration": 14,
        "must_see": "Black lunar sky",
        "captions": [],
    }
    spec = shot_review.contract(
        shot, {"shots": [shot], "visual_bible": {}}, aesthetic()
    )
    text = shot_review.prompt(
        spec,
        [{"index": 0, "rule": "timing", "evidence": "Caption still visible at 13.8s."}],
        states,
    )
    assert '"seconds": 13.8, "caption": null' in text and "上次看错" in text


def test_incomplete_review_is_completed_once_instead_of_discarded(tmp_path):
    from services.explainer_video.lab.director.stages.visual import registry

    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    selected(session)

    class Reviewer:
        def __init__(self):
            self.calls = 0

        async def async_think(self, messages, *args, **kwargs):
            self.calls += 1
            data = shot_verdict(prompt_text(messages))
            if self.calls == 1:
                data["must_see"] = []
            return LLMResponse(content=json.dumps(data))

    reviewer = Reviewer()
    tools = registry(
        session, reviewer, capture_fn=make_preview, calibrate_fn=no_calibration
    )

    async def call(name, **kwargs):
        return [
            json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    async def trial():
        assert (await call("write_canvas", shot_id="beat-0", source=SOURCE))["ok"]
        assert (await call("render_preview", shot_id="beat-0"))["ok"]
        result = await call("review_preview", shot_id="beat-0")
        assert result["ok"] and result["pass"]

    asyncio.run(trial())
    assert reviewer.calls == 2


def film_ready(tmp_path):
    """A visual session whose representative shots passed, ready for the film phase."""
    from services.explainer_video.lab.director.stages.visual import registry

    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    selected(session)

    class Reviewer:
        model_name = "fixture-vision"

        def __init__(self):
            self.calls = 0
            self.prompts = []

        async def async_think(self, messages, *args, **kwargs):
            self.calls += 1
            text = prompt_text(messages)
            self.prompts.append(text)
            if "第一次看这部科普短片的观众" in text:
                return LLMResponse(
                    content=json.dumps(viewer_verdict(text, getattr(self, "wrong", ())))
                )
            if "制作中发现某镜已审定的字幕" in text:
                return LLMResponse(
                    content=json.dumps(
                        {
                            "pass": getattr(self, "science_pass", True),
                            "evidence": "Checked against f0.",
                        }
                    )
                )
            return LLMResponse(
                content=json.dumps(
                    art() if "独立跨镜一致性审核" in text else shot_verdict(text)
                )
            )

    reviewer = Reviewer()

    async def call(tools, name, **kwargs):
        return [
            json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    tools = registry(
        session, reviewer, capture_fn=make_preview, calibrate_fn=no_calibration
    )

    async def style():
        for sid in ("beat-0", "beat-1"):
            assert (await call(tools, "write_canvas", shot_id=sid, source=SOURCE))["ok"]
            assert (await call(tools, "render_preview", shot_id=sid))["ok"]
            assert (await call(tools, "review_preview", shot_id=sid))["pass"]
        assert (await call(tools, "review_style"))["pass"]
        assert (await call(tools, "submit_visual"))[
            "status"
        ] == "style_ready_for_full_production"

    asyncio.run(style())
    return session, reviewer, call


def test_inspect_visual_answers_a_request_for_specific_shots(tmp_path):
    # 11-13: the whole-film payload is large, so the author asked for one shot
    # (inspect_visual(shots=["s1"])); the tool took no arguments and the run died in that loop.
    from services.explainer_video.lab.director.stages.visual import registry

    session, reviewer, call = film_ready(tmp_path)
    tools = registry(
        session, reviewer, capture_fn=make_preview, calibrate_fn=no_calibration
    )

    async def look():
        one = await call(tools, "inspect_visual", shots=["beat-0", "beat-1"])
        assert set(one["shots"]) == {"beat-0", "beat-1"}
        assert one["shots"]["beat-0"]["source"]
        assert "story" not in one and "aesthetic" not in one
        assert "versions" in one["shots"]["beat-0"]

        bad = await call(tools, "inspect_visual", shots=["beat-9"])
        assert not bad["ok"] and "beat-9" in bad["error"] and "beat-0" in bad["error"]

        whole = await call(tools, "inspect_visual")
        assert "story" in whole and "shots" not in whole

    asyncio.run(look())


def test_review_film_names_the_step_that_is_missing(tmp_path):
    # 11-13 soap2: the author rendered a shot, skipped review_preview and called review_film six times in a row;
    # "shots not passed yet: s2" never said the missing step was the review, so the loop guard ended the run.
    from services.explainer_video.lab.director.stages.visual import registry

    session, reviewer, call = film_ready(tmp_path)
    session.begin_film()
    tools = registry(
        session, reviewer, capture_fn=make_preview, calibrate_fn=no_calibration
    )

    async def film():
        sid = (await call(tools, "film_status"))["remaining"][0]
        assert (await call(tools, "write_canvas", shot_id=sid, source=SOURCE))["ok"]
        assert (await call(tools, "render_preview", shot_id=sid))["ok"]
        blocked = await call(tools, "review_film")
        assert not blocked["ok"]
        assert "has no review yet" in blocked["error"]
        assert f'review_preview(shot_id="{sid}")' in blocked["error"]
        assert (await call(tools, "review_preview", shot_id=sid))["pass"]
        row = next(
            r
            for r in (await call(tools, "film_status"))["shots"]
            if r["shot_id"] == sid
        )
        assert row["passed"] and row["reason"] == ""

    asyncio.run(film())


def test_reading_the_same_answer_a_third_time_is_refused():
    """11-14 pnp2: film_status was called ten times with the same arguments until the loop guard ended a
    five-hour run. A read that returns byte-identical output twice must not be served a third time."""
    import asyncio

    from services.explainer_video.lab.director.stages.editorial import EditorialTool

    class Session:
        def __init__(self):
            self.state = {"tool_calls": 0}
            self.lock = asyncio.Lock()
            self.logs = []

        def persist(self):
            pass

        def log(self, *args, **kwargs):
            self.logs.append((args, kwargs))

    def fn():
        return {"remaining": ["s1"], "shots": []}

    tool = EditorialTool(
        "film_status",
        "state of the film",
        {},
        [],
        fn,
        Session(),
        hint=lambda: "先去改 s1",
    )

    async def once():
        return json.loads([x async for x in tool.async_stream_run()][-1])

    async def run():
        return [await once() for _ in range(4)]

    out = asyncio.run(run())
    assert [row["ok"] for row in out] == [True, True, False, True]
    assert "3 times" in out[2]["error"] and "先去改 s1" in out[2]["error"]


def test_alternating_two_reads_still_trip_the_repeat_guard():
    """pnp2 stalled by alternating film_status / inspect_visual: a single-slot counter reset every time."""
    import asyncio

    from services.explainer_video.lab.director.stages.editorial import EditorialTool

    class Session:
        def __init__(self):
            self.state = {"tool_calls": 0}
            self.lock = asyncio.Lock()

        def persist(self):
            pass

        def log(self, *args, **kwargs):
            pass

    session = Session()
    status = EditorialTool(
        "film_status",
        "film state",
        {},
        [],
        lambda: {"remaining": ["s1"]},
        session,
        hint=lambda: "改 s1",
    )
    read = EditorialTool(
        "inspect_visual",
        "shot view",
        {},
        [],
        lambda: {"shots": {"s1": {}}},
        session,
        hint=lambda: "改 s1",
    )

    async def once(tool):
        return json.loads([x async for x in tool.async_stream_run()][-1])

    async def run():
        return [await once(tool) for tool in (status, read, status, read, status, read)]

    out = asyncio.run(run())
    # 第三个 film_status 与第三个 inspect_visual 都被拒：计数按 (工具, 参数) 各算各的
    assert [row["ok"] for row in out] == [True, True, True, True, False, False]
    assert "3 times" in out[4]["error"] and "3 times" in out[5]["error"]


def test_film_phase_finishes_every_shot_then_exports_and_packages_key_frames(tmp_path):
    from services.explainer_video.lab.director.stages.visual import registry

    session, reviewer, call = film_ready(tmp_path)
    session.begin_film()
    exported = []

    def fake_export(folder):
        exported.append(folder)
        return {"video": str(folder / "candidate" / "film.mp4")}

    tools = registry(
        session,
        reviewer,
        capture_fn=make_preview,
        calibrate_fn=no_calibration,
        export_fn=fake_export,
    )
    all_shots = [row["id"] for row in session.director.state["story"]["shots"]]

    async def film():
        status = await call(tools, "film_status")
        assert set(status["remaining"]) == set(all_shots) - {"beat-0", "beat-1"}
        assert not (await call(tools, "submit_film"))["ok"]
        for sid in status["remaining"]:
            assert (await call(tools, "write_canvas", shot_id=sid, source=SOURCE))["ok"]
            assert (await call(tools, "render_preview", shot_id=sid))["ok"]
            assert (await call(tools, "review_preview", shot_id=sid))["pass"]
        assert (await call(tools, "film_status"))["remaining"] == []
        assert (await call(tools, "review_film"))["pass"]
        return await call(tools, "submit_film")

    result = asyncio.run(film())
    assert result["status"] == "film_ready_for_human_review" and len(exported) == 1
    package = json.loads(
        (session.folder / "candidate" / "review-package.json").read_text()
    )
    assert [row["shot_id"] for row in package["shots"]] == all_shots
    assert package["shots"][1]["start"] == package["shots"][0]["duration"]
    assert (
        package["shots"][1]["frames"][0]["film_seconds"]
        == package["shots"][1]["start"] + package["shots"][1]["frames"][0]["seconds"]
    )


def test_reviewer_feedback_reopens_only_that_shot_and_needs_a_real_change(tmp_path):
    from services.explainer_video.lab.director.stages.visual import registry

    session, reviewer, call = film_ready(tmp_path)
    session.begin_film()
    tools = registry(
        session,
        reviewer,
        capture_fn=make_preview,
        calibrate_fn=no_calibration,
        export_fn=lambda folder: {"video": "film.mp4"},
    )

    async def finish():
        for sid in (await call(tools, "film_status"))["remaining"]:
            await call(tools, "write_canvas", shot_id=sid, source=SOURCE)
            await call(tools, "render_preview", shot_id=sid)
            await call(tools, "review_preview", shot_id=sid)
        await call(tools, "review_film")
        return await call(tools, "submit_film")

    assert asyncio.run(finish())["status"] == "film_ready_for_human_review"
    with pytest.raises(VideoError, match="within"):
        session.add_feedback(
            [{"shot_id": "beat-1", "seconds": 999, "note": "Too late."}]
        )
    added = session.add_feedback(
        [{"shot_id": "beat-1", "seconds": 3.5, "note": "The label covers the wave."}],
        reviewer="admin-a",
    )
    assert (
        added[0]["status"] == "open"
        and session.state["status"] == "revising_from_feedback"
    )
    tools = registry(
        session,
        reviewer,
        capture_fn=make_preview,
        calibrate_fn=no_calibration,
        export_fn=lambda folder: {"video": "film.mp4"},
    )

    async def revise():
        status = await call(tools, "film_status")
        assert (
            status["remaining"] == ["beat-1"]
            and status["shots"][1]["open_admin_feedback"][0]["note"]
            == "The label covers the wave."
        )
        same = await call(tools, "review_preview", shot_id="beat-1")
        assert not same["ok"] and "change the source" in same["error"]
        assert not (await call(tools, "submit_film"))["ok"]
        assert (
            await call(
                tools,
                "write_canvas",
                shot_id="beat-1",
                source=SOURCE.replace("50", "64"),
            )
        )["ok"]
        assert (await call(tools, "render_preview", shot_id="beat-1"))["ok"]
        verdict = await call(tools, "review_preview", shot_id="beat-1")
        assert verdict["pass"]
        assert (
            "人工审核员" in reviewer.prompts[-1]
            and "The label covers the wave." in reviewer.prompts[-1]
        )
        assert (await call(tools, "film_status"))["remaining"] == []
        await call(tools, "review_film")
        return await call(tools, "submit_film")

    assert asyncio.run(revise())["status"] == "film_ready_for_human_review"
    assert session.state["admin_feedback"][0]["status"] == "resolved"
    package = json.loads(
        (session.folder / "candidate" / "review-package.json").read_text()
    )
    assert (
        package["shots"][1]["feedback"][0]["status"] == "resolved"
        and package["film_version"] == 2
    )


def test_out_of_bounds_text_says_which_edge_and_how_far():
    labels = [
        {
            "text": "Right-aligned note",
            "bounds": [1180, 300, 1290, 320],
            "alpha": 1,
            "size": 22,
            "scale": 1,
        }
    ]
    issue = inspect_layout(labels, seconds=1.0, standard=aesthetic())[0]
    safe = aesthetic()["composition"]["scene_bounds"]
    assert (
        issue["kind"] == "text_out_of_bounds"
        and f"right by {round(1290 - safe[2])}px" in issue["evidence"]
    )
    assert "left by" not in issue["evidence"] and "inside" in issue["evidence"]


def test_low_contrast_text_is_reported_by_colour_not_only_opacity():
    from services.explainer_video.lab.director.checks.layout import (
        low_contrast,
        color_luminance,
        contrast,
    )

    sky = color_luminance("#3f7fc2")[0]

    def row(text, color, alpha=1):
        return {
            "text": text,
            "bounds": [0, 0, 10, 10],
            "color": color,
            "alpha": alpha,
            "background_luminance": sky,
        }

    samples = [
        (
            t / 4,
            [
                row("浅蓝字", "#5b93cf"),
                row("白字", "#ffffff"),
                row("淡出", "#ffffff", 0.3),
                row("rgba 浅蓝", "rgba(90, 145, 205, 0.9)"),
            ],
        )
        for t in range(6)
    ]
    issues = {x["text"]: x for x in low_contrast(samples)}
    assert set(issues) == {"浅蓝字", "rgba 浅蓝"} and issues["浅蓝字"]["worst"] < 1.5
    assert (
        "contrast" in issues["浅蓝字"]["evidence"]
        and issues["浅蓝字"]["kind"] == "text_low_contrast"
    )
    assert low_contrast(samples[:3]) == []  # a sub-second moment is not reported
    assert (
        color_luminance("#fff")[0] == pytest.approx(1)
        and color_luminance("gradient") is None
    )
    assert contrast(1, 0) == pytest.approx(21)


def test_repeated_technical_failures_stop_the_shot_until_a_human_note(tmp_path):
    from services.explainer_video.lab.director.stages.visual import (
        registry,
        MAX_TECHNICAL_FAILURES,
    )

    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    selected(session)

    def failing(folder, shot, source):
        return make_preview(folder, shot, source) | {
            "technical_pass": False,
            "layout_issues": [{"kind": "text_collision", "text": "x"}],
        }  # a hard kind: soft ones go to the reviewers at level 3

    session.state["auto_budget"] = {
        "beat-0": {"at": 0}
    }  # the one automatic refresh is already used (tested separately)
    tools = registry(session, None, capture_fn=failing, calibrate_fn=no_calibration)

    async def call(name, **kwargs):
        return [
            json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    async def trial():
        await call("write_canvas", shot_id="beat-0", source=SOURCE)
        first = await call("render_preview", shot_id="beat-0")
        assert first["technical_attempts_left"] == MAX_TECHNICAL_FAILURES - 1
        again = await call(
            "render_preview", shot_id="beat-0"
        )  # same version re-rendered: not a new attempt
        assert again["technical_attempts_left"] == MAX_TECHNICAL_FAILURES - 1
        for i in range(MAX_TECHNICAL_FAILURES - 1):
            await call(
                "write_canvas",
                shot_id="beat-0",
                source=SOURCE.replace("50", str(51 + i)),
            )
            last = await call("render_preview", shot_id="beat-0")
        assert (
            "Stop working on this shot" in last["stop"]
            and "text_collision" in last["stop"]
        )
        await call("write_canvas", shot_id="beat-0", source=SOURCE.replace("50", "99"))
        refused = await call("render_preview", shot_id="beat-0")
        assert not refused["ok"] and "render budget" in refused["error"]

    asyncio.run(trial())
    assert session.state["stuck_shots"]["beat-0"]["last_kinds"] == ["text_collision"]
    session.add_feedback(
        [
            {
                "shot_id": "beat-0",
                "seconds": 1,
                "note": "Try a calmer background behind the label.",
            }
        ]
    )
    assert (
        "beat-0" not in session.state["stuck_shots"]
        and "beat-0" not in session.state["technical_failures"]
    )


def test_soft_findings_go_to_the_reviewers_from_the_first_version(tmp_path):
    from services.explainer_video.lab.director.stages.visual import registry

    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    selected(session)

    def failing(folder, shot, source):
        return make_preview(folder, shot, source) | {
            "technical_pass": False,
            "layout_issues": [{"kind": "stage_sparse", "text": "x", "evidence": "空"}],
        }

    tools = registry(session, None, capture_fn=failing, calibrate_fn=no_calibration)

    async def call(name, **kwargs):
        return [
            json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    async def trial():
        results = []
        for i in range(8):
            await call(
                "write_canvas",
                shot_id="beat-0",
                source=SOURCE.replace("50", str(51 + i)),
            )
            results.append(await call("render_preview", shot_id="beat-0"))
        return results

    results = asyncio.run(trial())
    waived = [r for r in results if r.get("waived_issues")]
    # From the first version since 11-07: the reviewers score readability instead of more blocked versions.
    assert waived and results[0].get("waived_issues") and results[0]["technical_pass"]


def test_a_passing_render_resets_the_technical_failure_count(tmp_path):
    from services.explainer_video.lab.director.stages.visual import registry

    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    selected(session)
    outcome = {"pass": False}
    tools = registry(
        session,
        None,
        capture_fn=lambda f, s, src: (
            make_preview(f, s, src) | {"technical_pass": outcome["pass"]}
        ),
        calibrate_fn=no_calibration,
    )

    async def call(name, **kwargs):
        return [
            json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    async def trial():
        await call("write_canvas", shot_id="beat-0", source=SOURCE)
        await call("render_preview", shot_id="beat-0")
        assert session.state["technical_failures"]["beat-0"]["count"] == 1
        outcome["pass"] = True
        await call("write_canvas", shot_id="beat-0", source=SOURCE.replace("50", "52"))
        await call("render_preview", shot_id="beat-0")
        assert "beat-0" not in session.state["technical_failures"]

    asyncio.run(trial())


def test_a_shot_that_misleads_viewers_is_a_science_blocker_even_with_a_backstage_note():
    shot = {
        "id": "beat-0",
        "duration": 10,
        "must_see": "Zero vector (1,0) highlighted",
        "captions": [],
        "fact_ids": ["f0"],
        "scientific_boundary": "The special operations are not shown.",
    }
    spec = shot_review.contract(
        shot,
        {"shots": [shot], "visual_bible": {}},
        aesthetic(),
        {
            "f0": {
                "claim": "W with special operations is a vector space",
                "limitations": "Only with those operations.",
            }
        },
    )
    assert spec["verified_facts"][0]["limitations"] == "Only with those operations."
    base = shot_verdict("")
    base["must_see"] = [
        {"index": 0, "visible": True, "seconds": "2", "evidence": "Seen."}
    ]
    with pytest.raises(VideoError, match="viewer_takeaway"):
        shot_review.normalize({**base, "viewer_takeaway": None}, spec, [])
    wrong = shot_review.normalize(
        {
            **base,
            "viewer_takeaway": {
                "belief": "p+q=1 is a vector space with zero (1,0) under ordinary addition",
                "correct": False,
                "evidence": "The required special operations are never shown.",
            },
        },
        spec,
        [],
    )
    assert (
        not wrong["pass"]
        and wrong["blockers"][0]["rule"] == "science"
        and "special operations" in wrong["blockers"][0]["evidence"]
    )
    assert "幕后说明里写了不算交代" in shot_review.prompt(spec, [], [])


def test_film_review_runs_independent_viewer_and_continuity_checks_together(tmp_path):
    from services.explainer_video.lab.director.stages.visual import registry

    session, reviewer, call = film_ready(tmp_path)
    session.begin_film()
    tools = registry(
        session,
        reviewer,
        capture_fn=make_preview,
        calibrate_fn=no_calibration,
        export_fn=lambda folder: {"video": "film.mp4"},
    )
    reviewer.wrong = ("beat-2",)
    original_review = reviewer.async_think

    async def finish():
        for sid in (await call(tools, "film_status"))["remaining"]:
            await call(tools, "write_canvas", shot_id=sid, source=SOURCE)
            await call(tools, "render_preview", shot_id=sid)
            await call(tools, "review_preview", shot_id=sid)
        both_started = asyncio.Event()
        started = []

        async def review_together(messages, *args, **kwargs):
            text = prompt_text(messages)
            if "独立跨镜一致性审核" in text or "第一次看这部科普短片的观众" in text:
                started.append(text)
                if len(started) == 2:
                    both_started.set()
                await asyncio.wait_for(both_started.wait(), timeout=2)
            return await original_review(messages, *args, **kwargs)

        reviewer.async_think = review_together
        verdict = await call(tools, "review_film")
        assert (
            not verdict["pass"]
            and verdict["viewer"]["blockers"][0]["shot_id"] == "beat-2"
        )
        assert not (await call(tools, "submit_film"))["ok"]

    asyncio.run(finish())


def test_a_wrong_approved_subtitle_can_be_corrected_through_a_science_check(tmp_path):
    from services.explainer_video.lab.director.stages.visual import registry

    session, reviewer, call = film_ready(tmp_path)
    session.begin_film()
    tools = registry(
        session,
        reviewer,
        capture_fn=make_preview,
        calibrate_fn=no_calibration,
        export_fn=lambda folder: {"video": "film.mp4"},
    )
    story = session.director.state["story"]
    original = copy.deepcopy(story["shots"][1]["captions"])
    fixed = copy.deepcopy(original)
    fixed[0]["zh"] = fixed[0]["zh"][:-1] + "。"
    fixed[0]["en"] = "Both S4 and S5 fail."

    async def trial():
        await call(tools, "film_status")
        reviewer.science_pass = False
        rejected = await call(
            tools,
            "correct_captions",
            shot_id="beat-1",
            captions=fixed,
            reason="Caption says only S4 fails, but S5 fails too.",
        )
        assert not rejected["ok"] and "rejected" in rejected["error"]
        reviewer.science_pass = True
        too_fast = copy.deepcopy(fixed)
        too_fast[0]["en"] = " ".join(["word"] * 80)
        slow = (
            await call(
                tools,
                "correct_captions",
                shot_id="beat-1",
                captions=too_fast,
                reason="Caption says only S4 fails, but S5 fails too.",
            )
        )["error"]
        assert (
            "reads too fast" in slow
            and "All captions of beat-1" in slow
            and "caption 0" in slow
            and "TOO LONG" in slow
        )
        ok = await call(
            tools,
            "correct_captions",
            shot_id="beat-1",
            captions=fixed,
            reason="Caption says only S4 fails, but S5 fails too.",
        )
        assert ok["ok"] and "render_preview" in ok["next"]
        for sid in (await call(tools, "film_status"))["remaining"]:
            await call(tools, "write_canvas", shot_id=sid, source=SOURCE)
            await call(tools, "render_preview", shot_id=sid)
            await call(tools, "review_preview", shot_id=sid)
        status = await call(tools, "film_status")
        assert status["remaining"] == [] and all(
            row["previewed"] for row in status["shots"]
        )
        assert (await call(tools, "inspect_visual"))["caption_corrections"]["beat-1"][
            "reason"
        ].startswith("Caption says")
        assert (await call(tools, "review_film"))["pass"]
        assert session.director.missing() == []

    asyncio.run(trial())
    assert (
        session.director.shot("beat-1")["captions"][0]["en"] == "Both S4 and S5 fail."
    )
    assert (
        session.director.state["story"]["shots"][1]["captions"] == original
    )  # approved script untouched
    assert (
        session.director.effective_story()["shots"][0]["captions"]
        == story["shots"][0]["captions"]
    )
    assert session.director.state["caption_corrections"]["beat-1"]["science_check"][
        "pass"
    ]


def test_whole_film_review_has_continuity_and_a_round_limit_then_goes_to_the_admin(
    tmp_path,
):
    from services.explainer_video.lab.director.stages.visual import (
        registry,
        MAX_FILM_REVIEWS,
    )

    session, reviewer, call = film_ready(tmp_path)
    session.begin_film()
    tools = registry(
        session,
        reviewer,
        capture_fn=make_preview,
        calibrate_fn=no_calibration,
        export_fn=lambda folder: {"video": "film.mp4"},
    )
    reviewer.wrong = ("beat-2",)

    async def trial():
        for sid in (await call(tools, "film_status"))["remaining"]:
            await call(tools, "write_canvas", shot_id=sid, source=SOURCE)
            await call(tools, "render_preview", shot_id=sid)
            await call(tools, "review_preview", shot_id=sid)
        for round_ in range(1, MAX_FILM_REVIEWS + 1):
            verdict = await call(tools, "review_film")
            assert not verdict["pass"] and verdict["round"] == round_
            if round_ > 1:
                assert "上一轮你提出的阻塞问题" in reviewer.prompts[-1]
            if round_ < MAX_FILM_REVIEWS:
                assert not (await call(tools, "submit_film"))["ok"]
                # change a shot so the next review is a fresh one
                await call(
                    tools,
                    "write_canvas",
                    shot_id="beat-3",
                    source=SOURCE.replace("50", str(60 + round_)),
                )
                await call(tools, "render_preview", shot_id="beat-3")
                await call(tools, "review_preview", shot_id="beat-3")
        assert "limit reached" in verdict["next"]
        return await call(tools, "submit_film")

    assert asyncio.run(trial())["status"] == "film_ready_for_human_review"
    package = json.loads(
        (session.folder / "candidate" / "review-package.json").read_text()
    )
    assert (
        package["admin_attention"][0]["shot_id"] == "beat-2"
        and package["film_review_rounds"] == MAX_FILM_REVIEWS
    )


def test_after_the_film_review_limit_shots_are_frozen_and_a_human_can_extend_a_review_budget(
    tmp_path,
):
    from services.explainer_video.lab.director.stages.visual import (
        registry,
        MAX_FILM_REVIEWS,
    )

    session, reviewer, call = film_ready(tmp_path)
    session.begin_film()
    session.state["film_review_ledger"] = [
        {"round": i + 1, "key": "k", "pass": False, "blockers": []}
        for i in range(MAX_FILM_REVIEWS)
    ]
    session.persist()
    tools = registry(
        session,
        reviewer,
        capture_fn=make_preview,
        calibrate_fn=no_calibration,
        export_fn=lambda folder: {"video": "film.mp4"},
    )

    async def trial():
        frozen = await call(
            tools, "write_canvas", shot_id="beat-2", source=SOURCE.replace("50", "77")
        )
        assert not frozen["ok"] and "submit_film" in frozen["error"]

    asyncio.run(trial())
    with pytest.raises(VideoError, match="reviewer and a reason"):
        session.extend_review_budget("beat-2", reviewer="", reason="")
    row = session.extend_review_budget(
        "beat-2", reviewer="admin-a", reason="current version never reviewed"
    )
    assert row["extra"] == 1 and row["grants"][0]["reviewer"] == "admin-a"


def test_a_caption_that_is_fading_in_is_reported_as_on_schedule():
    rows = shot_review.text_by_frame(
        [
            {
                "seconds": 5.22,
                "labels": [
                    {"role": "caption", "text": "只要满足那组规则。", "alpha": 0.1}
                ],
            }
        ]
    )
    assert (
        rows[0]["caption"] is None
        and rows[0]["caption_fading_in"] == "只要满足那组规则。"
    )
    shot = {"id": "beat-0", "duration": 10, "must_see": "Rules", "captions": []}
    spec = shot_review.contract(
        shot, {"shots": [shot], "visual_bible": {}}, aesthetic()
    )
    assert "不是 timing 问题" in shot_review.prompt(spec, [], [])


def test_a_caption_correction_must_keep_every_caption_of_the_shot(tmp_path):
    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    selected(session)
    from services.explainer_video.lab.director.stages.visual import registry

    class Reviewer:
        model_name = "fake"

        async def async_think(self, *a, **k):
            raise AssertionError("no science check for a malformed correction")

    tools = registry(session, Reviewer())
    sid = (
        session.state["selected"][0]
        if isinstance(session.state["selected"], list)
        else list(session.state["selected"])[0]
    )
    current = session.director.shot(sid)["captions"]

    async def call(**kwargs):
        return [
            json.loads(x)
            async for x in tools.get("correct_captions").async_stream_run(**kwargs)
        ][-1]

    result = asyncio.run(
        call(
            shot_id=sid,
            captions=current[: max(0, len(current) - 1)] or [],
            reason="Wording fix that drops a caption by mistake.",
        )
    )
    assert not result["ok"] and f"send all {len(current)}" in result["error"]


def test_patch_canvas_edits_the_current_source_in_place(tmp_path):
    from services.explainer_video.lab.director.stages.visual import registry

    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    selected(session)
    tools = registry(
        session, None, capture_fn=make_preview, calibrate_fn=no_calibration
    )

    async def call(name, **kwargs):
        return [
            json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    async def trial():
        assert (await call("write_canvas", shot_id="beat-0", source=SOURCE))["ok"]
        assert "50" in SOURCE
        missing = await call(
            "patch_canvas",
            shot_id="beat-0",
            edits=[{"old": "no such text", "new": "x"}],
        )
        assert not missing["ok"] and "occurs 0 times" in missing["error"]
        first = SOURCE[SOURCE.index("50") - 12 : SOURCE.index("50") + 2]
        assert SOURCE.count(first) == 1
        assert (
            await call(
                "patch_canvas",
                shot_id="beat-0",
                edits=[{"old": first, "new": first[:-2] + "70"}],
            )
        )["ok"]
        assert session.director.state["components"]["beat-0"][
            "source"
        ] == SOURCE.replace(first, first[:-2] + "70", 1)

    asyncio.run(trial())


def test_render_repair_uses_one_shared_schedule_without_automatic_refresh(
    tmp_path, monkeypatch
):
    # 局部修复→诊断→重排→停止共用四次，不再另加一次自动预算刷新。
    from services.explainer_video.lab.director.stages.tools import (
        source as source_tools,
    )

    monkeypatch.setattr(source_tools, "HANDOFF_VERSIONS", 10000)
    from services.explainer_video.lab.director.stages.visual import (
        registry,
        MAX_TECHNICAL_FAILURES,
    )

    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    selected(session)

    def failing(folder, shot, source):
        p = make_preview(folder, shot, source)
        p.update(
            technical_pass=False,
            layout_issues=[{"kind": "text_collision", "seconds": 1, "text": "a"}],
        )
        return p

    tools = registry(session, None, capture_fn=failing, calibrate_fn=no_calibration)

    async def call(name, **kwargs):
        return [
            json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    async def trial():
        results = []
        for i in range(MAX_TECHNICAL_FAILURES):
            assert (
                await call(
                    "write_canvas",
                    shot_id="beat-0",
                    source=SOURCE.replace("50", str(100 + i)),
                )
            )["ok"]
            results.append(await call("render_preview", shot_id="beat-0"))
        return results

    results = asyncio.run(trial())
    assert not any("budget_refreshed" in row for row in results)
    assert [row["repair_stage"] for row in results] == [
        "local",
        "diagnose",
        "restructure",
        "stop",
    ]
    assert all("stop" not in row for row in results[:-1])
    assert (
        "stop" in results[-1]
        and session.state["stuck_shots"]["beat-0"]["reason"] == "technical_failures"
    )


def test_used_up_review_budget_restores_the_last_passing_version(tmp_path):
    # Smoke 11-05: shot-sign passed review, was edited again, and the budget ran out on an unreviewed edit.
    from services.explainer_video.lab.director.stages.visual import registry

    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    selected(session)

    def preview_with_source(folder, shot, source):
        from pathlib import Path

        p = make_preview(folder, shot, source)
        (Path(p["directory"]) / "component.js").write_text(source)
        return p

    class Reviewer:
        def __init__(self):
            self.calls = 0

        async def async_think(self, messages, *args, **kwargs):
            self.calls += 1
            return LLMResponse(
                content=json.dumps(
                    shot_verdict(
                        prompt_text(messages),
                        blocker=None if self.calls == 1 else f"Problem {self.calls}.",
                    )
                )
            )

    reviewer = Reviewer()
    tools = registry(
        session, reviewer, capture_fn=preview_with_source, calibrate_fn=no_calibration
    )

    async def call(name, **kwargs):
        return [
            json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    async def trial():
        passing = SOURCE.replace("50", "51")
        for i in range(shot_review.MAX_FRESH_REVIEWS):
            assert (
                await call(
                    "write_canvas",
                    shot_id="beat-0",
                    source=SOURCE.replace("50", str(51 + i)),
                )
            )["ok"]
            assert (await call("render_preview", shot_id="beat-0"))["ok"]
            assert (await call("review_preview", shot_id="beat-0"))["pass"] == (i == 0)
        assert (
            await call(
                "write_canvas", shot_id="beat-0", source=SOURCE.replace("50", "99")
            )
        )["ok"]
        assert (await call("render_preview", shot_id="beat-0"))["ok"]
        last = await call("review_preview", shot_id="beat-0")
        assert (
            last["pass"]
            and last["restored_version"] == 1
            and session.director.state["components"]["beat-0"]["source"] == passing
        )

    asyncio.run(trial())
    assert (
        reviewer.calls == shot_review.MAX_FRESH_REVIEWS
        and session.state["status"] != "needs_human_visual_judgement"
    )


def test_used_up_budget_without_a_pass_keeps_the_version_with_fewest_blockers(tmp_path):
    from services.explainer_video.lab.director.stages.visual import registry

    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    selected(session)

    def preview_with_source(folder, shot, source):
        from pathlib import Path

        p = make_preview(folder, shot, source)
        (Path(p["directory"]) / "component.js").write_text(source)
        return p

    class Reviewer:
        async def async_think(self, messages, *args, **kwargs):
            return LLMResponse(
                content=json.dumps(
                    shot_verdict(prompt_text(messages), blocker="Still wrong.")
                )
            )

    tools = registry(
        session, Reviewer(), capture_fn=preview_with_source, calibrate_fn=no_calibration
    )

    async def call(name, **kwargs):
        return [
            json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    async def trial():
        for i in range(shot_review.MAX_FRESH_REVIEWS):
            await call(
                "write_canvas",
                shot_id="beat-0",
                source=SOURCE.replace("50", str(51 + i)),
            )
            await call("render_preview", shot_id="beat-0")
            await call("review_preview", shot_id="beat-0")
        await call("write_canvas", shot_id="beat-0", source=SOURCE.replace("50", "99"))
        await call("render_preview", shot_id="beat-0")
        return await call("review_preview", shot_id="beat-0")

    last = asyncio.run(trial())
    assert (
        not last["pass"]
        and last["accepted_version"]
        and session.state["admin_attention"][-1]["kind"] == "accepted_with_issues"
    )
    assert session.state["shot_reviews"]["beat-0"]["unresolved_blockers"]


def test_a_persistent_explanation_gap_cannot_become_a_pass_on_the_second_try(tmp_path):
    # Learning is a product requirement. Iteration limits stop the loop; they
    # cannot turn an unchanged explanation gap into an acceptable picture.
    from services.explainer_video.lab.director.stages.visual import registry

    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    selected(session)
    sid = "beat-0"
    shot = session.director.shot(sid)
    if not (shot.get("education") or {}).get("explanation"):
        import pytest

        pytest.skip("fixture story has no education.explanation")

    class Reviewer:
        async def async_think(self, messages, *args, **kwargs):
            v = shot_verdict(prompt_text(messages))
            v["learner"] = {
                "can_follow": False,
                "missing_step": "the step is only in the caption",
            }
            return LLMResponse(content=json.dumps(v))

    tools = registry(
        session, Reviewer(), capture_fn=make_preview, calibrate_fn=no_calibration
    )

    async def call(name, **kwargs):
        return [
            json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    async def trial():
        out = []
        for i in range(2):
            await call(
                "write_canvas", shot_id=sid, source=SOURCE.replace("50", str(61 + i))
            )
            await call("render_preview", shot_id=sid)
            out.append(await call("review_preview", shot_id=sid))
        return out

    first, second = asyncio.run(trial())
    assert not first["pass"] and first["blockers"][-1]["rule"] == "teach"
    assert not second["pass"] and any(
        m.get("rule") == "teach" for m in second["blockers"]
    )
    assert not any(m.get("rule") == "teach" for m in second["minor"])


def test_a_render_timeout_reports_missing_evidence_without_diagnosing_the_source(
    tmp_path,
):
    # Maths batch 11-07 ug-clt s3: 58 timeouts reported as "could not use these arguments".
    import subprocess
    from services.explainer_video.lab.director.stages.visual import registry

    session, reviewer, _ = film_ready(tmp_path)
    session.begin_film()

    captures = []

    def slow(folder, shot, source):
        captures.append(source)
        raise subprocess.TimeoutExpired(["worker.py"], 50)

    tools = registry(session, reviewer, capture_fn=slow, calibrate_fn=no_calibration)

    async def call(name, **kwargs):
        return [
            json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    from test_director_film import SOURCE

    asyncio.run(call("write_canvas", shot_id="beat-2", source=SOURCE))
    out = asyncio.run(call("render_preview", shot_id="beat-2"))
    assert (
        not out["ok"]
        and "did not finish measuring" in out["error"]
        and "Check renderer load" in out["error"]
        and "could not use these arguments" not in out["error"]
    )
    asyncio.run(call("render_preview", shot_id="beat-2"))
    # Reproduce the lever prototype's five identical render_preview requests.
    # A retry that cannot produce measurements must not trigger another expensive capture.
    for _ in range(3):
        refused = asyncio.run(call("render_preview", shot_id="beat-2"))
        assert "timed out twice" in refused["error"]
    assert captures == [SOURCE, SOURCE]
    assert session.state["render_timeouts"]["beat-2"] == 2
    assert not session.state["technical_failures"].get("beat-2")
    assert not session.state["shot_reviews"].get("beat-2")
    unchanged = asyncio.run(call("write_canvas", shot_id="beat-2", source=SOURCE))
    assert "timed out twice" in unchanged["error"]

    edited = SOURCE.replace("50", "71")
    asyncio.run(call("write_canvas", shot_id="beat-2", source=edited))
    asyncio.run(call("render_preview", shot_id="beat-2"))
    assert (
        session.state["render_timeouts"]["beat-2"] == 3
        and session.state["technical_failures"]["beat-2"]["count"] == 1
    )
    assert captures[-1] == edited


def test_concurrent_preview_requests_share_the_timeout_limit_and_explicit_repair_reopens_it(
    tmp_path,
):
    import subprocess
    import threading
    from services.explainer_video.lab.director.stages.tools.convergence import (
        begin_repair_cycle,
    )
    from services.explainer_video.lab.director.stages.visual import registry

    session, reviewer, _ = film_ready(tmp_path)
    session.begin_film()
    captures = []
    working = threading.Event()
    release = threading.Event()
    allow_success = False

    def capture(folder, shot, source):
        captures.append(shot["id"])
        if allow_success:
            return make_preview(folder, shot, source)
        working.set()
        assert release.wait(5)
        raise subprocess.TimeoutExpired(["worker.py"], 50)

    tools = registry(session, reviewer, capture_fn=capture, calibrate_fn=no_calibration)
    tools.get("write_canvas").fn(shot_id="beat-2", source=SOURCE)
    preview = tools.get("render_preview").fn

    async def simultaneous():
        tasks = [asyncio.create_task(preview(shot_id="beat-2")) for _ in range(5)]
        assert await asyncio.to_thread(working.wait, 1)
        release.set()
        return await asyncio.gather(*tasks, return_exceptions=True)

    failures = asyncio.run(simultaneous())
    assert all(isinstance(error, VideoError) for error in failures)
    assert captures == ["beat-2", "beat-2"]
    # A retained session refuses the same real capture after a process restart.
    session = VisualSession(
        session.folder, tmp_path / "editorial", reviewer_model=session.reviewer_model
    )
    preview = (
        registry(session, reviewer, capture_fn=capture, calibrate_fn=no_calibration)
        .get("render_preview")
        .fn
    )
    with pytest.raises(VideoError, match="timed out twice"):
        asyncio.run(preview(shot_id="beat-2"))
    begin_repair_cycle(
        session.state, "beat-2", "renderer load fixed after the failed attempt"
    )
    allow_success = True
    result = asyncio.run(preview(shot_id="beat-2"))
    assert result["technical_pass"] and len(captures) == 3
    assert session.state["render_timeouts"]["beat-2"] == 2


def test_a_slow_second_judge_is_replaced_by_a_fresh_first_family_vote(
    tmp_path, monkeypatch
):
    """11-11 admin: haiku took a median 300 s per jury vote and every round waited for it; cap it at 200 s."""
    from services.explainer_video.lab.director.stages.visual import registry
    import time

    def decisions(folder):
        path = folder / "decisions.jsonl"
        return (
            [json.loads(lx) for lx in path.read_text().splitlines() if lx.strip()]
            if path.exists()
            else []
        )

    monkeypatch.setenv("EXPLAINER_REVIEW_JURY", "2")
    monkeypatch.setattr(
        "services.explainer_video.lab.director.stages.tools.review.second_deadline",
        lambda: 0.2,
    )
    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    selected(session)

    class Reviewer:
        def __init__(self, delay=0):
            self.calls = 0
            self.delay = delay

        async def async_think(self, messages, *args, **kwargs):
            self.calls += 1
            await asyncio.sleep(self.delay)
            return LLMResponse(
                content=json.dumps(shot_verdict(prompt_text(messages), blocker=None))
            )

    first, slow = Reviewer(), Reviewer(delay=5)
    tools = registry(
        session,
        first,
        capture_fn=make_preview,
        calibrate_fn=no_calibration,
        second_llm=slow,
    )

    async def call(name, **kwargs):
        return [
            json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    async def trial():
        assert (await call("write_canvas", shot_id="beat-0", source=SOURCE))["ok"]
        assert (await call("render_preview", shot_id="beat-0"))["ok"]
        started = time.monotonic()
        verdict = await call("review_preview", shot_id="beat-0")
        return verdict, time.monotonic() - started

    verdict, took = asyncio.run(trial())
    assert verdict["pass"] and took < 3 and slow.calls >= 1
    rows = [
        r for r in decisions(session.folder) if r.get("decision") == "second_replaced"
    ]
    assert rows and "timed out" in rows[0]["reason"]
    jury = [r for r in decisions(session.folder) if r.get("decision") == "jury"]
    assert jury and jury[-1]["size"] == 2  # still two votes


def test_unreadable_layout_findings_no_longer_go_to_the_reviewers(tmp_path):
    """11-11 管理员：线压字、对比度过低是真的看不清，不再放行；画面空/主体小仍交给审片员。"""
    from services.explainer_video.lab.director.stages.visual import registry

    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    selected(session)

    def failing(folder, shot, source):
        return make_preview(folder, shot, source) | {
            "technical_pass": False,
            "layout_issues": [
                {"kind": "text_low_contrast", "text": "x", "evidence": "faint"}
            ],
        }

    tools = registry(session, None, capture_fn=failing, calibrate_fn=no_calibration)

    async def call(name, **kwargs):
        return [
            json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    async def trial():
        await call("write_canvas", shot_id="beat-0", source=SOURCE)
        await call("render_preview", shot_id="beat-0")
        return await call("review_preview", shot_id="beat-0")

    result = asyncio.run(trial())
    assert not result.get("ok") and "programmatic checks" in result["error"]


def test_a_passing_review_must_accept_every_waived_finding():
    from services.explainer_video.lab.director.reviews import shot_review
    from services.explainer_video.lab.director.reviews.policy import REVIEW_CHECKS

    spec = {"must_see": ["画面里有一只兔子"]}
    verdict = {
        "perception": {
            "light_sources": "左上",
            "shadows": "右下，连着物体",
            "rays_and_arrows": "无",
            "contacts_and_scale": "兔子在草地上",
        },
        "observations": ["兔子在画面中央"],
        "physical_consistency": {"consistent": True, "evidence": "影子背离光源"},
        "viewer_takeaway": {
            "belief": "兔子在草地上",
            "correct": True,
            "evidence": "与事实一致",
        },
        "learner": {"can_follow": True, "missing_step": "无"},
        "must_see": [
            {"index": 0, "visible": True, "seconds": "0–5s", "evidence": "中央可见兔子"}
        ],
        "problems": [],
        "pass": True,
        "taste_score": 4,
        "explanation_score": 4,
        "checks": {key: True for key in REVIEW_CHECKS},
    }
    with pytest.raises(VideoError, match="accepted_issues"):
        shot_review.normalize(dict(verdict), spec, [], waived={"stage_sparse"})
    accepted = dict(verdict)
    accepted["accepted_issues"] = [{"kind": "stage_sparse", "why": "留白是刻意的对比"}]
    out = shot_review.normalize(accepted, spec, [], waived={"stage_sparse"})
    assert out["pass"] and out["accepted_issues"][0]["kind"] == "stage_sparse"


def test_the_same_must_see_blocker_twice_is_called_a_contract_problem():
    """合同自相矛盾时，重画解决不了：第二次同因被拦要明确说“怀疑合同”。"""
    from services.explainer_video.lab.director.stages.tools.review import (
        note_contract_escalation,
    )

    state = {}
    first = {"pass": False, "blockers": [{"rule": "must_see:1", "evidence": "no x₀"}]}
    assert note_contract_escalation(state, "s6", dict(first)) is None
    second = {"pass": False, "blockers": [{"rule": "must_see:1", "evidence": "no x₀"}]}
    note = note_contract_escalation(state, "s6", second)
    assert note and "合同" in note and "must_see:1" in note
    assert second["contract_note"] == note


def test_contract_symbols_in_a_beat_must_be_drawn():
    """节拍里的 x₀/x₁ 在画面标签里找不到 → 预警；标签用了同一个符号就不报。"""
    from services.explainer_video.lab.director.checks.contract import (
        contract_symbol_issues,
    )

    shot = {
        "beats": [{"start": 5, "end": 10, "see": "两个点 x₀、x₁ 代表变量取假/取真"}],
        "captions": [{"zh": "看这两个点", "en": "look here"}],
    }
    wrong = [{"seconds": 8, "labels": [{"text": "A", "alpha": 1}]}]
    issues = contract_symbol_issues(wrong, shot)
    assert {i["text"] for i in issues} == {"x₀", "x₁"}
    right = [
        {
            "seconds": 8,
            "labels": [{"text": "x_0", "alpha": 1}, {"text": "x1", "alpha": 1}],
        }
    ]
    assert contract_symbol_issues(right, shot) == []


def test_a_cached_pass_that_never_signed_the_waived_findings_is_not_reused():
    """同一份源码 → 同一个 identity，但放行清单可能后来才报出来：复用缓存要连清单一起比。"""
    from services.explainer_video.lab.director.stages.tools.review import (
        unsigned_waivers,
    )

    preview = {"waived_issues": [{"kind": "text_over_graphics"}]}
    assert unsigned_waivers({"pass": True}, preview) == {"text_over_graphics"}
    assert (
        unsigned_waivers(
            {
                "pass": True,
                "accepted_issues": [
                    {"kind": "text_over_graphics", "why": "压住的是装饰"}
                ],
            },
            preview,
        )
        == set()
    )
    # 否决票不需要签字，照旧复用
    assert unsigned_waivers({"pass": False}, preview) == set()


def test_a_missed_patch_shows_the_closest_line_in_the_current_source():
    """工人拿旧行去 patch 时只被告知"occurs 0 times"只能猜；给出当前最接近的一行即可照抄。"""
    from services.explainer_video.lab.director.stages.tools.source import _closest_line

    source = "const a = 1;\nctx.fillStyle = palette.blue;\nctx.fillRect(x, y, w, h);\n"
    hint = _closest_line("ctx.fillSyle = palette.blue;", source, 0)
    assert "Closest line" in hint and "ctx.fillStyle = palette.blue;" in hint
    assert _closest_line("nothing like this", "const a = 1;\n", 0) == ""
    assert _closest_line("a", source, 3) == ""  # 出现多次不是"找不到"，不给候选


def test_a_blocker_restated_word_for_word_is_not_counted_as_rechecked():
    """已修好的项被原句照抄回来，会把发布判定越积越多：同一句、无新证据 → 降级为待人工确认。"""
    from services.explainer_video.lab.director.stages.tools.review import (
        demote_verbatim_carryovers,
    )

    prior = [{"index": 0, "rule": "must_see:1", "evidence": "QC/QA 栏在左侧 x=87–249"}]
    echoed = {
        "pass": False,
        "blockers": [
            {
                "rule": "must_see:1",
                "carried_over": True,
                "prior_index": 0,
                "evidence": "QC/QA 栏在左侧 x=87–249",
            }
        ],
        "minor": [],
    }
    out = demote_verbatim_carryovers(dict(echoed), prior)
    assert out["pass"] is True and out["blockers"] == []
    assert out["unverified_blockers"][0]["unverified"] is True
    assert "待人工确认" in out["unverified_blockers"][0]["note"]

    fresh = {
        "pass": False,
        "blockers": [
            {
                "rule": "must_see:1",
                "carried_over": True,
                "prior_index": 0,
                "evidence": "当前帧里 QC/QA 栏仍在左侧 x=90–250（新坐标）",
            }
        ],
        "minor": [],
    }
    kept = demote_verbatim_carryovers(dict(fresh), prior)
    assert kept["pass"] is False and len(kept["blockers"]) == 1


def test_a_cross_shot_extension_lets_the_shot_be_reviewed_once_more(
    tmp_path, monkeypatch
):
    """跨镜审美点名后给的那次额度必须真的能换成一次审片。

    11-13 soap2：s2 的油分子画成黑色，单镜审片（只看这一镜）放过了；跨镜审美要求改，
    但那一镜的审片预算已用尽、还已经被"带问题放行"，于是模型既不敢改也审不了，
    连调 10 次 inspect_visual 被守护停住。
    """
    monkeypatch.setenv("EXPLAINER_ACCEPT_WITH_ISSUES", "0")
    import time as _time

    from services.explainer_video.lab.director.stages.visual import (
        grant_style_review_budget,
        registry,
    )

    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    selected(session)

    class Reviewer:
        def __init__(self):
            self.calls = 0

        async def async_think(self, messages, config=None, **kwargs):
            self.calls += 1
            return LLMResponse(
                content=json.dumps(
                    shot_verdict(
                        prompt_text(messages), blocker=f"Problem {self.calls}."
                    )
                )
            )

    reviewer = Reviewer()
    tools = registry(
        session, reviewer, capture_fn=make_preview, calibrate_fn=no_calibration
    )

    async def call(name, **kwargs):
        return [
            json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    async def trial():
        for i in range(shot_review.MAX_FRESH_REVIEWS):
            assert (
                await call(
                    "write_canvas",
                    shot_id="beat-0",
                    source=SOURCE.replace("50", str(51 + i)),
                )
            )["ok"]
            assert (await call("render_preview", shot_id="beat-0"))["ok"]
            assert not (await call("review_preview", shot_id="beat-0"))["pass"]

        session.state["style_reviews"] = {
            "k1": {
                "pass": False,
                "at": _time.time(),
                "blockers": [
                    {
                        "shot_id": "beat-0",
                        "rule": "hard_failure:2",
                        "evidence": "colours differ",
                    }
                ],
            }
        }
        session.persist()
        assert grant_style_review_budget(session) == ["beat-0"]
        assert grant_style_review_budget(session) == []  # 只给一次

        assert (
            await call(
                "write_canvas", shot_id="beat-0", source=SOURCE.replace("50", "77")
            )
        )["ok"]
        assert (await call("render_preview", shot_id="beat-0"))["ok"]
        last = await call("review_preview", shot_id="beat-0")
        # 第 N+1 次真的跑了（额度换到了一次真实审片），结论仍是不过
        assert reviewer.calls == shot_review.MAX_FRESH_REVIEWS + 1
        assert last["ok"] is True and last["pass"] is False

    asyncio.run(trial())


def test_a_cross_shot_extension_only_goes_to_representative_shots(tmp_path):
    from services.explainer_video.lab.director.stages.visual import (
        grant_style_review_budget,
    )

    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    selected(session)
    session.state["style_reviews"] = {
        "k1": {
            "pass": False,
            "at": 1,
            "blockers": [
                {"shot_id": "beat-0", "rule": "hard_failure:2", "evidence": "a"},
                {
                    "shot_id": "beat-9",
                    "rule": "hard_failure:2",
                    "evidence": "not selected",
                },
            ],
        }
    }
    assert grant_style_review_budget(session) == ["beat-0"]
    assert "beat-9" not in session.state["review_budget_extensions"]

    # 跨镜通过之后不再给
    session.state["style_reviews"]["k2"] = {"pass": True, "at": 2, "blockers": []}
    assert grant_style_review_budget(session) == []


def test_a_version_rejected_by_a_higher_layer_is_not_restored(tmp_path):
    """版本账本：单镜过了、但被跨镜审美或整片审查否过的版本，不能当"更好的版本"退回。

    11-13 soap2 的闭环：改完审不过 → 预算用尽 → 退回"最近通过版本"，而那一版正是
    跨镜审美点名要改的 → 再改 → 再退。
    """
    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    identity_a, identity_b = "a" * 64, "b" * 64

    session.note_version_verdict("beat-0", "shot", identity_a, True)
    session.note_version_verdict("beat-0", "shot", identity_b, True)
    session.note_version_verdict(
        "beat-0", "style", identity_a, False, ["hard_failure:2"]
    )

    assert session.version_rejected_by_higher_layer(identity_a) is True
    assert session.version_rejected_by_higher_layer(identity_b) is False

    # 整片审查也算更高层
    session.note_version_verdict("beat-0", "film", identity_b, False, ["must_see:1"])
    assert session.version_rejected_by_higher_layer(identity_b) is True

    # 后来通过（比如改好了）应当解除
    session.note_version_verdict("beat-0", "style", identity_a, True)
    assert session.version_rejected_by_higher_layer(identity_a) is False


def test_an_advisory_lets_a_drawn_run_adopt_a_non_verdict_change(tmp_path, monkeypatch):
    """只改兜底逻辑、不动判据的补丁，应当能落到已经画过的运行上，并留一条迁移记录。"""
    from services.explainer_video.lab.director.stages import visual as V

    editorial = editorial_ready(tmp_path / "editorial")
    first = VisualSession(tmp_path / "visual", editorial.folder)
    # 造出"已经画过、绑定是旧的"状态
    first.state["binding"] = "0" * 64
    first.state["implementation_files"] = {
        **V.visual_identity_files(),
        "shot_review.py": "older",
    }
    first.state["binding_parts"] = {
        **(first.state.get("binding_parts") or {}),
        "implementation": "0" * 64,
    }
    first.persist()
    # 让它看起来"已经画过一镜"：否则 untouched 分支会先命中，测不到 advisory
    canvas = tmp_path / "visual" / "director-session.json"
    row = json.loads(canvas.read_text())
    row.setdefault("components", {})["beat-0"] = {
        "identity": "c" * 64,
        "source": "// drawn",
    }
    row.setdefault("previews", {})["beat-0"] = {"identity": "c" * 64}
    canvas.write_text(json.dumps(row))

    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "identity_advisory.json").write_text(
        json.dumps(
            {
                "to": V.visual_identity(),
                "allow": ["shot_review.py"],
                "legacy_adopt": True,
                "reason": "only the fallback choice changed, no verdict moved",
            }
        )
    )
    monkeypatch.setattr(V, "DOCS", docs)

    resumed = VisualSession(tmp_path / "visual", editorial.folder)
    assert resumed.state["binding"] != "0" * 64
    migration = resumed.state["identity_migrations"][-1]
    assert "advisory" in migration["reason"]
    assert (
        resumed.state["implementation_files"]["shot_review.py"]
        == V.visual_identity_files()["shot_review.py"]
    )


def _a_passing_older_version(session, tmp_path, source):
    """造一个"审片通过过的旧版本"：目录 + component.js + 历史结论。"""
    from services.explainer_video.lab.director.render.canvas import identity

    shot = session.director.shot("beat-0")
    key = identity(shot, source)
    directory = tmp_path / "visual" / "shots" / "beat-0" / key[:16]
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "component.js").write_text(source)
    session.state.setdefault("versions", {}).setdefault("beat-0", []).append(
        {"identity": key, "directory": str(directory), "n": 1}
    )
    session.state.setdefault("shot_review_history", {})[key] = {"pass": True}
    session.persist()
    return key


def _run_out_the_budget(session, tools):
    async def trial():
        async def call(name, **kwargs):
            return [
                json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
            ][-1]

        await call("write_canvas", shot_id="beat-0", source=SOURCE.replace("50", "88"))
        await call("render_preview", shot_id="beat-0")
        first = await call("review_preview", shot_id="beat-0")
        if not first.get("pass"):
            # 预算 1 轮：第一次正常审，第二次才走"用尽"的收尾
            await call(
                "write_canvas", shot_id="beat-0", source=SOURCE.replace("50", "89")
            )
            await call("render_preview", shot_id="beat-0")
        return await call("review_preview", shot_id="beat-0")

    return asyncio.run(trial())


def test_restore_brings_back_a_passing_version(tmp_path, monkeypatch):
    """基线：预算用尽时，退回一个通过过、且没有被更高层否过的版本。"""
    monkeypatch.setenv("EXPLAINER_ACCEPT_WITH_ISSUES", "0")
    monkeypatch.setattr(shot_review, "MAX_FRESH_REVIEWS", 1)
    from services.explainer_video.lab.director.stages.visual import registry

    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    selected(session)
    key = _a_passing_older_version(session, tmp_path, SOURCE.replace("50", "61"))

    class Reviewer:
        async def async_think(self, messages, config=None, **kwargs):
            return LLMResponse(
                content=json.dumps(
                    shot_verdict(prompt_text(messages), blocker="Problem.")
                )
            )

    tools = registry(
        session, Reviewer(), capture_fn=make_preview, calibrate_fn=no_calibration
    )
    last = _run_out_the_budget(session, tools)
    assert last.get("restored_from") == key[:16]


def test_restore_refuses_a_version_the_style_review_rejected(tmp_path, monkeypatch):
    """闭环的另一半：那一版被跨镜审美点名过，就不能再被当成"更好的版本"退回。"""
    monkeypatch.setenv("EXPLAINER_ACCEPT_WITH_ISSUES", "0")
    monkeypatch.setattr(shot_review, "MAX_FRESH_REVIEWS", 1)
    from services.explainer_video.lab.director.stages.visual import registry

    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    selected(session)
    key = _a_passing_older_version(session, tmp_path, SOURCE.replace("50", "61"))
    session.note_version_verdict("beat-0", "style", key, False, ["hard_failure:2"])

    class Reviewer:
        async def async_think(self, messages, config=None, **kwargs):
            return LLMResponse(
                content=json.dumps(
                    shot_verdict(prompt_text(messages), blocker="Problem.")
                )
            )

    tools = registry(
        session, Reviewer(), capture_fn=make_preview, calibrate_fn=no_calibration
    )
    last = _run_out_the_budget(session, tools)
    assert last["ok"] is False and "human visual decision" in last["error"]


def test_a_human_note_buys_a_fresh_review(tmp_path):
    """11-14: with the review budget spent, a human note could never be confirmed fixed — review_preview only
    answered "budget used up, keeping version N", so pnp2 rewrote s5 149 times against a note it could not close."""
    session, reviewer, call = film_ready(tmp_path)
    session.begin_film()
    sid = "beat-0"
    # 这一镜的审片预算已用尽（做过上限那么多轮）
    from services.explainer_video.lab.director.reviews import shot_review

    session.state.setdefault("review_ledger", {})[sid] = [
        {"version": shot_review.MAX_FRESH_REVIEWS}
    ]
    session.state.setdefault("review_budget_extensions", {})[sid] = {
        "extra": 0,
        "grants": [],
    }
    session.add_feedback(
        [{"shot_id": sid, "seconds": 1.0, "note": "这里要明显高于那里"}]
    )
    row = session.state["review_budget_extensions"][sid]
    assert row["extra"] == 2
    assert row["grants"][-1]["reviewer"] == "admin"
    assert "must be reviewable" in row["grants"][-1]["reason"]


def test_a_shot_that_is_rewritten_forever_is_stopped(tmp_path):
    """11-15: pnp2 s5 reached 149 versions while a dead review budget kept answering "budget used up"."""
    from services.explainer_video.lab.director.stages.tools.common import (
        MAX_VERSIONS_PER_SHOT,
    )
    from services.explainer_video.lab.director.stages.visual import registry

    session, reviewer, call = film_ready(tmp_path)
    session.begin_film()
    tools = registry(
        session, reviewer, capture_fn=make_preview, calibrate_fn=no_calibration
    )
    session.state.setdefault("versions", {})["beat-0"] = [
        {"n": n} for n in range(1, MAX_VERSIONS_PER_SHOT + 1)
    ]
    out = asyncio.run(call(tools, "write_canvas", shot_id="beat-0", source=SOURCE))
    assert out["ok"] is False
    # 11-17：15 版起不再是"churn 报错"，而是把这一镜连同审片意见转交管理员
    assert "转人工" in out["error"]
    assert session.state["handoff"]["beat-0"]["version"] == MAX_VERSIONS_PER_SHOT


def test_the_same_failure_three_times_brings_a_strategy_and_five_stops_it():
    """11-15 compound/rainbow: six identical failures ended the topic (paraphrased quote, unchanged patch)."""
    import asyncio

    from services.explainer_video.lab.director.stages.editorial import EditorialTool

    class Session:
        def __init__(self):
            self.state = {"tool_calls": 0}
            self.lock = asyncio.Lock()
            self.logs = []

        def persist(self):
            pass

        def log(self, *args, **kwargs):
            self.logs.append((args, kwargs))

    calls = []

    def fn(**kwargs):
        calls.append(kwargs)
        raise ValueError("quote not found in source-x")

    tool = EditorialTool("record_fact", "record a fact", {}, [], fn, Session())

    async def once():
        return json.loads([x async for x in tool.async_stream_run(quote="q")][-1])

    async def run():
        return [await once() for _ in range(5)]

    out = asyncio.run(run())
    assert "第 3 次同样的失败" in out[2]["error"] and "逐字片段" in out[2]["error"]
    assert out[3]["ok"] is False and "第 4 次同样的失败" in out[3]["error"]
    # 第五次不再执行函数本身
    assert "不再执行" in out[4]["error"]
    assert len(calls) == 4


def test_the_ladder_counts_by_error_not_by_arguments():
    """11-16 compound: the author tried a different quote each time, so the old args-keyed ladder never fired
    and the loop-breaker killed the topic first. The third failure of the same kind now brings the strategy."""
    import asyncio

    from services.explainer_video.lab.director.stages.editorial import EditorialTool

    class Session:
        def __init__(self):
            self.state = {"tool_calls": 0}
            self.lock = asyncio.Lock()

        def persist(self):
            pass

        def log(self, *args, **kwargs):
            pass

    def fn(**kwargs):
        raise ValueError(f"quote not found in source-x: {kwargs.get('quote')}")

    tool = EditorialTool(
        "record_fact",
        "record a fact",
        {"quote": {"type": "string"}},
        ["quote"],
        fn,
        Session(),
    )
    quotes = ["第一段引文不是逐字", "第二段引文也不一样", "第三段又换了句子"]

    async def run():
        out = []
        for quote in quotes:
            out.append(
                json.loads([x async for x in tool.async_stream_run(quote=quote)][-1])
            )
        return out

    out = asyncio.run(run())
    assert "第 3 次同样的失败" in out[2]["error"]
    assert "逐字片段" in out[2]["error"]
    assert "第 3 次" not in out[1]["error"]


def test_a_human_note_lifts_the_churn_cap(tmp_path):
    """11-15: the version cap stops a shot that is looping — unless a person has just asked for a change."""
    from services.explainer_video.lab.director.stages.tools.common import (
        MAX_VERSIONS_PER_SHOT,
    )
    from services.explainer_video.lab.director.stages.visual import registry

    session, reviewer, call = film_ready(tmp_path)
    session.begin_film()
    tools = registry(
        session, reviewer, capture_fn=make_preview, calibrate_fn=no_calibration
    )
    session.state.setdefault("versions", {})["beat-0"] = [
        {"n": n, "identity": f"v{n}"} for n in range(1, MAX_VERSIONS_PER_SHOT + 1)
    ]
    blocked = asyncio.run(call(tools, "write_canvas", shot_id="beat-0", source=SOURCE))
    assert blocked["ok"] is False
    session.add_feedback(
        [{"shot_id": "beat-0", "seconds": 1.0, "note": "这里要明显高于那里"}]
    )
    allowed = asyncio.run(
        call(tools, "write_canvas", shot_id="beat-0", source=SOURCE.replace("50", "70"))
    )
    assert allowed["ok"] is True, allowed.get("error")


def test_a_regression_keeps_the_shot_unpassed_even_though_the_review_passed(tmp_path):
    """11-14 (T7): pnp2 s5's items were fixed, broken again, and the shot still counted as done."""
    session, reviewer, call = film_ready(tmp_path)
    session.begin_film()
    review = session.state["shot_reviews"]["beat-0"]
    old = "3秒帧中只见两条交叉蓝色箭头，未见每行、每列、每块各有箭头指向子句"
    session.state.setdefault("shot_holds", {})["beat-0"] = [
        {"rule": "must_see:0", "evidence": old}
    ]
    review["blockers"] = [
        {
            "rule": "must_see:0",
            "evidence": "3秒帧中只见两条交叉蓝色箭头，没有每行每列每块的箭头",
        }
    ]
    status = session.film_status()
    row = next(r for r in status["shots"] if r["shot_id"] == "beat-0")
    assert row["passed"] is False and "回归" in row["reason"]


def test_all_shots_passed_triggers_the_deterministic_film_finish(tmp_path, monkeypatch):
    """11-16 daily《大模型限流》：8 镜全过、整片审查 0 轮，模型写完总结就停，produce 把整部片判失败。"""
    from types import SimpleNamespace

    from services.explainer_video.lab.director.stages import parallel

    session, reviewer, call = film_ready(tmp_path)
    session.begin_film()
    # 收尾只关心"还有没有镜头没过"：这里把它固定为全部过审
    monkeypatch.setattr(parallel, "VisualSession", lambda *a, **k: session)
    monkeypatch.setattr(session, "film_status", lambda: {"shots": [], "remaining": []})
    monkeypatch.setattr(session, "open_feedback", lambda: [])

    called = []

    class Tool:
        def __init__(self, name):
            self.name = name

        async def fn(self):
            called.append(self.name)
            if self.name == "review_film":
                session.state.setdefault("film_review_ledger", []).append({"round": 1})
                return {"pass": True, "blockers": []}
            return {"video": "film.mp4", "review_package": "pkg.json"}

    class Base:
        def get(self, name):
            return Tool(name)

    monkeypatch.setattr(parallel, "registry", lambda *a, **k: Base())
    monkeypatch.setattr(
        parallel, "VisualLLM", lambda *a, **k: SimpleNamespace(model_name="fixture")
    )
    monkeypatch.setattr(
        parallel, "get_vision_llm", lambda: SimpleNamespace(model_name="fixture")
    )
    out = asyncio.run(
        parallel.finalize_if_ready(
            session.folder,
            session.state["editorial_folder"],
            {"status": "needs_agent_work"},
        )
    )
    assert called == ["review_film", "submit_film"]
    assert out["video"] == "film.mp4"
    assert out["finished_by"] == "deterministic_finalizer"


def test_the_finalizer_leaves_an_unfinished_film_alone(tmp_path, monkeypatch):
    from services.explainer_video.lab.director.stages import parallel

    session, reviewer, call = film_ready(tmp_path)
    session.begin_film()
    # 还有一镜没过：不该替模型收尾
    monkeypatch.setattr(parallel, "VisualSession", lambda *a, **k: session)
    monkeypatch.setattr(
        session, "film_status", lambda: {"shots": [], "remaining": ["beat-1"]}
    )
    monkeypatch.setattr(
        parallel,
        "registry",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("不该构建工具")),
    )
    out = asyncio.run(
        parallel.finalize_if_ready(
            session.folder,
            session.state["editorial_folder"],
            {"status": "needs_agent_work"},
        )
    )
    assert out["status"] == "needs_agent_work"


def test_a_failed_film_review_is_routed_back_to_the_named_shot(tmp_path, monkeypatch):
    """11-16《气象灾害防御》：整片审查拦下 s5/s7 的 viewer 口径，但下一轮只看到"整片没过"。"""
    from types import SimpleNamespace

    from services.explainer_video.lab.director.stages import parallel

    session, reviewer, call = film_ready(tmp_path)
    session.begin_film()
    monkeypatch.setattr(parallel, "VisualSession", lambda *a, **k: session)
    monkeypatch.setattr(session, "film_status", lambda: {"shots": [], "remaining": []})
    monkeypatch.setattr(session, "open_feedback", lambda: [])

    class Tool:
        def __init__(self, name):
            self.name = name

        async def fn(self):
            if self.name == "review_film":
                session.state.setdefault("film_review_ledger", []).append({"round": 1})
                return {
                    "pass": False,
                    "blockers": [
                        {
                            "shot_id": "beat-0",
                            "rule": "viewer",
                            "seconds": 5.0,
                            "evidence": "观众会相信：红色预警一律停止外出，超出了已核实事实",
                        }
                    ],
                }
            return {"video": "film.mp4"}

    class Base:
        def get(self, name):
            return Tool(name)

    monkeypatch.setattr(parallel, "registry", lambda *a, **k: Base())
    monkeypatch.setattr(
        parallel, "VisualLLM", lambda *a, **k: SimpleNamespace(model_name="fixture")
    )
    monkeypatch.setattr(
        parallel, "get_vision_llm", lambda: SimpleNamespace(model_name="fixture")
    )
    out = asyncio.run(
        parallel.finalize_if_ready(
            session.folder,
            session.state["editorial_folder"],
            {"status": "needs_agent_work"},
        )
    )
    assert out["routed_to_shots"] == ["beat-0"]
    notes = [f for f in session.state["admin_feedback"] if f["status"] == "open"]
    assert len(notes) == 1 and notes[0]["shot_id"] == "beat-0"
    assert notes[0]["reviewer"] == "film_review"


def test_two_processes_cannot_drive_the_same_film(tmp_path):
    """11-16：手动轮与队列续跑同时写 visual-session.json，把对方的 .tmp 覆盖掉，persist 崩溃。"""
    import pytest

    from services.explainer_video.lab.director.stages.parallel import RunLock
    from services.explainer_video import VideoError

    with RunLock(tmp_path):
        with pytest.raises(VideoError, match="已经有进程在跑"):
            with RunLock(tmp_path):
                pass
    # 锁释放后可以再进
    with RunLock(tmp_path):
        assert (tmp_path / ".run.lock").exists()


def test_budget_cap_below_what_is_already_spent_is_rejected(tmp_path):
    """11-16：续跑传 max_steps=400，而该片已累计 728 步，所有 worker 第一步就失败。"""
    import pytest

    from services.explainer_video.lab.director.stages.parallel import (
        check_budget_headroom,
    )
    from services.explainer_video import VideoError

    class Session:
        state = {"budget": {"steps": 728, "tokens": 27_000_000}}

    with pytest.raises(VideoError, match="已消耗"):
        check_budget_headroom(Session(), {"max_steps": 400})
    with pytest.raises(VideoError, match="已消耗"):
        check_budget_headroom(Session(), {"max_tokens": 25_000_000})
    check_budget_headroom(Session(), {"max_steps": 1400, "max_tokens": 60_000_000})


def test_a_shot_past_fifteen_versions_is_handed_to_the_admin(tmp_path):
    """11-17：s6 为了"取走令牌"改了 143 版。到 15 版必须转人工，而不是继续磨。"""
    from services.explainer_video.lab.director.stages.tools.common import (
        HANDOFF_VERSIONS,
    )
    from services.explainer_video.lab.director.stages.visual import registry

    session, reviewer, call = film_ready(tmp_path)
    session.begin_film()
    tools = registry(
        session, reviewer, capture_fn=make_preview, calibrate_fn=no_calibration
    )
    session.state.setdefault("versions", {})["beat-0"] = [
        {"n": n, "identity": f"v{n}"} for n in range(1, HANDOFF_VERSIONS + 1)
    ]
    out = asyncio.run(call(tools, "write_canvas", shot_id="beat-0", source=SOURCE))
    assert out["ok"] is False
    assert "转人工" in out["error"]
    row = session.state["handoff"]["beat-0"]
    assert row["version"] == HANDOFF_VERSIONS
    assert "options" in row and len(row["options"]) == 3
    assert session.state["status"] == "needs_human_visual_judgement"


def test_an_open_admin_note_lets_the_shot_keep_being_edited(tmp_path):
    """有未决管理员意见时，不因为版数多就转人工（人刚给过明确方向）。"""
    from services.explainer_video.lab.director.stages.tools.common import (
        HANDOFF_VERSIONS,
    )
    from services.explainer_video.lab.director.stages.visual import registry

    session, reviewer, call = film_ready(tmp_path)
    session.begin_film()
    tools = registry(
        session, reviewer, capture_fn=make_preview, calibrate_fn=no_calibration
    )
    session.state.setdefault("versions", {})["beat-0"] = [
        {"n": n, "identity": f"v{n}"} for n in range(1, HANDOFF_VERSIONS + 1)
    ]
    session.add_feedback(
        [{"shot_id": "beat-0", "seconds": 1.0, "note": "这里要明显高于那里"}]
    )
    out = asyncio.run(
        call(tools, "write_canvas", shot_id="beat-0", source=SOURCE.replace("50", "70"))
    )
    assert out["ok"] is True
    assert "handoff" not in session.state or "beat-0" not in session.state["handoff"]


def test_an_old_admin_note_no_longer_exempts_a_churning_shot(tmp_path):
    """11-17：fb-2 一直 open，s6 就能一直改到 143 版。意见之后只有 10 版机会。"""
    import time

    from services.explainer_video.lab.director.stages.tools.common import (
        HANDOFF_VERSIONS,
    )
    from services.explainer_video.lab.director.stages.visual import registry

    session, reviewer, call = film_ready(tmp_path)
    session.begin_film()
    tools = registry(
        session, reviewer, capture_fn=make_preview, calibrate_fn=no_calibration
    )
    now = time.time()
    session.state.setdefault("versions", {})["beat-0"] = [
        {"n": n, "identity": f"v{n}", "at": now - 1000 + n}
        for n in range(1, HANDOFF_VERSIONS + 1)
    ]
    session.add_feedback(
        [{"shot_id": "beat-0", "seconds": 1.0, "note": "这里要明显高于那里"}]
    )
    session.state["admin_feedback"][-1]["created_at"] = (
        now - 1200
    )  # 意见比这些版本都早，之后已改过 15 版
    out = asyncio.run(call(tools, "write_canvas", shot_id="beat-0", source=SOURCE))
    assert out["ok"] is False and "转人工" in out["error"]
