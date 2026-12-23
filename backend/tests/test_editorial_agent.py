"""Research/story gates and real shared-agent-loop behavior; no paid calls."""

import copy
import asyncio
import json

import pytest

from agent_core.llm.base import LLMResponse, StreamFinishEvent, ToolCallRequest
from services.explainer_video import VideoError
from services.explainer_video.lab.director.stages.editorial import (
    complete_turns,
    EditorialSession,
    publisher,
    redirect_link,
    source_index,
    run,
    story_schema,
    experiment_budget,
    provider_failure,
)
from services.explainer_video.lab.director.checks.layout import collisions
from test_director_film import story as base_story


TEXT = "A molecule can redirect a small part of incoming light into other directions. The result depends on wavelength and particle size. "


def seed(session):
    for i, url in enumerate(
        (
            "https://science.nasa.gov/a",
            "https://spaceplace.nasa.gov/b",
            "https://www.noaa.gov/c",
        )
    ):
        session.state["sources"][f"s{i}"] = {
            "id": f"s{i}",
            "url": url,
            "text": TEXT,
            "status": "read",
        }
    session.state["searches"] = [{"query": str(i)} for i in range(3)] + [
        {"query": "latest " + __import__("time").strftime("%Y")},
        {"query": "news breakthrough " + __import__("time").strftime("%Y")},
    ]
    for i in range(4):
        session.add_fact(
            {
                "id": f"f{i}",
                "claim": "Some incoming light changes direction.",
                "source_id": f"s{i % 3}",
                "quote": TEXT[:76],
                "limitations": "A simplified description.",
                "story_value": "Explain the visible ray.",
            }
        )


def story():
    result = base_story()
    result["visual_bible"] = {
        "world": "Flat scientific illustration",
        "palette": {
            "background": "#F5F1E8",
            "ink": "#203247",
            "blue": "#2E78BB",
            "red": "#D66751",
        },
        "typography": "One font, three levels",
        "recurring_objects": ["one observer"],
        "camera_grammar": "Stable comparison",
    }
    for direction in result["directions"]:
        direction.update(
            approach="Observable comparison",
            strength="Clear evidence",
            risk="Too much text",
        )
    result.update(
        narrative_design={
            key: "A concrete editorial choice"
            for key in (
                "central_question",
                "audience_prior",
                "change_in_understanding",
                "ending_answer",
                "omitted_and_why",
            )
        },
        art_direction={
            "standard_id": "editorial-instrument-v3.1",
            "specific_choices": ["One stable observer and clear ink hierarchy."],
            "avoid": ["Decorative cards."],
        },
    )
    for shot in result["shots"]:
        shot.update(
            fact_ids=["f0"],
            new_understanding="The ray can change direction.",
            why_here="Resolve the preceding question.",
        )
        shot.update(reveal_at=3, sound_events=[])
        # 11-10: picture contract as timed beats; start_image / end_image / must_see are derived from them.
        shot["beats"] = [
            {"start": 0, "end": 11, "see": "A beam is approaching"},
            {"start": 11, "end": shot["duration"], "see": "The wave reaches the eye"},
        ]
    return result


def verdict(**extra):
    return {
        "pass": True,
        "observations": ["The incoming and redirected rays share a source."],
        "issues": [],
        **extra,
    }


def test_quotes_and_actual_reads_are_required(tmp_path):
    session = EditorialSession(tmp_path, "A question")
    seed(session)
    fact = copy.deepcopy(session.state["facts"]["f0"])
    fact["quote"] = "A statement that the source never made."
    with pytest.raises(VideoError, match="quote not found"):
        session.add_fact(fact)
    fact["quote"] = TEXT[:76]
    session.state["sources"]["s0"]["status"] = "search_hit"
    with pytest.raises(VideoError, match="has not been read"):
        session.add_fact(fact)


def test_publisher_aliases_do_not_count_as_diversity():
    assert publisher("https://science.nasa.gov/a") == publisher(
        "https://spaceplace.nasa.gov/b"
    )
    assert publisher("https://www.noaa.gov/c") != publisher(
        "https://science.nasa.gov/a"
    )
    assert publisher("https://physics.ox.ac.uk/a") == "ox.ac.uk"


def test_search_redirect_links_do_not_count_as_publishers(tmp_path):
    goto = "https://www.google.com/goto?url=CAESbAHrOzAV"
    assert redirect_link(goto) and not redirect_link(
        "https://www.google.com/search/about"
    )
    session = EditorialSession(tmp_path, "A question")
    for i, url in enumerate(("https://science.nasa.gov/a", goto + "1", goto + "2")):
        session.state["sources"][f"s{i}"] = {
            "id": f"s{i}",
            "url": url,
            "text": TEXT,
            "status": "read",
        }
    session.state["searches"] = [{"query": str(i)} for i in range(3)] + [
        {"query": "latest " + __import__("time").strftime("%Y")},
        {"query": "news breakthrough " + __import__("time").strftime("%Y")},
    ]
    for i in range(4):
        session.add_fact(
            {
                "id": f"f{i}",
                "claim": "Some incoming light changes direction.",
                "source_id": f"s{i % 3}",
                "quote": TEXT[:76],
                "limitations": "A simplified description.",
                "story_value": "Explain the visible ray.",
            }
        )
    with pytest.raises(VideoError, match="1 publishers"):
        session.evidence_ready()


def test_inspection_index_omits_snippets_and_redirect_tokens():
    sources = {
        "a": {
            "id": "a",
            "url": "https://spaceplace.nasa.gov/x",
            "title": "Read page",
            "text": TEXT,
            "status": "read",
            "snippet": "lead",
        },
        "b": {
            "id": "b",
            "url": "https://www.google.com/goto?url=CAESopaque",
            "title": "Hit",
            "snippet": "unverified lead text",
            "status": "search_hit",
        },
    }
    index = source_index(sources)
    dumped = json.dumps(index)
    assert (
        "unverified lead text" not in dumped
        and "CAESopaque" not in dumped
        and TEXT not in dumped
    )
    assert index["read"][0]["url"] == "https://spaceplace.nasa.gov/x" and index["read"][
        0
    ]["total_chars"] == len(TEXT)
    assert index["unread_search_hits"] == [
        {"id": "b", "title": "Hit", "publisher": "unresolved-redirect"}
    ]


def test_inspection_points_to_persistent_facts_instead_of_repeating_them(tmp_path):
    from services.explainer_video.lab.director.stages.editorial import registry

    session = EditorialSession(tmp_path, "A question")
    seed(session)
    result = registry(session, llm=None).get("inspect_editorial").fn()
    assert (
        result["facts"]["ids"] == ["f0", "f1", "f2", "f3"]
        and result["facts"]["count"] == 4
    )
    assert TEXT[:76] not in json.dumps(result, ensure_ascii=False)


def test_resume_drops_only_an_incomplete_trailing_tool_turn():
    done = [
        {"role": "user", "content": "start"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "a",
                    "type": "function",
                    "function": {"name": "x", "arguments": "{}"},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "a", "content": "{}"},
    ]
    partial = done + [
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "b",
                    "type": "function",
                    "function": {"name": "x", "arguments": "{}"},
                },
                {
                    "id": "c",
                    "type": "function",
                    "function": {"name": "x", "arguments": "{}"},
                },
            ],
        },
        {"role": "tool", "tool_call_id": "b", "content": "{}"},
    ]
    assert complete_turns(partial) == done
    assert complete_turns(done) == done
    assert complete_turns(done[:1]) == done[:1]


def test_invalid_shot_id_error_names_the_id_and_rule(tmp_path):
    session = EditorialSession(tmp_path, "A question")
    seed(session)
    data = story()
    data["shots"][0]["id"] = "Shot_1"
    with pytest.raises(VideoError, match="'Shot_1'.*lowercase"):
        session.set_story(data)
    data = story()
    data["shots"][1]["id"] = data["shots"][0]["id"]
    with pytest.raises(VideoError, match="used twice"):
        session.set_story(data)


def test_nested_story_schema_exposes_authoring_fields():
    schema = story_schema()
    assert "narrative_design" in schema["required"]
    assert "central_question" in schema["properties"]["narrative_design"]["required"]
    shot = schema["properties"]["shots"]["items"]
    assert {"fact_ids", "new_understanding", "why_here"} <= set(shot["required"])
    assert "start" in shot["properties"]["captions"]["items"]["required"]


def test_experiment_defaults_have_no_cumulative_limit_but_explicit_caps_work():
    budget = experiment_budget()
    assert all(
        getattr(budget, name) is None
        for name in (
            "max_steps",
            "max_tool_calls",
            "max_tokens",
            "max_credits",
            "deadline",
        )
    )
    budget.tokens = 282097
    budget.steps = 200
    budget.tool_calls = 500
    assert budget.exceeded() is None
    assert experiment_budget(max_tokens=280000).max_tokens == 280000
    assert experiment_budget(max_tokens=0, max_steps=0, timeout=0).deadline is None
    limited = experiment_budget(max_tokens=20)
    limited.tokens = 21
    assert limited.exceeded() == "max_tokens"
    with pytest.raises(ValueError):
        experiment_budget(max_steps=-1)


def test_gateway_waf_is_classified_separately_from_model_rejection():
    response = LLMResponse(
        content="",
        finish_reason="error",
        metadata={
            "error": True,
            "error_message": '<script>location.href="https://waf.tencent.com/501page.html?u=private&id=trace-123&st=01"</script>',
            "http_status": 403,
            "provider_request_id": "req-123",
            "exception_type": "PermissionDeniedError",
        },
    )
    diagnosis = provider_failure(response)
    assert diagnosis["category"] == "gateway_waf_response"
    assert diagnosis["http_status"] == 403 and diagnosis["waf_reference"] == "trace-123"
    assert (
        not diagnosis["model_rejection_established"]
        and not diagnosis["root_cause_established"]
    )
    assert "private" not in json.dumps(diagnosis)


def test_provider_failure_is_not_reported_as_agent_quality_failure(tmp_path):
    class Model:
        model_name = "fixture-model"
        base_url = "fixture://gateway"

        async def stream_think(self, messages, **kwargs):
            yield StreamFinishEvent(
                LLMResponse(
                    content="",
                    finish_reason="error",
                    metadata={
                        "error": True,
                        "error_message": "https://waf.tencent.com/501page.html?id=trace-123&st=01",
                        "http_status": 403,
                        "provider_request_id": "request-123",
                    },
                )
            )

    result = asyncio.run(run(tmp_path, "A question", raw=Model()))
    assert result["status"] == "provider_unavailable"
    state = json.loads((tmp_path / "editorial-session.json").read_text())
    assert state["provider_failure"]["category"] == "gateway_waf_response"
    assert all(value is None for value in state["budget_limits"].values())


def test_complete_story_needs_research_and_evidence_links(tmp_path):
    session = EditorialSession(tmp_path, "A question")
    with pytest.raises(VideoError, match="research incomplete"):
        session.set_story(story())
    seed(session)
    data = story()
    data["shots"][0]["fact_ids"] = ["invented"]
    with pytest.raises(VideoError, match="recorded fact ids"):
        session.set_story(data)
    session.set_story(story())
    with pytest.raises(VideoError, match="science"):
        session.submit()


def test_revision_invalidates_both_reviews_and_intervention_blocks_autonomy(tmp_path):
    session = EditorialSession(tmp_path, "A question")
    seed(session)
    session.set_story(story())
    session.save_review("science", verdict())
    session.save_review("story", verdict())
    changed = story()
    changed["logline"] = "A revised scientific question"
    session.set_story(changed)
    assert not session.state["reviews"]
    session.save_review("science", verdict())
    session.save_review("story", verdict())
    session.state["interventions"] = ["Operator fixed the plot"]
    with pytest.raises(VideoError, match="external"):
        session.submit()


def test_evidence_revision_changes_identity_and_revokes_reviews(tmp_path):
    session = EditorialSession(tmp_path, "A question")
    seed(session)
    session.set_story(story())
    old = session.state["story_key"]
    session.save_review("science", verdict())
    session.save_review("story", verdict())
    fact = copy.deepcopy(session.state["facts"]["f0"])
    fact["limitations"] = "Narrower conditions now apply."
    session.add_fact(fact)
    assert session.state["story_key"] != old and not session.state["reviews"]
    with pytest.raises(VideoError, match="science"):
        session.submit()


def test_contradictory_review_is_error_not_approval(tmp_path):
    session = EditorialSession(tmp_path, "A question")
    seed(session)
    session.set_story(story())
    with pytest.raises(VideoError, match="contradictory"):
        session.save_review("science", verdict(**{"pass": False}))
    assert not session.state["reviews"]


def test_review_transport_failure_resumes_only_missing_editor_not_new_verdict(tmp_path):
    from services.explainer_video.lab.director.stages.editorial import registry

    session = EditorialSession(tmp_path, "A question")
    seed(session)
    session.set_story(story())

    class Reviewer:
        def __init__(self):
            self.calls = []

        async def review(self, messages):
            self.calls.append(messages[0]["content"])
            if len(self.calls) == 2:
                raise VideoError("review provider failed")
            return verdict()

    reviewer = Reviewer()
    tool = registry(session, reviewer).get("review_story")

    async def call():
        return [json.loads(x) async for x in tool.async_stream_run()][-1]

    assert not asyncio.run(call())["ok"]
    assert (
        "science" in session.state["reviews"] and session.state["reviewed_keys"] == []
    )
    assert asyncio.run(call())["ok"] and len(reviewer.calls) == 3
    assert (
        reviewer.calls[1] == reviewer.calls[2]
        and reviewer.calls[0] != reviewer.calls[2]
    )
    assert "already reviewed" in asyncio.run(call())["error"]
    assert len(reviewer.calls) == 3


def test_local_draft_patch_checks_version_preserves_other_shots_and_revokes_reviews(
    tmp_path, monkeypatch
):
    # The refusal is opt-in since 11-09 (a serial author cannot race with itself, and a buried key cost six retries);
    # this test guards the strict mode that still refuses a stale key.
    monkeypatch.setenv("EXPLAINER_PATCH_STRICT", "1")
    from services.explainer_video.lab.director.stages.editorial import registry
    from services.explainer_video.common import digest

    session = EditorialSession(tmp_path, "A question")
    seed(session)
    session.set_story(story())
    session.save_review("science", verdict())
    session.save_review("story", verdict())
    old = copy.deepcopy(session.state["story"])
    base = digest(old)
    tool = registry(session, None).get("patch_story")

    async def call(key, patches):
        return [
            json.loads(x)
            async for x in tool.async_stream_run(base_draft_key=key, patches=patches)
        ][-1]

    patch = [
        {
            "op": "replace",
            "shot_id": "beat-4",
            "path": "/captions",
            "value": [
                {
                    "start": 1,
                    "end": 7,
                    "zh": "改变方向的部分光",
                    "en": "Part of the light changes direction.",
                }
            ],
        }
    ]
    assert asyncio.run(call(base, patch))["ok"]
    assert session.state["story"]["shots"][5] == old["shots"][5]
    assert session.state["story"]["shots"][4]["captions"] != old["shots"][4]["captions"]
    assert not session.state["reviews"]
    assert "draft changed" in asyncio.run(call(base, patch))["error"]
    current = digest(session.state["story"])
    bad = [{"op": "replace", "shot_id": "beat-4", "path": "/duration", "value": 1}]
    assert not asyncio.run(call(current, bad))["ok"]
    # Invalid candidate is retained for the agent to recover, but not accepted.
    saved = json.loads((tmp_path / "editorial-draft.json").read_text())
    assert (
        saved["shots"][4]["duration"] == 1
        and session.state["story"]["shots"][4]["duration"] == 22
    )
    assert asyncio.run(
        call(
            digest(saved),
            [{"op": "replace", "shot_id": "beat-4", "path": "/duration", "value": 22}],
        )
    )["ok"]


def test_invalid_latest_draft_cannot_fall_back_to_old_submitted_approval(tmp_path):
    session = EditorialSession(tmp_path, "A question")
    seed(session)
    session.set_story(story())
    session.save_review("science", verdict())
    session.save_review("story", verdict())
    session.submit()
    invalid = story()
    invalid["shots"][1]["duration"] = 1
    with pytest.raises(VideoError):
        session.set_story(invalid)
    with pytest.raises(VideoError, match="latest draft"):
        session.submit()
    # Explicitly restoring exactly the same known-reviewed story needs no
    # reroll. A changed valid story would invalidate both old approvals.
    session.set_story(story())
    assert session.submit()["submitted"]


def test_visible_label_overlap_is_reported_but_hidden_text_is_ignored():
    labels = [
        {"text": "Wavelength", "bounds": [50, 50, 170, 75], "alpha": 1},
        {"text": "Blue: short", "bounds": [70, 68, 190, 90], "alpha": 1},
    ]
    result = collisions(labels, seconds=7.25)
    assert result and result[0]["texts"] == ["Wavelength", "Blue: short"]
    labels[1]["alpha"] = 0.01
    assert not collisions(labels, seconds=7.25)


def test_real_browser_reports_overlapping_main_labels(tmp_path):
    import os
    import subprocess
    import sys

    if os.getenv("RUN_VIZ_BROWSER_TESTS") != "1":
        pytest.skip("set RUN_VIZ_BROWSER_TESTS=1")
    from services.explainer_video.lab.director.render.canvas import HERE
    from services.explainer_video.common import brand_svg

    source = 'function draw(ctx,t,d,A){A.text(ctx,"Wavelength",250,180,24,"#203247");A.text(ctx,"Blue light",265,187,22,"#203247");return {};}'
    payload = {
        "payload": {
            "shot": {"id": "overlap-probe", "duration": 4, "captions": []},
            "source": source,
            "brand_sprite": brand_svg(),
        },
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
    assert observed["layout_samples"] >= 16
    # Since 11-07 the host moves the later label out of the way and reports it; the check itself is tested in checks.layout.
    assert not any(
        row.get("texts") == ["Wavelength", "Blue light"]
        for row in observed["layout_issues"]
    )
    moved = [
        lx
        for st in observed["states"]
        for lx in st["labels"]
        if lx["text"] == "Blue light" and (lx.get("fitted") or {}).get("avoided")
    ]
    assert moved and moved[0]["fitted"]["avoided"] == ["Wavelength"]


def test_shared_loop_agent_recovers_from_unresearched_story_and_finishes(tmp_path):
    class Search:
        def search(self, query, **kwargs):
            index = int(query[-1])
            return type(
                "Result",
                (),
                {
                    "results": [
                        {
                            "url": f"https://{('nasa.gov', 'noaa.gov', 'si.edu')[index]}/page",
                            "title": query,
                            "content": TEXT,
                        }
                    ]
                },
            )()

    async def fetch(_):
        return TEXT * 3

    class Model:
        model_name = "fixture-model"
        base_url = "fixture://editorial"

        def __init__(self):
            self.step = 0

        async def stream_think(self, messages, **kwargs):
            if not kwargs.get("tools"):
                yield StreamFinishEvent(
                    LLMResponse(
                        content=json.dumps(verdict()), usage={"total_tokens": 10}
                    )
                )
                return
            index = self.step
            self.step += 1
            if index == 0:
                name, args = "write_story", {"story": story()}
            elif index <= 3:
                name, args = (
                    "search_sources",
                    {
                        "query": f"question-{index - 1}",
                        "purpose": "Research a separate explanatory gap",
                    },
                )
            elif index <= 6:
                session = json.loads((tmp_path / "editorial-session.json").read_text())
                name, args = (
                    "read_source",
                    {"source_id": list(session["sources"])[index - 4]},
                )
            elif index <= 10:
                session = json.loads((tmp_path / "editorial-session.json").read_text())
                i = index - 7
                name, args = (
                    "record_fact",
                    {
                        "fact": {
                            "id": f"f{i}",
                            "claim": "Part of light changes direction.",
                            "source_id": list(session["sources"])[i % 3],
                            "quote": TEXT[:76],
                            "limitations": "Qualitative.",
                            "story_value": "Support a comparison.",
                        }
                    },
                )
            elif index == 11:
                name, args = "write_story", {"story": story()}
            elif index == 12:
                name, args = "review_story", {}
            elif index == 13:
                name, args = "submit_story", {}
            else:
                yield StreamFinishEvent(
                    LLMResponse(content="Submitted.", usage={"total_tokens": 5})
                )
                return
            yield StreamFinishEvent(
                LLMResponse(
                    content="",
                    tool_calls=[ToolCallRequest(str(index), name, args)],
                    finish_reason="tool_calls",
                    usage={"total_tokens": 10},
                )
            )

        async def async_think(self, messages, **kwargs):
            return LLMResponse(
                content=json.dumps(verdict()), usage={"total_tokens": 10}
            )

    result = asyncio.run(
        run(
            tmp_path,
            "A question",
            raw=Model(),
            search=Search(),
            fetch=fetch,
            max_steps=20,
        )
    )
    assert result["status"] == "story_ready_for_visual_development"
    session = json.loads((tmp_path / "editorial-session.json").read_text())
    assert session["tool_calls"] == 14 and session["model_calls"] == 17
    events = (tmp_path / "editorial-events.jsonl").read_text()
    assert "research incomplete" in events
    assert not session["interventions"]


def test_underlay_and_faint_text_rules():
    from services.explainer_video.lab.director.checks.layout import (
        text_over_graphics,
        faint_text,
    )

    def rows(f, n):
        return [
            {
                "text": "Label",
                "bounds": [0, 0, 60, 20],
                "edge_fraction": f,
                "edge_pixels": n,
                "source_line": 12,
                "object_id": "readout",
            }
        ]

    hits = text_over_graphics(
        [(1.0, rows(0.03, 40)), (1.25, rows(0.04, 50)), (2.0, rows(0.001, 1))]
    )
    assert (
        len(hits) == 1
        and hits[0]["first_seconds"] == 1.0
        and hits[0]["last_seconds"] == 1.25
        and hits[0]["worst"] == 0.04
        and hits[0]["worst_seconds"] == 1.25
        and hits[0]["source_line"] == 12
        and hits[0]["object_id"] == "readout"
    )
    assert not text_over_graphics([(1.0, rows(0.03, 10))])

    def label(a):
        return [{"text": "Note", "alpha": a}]

    fade = [(t / 4, label(a)) for t, a in enumerate((0.2, 0.5, 0.9, 1, 1))]
    held = [(t / 4, label(0.3)) for t in range(6)]
    assert not faint_text(fade)
    issue = faint_text(held)
    assert (
        issue
        and issue[0]["kind"] == "text_faint"
        and issue[0]["last_seconds"] - issue[0]["first_seconds"] >= 1
    )


def test_real_browser_flags_lines_through_labels_and_held_faint_text(tmp_path):
    import os
    import subprocess
    import sys

    if os.getenv("RUN_VIZ_BROWSER_TESTS") != "1":
        pytest.skip("set RUN_VIZ_BROWSER_TESTS=1")
    from services.explainer_video.lab.director.render.canvas import HERE
    from services.explainer_video.common import brand_svg

    source = """function draw(ctx,t,d,A){
  const g=ctx.createLinearGradient(0,0,0,300);g.addColorStop(0,"#d5dbe0");g.addColorStop(1,"#f5f1e8");
  ctx.fillStyle=g;ctx.fillRect(0,0,1280,300);A.text(ctx,"Clear sky label",300,150,24,"#203247");A.line(ctx,300,180,300,240,"#203247",2);
  A.line(ctx,700,100,1000,220,"#2E78BB",2);
  A.text(ctx,"Crossed label",850,160,24,"#203247");
  ctx.save();ctx.globalAlpha=.3;A.text(ctx,"Held faint",300,400,24,"#203247");ctx.restore();return {};
}"""
    payload = {
        "payload": {
            "shot": {"id": "underlay-probe", "duration": 4, "captions": []},
            "source": source,
            "brand_sprite": brand_svg(),
        },
        "directory": str(tmp_path),
        "video": False,
    }
    result = subprocess.run(
        [sys.executable, str(HERE / "worker.py")],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=60,
        env={"PATH": "/usr/bin:/bin:/usr/local/bin"},
    )
    assert result.returncode == 0, result.stderr[-1000:]
    issues = json.loads(result.stdout)["layout_issues"]
    crossings = [row for row in issues if row["kind"] == "text_over_graphics"]
    assert [row["text"] for row in crossings] == ["Crossed label"], issues
    assert crossings[0]["source_line"] == 5
    assert [row["line"] for row in crossings[0]["source_candidates"]] == [4]
    assert {row["text"] for row in issues if row["kind"] == "text_faint"} == {
        "Held faint"
    }


def test_a_list_of_arguments_gets_a_clear_one_call_per_item_error(tmp_path):
    from services.explainer_video.lab.director.stages.editorial import registry

    session = EditorialSession(tmp_path, "A question")
    tools = registry(session, None)

    async def trial():
        return [
            e
            async for e in tools.async_stream_execute(
                "c1", "record_fact", [{"id": "f0"}, {"id": "f1"}], 1
            )
        ]

    events = asyncio.run(trial())
    assert (
        "must be one JSON object" in events[-1].result
        and "one record_fact call per item" in events[-1].result
    )


def test_gateway_refusal_withdraws_the_sources_just_read_and_never_resends_them(
    tmp_path,
):
    secret = "UNIQUE-REFUSED-PASSAGE " * 20

    class Search:
        def search(self, query, **kwargs):
            return type(
                "Result",
                (),
                {
                    "results": [
                        {"url": "https://example.org/a", "title": "A", "content": TEXT}
                    ]
                },
            )()

    async def fetch(_):
        return secret + TEXT

    class Model:
        model_name = "fixture-model"
        base_url = "fixture://editorial"

        def __init__(self):
            self.step = 0
            self.sent = []

        async def stream_think(self, messages, **kwargs):
            index = self.step
            self.step += 1
            self.sent.append(json.dumps(messages, ensure_ascii=False))
            if index == 0:
                call = ("search_sources", {"query": "q", "purpose": "Find a source"})
            elif index == 1:
                sid = list(
                    json.loads((tmp_path / "editorial-session.json").read_text())[
                        "sources"
                    ]
                )[0]
                call = ("read_source", {"source_id": sid})
            elif index == 2:
                yield StreamFinishEvent(
                    LLMResponse(
                        content="",
                        finish_reason="error",
                        metadata={
                            "error": True,
                            "error_message": "https://waf.tencent.com/501page.html?id=trace-9&st=01",
                            "http_status": 501,
                        },
                    )
                )
                return
            elif index == 3:
                sid = list(
                    json.loads((tmp_path / "editorial-session.json").read_text())[
                        "sources"
                    ]
                )[0]
                call = ("read_source", {"source_id": sid})
            else:
                yield StreamFinishEvent(
                    LLMResponse(content="Stopping.", usage={"total_tokens": 5})
                )
                return
            yield StreamFinishEvent(
                LLMResponse(
                    content="",
                    tool_calls=[ToolCallRequest(str(index), *call)],
                    finish_reason="tool_calls",
                    usage={"total_tokens": 10},
                )
            )

    model = Model()
    from services.explainer_video.lab.director.robust.gateway import run_editorial

    result = asyncio.run(
        run_editorial(
            tmp_path,
            "A question",
            raw=model,
            search=Search(),
            fetch=fetch,
            max_steps=20,
        )
    )
    assert result["status"] == "needs_agent_work"
    assert "UNIQUE-REFUSED-PASSAGE" in model.sent[2]  # the request the gateway refused
    assert all("UNIQUE-REFUSED-PASSAGE" not in sent for sent in model.sent[3:])
    assert (
        "model gateway refused" in model.sent[3] and "could not fetch" in model.sent[4]
    )
    state = json.loads((tmp_path / "editorial-session.json").read_text())
    source = next(iter(state["sources"].values()))
    assert source["status"] == "gateway_refused" and source["text"] is None
    assert (
        state["gateway_refusals"][0]["failure"]["waf_reference"] == "trace-9"
        and "provider_failure" not in state
    )


def test_a_waf_stopped_run_without_a_source_to_withdraw_is_not_resumed(tmp_path):
    from services.explainer_video.lab.director.robust.gateway import run_editorial

    session = EditorialSession(tmp_path, "A question")
    session.state["provider_failure"] = {"category": "gateway_waf_response"}
    session.persist()
    (tmp_path / "editorial-history.json").write_text(
        json.dumps([{"role": "user", "content": "start"}])
    )

    class Model:
        model_name = "m"
        base_url = "x"

        async def stream_think(self, *a, **k):
            raise AssertionError("must not resend")

    assert (
        asyncio.run(run_editorial(tmp_path, "A question", raw=Model()))["status"]
        == "provider_unavailable"
    )


def blocker(target, text="The caption claims more than the quote supports.", **extra):
    return {
        "pass": False,
        "observations": ["Checked the shot against its fact."],
        "issues": [{"target_id": target, "evidence": text, "route": "story", **extra}],
    }


def test_minor_points_do_not_block_and_pass_is_derived(tmp_path):
    session = EditorialSession(tmp_path, "A question")
    seed(session)
    session.set_story(story())
    saved = session.save_review(
        "story", blocker("beat-1", "Wording could be warmer.", severity="minor")
    )
    assert (
        saved["pass"]
        and saved["issues"] == []
        and saved["minor"][0]["target_id"] == "beat-1"
    )
    assert saved["reviewer_pass_claim"] is False
    mixed = session.save_review(
        "science",
        {
            **blocker("beat-0"),
            "issues": blocker("beat-0")["issues"]
            + [
                {
                    "target_id": "beat-2",
                    "evidence": "Tone.",
                    "route": "story",
                    "severity": "minor",
                }
            ],
        },
    )
    assert not mixed["pass"] and [i["target_id"] for i in mixed["issues"]] == ["beat-0"]


def test_story_reviews_keep_a_ledger_flag_non_convergence_and_stop_at_the_limit(
    tmp_path,
):
    from services.explainer_video.lab.director.stages.editorial import (
        registry,
        MAX_STORY_REVIEWS,
    )

    session = EditorialSession(tmp_path, "A question")
    seed(session)
    session.set_story(story())

    class Reviewer:
        def __init__(self):
            self.prompts = []

        async def review(self, messages):
            self.prompts.append(messages[1]["content"])
            return blocker("beat-1")

    reviewer = Reviewer()
    tool = registry(session, reviewer).get("review_story")

    async def call():
        return [json.loads(x) async for x in tool.async_stream_run()][-1]

    results = []
    for i in range(MAX_STORY_REVIEWS):
        session.state["story_key"] = f"draft-{i}"
        session.state["reviews"] = {}
        results.append(asyncio.run(call()))
    assert "not_converging" not in results[1] and results[2]["not_converging"] == {
        "beat-1": 3
    }
    assert (
        "Simplify" in results[2]["next"]
        and results[0]["reviews_left"] == MAX_STORY_REVIEWS - 1
    )
    assert (
        "上一轮" not in reviewer.prompts[0]
        and "上一轮" in reviewer.prompts[2]
        and "more than the quote" in reviewer.prompts[2]
    )
    ledger = session.state["review_ledger"]
    assert [row["round"] for row in ledger] == list(
        range(1, MAX_STORY_REVIEWS + 1)
    ) and ledger[0]["story"]["issues"][0]["target_id"] == "beat-1"
    session.state["story_key"] = "one-more"
    session.state["reviews"] = {}
    stopped = asyncio.run(call())
    assert not stopped["ok"] and "human editorial decision" in stopped["error"]
    assert (
        session.state["status"] == "needs_human_editorial_judgement"
        and len(reviewer.prompts) == 2 * MAX_STORY_REVIEWS
    )


def test_near_identical_searches_are_flagged_then_refused(tmp_path):
    from services.explainer_video.lab.director.stages.editorial import (
        registry,
        similar_queries,
    )

    assert similar_queries(
        '"degree exactly 2" polynomials not a vector space',
        [{"query": "polynomials of degree exactly 2 not a vector space"}],
    )
    assert not similar_queries(
        "unit circle subspace",
        [{"query": "polynomials of degree exactly 2 not a vector space"}],
    )

    class Search:
        def search(self, query, **kwargs):
            return type(
                "Result",
                (),
                {
                    "results": [
                        {"url": "https://example.org/a", "title": "A", "content": TEXT}
                    ]
                },
            )()

    session = EditorialSession(tmp_path, "A question")
    tools = registry(session, None, Search(), None)

    async def call(q):
        return [
            json.loads(x)
            async for x in tools.get("search_sources").async_stream_run(
                query=q, purpose="p"
            )
        ][-1]

    first = asyncio.run(call("polynomials degree exactly 2 not vector space"))
    assert first["ok"] and "repeat_notice" not in first
    second = asyncio.run(call("polynomials of degree exactly 2 not a vector space"))
    assert (
        "near-identical to 1" in second["repeat_notice"]
        and "0 of 1 results are new" in second["repeat_notice"]
    )
    asyncio.run(call('"polynomials" degree exactly 2 not vector space'))
    refused = asyncio.run(call("polynomials degree exactly 2 is not a vector space"))
    assert not refused["ok"] and "near-identical searches" in refused["error"]
    assert asyncio.run(call("unit circle is not a subspace"))["ok"]


def test_patch_path_errors_name_the_real_array_length():
    from services.explainer_video.lab.director.stages.revise_story import (
        apply_story_patches,
    )

    data = story()
    sid = data["shots"][0]["id"]
    n = len(data["shots"][0]["action_timeline"])
    with pytest.raises(VideoError, match=f"has {n} entries .*replace the whole array"):
        apply_story_patches(
            data,
            [
                {
                    "op": "replace",
                    "shot_id": sid,
                    "path": f"/action_timeline/{n}",
                    "value": {},
                }
            ],
        )
    with pytest.raises(VideoError, match="is not a field"):
        apply_story_patches(
            data,
            [{"op": "replace", "shot_id": sid, "path": "/no_such_field", "value": "x"}],
        )
    changed = apply_story_patches(
        data,
        [
            {
                "op": "replace",
                "shot_id": sid,
                "path": "/action_timeline/0/action",
                "value": "New action",
            }
        ],
    )
    assert changed["shots"][0]["action_timeline"][0]["action"] == "New action"


def test_identical_failing_calls_are_flagged_by_the_registry(tmp_path):
    from services.explainer_video.lab.director.stages.editorial import registry

    session = EditorialSession(tmp_path, "A question")
    tools = registry(session, None)

    async def once():
        return [
            e
            async for e in tools.async_stream_execute(
                "c", "patch_story", {"base_draft_key": "x", "patches": []}, 1
            )
        ][-1].result

    first = asyncio.run(once())
    second = asyncio.run(once())
    assert (
        "repeat_notice" not in first
        and "failed 2 times" in json.loads(second)["repeat_notice"]
    )


def test_timeline_joins_calls_arguments_and_results_in_order(tmp_path):
    from services.explainer_video.lab.director.timeline import build

    folder = tmp_path / "editorial"
    folder.mkdir()
    call = {
        "id": "c1",
        "type": "function",
        "function": {"name": "read_source", "arguments": '{"source_id": "s1"}'},
    }
    (folder / "editorial-response-1793000000000000000.json").write_text(
        json.dumps(
            {
                "content": "Reading.",
                "tool_calls": [call],
                "usage": {"total_tokens": 12},
                "finish_reason": "tool_calls",
            }
        )
    )
    (folder / "editorial-history.json").write_text(
        json.dumps(
            [
                {"role": "assistant", "tool_calls": [call]},
                {
                    "role": "tool",
                    "tool_call_id": "c1",
                    "content": '{"ok": false, "error": "source body unavailable"}',
                },
            ]
        )
    )
    (folder / "editorial-events.jsonl").write_text(
        json.dumps(
            {
                "at": 1793000001.0,
                "kind": "tool_error",
                "tool": "read_source",
                "error": "source body unavailable",
            }
        )
        + "\n"
    )
    (folder / "editorial-session.json").write_text(
        json.dumps(
            {
                "status": "draft",
                "review_ledger": [
                    {
                        "round": 1,
                        "at": 1793000002.0,
                        "science": {
                            "pass": False,
                            "issues": [{"target_id": "s1", "evidence": "x"}],
                        },
                        "story": {"pass": True, "issues": []},
                    }
                ],
            }
        )
    )
    summary = build(tmp_path)
    rows = [
        json.loads(line)
        for line in (tmp_path / "actions.jsonl").read_text().splitlines()
    ]
    assert [r["kind"] for r in rows] == [
        "model_call",
        "tool",
        "review_round",
    ] and summary["failed_tool_calls"] == 1
    assert (
        rows[1]["arguments"] == '{"source_id": "s1"}'
        and rows[1]["error"] == "source body unavailable"
    )
    assert "review round 1" in (tmp_path / "timeline.html").read_text()


def test_an_accepted_story_stays_readable_after_editorial_code_changes(tmp_path):
    session = EditorialSession(tmp_path, "A question")
    session.state["identity"] = "older-code"
    session.persist()
    with pytest.raises(VideoError, match="inputs changed"):
        EditorialSession(tmp_path, "A question")
    session.state["status"] = "story_ready_for_visual_development"
    session.persist()
    assert (
        EditorialSession(tmp_path, "A question").accepted_under_identity == "older-code"
    )
    with pytest.raises(VideoError, match="inputs changed"):
        EditorialSession(tmp_path, "Another question")


def test_agent_and_ledger_see_the_normalized_verdict_not_the_raw_one(tmp_path):
    from services.explainer_video.lab.director.stages.editorial import registry

    session = EditorialSession(tmp_path, "A question")
    seed(session)
    session.set_story(story())

    class Reviewer:
        async def review(self, messages):
            return blocker(
                "beat-1", "Caption lands two seconds early.", severity="minor"
            )

    tool = registry(session, Reviewer()).get("review_story")

    async def call():
        return [json.loads(x) async for x in tool.async_stream_run()][-1]

    result = asyncio.run(call())
    assert (
        result["science"]["pass"]
        and result["story"]["pass"]
        and result["science"]["minor"]
    )
    assert session.state["review_ledger"][0]["science"] == {"pass": True, "issues": []}


def test_a_refused_turn_without_new_sources_is_removed_not_resent(tmp_path):
    from services.explainer_video.lab.director.robust.gateway import withdraw

    session = EditorialSession(tmp_path, "A question")
    session.state["provider_failure"] = {
        "category": "gateway_waf_response",
        "waf_reference": "r1",
    }
    session.persist()
    call = {
        "id": "w1",
        "type": "function",
        "function": {
            "name": "write_story",
            "arguments": '{"story": {"title": "REFUSED-DRAFT"}}',
        },
    }
    history = [
        {"role": "user", "content": "start"},
        {"role": "assistant", "tool_calls": [call]},
        {
            "role": "tool",
            "tool_call_id": "w1",
            "content": '{"ok": false, "error": "x"}',
        },
    ]
    (tmp_path / "editorial-history.json").write_text(json.dumps(history))
    assert withdraw(tmp_path) == ["turn:write_story"]
    saved = json.loads((tmp_path / "editorial-history.json").read_text())
    assert (
        "REFUSED-DRAFT" not in json.dumps(saved)
        and saved[-1]["role"] == "user"
        and "gateway refused" in saved[-1]["content"]
    )
    state = json.loads((tmp_path / "editorial-session.json").read_text())
    assert "provider_failure" not in state and state["gateway_refusals"][0][
        "sources"
    ] == ["turn:write_story"]


def test_a_patch_that_changes_nothing_says_so_instead_of_crashing(tmp_path):
    """11-10 daily course: the no-op hint imported production_limits from the wrong module, so every patch_story of an
    unchanged draft failed with ImportError and the author gave up after eight tries (needs_agent_work)."""
    from services.explainer_video.lab.director.stages.editorial import registry

    session = EditorialSession(tmp_path, "A question")
    seed(session)
    session.set_story(story())
    tool = registry(session, None).get("patch_story")
    same = copy.deepcopy(session.state["story"]["shots"][4]["captions"])

    async def call():
        return [
            json.loads(x)
            async for x in tool.async_stream_run(
                patches=[
                    {
                        "op": "replace",
                        "shot_id": "beat-4",
                        "path": "/captions",
                        "value": same,
                    }
                ]
            )
        ][-1]

    out = asyncio.run(call())
    assert (
        not out["ok"]
        and "changed nothing" in out["error"]
        and "ImportError" not in out["error"]
    )


def test_beats_are_consecutive_timed_pictures_and_replace_the_three_free_text_fields():
    """11-10 admin: a shot is several pictures over time. Daily course s4 had start_image "tall bar beside a short bar"
    and must_see "the tall bar collapses into a short bar"; seven reviews alternated between the two."""
    from services.explainer_video.lab.director.stages.session import (
        validate_beats,
        contract_view,
        must_see_windows,
    )

    ok = [
        {"start": 0, "end": 3, "see": "一根高柱，顶部一段灰色标“记忆”"},
        {"start": 3, "end": 7, "see": "灰色段被抽走，同一根柱变矮"},
        {"start": 7, "end": 12, "see": "柱顶与原高度之间出现落差箭头"},
    ]
    validate_beats("s4", ok, 12)
    for bad, match in (
        ([ok[0]], "2–5 beats"),
        ([ok[0], {**ok[1], "start": 4}], "starts at 4s"),
        ([ok[0], {**ok[1], "end": 6}], "ends at 6s"),
    ):
        with pytest.raises(VideoError, match=match):
            validate_beats("s4", bad, 12 if match != "ends at 6s" else 12)
    view = contract_view(
        {
            "id": "s4",
            "beats": ok,
            "must_see": "旧写法",
            "start_image": "高柱旁边一根矮柱",
        }
    )
    assert view["start_image"].startswith("一根高柱") and view["end_image"].startswith(
        "柱顶"
    )
    assert view["must_see"].split("；")[1] == "3–7s：灰色段被抽走，同一根柱变矮"
    assert must_see_windows(view["must_see"]) == [(0, 3), (3, 7), (7, 12)]
    legacy = {"id": "s1", "must_see": "A；B", "start_image": "x"}
    assert contract_view(legacy) is legacy and must_see_windows("A；B") == [None, None]


def test_a_new_run_needs_beats_but_a_story_from_before_keeps_its_free_text_contract(
    tmp_path,
):
    from services.explainer_video.lab.director.stages.session import (
        validate_story,
        DirectorSession,
    )
    from services.explainer_video.lab.director.stages.production import LEGACY

    session = EditorialSession(tmp_path, "A question")
    seed(session)
    old = story()
    for shot in old["shots"]:
        shot.pop("beats")
    with pytest.raises(VideoError, match="beats"):
        session.set_story(old)
    assert validate_story(old, LEGACY)  # earlier runs: unchanged rules
    director = DirectorSession(tmp_path / "d")
    director.state["story"] = old
    assert (
        director.effective_story() is old
    )  # no copy, so render identities stay the same


def test_a_subtitle_that_talks_about_one_beat_while_another_is_on_screen_is_named():
    """11-10 daily course s2: 『题目』 turned at 6–8 s, the subtitle said 换一套题目 at 8 s while 『评分规则』 turned."""
    from services.explainer_video.lab.director.stages.session import beat_caption_notes

    caps = [
        {"start": 0, "end": 4, "zh": "一个分数，其实是三样东西的产物。"},
        {"start": 4, "end": 8, "zh": "模型、题目、评分规则。"},
        {"start": 8, "end": 13, "zh": "换一套题目，分数可能会变。"},
    ]
    head = {
        "start": 0,
        "end": 4,
        "see": "三个旋钮『模型』『题目』『评分规则』连线汇到右侧分数柱",
    }
    bad = [
        head,
        {"start": 4, "end": 6, "see": "『模型』旋钮转动"},
        {"start": 6, "end": 8, "see": "『题目』旋钮转动"},
        {"start": 8, "end": 13, "see": "『评分规则』旋钮转动"},
    ]
    good = [
        head,
        {"start": 4, "end": 8, "see": "『模型』再『评分规则』旋钮转动"},
        {"start": 8, "end": 13, "see": "『题目』旋钮转动"},
    ]
    notes = beat_caption_notes(
        {"shots": [{"id": "s2", "captions": caps, "beats": bad}]}
    )
    assert len(notes) == 1 and "8s" in notes[0] and "评分规则" in notes[0]
    assert (
        beat_caption_notes({"shots": [{"id": "s2", "captions": caps, "beats": good}]})
        == []
    )
    early = [
        {"start": 0, "end": 4, "see": "一根柱"},
        {"start": 4, "end": 8, "see": "柱旁出现『记忆』块"},
    ]
    assert (
        "才出现"
        in beat_caption_notes(
            {
                "shots": [
                    {
                        "id": "s4",
                        "captions": [{"start": 0, "end": 3, "zh": "记忆在作怪"}],
                        "beats": early,
                    }
                ]
            }
        )[0]
    )


def test_a_source_that_failed_to_fetch_is_not_fetched_again(tmp_path):
    """抓不到的地址记在来源上：同一条再读一次直接拒绝，不再发第二次网络请求。"""
    import asyncio
    import json

    from services.explainer_video.lab.director.stages.editorial import (
        EditorialSession,
        registry,
    )

    session = EditorialSession(tmp_path, "A question")
    session.state["sources"] = {
        "s1": {
            "id": "s1",
            "url": "https://blocked.example/a-page",
            "title": "Blocked",
            "status": "found",
            "snippet": "",
        }
    }
    session.persist()

    calls = []

    async def fetch(url):
        calls.append(url)
        return ""

    tools = registry(session, None, fetch=fetch)
    tool = tools.get("read_source")

    def read_once():
        async def run():
            return [
                json.loads(chunk)
                async for chunk in tool.async_stream_run(source_id="s1")
            ]

        return asyncio.run(run())[0]

    first = read_once()
    assert first["ok"] is False and "could not fetch" in first["error"]
    second = read_once()
    assert second["ok"] is False and "不要再抓这个地址" in second["error"]
    assert len(calls) == 1


def test_patch_examples_use_a_real_shot_id_and_relative_paths():
    """inspect 里给的补丁模板要能照抄：shot_id 单独放，path 相对镜头（11-12 有 7 次把 id 写进 path）。"""
    from services.explainer_video.lab.director.stages.editorial import _patch_examples

    story = {
        "shots": [
            {"id": "s7", "captions": [{"start": 0, "end": 2, "zh": "甲", "en": "a"}]}
        ]
    }
    examples = _patch_examples(story)
    assert examples["one_caption_field"]["shot_id"] == "s7"
    assert examples["one_caption_field"]["path"] == "/captions/0/zh"
    assert examples["whole_caption_array"]["value"] == [
        {"start": 0, "end": 2, "zh": "甲", "en": "a"}
    ]
    assert "shot_id" not in examples["story_level_field"]
    assert "/shots/" in examples["note"]  # 说明里点明这种写法会被拒


def test_a_failed_quote_lets_the_agent_read_one_more_passage(tmp_path):
    """引文对不上时放行一次读取：否则"记不成卡"和"读了 4 段不许再读"会互锁（11-12 soap 实跑停在这里）。"""
    import asyncio
    import json

    from services.explainer_video import VideoError
    from services.explainer_video.lab.director.stages.editorial import (
        EditorialSession,
        registry,
    )

    session = EditorialSession(tmp_path, "A question")
    session.state["sources"] = {
        "s1": {
            "id": "s1",
            "url": "https://example.org/page",
            "title": "Page",
            "status": "read",
            "text": "text " * 4000,
        }
    }
    session.state["passages_since_record"] = [
        ["s1", 0],
        ["s1", 14000],
        ["s1", 28000],
        ["s1", 42000],
    ]
    session.persist()

    tools = registry(session, None, fetch=lambda url: "")
    tool = tools.get("read_source")

    def read(offset):
        async def run():
            return [
                json.loads(chunk)
                async for chunk in tool.async_stream_run(source_id="s1", offset=offset)
            ]

        return asyncio.run(run())[0]

    blocked = read(56000)
    assert blocked["ok"] is False and "recorded nothing" in blocked["error"]

    with pytest.raises(VideoError, match="quote not found"):
        session.add_fact(
            {
                "id": "f1",
                "claim": "Something the source says.",
                "source_id": "s1",
                "quote": "a sentence that is definitely not in the page text",
                "limitations": "Qualitative.",
                "story_value": "Support a point.",
            }
        )

    allowed = read(56000)
    assert allowed["ok"] is True
    assert read(70000)["ok"] is False  # 只放一次
