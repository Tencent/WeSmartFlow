"""Which model authors the video (script and Canvas source).

EXPLAINER_AGENT_MODEL picks the authoring agent for the editorial and visual
stages (default: the course pipeline's model). The image reviewer is chosen
separately by EXPLAINER_VISION_MODEL in visual.py.
"""

import os
import time

from ....common import MODEL

AGENT_MODEL_ENV = "EXPLAINER_AGENT_MODEL"


def agent_model():
    return os.getenv(AGENT_MODEL_ENV) or MODEL


# Hedging doubles the request count exactly when the gateway is already struggling. The 11-08 physics runs hedged 38
# times across 7 shots — 38 extra copies pushed into a pool that was already stalling. It is now capped: at most
# EXPLAINER_HEDGE_BUDGET duplicates per run, and no more than EXPLAINER_HEDGE_STORM within any EXPLAINER_HEDGE_WINDOW
# seconds. Past that a call waits out its own deadline instead of adding a copy; the transient retry still applies.
_HEDGE_BUDGET = int(os.getenv("EXPLAINER_HEDGE_BUDGET", "20"))
_HEDGE_STORM = int(os.getenv("EXPLAINER_HEDGE_STORM", "3"))
_HEDGE_WINDOW = float(os.getenv("EXPLAINER_HEDGE_WINDOW", "120"))
_hedge_state = {"total": 0, "recent": []}
_rate_limited_until = {}


def _hedge_allowed():
    """Whether one more duplicate may be sent, and why not when it may not."""
    import time

    if _HEDGE_BUDGET > 0 and _hedge_state["total"] >= _HEDGE_BUDGET:
        return False, f"budget of {_HEDGE_BUDGET} duplicates used up"
    now = time.monotonic()
    _hedge_state["recent"][:] = [
        t for t in _hedge_state["recent"] if now - t <= _HEDGE_WINDOW
    ]
    if _HEDGE_STORM > 0 and len(_hedge_state["recent"]) >= _HEDGE_STORM:
        return (
            False,
            f"{len(_hedge_state['recent'])} duplicates already in the last {_HEDGE_WINDOW:g}s",
        )
    return True, ""


def _note_hedge_sent():
    import time

    _hedge_state["total"] += 1
    _hedge_state["recent"].append(time.monotonic())


def hedge_stats():
    """Duplicates sent so far and when (read by the run summary; the cap is per process)."""
    return {"total": _hedge_state["total"], "recent": list(_hedge_state["recent"])}


def reset_hedge_budget():
    """Forget the duplicates sent so far and re-read the caps. Tests call it between cases; a supervisor restart
    gets a fresh process anyway."""
    global _HEDGE_BUDGET, _HEDGE_STORM, _HEDGE_WINDOW
    _HEDGE_BUDGET = int(os.getenv("EXPLAINER_HEDGE_BUDGET", "20"))
    _HEDGE_STORM = int(os.getenv("EXPLAINER_HEDGE_STORM", "3"))
    _HEDGE_WINDOW = float(os.getenv("EXPLAINER_HEDGE_WINDOW", "120"))
    _hedge_state.update(total=0, recent=[])
    _rate_limited_until.clear()


class Deadline:
    """A whole-call deadline. The gateway sometimes holds a call open (keeping the connection
    alive) for ~15 minutes and then drops it, so the HTTP read timeout never fires. After the
    deadline the call ends as a TimeoutError failure, which the transient retry handles."""

    def __init__(self, raw, seconds, hedge=None):
        self.raw, self.seconds = raw, seconds
        # Hedged request: a call with no answer after `hedge` seconds gets a second, identical request
        # in parallel and the first answer wins. Healthy calls answer in 3 s (median) / 80 s (p99);
        # a stalled call otherwise costs the whole deadline before the retry even starts.
        self.hedge = (
            float(os.getenv("EXPLAINER_CALL_HEDGE", "150")) if hedge is None else hedge
        )
        self.hedges = 0

    def __getattr__(self, name):
        return getattr(self.raw, name)

    def _failure(self):
        from agent_core.llm.base import LLMResponse

        return LLMResponse(
            content="",
            finish_reason="error",
            metadata={
                "error": True,
                "exception_type": "TimeoutError",
                "error_message": f"model call exceeded the {self.seconds:g}s deadline (gateway stall); timed out",
            },
        )

    def _hedging(self):
        return 0 < self.hedge < self.seconds

    def _note_hedge(self):
        self.hedges += 1
        print(
            f"model call: no answer after {self.hedge:g}s, sent a parallel duplicate (hedge {self.hedges})",
            flush=True,
        )

    def _stamp(self, response, copies, start):
        """Record how the call went in the response metadata (saved with every response file, read by trace.py):
        model, wall seconds, and how many identical copies were sent (2 = hedged). A cancelled copy's
        tokens are not reported by the gateway, so its cost is unknown and not included."""
        import time

        if response is None:
            return
        try:
            meta = dict(getattr(response, "metadata", None) or {})
            meta.update(
                model=getattr(self.raw, "model_name", None),
                call_seconds=round(time.monotonic() - start, 2),
                call_copies=copies,
            )
            response.metadata = meta
        except Exception:
            pass

    @staticmethod
    def _is_error(event):
        response = getattr(event, "response", None)
        return (
            response is not None and getattr(response, "finish_reason", None) == "error"
        )

    @property
    def _pool(self):
        return getattr(self.raw, "base_url", None), getattr(
            self.raw, "model_name", None
        )

    def _note_rate_limit(self, response):
        from .transient import DELAYS

        meta = response.metadata or {}
        status = meta.get("http_status")
        if status is not None:
            limited = str(status) == "429"
        else:
            text = (
                str(meta.get("error_message") or "") + " " + str(response.content or "")
            ).lower()
            limited = meta.get("exception_type") == "RateLimitError" or any(
                marker in text for marker in ("429", "rate limit", "too many requests")
            )
        if limited:
            delay = meta.get("retry_after_seconds")
            until = time.monotonic() + (delay if delay is not None else DELAYS[0])
            _rate_limited_until[self._pool] = max(
                _rate_limited_until.get(self._pool, 0), until
            )
        return limited

    def _cooldown_response(self):
        from agent_core.llm.base import LLMResponse

        remaining = _rate_limited_until.get(self._pool, 0) - time.monotonic()
        if remaining > 0:
            return LLMResponse(
                content="",
                finish_reason="error",
                metadata={
                    "error": True,
                    "http_status": 429,
                    "retry_after_seconds": remaining,
                    "exception_type": "RateLimitError",
                    "call_copies": 0,
                    "error_message": "Still in cooldown after the preceding provider rate limit",
                },
            )
        return None

    async def stream_think(self, messages, **kwargs):
        """Race whole calls, not first bytes: the gateway also stalls mid-stream after the first
        chunk. Each copy's events are buffered; the first copy to finish wins and its events are
        replayed in order, so the caller never sees a mix of two copies."""
        import asyncio
        import time
        from agent_core.llm.base import StreamFinishEvent

        start = time.monotonic()
        end = start + self.seconds
        copies = []
        pending = {}
        hedged = not self._hedging()
        winner = None
        fallback = None

        def launch():
            it = self.raw.stream_think(messages, **kwargs).__aiter__()
            copies.append({"it": it, "events": []})
            pending[asyncio.ensure_future(it.__anext__())] = len(copies) - 1

        def hedge():
            nonlocal hedged, end
            if hedged:
                return
            # Set before deciding: a suppressed hedge must not be retried every 50 ms until the deadline.
            hedged = True
            if self._cooldown_response() is not None:
                return
            allowed, why = _hedge_allowed()
            if not allowed:
                # Do not sit out the whole deadline either: a gateway not worth a duplicate is also not worth
                # 9 minutes of silence. End early so the transient retry can take over (11-09: budget ran out and
                # both runs then sat at "waiting out the deadline" with no output for many minutes).
                cap = float(os.getenv("EXPLAINER_STALL_CAP", "180"))
                if cap > 0:
                    end = min(end, start + cap)
                print(
                    f"model call: duplicate suppressed ({why}); ending after {min(self.seconds, cap) if cap > 0 else self.seconds:g}s instead of {self.seconds:g}s",
                    flush=True,
                )
                return
            _note_hedge_sent()
            self._note_hedge()
            launch()

        cooldown = self._cooldown_response()
        if cooldown is not None:
            yield StreamFinishEvent(cooldown)
            return
        launch()
        try:
            while winner is None and pending:
                left = end - time.monotonic()
                if left <= 0:
                    break
                wait = (
                    left
                    if hedged
                    else max(0.05, min(left, start + self.hedge - time.monotonic()))
                )
                done, _ = await asyncio.wait(
                    list(pending), timeout=wait, return_when=asyncio.FIRST_COMPLETED
                )
                if not done:
                    hedge()
                    continue
                for task in done:
                    i = pending.pop(task)
                    copy = copies[i]
                    try:
                        event = task.result()
                    except StopAsyncIteration:
                        if copy["events"]:
                            winner = i
                            break  # ended without a finish event: take it as complete
                        continue
                    except Exception:
                        if pending or not hedged:
                            hedge()
                            continue
                        raise
                    copy["events"].append(event)
                    if isinstance(event, StreamFinishEvent):
                        limited = self._is_error(event) and self._note_rate_limit(
                            event.response
                        )
                        if limited and pending:
                            fallback = event
                            continue
                        if (
                            self._is_error(event)
                            and (pending or not hedged)
                            and not limited
                        ):
                            fallback = fallback or event
                            hedge()
                            continue  # e.g. a 502: the other copy may still answer
                        winner = i
                        break
                    pending[asyncio.ensure_future(copy["it"].__anext__())] = i
        finally:
            for task in pending:
                task.cancel()
            for task in list(pending):
                try:
                    await task
                except BaseException:
                    pass
            for copy in copies:
                try:
                    await copy["it"].aclose()
                except Exception:
                    pass
        if winner is None:
            final = (
                fallback
                if fallback is not None and time.monotonic() < end
                else StreamFinishEvent(self._failure())
            )
            self._stamp(final.response, len(copies), start)
            yield final
            return
        for event in copies[winner]["events"]:
            if isinstance(event, StreamFinishEvent):
                self._stamp(event.response, len(copies), start)
            yield event

    async def async_think(self, messages, **kwargs):
        import asyncio
        import time

        start = time.monotonic()
        end = start + self.seconds
        cooldown = self._cooldown_response()
        if cooldown is not None:
            return cooldown
        tasks = [asyncio.ensure_future(self.raw.async_think(messages, **kwargs))]
        hedged = not self._hedging()
        fallback = None
        before = self.hedges

        def launched():
            return 1 + self.hedges - before

        def hedge_more():
            nonlocal hedged, end
            if hedged:
                return False
            hedged = True
            if self._cooldown_response() is not None:
                return False
            allowed, why = _hedge_allowed()
            if not allowed:
                cap = float(os.getenv("EXPLAINER_STALL_CAP", "180"))
                if cap > 0:
                    end = min(end, start + cap)
                print(
                    f"model call: duplicate suppressed ({why}); ending after {min(self.seconds, cap) if cap > 0 else self.seconds:g}s instead of {self.seconds:g}s",
                    flush=True,
                )
                return False
            _note_hedge_sent()
            self._note_hedge()
            tasks.append(
                asyncio.ensure_future(self.raw.async_think(messages, **kwargs))
            )
            return True

        try:
            while tasks:
                left = end - time.monotonic()
                if left <= 0:
                    break
                wait = (
                    left
                    if hedged
                    else max(0.05, min(left, start + self.hedge - time.monotonic()))
                )
                done, _ = await asyncio.wait(
                    tasks, timeout=wait, return_when=asyncio.FIRST_COMPLETED
                )
                if not done:
                    hedge_more()
                    continue
                for task in done:
                    tasks.remove(task)
                    try:
                        response = task.result()
                    except Exception:
                        if tasks:
                            continue
                        raise
                    limited = getattr(
                        response, "finish_reason", None
                    ) == "error" and self._note_rate_limit(response)
                    if limited and tasks:
                        fallback = response
                        continue
                    if (
                        getattr(response, "finish_reason", None) == "error"
                        and (tasks or not hedged)
                        and not limited
                    ):
                        fallback = fallback or response
                        hedge_more()
                        continue
                    self._stamp(response, launched(), start)
                    return response
            final = (
                fallback
                if fallback is not None and time.monotonic() < end
                else self._failure()
            )
            self._stamp(final, launched(), start)
            return final
        finally:
            for task in tasks:
                task.cancel()


SHOT_MODEL_ENV = "EXPLAINER_SHOT_MODEL"
VISION_HINTS = ("flash", "gpt", "luna", "gemini", "claude", "vl")


def shot_model():
    """Drawing needs visual feedback; editorial selection remains independent."""
    return os.getenv(SHOT_MODEL_ENV) or "deepseek-v4-flash"


def compatible_tool_choice(model, choice):
    """P6N v4-flash accepts image tools with auto, but required returns HTTP 400.

    Verified on both text and image requests; this is a transport capability,
    not permission to discard tools or their results.
    """
    if choice == "required" and "deepseek-v4-flash" in str(model).lower():
        return "auto"
    return choice


def shot_sees_frames(model=None):
    """Shot workers are shown their own key frames when the shot model reads images
    (EXPLAINER_SHOT_SEES_FRAMES=1/0 overrides; deepseek-v4-pro cannot, v4-flash can)."""
    value = os.getenv("EXPLAINER_SHOT_SEES_FRAMES")
    if value is not None:
        return value != "0"
    name = (model or shot_model()).lower()
    return "pro" not in name and any(h in name for h in VISION_HINTS)


def eyes_model():
    """A vision model that looks at a shot's frames for an author that cannot (EXPLAINER_SHOT_EYES; '0' disables)."""
    value = os.getenv("EXPLAINER_SHOT_EYES", "deepseek-v4-flash")
    return _active_side_model(value)


def _active_side_model(value):
    """Haiku was retired by the user; saved environment settings cannot revive it."""
    value = str(value or "").strip()
    return None if value in ("", "0") or "haiku" in value.lower() else value


def second_model():
    """Optional explicitly configured second judge, disabled by default.

    Eyes and review are different roles. Removing a second judge must not
    silently infer another model from the eyes configuration.
    """
    return _active_side_model(os.getenv("EXPLAINER_SECOND_JUDGE"))


def second_llm():
    model = second_model()
    if not model:
        return None
    return _throttled(
        Deadline(_agent_llm(model), float(os.getenv("EXPLAINER_EYES_DEADLINE", "240"))),
        model,
    )


_GATES = {}


class Throttled:
    """Caps how many calls to one model pool are in flight at once.

    The gateway throttles per model pool, so a burst of shot workers overflows one model while others stay idle.
    The side models (eyes, second judge) are the ones that suffer: 11-09, 9 parallel haiku calls, 3 of 4 timed out
    although a single call answers in 5 s. A per-model gate keeps the burst from ever reaching the pool.
    """

    def __init__(self, raw, model, limit):
        self.raw = raw
        self.model = model
        self.limit = limit

    def __getattr__(self, name):
        return getattr(self.raw, name)

    def _gate(self):
        import asyncio

        loop = asyncio.get_event_loop()
        key = (id(loop), self.model, self.limit)
        gate = _GATES.get(key)
        if gate is None:
            gate = asyncio.Semaphore(self.limit)
            _GATES[key] = gate
        return gate

    async def async_think(self, *args, **kwargs):
        async with self._gate():
            return await self.raw.async_think(*args, **kwargs)

    async def stream_think(self, *args, **kwargs):
        async with self._gate():
            async for event in self.raw.stream_think(*args, **kwargs):
                yield event


def _throttled(llm, model):
    limit = int(os.getenv("EXPLAINER_SIDE_CONCURRENCY", "4"))
    return Throttled(llm, model, limit) if limit > 0 else llm


def eyes_llm():
    model = eyes_model()
    if not model:
        return None
    return _throttled(
        Deadline(_agent_llm(model), float(os.getenv("EXPLAINER_EYES_DEADLINE", "240"))),
        model,
    )


def shot_llm():
    llm = _agent_llm(shot_model())
    seconds = float(os.getenv("EXPLAINER_CALL_DEADLINE", "540"))
    return Deadline(llm, seconds) if seconds > 0 else llm


def agent_llm():
    llm = _agent_llm()
    seconds = float(os.getenv("EXPLAINER_CALL_DEADLINE", "540"))
    return Deadline(llm, seconds) if seconds > 0 else llm


def _agent_llm(model=None):
    from services.llm_factory import create_openai_llm
    from ..core.tenant import llm_billing_kwargs

    billing = llm_billing_kwargs()
    return create_openai_llm(
        billing["user_id"],
        api_key=os.getenv("LLM_API_KEY", ""),
        base_url=os.getenv("LLM_BASE_URL", ""),
        model=model or agent_model(),
        with_quota=billing["with_quota"],
        scene="explainer_video",
        is_system=billing["is_system"],
        max_retries=0,  # The video workflow handles retry and pool cooldown.
        # The gateway can return a long generation only when it is complete (no bytes
        # meanwhile); a long Canvas source took over 300 s and timed out on every retry.
        timeout=float(os.getenv("EXPLAINER_AGENT_TIMEOUT", "480")),
    )
