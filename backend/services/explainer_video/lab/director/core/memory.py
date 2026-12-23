"""Cache-friendly conversation memory: append-only between compactions.

Why: a sliding window (WindowMemory) drops one message from the front on every turn, so every
request differs from the previous one right after the system prompt and the provider's prefix cache
only ever covers system + tools (measured 11-04: 48% hit rate, 77% of the shot-drawing spend was
uncached input). Cached input costs about 1/30 of uncached.

How: the request view is
    pinned opening (the task instruction and anything sent with it)
  + one frozen summary message (written at the last compaction, then never changed)
  + every message since the last compaction, verbatim.
Between compactions the view only grows at the end, so the previous request is a prefix of the next
one. When the live part exceeds `limit` messages (or the token budget), it is compacted once: the
older part is replaced by a summary and only the newest `keep` messages stay. Compactions are rare
(every limit-keep messages), and each one is recorded through `on_compact` (trace / decisions).

The full history is never altered (all_messages() returns everything); only the view is compacted.
The compaction point is persisted with state() and restored only when it still matches the history.
Nothing here knows about shots, films or any subject: the summary is built from tool names and the
scalar fields of their results; a stage can add its own frozen snapshot (e.g. the current source).

Live state (facts recorded so far, review status) must not go into the system prompt: a system prompt
that changes whenever the state changes invalidates the whole cached prefix (measured 11-04: the
editorial system prompt changed on 38 of 78 calls). Pass it as `trailer` instead: it is sent as the
last message of every request and never stored, so only that message is uncached.
"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Callable, List, Optional

from agent_core.memory.base import BaseMemory, Message, estimate_tokens, safe_cut

SUMMARY_HEAD = (
    "[Memory] 为了控制请求长度，早先的对话已压缩成下面的摘要（之后的对话保持原文）。"
)
SUMMARY_LINES = 60  # newest digest lines kept across compactions
SUMMARY_CHARS = 6000  # digest cap (snapshot text comes on top)
RESULT_HEAD = 140


def _anchor(message: Optional[Message]) -> str:
    if message is None:
        return ""
    return hashlib.sha1(
        json.dumps(message, ensure_ascii=False, sort_keys=True, default=str).encode()
    ).hexdigest()[:16]


def _scalar_brief(value, limit=RESULT_HEAD) -> str:
    """A tool result in one line: its short scalar fields if it is JSON, else its first characters."""
    text = (
        value
        if isinstance(value, str)
        else json.dumps(value, ensure_ascii=False, default=str)
    )
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        data = None
    if isinstance(data, dict):
        parts = []
        for key, item in data.items():
            if isinstance(item, (bool, int, float)) or (
                isinstance(item, str) and len(item) <= 60
            ):
                parts.append(f"{key}={item}")
            elif (
                isinstance(item, list)
                and item
                and all(isinstance(x, str) and len(x) <= 40 for x in item[:4])
            ):
                parts.append(
                    f"{key}=[{', '.join(item[:4])}{'…' if len(item) > 4 else ''}]"
                )
            if len(", ".join(parts)) > limit:
                break
        line = ", ".join(parts)
    else:
        line = " ".join(str(text).split())
    return line[:limit] + ("…" if len(line) > limit else "")


def _args_brief(arguments) -> str:
    try:
        data = json.loads(arguments or "{}")
    except (TypeError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    out = [
        f"{k}={v}"
        for k, v in data.items()
        if isinstance(v, (bool, int, float)) or (isinstance(v, str) and len(v) <= 40)
    ]
    big = [
        f"{k}:{len(v)}字" for k, v in data.items() if isinstance(v, str) and len(v) > 40
    ]
    return ", ".join(out + big)[:120]


def digest(messages: List[Message]) -> List[str]:
    """One line per tool call (name, short arguments, short result) and per non-tool user message."""
    results = {
        m.get("tool_call_id"): m.get("content")
        for m in messages
        if m.get("role") == "tool"
    }
    lines = []
    for message in messages:
        role = message.get("role")
        if role == "assistant":
            for call in message.get("tool_calls") or []:
                fn = call.get("function") or {}
                result = results.get(call.get("id"))
                tail = f" → {_scalar_brief(result)}" if result is not None else ""
                lines.append(
                    f"- {fn.get('name')}({_args_brief(fn.get('arguments'))}){tail}"
                )
        elif role == "user":
            content = message.get("content")
            if isinstance(content, list):
                content = " ".join(
                    p.get("text", "")
                    for p in content
                    if isinstance(p, dict) and p.get("type") == "text"
                )
            text = " ".join(str(content or "").split())
            if text:
                lines.append(
                    f"- [消息] {text[:RESULT_HEAD]}{'…' if len(text) > RESULT_HEAD else ''}"
                )
    return lines


class CompactingMemory(BaseMemory):
    """See the module docstring. `limit`: live messages before compacting; `keep`: live messages after."""

    def __init__(
        self,
        limit: int = 24,
        keep: int = 10,
        messages: Optional[List[Message]] = None,
        state: Optional[dict] = None,
        snapshot: Optional[Callable[[], str]] = None,
        on_compact: Optional[Callable[[dict], None]] = None,
        max_live_tokens: Optional[int] = None,
        trailer: Optional[Callable[[], Optional[str]]] = None,
        projection: Optional[Callable[[List[Message]], List[Message]]] = None,
    ):
        self.limit = max(4, limit)
        self.trailer = trailer
        self.projection = projection
        self.max_live_tokens = max_live_tokens
        self.keep = max(2, min(keep, self.limit - 2))
        self._messages: List[Message] = list(messages or [])
        self.snapshot = snapshot
        self.on_compact = on_compact
        self.base = 0
        self.summary_lines: List[str] = []
        self.summary_extra = ""
        self.compactions: List[dict] = []
        state = state or {}
        base = int(state.get("base") or 0)
        if 0 < base < len(self._messages) and state.get("anchor") == _anchor(
            self._messages[base]
        ):
            self.base = base
            self.summary_lines = list(state.get("summary_lines") or [])
            self.summary_extra = state.get("summary_extra") or ""
            self.compactions = list(state.get("compactions") or [])
        elif base:
            # The history changed under us (archived, WAF rows withdrawn): start the view afresh.
            self.compactions = [
                *list(state.get("compactions") or []),
                {"at": time.time(), "reason": "state_mismatch", "old_base": base},
            ]

    # ---- BaseMemory -------------------------------------------------------------------------
    def append(self, message: Message) -> None:
        self._messages.append(message)

    async def render(
        self, ctx=None, token_budget: Optional[int] = None
    ) -> List[Message]:
        self.compact_if_needed(token_budget)
        return self.view()

    def all_messages(self) -> List[Message]:
        return list(self._messages)

    def clear(self) -> None:
        self._messages.clear()
        self.base = 0
        self.summary_lines, self.summary_extra = [], ""

    def __len__(self) -> int:
        return len(self._messages)

    # ---- view and compaction --------------------------------------------------------------
    def _pinned_end(self) -> int:
        """The opening user messages before the first assistant turn (the task, reference pictures)."""
        end = 0
        while end < len(self._messages) and self._messages[end].get("role") == "user":
            end += 1
        return end

    def _live_start(self) -> int:
        return max(self.base, self._pinned_end())

    def summary_message(self) -> Optional[Message]:
        if not self.summary_lines and not self.summary_extra:
            return None
        text = SUMMARY_HEAD + "\n" + "\n".join(self.summary_lines)
        if self.summary_extra:
            text += "\n\n" + self.summary_extra
        return {"role": "user", "content": text}

    def view(self) -> List[Message]:
        pinned = self._messages[: self._pinned_end()]
        summary = self.summary_message()
        out = [
            *pinned,
            *([summary] if summary else []),
            *self._messages[self._live_start() :],
        ]
        text = self.trailer() if self.trailer is not None else None
        if text:
            out.append({"role": "user", "content": text})
        return self.projection(out) if self.projection is not None else out

    def compact_if_needed(self, token_budget: Optional[int] = None) -> Optional[dict]:
        live = len(self._messages) - self._live_start()
        over_count = live > self.limit
        over_tokens = bool(
            token_budget
            and token_budget > 0
            and estimate_tokens(self.view()) > token_budget
        )
        over_live = bool(
            self.max_live_tokens and self._live_tokens() > self.max_live_tokens
        )
        if not over_count and not over_tokens and not over_live:
            return None
        keep = self.keep
        event = None
        while True:
            event = self._compact(keep, "count" if over_count else "tokens") or event
            if (
                not (
                    token_budget
                    and token_budget > 0
                    and estimate_tokens(self.view()) > token_budget
                )
                or keep <= 2
            ):
                break
            keep = max(
                2, keep // 2
            )  # a few huge tool results: compact further rather than overflow
        return event

    def _live_tokens(self):
        live = self._messages[self._live_start() :]
        return estimate_tokens(
            self.projection(live) if self.projection is not None else live
        )

    def _compact(self, keep: int, reason: str) -> Optional[dict]:
        start = self._live_start()
        tail = safe_cut(self._messages[start:], keep)
        new_base = len(self._messages) - len(tail)
        if new_base <= start:
            return None
        before = estimate_tokens(self.view())
        dropped = self._messages[start:new_base]
        self.summary_lines = (self.summary_lines + digest(dropped))[-SUMMARY_LINES:]
        while self.summary_lines and len("\n".join(self.summary_lines)) > SUMMARY_CHARS:
            self.summary_lines.pop(0)
        if self.snapshot is not None:
            try:
                self.summary_extra = self.snapshot() or ""
            except (
                Exception
            ) as error:  # the snapshot is a convenience; the agent can still inspect
                self.summary_extra = (
                    f"(snapshot unavailable: {error.__class__.__name__})"
                )
        self.base = new_base
        event = {
            "at": time.time(),
            "reason": reason,
            "dropped": len(dropped),
            "kept": len(tail),
            "base": new_base,
            "tokens_before": before,
            "tokens_after": estimate_tokens(self.view()),
        }
        self.compactions.append(event)
        if self.on_compact is not None:
            try:
                self.on_compact(event)
            except Exception:
                pass
        return event

    def state(self) -> dict:
        anchor = (
            _anchor(self._messages[self.base])
            if 0 < self.base < len(self._messages)
            else ""
        )
        return {
            "base": self.base,
            "anchor": anchor,
            "summary_lines": self.summary_lines,
            "summary_extra": self.summary_extra,
            "compactions": self.compactions[-50:],
            "limit": self.limit,
            "keep": self.keep,
        }

    def __repr__(self) -> str:
        return f"<CompactingMemory limit={self.limit} keep={self.keep} messages={len(self._messages)} base={self.base}>"


def state_path(history_path):
    """Where a conversation's compaction state is kept, next to its history file."""
    from pathlib import Path

    path = Path(history_path)
    return path.with_name(path.stem + "-memory.json")


def load(history_path, messages, **options) -> CompactingMemory:
    path = state_path(history_path)
    try:
        state = json.loads(path.read_text()) if path.exists() else None
    except (OSError, ValueError):
        state = None
    return CompactingMemory(messages=messages, state=state, **options)
