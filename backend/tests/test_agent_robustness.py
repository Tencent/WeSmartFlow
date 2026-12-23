"""Shared agent robustness: loop-breaker, actionable errors, rule fingerprints."""

import json

import pytest

from agent_core.agent.stuck import StuckDetector, STOP_AT, WARN_AT
from services.explainer_video import VideoError
from services.explainer_video.lab.director.stages.editorial import explain_error
from services.explainer_video.lab.director.stages.session import validate_story
from services.explainer_video.common import rule_digest
from test_editorial_agent import story


def fail(message):
    return json.dumps({"ok": False, "error": message})


def test_same_failure_gets_one_notice_then_stops_the_run():
    detector = StuckDetector()
    results = []
    for i in range(STOP_AT):
        # numbers and ids vary between attempts; the failure is still the same
        results.append(
            detector.observe(
                [("patch_story", {"n": i}, fail(f"shot s{i}: index {i} out of range"))]
            )
        )
    notices = [n for n, _ in results if n]
    assert (
        len(notices) == 1
        and f"failed {WARN_AT} times" in notices[0]
        and '"n": 2' in notices[0]
    )
    assert results[-1][1] and "patch_story failed 6 times" in results[-1][1]


def test_successes_and_different_failures_do_not_trip_the_breaker():
    detector = StuckDetector()
    for i in range(10):
        notice, stop = detector.observe(
            [
                ("read_source", {}, fail(f"could not fetch https://site{i}.example")),
                ("record_fact", {}, json.dumps({"ok": True})),
            ]
        )
        assert stop is None
    assert detector.streak == 0


def test_a_streak_of_all_failing_steps_stops_even_with_different_errors():
    detector = StuckDetector()
    from agent_core.agent.stuck import STOP_STREAK

    stops = [
        detector.observe([("tool" + str(i), {}, "Error: something " + "x" * i)])[1]
        for i in range(STOP_STREAK)
    ]
    assert stops[-1] and "every tool call failed" in stops[-1] and not any(stops[:-1])


def test_raw_python_errors_become_actionable_messages():
    message = explain_error(
        "patch_story",
        IndexError("list index out of range"),
        {"patches": [], "base_draft_key": "k"},
    )
    assert (
        "index points past the end of a list" in message
        and "base_draft_key, patches" in message
    )
    assert explain_error("x", VideoError("clear message"), {}) == "clear message"


def test_argument_errors_name_what_the_tool_accepts():
    # 11-13: a zero-argument tool told the author to "check the schema" six times in a row; it never said that
    # there is nothing to send, so the same call came back until the loop guard stopped the run.
    message = explain_error(
        "inspect_visual",
        TypeError(
            "build_registry.<locals>.<lambda>() got an unexpected keyword argument 'shots'"
        ),
        {"shots": ["s1"]},
        accepted=[],
        required=(),
    )
    assert "takes no arguments" in message and "You sent shots" in message

    message = explain_error(
        "render_preview",
        TypeError("render_preview() got an unexpected keyword argument 'shots'"),
        {"shot_id": "s1", "shots": ["s1"]},
        accepted=["shot_id"],
        required=["shot_id"],
    )
    assert "accepts: shot_id*" in message and "You sent shots" in message


@pytest.mark.parametrize(
    "change,expected",
    [
        (
            lambda s: s["shots"][0].update(duration=45),
            r"duration 45s is invalid; each shot must be 4–30s",
        ),
        (
            lambda s: s.update(hero_shot_id="nope"),
            r"hero_shot_id 'nope' is not a shot id; use one of",
        ),
        (
            lambda s: s["shots"][0]["action_timeline"].append(
                {"at": 99, "action": "x", "focus": "y"}
            ),
            r"action at=99 is invalid",
        ),
    ],
)
def test_story_validation_errors_name_the_shot_value_and_rule(change, expected):
    data = story()
    change(data)
    with pytest.raises(VideoError, match=expected):
        validate_story(data)


def test_rule_fingerprint_ignores_error_wording_but_not_rules(tmp_path):
    path = tmp_path / "m.py"
    path.write_text(
        "def f(x):\n    if x > 3:\n        raise ValueError('too big')\n    return 'prompt'\n"
    )
    base = rule_digest(path)
    path.write_text(
        "def f(x):\n    # clearer now\n    if x > 3:\n        raise ValueError(f'x is {x}; must be at most 3')\n    return 'prompt'\n"
    )
    assert rule_digest(path) == base
    path.write_text(
        "def f(x):\n    if x > 4:\n        raise ValueError('too big')\n    return 'prompt'\n"
    )
    assert rule_digest(path) != base
    path.write_text(
        "def f(x):\n    if x > 3:\n        raise ValueError('too big')\n    return 'new prompt'\n"
    )
    assert rule_digest(path) != base


def test_gateway_safe_style_flags_exactly_the_blocked_patterns():
    from services.explainer_video.lab.director.robust.waf import violations

    bad = [
        "const s = A.ramp(t, 0, 2);",
        "A.text(ctx, 'label', 100.0, 200.0, 20.0, INK, RIGHT);",
        "A.line(c, x, y, xx, yy, INK, 2);",
        "f(a, -1)",
    ]
    good = [
        "const s = A.ramp(t, 0, 2.0);",
        'A.text(ctx, "it\'s fine", 100, 200, 20, INK, RIGHT);',
        "ctx.arc(x, y, r, 0, A.TAU);",
        "const v = Math.max(0, x);",
        "A.dot(c, x, y, R_DOT);",
        "const k = f(2);",
        "// a comment with 'quotes', 2)",
    ]
    for line in bad:
        assert violations(line), line
    for line in good:
        assert not violations(line), line
    found = violations(
        "function draw(ctx,t,d,A){\n  const s = A.ramp(t, 0, 2);\n  return {};\n}"
    )
    assert found[0][0] == 2 and "2.0" in found[0][2]


def test_rejected_source_never_reaches_the_gateway_again():
    from services.explainer_video.lab.director.robust.waf import sanitize, REMOVED

    bad = {
        "id": "c1",
        "type": "function",
        "function": {
            "name": "write_canvas",
            "arguments": json.dumps(
                {"shot_id": "s", "source": "A.text(ctx, 'x', 1.0, 'right');"}
            ),
        },
    }
    good = {
        "id": "c2",
        "type": "function",
        "function": {
            "name": "write_canvas",
            "arguments": json.dumps({"shot_id": "s", "source": "A.ramp(t, 0, 2.0);"}),
        },
    }
    out = sanitize([{"role": "assistant", "content": "", "tool_calls": [bad, good]}])
    args = [
        json.loads(c["function"]["arguments"])["source"] for c in out[0]["tool_calls"]
    ]
    assert args == [REMOVED, "A.ramp(t, 0, 2.0);"] and "'x'" not in json.dumps(out)


def test_a_cut_off_reply_is_retried_with_a_notice_instead_of_ending_the_run(tmp_path):
    import asyncio
    from agent_core.llm.base import LLMResponse, StreamFinishEvent
    from services.explainer_video.lab.director.stages.editorial import run

    class Model:
        model_name = "fixture"
        base_url = "fixture://"

        def __init__(self):
            self.sent = []

        async def stream_think(self, messages, **kwargs):
            self.sent.append(json.dumps(messages, ensure_ascii=False))
            if len(self.sent) == 1:
                yield StreamFinishEvent(
                    LLMResponse(
                        content="partial",
                        finish_reason="length",
                        usage={"total_tokens": 5},
                    )
                )
                return
            yield StreamFinishEvent(
                LLMResponse(content="Stopping.", usage={"total_tokens": 5})
            )

    model = Model()
    result = asyncio.run(run(tmp_path, "A question", raw=model, max_steps=5))
    assert len(model.sent) == 2 and "cut off at the output limit" in model.sent[1]
    assert result["final"]["reason"] == "stop"


def test_render_preview_groups_repeated_layout_issues():
    from services.explainer_video.lab.director.stages.visual import compact_issues

    rows = [
        {
            "kind": "text_collision",
            "texts": ["大", "者"],
            "seconds": t / 4,
            "evidence": "overlap",
        }
        for t in range(40)
    ]
    rows += [
        {
            "kind": "text_out_of_bounds",
            "text": f"c{i}",
            "seconds": 1.0,
            "evidence": "out",
        }
        for i in range(60)
    ]
    out = compact_issues(rows, limit=5)
    assert (
        len(out) == 6
        and out[0]["count"] == 40
        and out[0]["first_seconds"] == 0
        and out[0]["last_seconds"] == 9.75
    )
    assert (
        out[-1]["kind"] == "more"
        and out[-1]["groups"] == 56
        and "fewer, larger labels" in out[-1]["evidence"]
    )
    assert len(json.dumps(out)) < 3000


def test_transient_network_failures_are_retried_but_waf_and_model_errors_are_not(
    monkeypatch,
):
    import asyncio
    from agent_core.llm.base import LLMResponse, StreamFinishEvent
    from services.explainer_video.lab.director.robust import transient
    from services.explainer_video.lab.director.stages.editorial import (
        EditorialSession,
        EditorialLLM,
    )

    assert transient.is_transient(
        {
            "category": "provider_error",
            "cause_chain": [{"exception_type": "ReadTimeout"}],
        }
    )
    assert transient.is_transient({"category": "provider_error", "http_status": 503})
    assert not transient.is_transient(
        {"category": "gateway_waf_response", "http_status": 501}
    )
    assert not transient.is_transient(
        {"category": "provider_error", "http_status": 400}
    )
    assert transient.is_transient(
        {
            "category": "provider_error",
            "exception_type": "APIError",
            "summary": "The upstream model service is abnormal or unreachable. Please try again.",
        }
    )
    assert not transient.is_transient(
        {
            "category": "provider_error",
            "exception_type": "APIError",
            "summary": "Invalid request: bad schema",
        }
    )
    monkeypatch.setattr(transient, "DELAYS", (0, 0))
    timeout = LLMResponse(
        content="",
        finish_reason="error",
        metadata={
            "error": True,
            "error_message": "timed out",
            "exception_type": "ReadTimeout",
        },
    )
    ok = LLMResponse(content="fine", usage={"total_tokens": 3})

    class Raw:
        model_name = "m"
        base_url = "x"

        def __init__(self, replies):
            self.replies = list(replies)
            self.calls = 0

        async def stream_think(self, messages, **kwargs):
            self.calls += 1
            yield StreamFinishEvent(self.replies.pop(0))

    import tempfile
    import pathlib

    session = EditorialSession(pathlib.Path(tempfile.mkdtemp()), "Q")

    async def first(raw):
        llm = EditorialLLM(raw, session, None)
        return [e async for e in llm.stream_think([{"role": "user", "content": "x"}])][
            -1
        ].response

    raw = Raw([timeout, timeout, ok])
    assert (
        asyncio.run(first(raw)).content == "fine"
        and raw.calls == 3
        and "provider_failure" not in session.state
    )
    raw = Raw([timeout, timeout, timeout])
    assert (
        asyncio.run(first(raw)).is_error
        and raw.calls == 3
        and session.state["provider_failure"]["exception_type"] == "ReadTimeout"
    )


@pytest.mark.production_defaults
def test_new_runs_default_to_short_films_and_old_runs_keep_their_limits(
    tmp_path, monkeypatch
):
    from services.explainer_video.lab.director.stages import production
    from services.explainer_video.lab.director.stages.editorial import EditorialSession

    monkeypatch.delenv("EXPLAINER_FILM_SECONDS", raising=False)
    monkeypatch.delenv("EXPLAINER_FILM_SHOTS", raising=False)
    monkeypatch.delenv("EXPLAINER_REQUIRE_BRIEF", raising=False)
    monkeypatch.delenv("EXPLAINER_REQUIRE_BEATS", raising=False)
    monkeypatch.delenv("EXPLAINER_REQUIRE_BEAT_INVARIANTS", raising=False)
    monkeypatch.delenv("EXPLAINER_REQUIRE_TEACHING_MODEL", raising=False)
    session = EditorialSession(tmp_path / "new", "Q")
    assert session.state["production"] == {
        "film_seconds": [120, 150],
        "shots": [4, 12],
        "brief_required": True,
        "beats_required": True,
        "beat_invariants_required": True,
        "teaching_model_required": True,
    }
    assert production.limits({}) == production.LEGACY  # runs started before the setting
    long_story = story()
    for shot in long_story["shots"]:
        shot["duration"] = 27  # 162 s
        shot["beats"][-1]["end"] = 27
        for beat in shot["beats"]:
            beat["invariant"] = beat["see"]
    # 11-11 管理员：告诉作者 120–150 s，程序只在超过 180 s 时拒稿，162 s 的稿子要能过。
    assert validate_story(long_story, production.limits(session.state))
    assert validate_story(long_story, production.LEGACY)
    too_long = story()
    seven = [dict(too_long["shots"][0]) for _ in range(7)]
    for i, shot in enumerate(seven):
        shot["id"] = f"beat-{i}"
        shot["duration"] = 27
        shot["beats"][-1]["end"] = 27
        for beat in shot["beats"]:
            beat["invariant"] = beat["see"]
    too_long["shots"] = seven  # 7 × 27 = 189 s > 180 s
    with pytest.raises(VideoError, match="must be 120–180s"):
        validate_story(too_long, production.limits(session.state))


def test_quotes_match_through_latex_and_whitespace_but_not_different_content():
    from services.explainer_video.lab.director.stages.quotes import found, closest

    source = r"A1 If \(\mathbf{u}\) and \(\mathbf{v}\) are in \(V\), then \(\mathbf{u}+\mathbf{v}\) is in \(V\). S1 If v is in V..."
    assert found("If u and v are in V, then u + v is in V.", source)
    assert found("then  u+v is in V", source)
    assert not found("If u and v are in V, then u - v is in V.", source)
    assert "u}+" in closest("If u and v are in V, then u - v is in V.", source)


def test_earlier_assistant_narration_is_dropped_but_tool_calls_and_latest_prose_stay():
    from services.explainer_video.lab.director.robust.waf import sanitize

    def call(i):
        return {
            "id": i,
            "type": "function",
            "function": {"name": "render_preview", "arguments": '{"shot_id": "s"}'},
        }

    history = [
        {"role": "user", "content": "go"},
        {
            "role": "assistant",
            "content": "moveTo(171-12=159, 394) then if (x) …",
            "tool_calls": [call("a")],
        },
        {"role": "tool", "tool_call_id": "a", "content": '{"ok": true}'},
        {"role": "assistant", "content": "Latest plan.", "tool_calls": [call("b")]},
        {"role": "tool", "tool_call_id": "b", "content": '{"ok": true}'},
    ]
    out = sanitize(history)
    assert out[1]["content"] == "" and out[1]["tool_calls"] == history[1]["tool_calls"]
    assert out[3]["content"] == "Latest plan." and out[2] == history[2]


def test_drawing_instructions_do_not_contain_the_blocked_pattern():
    import re
    from pathlib import Path

    text = (
        Path(__file__).resolve().parents[1]
        / "services/explainer_video/lab/director/docs/component_api.md"
    ).read_text()
    assert not re.search(r",\s*-?\d+\s*\)", text) and not re.search(
        r"'[^'\n]{1,40}'\s*\)", text
    )


def test_sites_refusing_our_fetcher_do_not_count_as_the_agent_failing():
    from agent_core.agent.stuck import StuckDetector, STOP_STREAK
    import json

    d = StuckDetector()
    refused = json.dumps(
        {
            "ok": False,
            "error": "could not fetch https://example.org/x; use another source",
        }
    )
    for i in range(STOP_STREAK + 5):
        notice, stop = d.observe(
            [("read_source", {"id": i}, refused.replace("x;", f"{i};"))]
        )
        assert stop is None
    assert d.streak == 0


def test_a_waf_stopped_visual_run_drops_the_refused_turn_and_names_it(tmp_path):
    import json
    from services.explainer_video.lab.director.robust import gateway

    history = tmp_path / "visual-history.json"
    history.write_text(
        json.dumps(
            [
                {"role": "user", "content": "start"},
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "a",
                            "function": {"name": "inspect_visual", "arguments": "{}"},
                        }
                    ],
                },
                {"role": "tool", "tool_call_id": "a", "content": '{"ok": true}'},
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "b",
                            "function": {
                                "name": "write_canvas",
                                "arguments": '{"source": "x"}',
                            },
                        }
                    ],
                },
                {"role": "tool", "tool_call_id": "b", "content": '{"ok": true}'},
            ]
        )
    )
    (tmp_path / "visual-session.json").write_text(
        json.dumps(
            {
                "status": "provider_unavailable",
                "selected": {"s1": "r"},
                "provider_failure": {
                    "category": "gateway_waf_response",
                    "history": str(history),
                },
            }
        )
    )
    assert gateway.stopped_visual(tmp_path)
    assert gateway.recover_visual(tmp_path) == ["write_canvas"]
    rows = json.loads(history.read_text())
    assert (
        len(rows) == 4
        and "write_canvas" in rows[-1]["content"]
        and "not resent" in rows[-1]["content"]
    )
    state = json.loads((tmp_path / "visual-session.json").read_text())
    assert (
        "provider_failure" not in state
        and state["status"] == "crafting_style_shots"
        and state["gateway_refusals"][0]["removed"] == ["write_canvas"]
    )
    assert gateway.recover_visual(tmp_path) is None and not gateway.stopped_visual(
        tmp_path
    )
    # the same tool results refused again: nothing is resumed (that would only resend them)
    rows.append(
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "c", "function": {"name": "write_canvas", "arguments": "{}"}}
            ],
        }
    )
    rows.append({"role": "tool", "tool_call_id": "c", "content": '{"ok": true}'})
    history.write_text(json.dumps(rows))
    state["provider_failure"] = {
        "category": "gateway_waf_response",
        "history": str(history),
    }
    state["gateway_refusals"][0]["content"] = (
        __import__("hashlib")
        .sha256(json.dumps([rows[-1]["content"]], ensure_ascii=False).encode())
        .hexdigest()
    )
    (tmp_path / "visual-session.json").write_text(json.dumps(state))
    assert gateway.recover_visual(tmp_path) is None and gateway.stopped_visual(tmp_path)


def test_a_shot_source_refused_twice_is_withdrawn_and_the_worker_restarts(tmp_path):
    import hashlib
    import json
    from services.explainer_video.lab.director.robust import gateway

    history = tmp_path / "film-shot-s8-history.json"
    rows = [
        {"role": "user", "content": "do s8"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "a", "function": {"name": "inspect_shot", "arguments": "{}"}}
            ],
        },
        {"role": "tool", "tool_call_id": "a", "content": '{"current_source": "code"}'},
    ]
    history.write_text(json.dumps(rows))
    digest = hashlib.sha256(
        json.dumps([rows[2]["content"]], ensure_ascii=False).encode()
    ).hexdigest()
    (tmp_path / "visual-session.json").write_text(
        json.dumps(
            {
                "status": "provider_unavailable",
                "phase": "film",
                "provider_failure": {
                    "category": "gateway_waf_response",
                    "history": str(history),
                },
                "gateway_refusals": [
                    {
                        "history": history.name,
                        "removed": ["inspect_shot"],
                        "content": digest,
                    }
                ],
            }
        )
    )
    (tmp_path / "director-session.json").write_text(
        json.dumps({"components": {"s8": {"source": "code"}}, "previews": {"s8": {}}})
    )
    assert gateway.recover_visual(tmp_path) == ["source:s8"]
    director = json.loads((tmp_path / "director-session.json").read_text())
    assert (
        "s8" not in director["components"]
        and director["withdrawn_components"][0]["shot_id"] == "s8"
    )
    assert json.loads(history.read_text())[0]["content"].startswith("[Gateway notice]")


def test_a_stalled_model_call_ends_at_the_deadline_as_a_transient_timeout():
    import asyncio
    from agent_core.llm.base import StreamFinishEvent
    from services.explainer_video.lab.director.robust.models import Deadline
    from services.explainer_video.lab.director.stages.editorial import provider_failure
    from services.explainer_video.lab.director.robust.transient import is_transient

    class Stalled:
        model_name = "stalled"

        async def stream_think(self, messages, **kwargs):
            await asyncio.sleep(30)
            yield None

    async def run():
        return [e async for e in Deadline(Stalled(), 0.2).stream_think([])]

    events = asyncio.run(run())
    assert len(events) == 1 and isinstance(events[0], StreamFinishEvent)
    failure = provider_failure(events[0].response)
    assert failure["category"] == "provider_error" and is_transient(failure)
    assert Deadline(Stalled(), 1).model_name == "stalled"


def _hedge_fixture(first_delay, first_error=False):
    import asyncio
    from agent_core.llm.base import LLMResponse, StreamFinishEvent

    class Flaky:
        model_name = "flaky"

        def __init__(self):
            self.calls = 0

        async def stream_think(self, messages, **kwargs):
            self.calls += 1
            n = self.calls
            if n == 1:
                await asyncio.sleep(first_delay)
                if first_error:
                    yield StreamFinishEvent(
                        LLMResponse(
                            content="",
                            finish_reason="error",
                            metadata={"error": True, "error_message": "502"},
                        )
                    )
                    return
            yield StreamFinishEvent(
                LLMResponse(content=f"copy {n}", finish_reason="stop")
            )

        async def async_think(self, messages, **kwargs):
            self.calls += 1
            if self.calls == 1:
                await asyncio.sleep(first_delay)
            return LLMResponse(content=f"copy {self.calls}", finish_reason="stop")

    return Flaky()


def test_a_stalled_call_is_hedged_and_the_first_answer_wins():
    import asyncio
    import time
    from services.explainer_video.lab.director.robust.models import Deadline

    raw = _hedge_fixture(30)
    d = Deadline(raw, 5, hedge=0.2)

    async def run():
        return [e async for e in d.stream_think([])]

    t = time.monotonic()
    events = asyncio.run(run())
    assert time.monotonic() - t < 2 and raw.calls == 2 and d.hedges == 1
    assert len(events) == 1 and events[0].response.content == "copy 2"
    raw = _hedge_fixture(30)
    d = Deadline(raw, 5, hedge=0.2)
    assert asyncio.run(d.async_think([])).content == "copy 2" and d.hedges == 1


def test_a_fast_call_is_not_duplicated_and_a_failed_copy_is_retried_in_parallel():
    import asyncio
    from services.explainer_video.lab.director.robust.models import Deadline

    raw = _hedge_fixture(0.01)
    d = Deadline(raw, 5, hedge=1)
    events = asyncio.run(_collect(d))
    assert raw.calls == 1 and d.hedges == 0 and events[0].response.content == "copy 1"
    raw = _hedge_fixture(0.01, first_error=True)
    d = Deadline(raw, 5, hedge=1)
    events = asyncio.run(_collect(d))
    assert raw.calls == 2 and events[0].response.content == "copy 2"


async def _collect(d):
    return [e async for e in d.stream_think([])]


@pytest.mark.parametrize("stream", [False, True])
def test_429_without_response_body_blocks_duplicates_in_the_same_pool(stream):
    import asyncio
    from agent_core.llm.base import LLMResponse, StreamFinishEvent
    from services.explainer_video.lab.director.robust.models import (
        Deadline,
        reset_hedge_budget,
    )

    class Limited:
        model_name = "pool"
        base_url = "fixture://gateway"
        calls = 0

        async def async_think(self, messages, **kwargs):
            self.calls += 1
            return LLMResponse(
                content="",
                finish_reason="error",
                metadata={
                    "error": True,
                    "http_status": 429,
                    "retry_after_seconds": 60,
                },
            )

        async def stream_think(self, messages, **kwargs):
            yield StreamFinishEvent(await self.async_think(messages))

    async def call(raw):
        client = Deadline(raw, 5, hedge=1)
        return (
            (await _collect(client))[-1].response
            if stream
            else await client.async_think([])
        )

    async def run():
        first, second, other = Limited(), Limited(), Limited()
        other.model_name = "other-pool"
        assert (await call(first)).metadata["http_status"] == 429
        limited = await call(second)
        assert (
            limited.metadata["http_status"] == 429
            and limited.metadata["retry_after_seconds"] > 0
        )
        await call(other)
        assert (first.calls, second.calls, other.calls) == (1, 0, 1)

    reset_hedge_budget()
    try:
        asyncio.run(run())
    finally:
        reset_hedge_budget()


def test_retry_after_is_carried_to_transient_wait(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from agent_core.llm.base import LLMResponse
    from agent_core.llm.openai_llm import _error_diagnostics
    from services.explainer_video.lab.director.robust import transient
    from services.explainer_video.lab.director.stages.editorial import provider_failure

    exc = RuntimeError("rate limited")
    exc.response = SimpleNamespace(status_code=429, headers={"retry-after": "42"})
    failure = provider_failure(
        LLMResponse(content="", finish_reason="error", metadata=_error_diagnostics(exc))
    )
    waits = []

    async def record(seconds):
        waits.append(seconds)

    monkeypatch.setattr(transient.asyncio, "sleep", record)
    assert asyncio.run(transient.wait(0, failure))
    assert waits == [42]
    failure["retry_after_seconds"] = 3600
    assert not asyncio.run(transient.wait(0, failure))
    assert waits == [42]


@pytest.mark.parametrize("stream", [False, True])
def test_pool_cooldown_also_suppresses_a_stalled_siblings_hedge_and_expires(stream):
    import asyncio
    from agent_core.llm.base import LLMResponse, StreamFinishEvent
    from services.explainer_video.lab.director.robust.models import (
        Deadline,
        reset_hedge_budget,
    )

    class Sibling:
        model_name = "shared"
        base_url = "fixture://shared"

        def __init__(self, limited, started):
            self.limited = limited
            self.started = started
            self.calls = 0

        async def async_think(self, messages, **kwargs):
            self.calls += 1
            if self.limited:
                return LLMResponse(
                    content="",
                    finish_reason="error",
                    metadata={
                        "http_status": 429,
                        "retry_after_seconds": 0.20,
                    },
                )
            self.started.set()
            await asyncio.sleep(0.08)
            return LLMResponse(content="finished")

        async def stream_think(self, messages, **kwargs):
            yield StreamFinishEvent(await self.async_think(messages))

    async def call(raw):
        client = Deadline(raw, 1, hedge=0.015)
        return (
            (await _collect(client))[-1].response
            if stream
            else await client.async_think([])
        )

    async def run():
        started = asyncio.Event()
        healthy, limited = Sibling(False, started), Sibling(True, started)
        inflight = asyncio.create_task(call(healthy))
        await started.wait()
        assert (await call(limited)).metadata["http_status"] == 429
        assert (await inflight).content == "finished"
        assert healthy.calls == limited.calls == 1
        await asyncio.sleep(0.21)
        await call(limited)
        assert limited.calls == 2

    reset_hedge_budget()
    try:
        asyncio.run(run())
    finally:
        reset_hedge_budget()


def test_a_call_that_stalls_mid_stream_is_hedged_without_mixing_the_two_copies():
    import asyncio
    from agent_core.llm.base import LLMResponse, StreamChunkEvent, StreamFinishEvent
    from services.explainer_video.lab.director.robust.models import (
        Deadline,
        reset_hedge_budget,
    )

    # The duplicate cap is per process; earlier cases in this file spend it, which is the point of the cap.
    reset_hedge_budget()

    class MidStall:
        model_name = "mid"
        calls = 0

        async def stream_think(self, messages, **kwargs):
            MidStall.calls += 1
            n = MidStall.calls
            yield StreamChunkEvent(delta=f"copy {n} ", content=f"copy {n} ")
            if n == 1:
                await asyncio.sleep(30)  # first chunk arrived, then the gateway stalls
            yield StreamFinishEvent(
                LLMResponse(content=f"copy {n} done", finish_reason="stop")
            )

    d = Deadline(MidStall(), 5, hedge=0.2)
    events = asyncio.run(_collect(d))
    assert MidStall.calls == 2 and d.hedges == 1
    assert [getattr(e, "delta", None) for e in events[:-1]] == ["copy 2 "] and events[
        -1
    ].response.content == "copy 2 done"


def test_the_same_call_returning_the_same_result_is_noticed_then_stopped():
    # Bench vla 11-06: read_style_source returned the same empty source 944 times; it never failed, so nothing noticed.
    from agent_core.agent.stuck import StuckDetector, REPEAT_WARN, REPEAT_STOP

    d = StuckDetector()
    same = ("read_style_source", {"shot_id": "s2"}, '{"ok": true, "source": null}')
    out = [d.observe([same]) for _ in range(REPEAT_STOP)]
    assert (
        out[REPEAT_WARN - 2] == (None, None)
        and "returned the same result" in out[REPEAT_WARN - 1][0]
    )
    assert out[-1][1] and "read_style_source" in out[-1][1]
    d2 = StuckDetector()
    assert all(
        d2.observe(
            [
                (
                    "render_preview",
                    {"shot_id": "s2"},
                    f'{{"ok": true, "identity": "{i}"}}',
                )
            ]
        )
        == (None, None)
        for i in range(12)
    )


def test_a_page_re_read_now_and_then_is_not_stopped():
    # Bench kakeya v6 11-06: the editorial re-read a passage every ~10 calls and was stopped after 10 such reads.
    from agent_core.agent.stuck import StuckDetector

    d = StuckDetector()
    same = (
        "read_source",
        {"source_id": "a", "offset": 0},
        '{"ok": true, "text": "page"}',
    )
    for i in range(120):
        step = (
            [same]
            if i % 10 == 0
            else [("record_fact", {"n": i}, f'{{"ok": true, "id": "f{i}"}}')]
        )
        assert d.observe(step)[1] is None


def test_quotes_tolerate_how_maths_is_written_but_not_what_it_says():
    # Maths batch 11-07: hs-bayes and gr-stokes stopped on quotes that were faithful to the page.
    from services.explainer_video.lab.director.stages.quotes import found

    page = r"所以该球为红球的概率为\(\dfrac{49}{120}\)．事件\(A_1\cup A_2\cup …\cup A_n=Ω\)，且\(P(A_i )>0\)"
    assert found("所以该球为红球的概率为49/120", page) and found(
        "A1∪A2∪…∪An=Ω，且P(Ai)>0", page
    )
    assert not found("所以该球为红球的概率为49/121", page) and not found(
        "所以该球为红球的概率为120/49", page
    )
    assert not found("A1∩A2∪…∪An=Ω", page)
    english = (
        "when \\(k=1\\text{,}\\) this is both Green’s theorem and our Stokes’ theorem"
    )
    assert found(
        "when k=1, this is both Green's theorem and our Stokes' theorem", english
    )
    assert not found("when k=2, this is both Green's theorem", english)


def test_any_5xx_from_the_gateway_is_retried_but_a_waf_refusal_is_not():
    """11-10 daily course: "Error code: 572" took down all six shot workers within 40 s, unretried."""
    from services.explainer_video.lab.director.robust.transient import is_transient

    assert is_transient(
        {
            "category": "provider_error",
            "http_status": 572,
            "exception_type": "InternalServerError",
        }
    )
    assert is_transient({"category": "provider_error", "http_status": 599})
    assert not is_transient(
        {
            "category": "provider_error",
            "http_status": 400,
            "exception_type": "BadRequestError",
        }
    )
    assert not is_transient({"category": "gateway_waf_response", "http_status": 503})
