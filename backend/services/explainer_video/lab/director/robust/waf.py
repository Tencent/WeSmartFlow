"""Gateway-safe Canvas source style.

The model gateway's firewall reads each request body as one line and blocks
JavaScript that looks like a SQL IF(...) probe: after any `if (`, a call whose
last argument is a bare integer (`A.ramp(t, 0, 2)`) or a single-quoted string
(`A.text(ctx, 'x', ..., 'right')`). Tested on the gateway 2026-10-31: the same
code with `2.0`, a named constant or double quotes passes.

Rules: strings use double quotes; a call never ends with a bare integer
literal (write 2.0 or use a named constant).
"""

from __future__ import annotations
import json
import re

_STRING = re.compile(r'"(?:\\.|[^"\\\n])*"|`(?:\\.|[^`\\])*`')
_COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)
_SINGLE = re.compile(r"'(?:\\.|[^'\\\n])*'")
_LAST_INT = re.compile(r"[,(]\s*-?\d+\s*\)")
REMOVED = "[source removed: it broke the gateway-safe style and was rejected; write a corrected version]"


def violations(source: str, limit: int = 6):
    """[(line, text, problem)] for the two patterns the gateway blocks."""
    found = []
    for number, line in enumerate(source.splitlines(), 1):
        code = _COMMENT.sub("", line)
        if _SINGLE.search(_STRING.sub('""', code)):
            found.append(
                (number, line.strip()[:90], "single-quoted string: use double quotes")
            )
        elif _LAST_INT.search(_STRING.sub('""', code)):
            hit = _LAST_INT.search(_STRING.sub('""', code)).group(0)
            if not re.fullmatch(r"\(\s*-?\d+\s*\)", hit):  # f(2) alone is fine
                found.append(
                    (
                        number,
                        line.strip()[:90],
                        f"call ends with bare integer `{hit.strip(', (')}`: write it as {hit.strip(', ()').strip()}.0 or a named constant",
                    )
                )
        if len(found) >= limit:
            break
    return found


def message(found):
    lines = "; ".join(f"line {n}: {problem} ({text})" for n, text, problem in found)
    return (
        "source uses patterns the model gateway blocks, so it was not saved. Rules: double quotes for every string; "
        "never end a call with a bare integer (2 -> 2.0, or a named constant). Fix: "
        + lines
    )


KEEP_PROSE = 1  # assistant narration kept for the latest turn(s) only


KEEP_RESULTS = 3  # newest tool results kept in full
RESULT_CHARS = 600  # older ones shortened to this


def sanitize(messages, keep_prose=None, keep_results=None):
    """Drop rejected Canvas source from outgoing history (never sent to the gateway),
    and the narration of earlier assistant turns. Their tool calls and results stay;
    the prose (often long reasoning full of code fragments) is not needed later and
    both enlarges every request and can combine with other text into WAF patterns.

    keep_prose / keep_results default to KEEP_PROSE / KEEP_RESULTS. A conversation kept by
    core.memory.CompactingMemory passes keep_prose=0 and keep_results=0 (never shorten): any rule that
    depends on "the latest n" changes an earlier message on every turn and defeats the prefix cache."""
    keep_prose = KEEP_PROSE if keep_prose is None else keep_prose
    keep_results = KEEP_RESULTS if keep_results is None else keep_results
    assistant_turns = [
        i
        for i, row in enumerate(messages)
        if isinstance(row, dict) and row.get("role") == "assistant"
    ]
    keep = set(assistant_turns[-keep_prose:]) if keep_prose > 0 else set()
    out = []
    for index, row in enumerate(messages):
        if (
            isinstance(row, dict)
            and row.get("role") == "assistant"
            and row.get("tool_calls")
            and index not in keep
            and row.get("content")
        ):
            row = {**row, "content": ""}
        calls = row.get("tool_calls") if isinstance(row, dict) else None
        if calls:
            changed = []
            for call in calls:
                fn = call.get("function") or {}
                if fn.get("name") == "write_canvas":
                    try:
                        args = json.loads(fn.get("arguments") or "{}")
                    except ValueError:
                        args = None
                    if (
                        isinstance(args, dict)
                        and isinstance(args.get("source"), str)
                        and violations(args["source"], 1)
                    ):
                        args["source"] = REMOVED
                        call = {
                            **call,
                            "function": {
                                **fn,
                                "arguments": json.dumps(args, ensure_ascii=False),
                            },
                        }
                changed.append(call)
            row = {**row, "tool_calls": changed}
        out.append(row)
    # Older tool results are shortened: the agent re-reads with an inspect tool when it needs them.
    tools_at = (
        [
            i
            for i, row in enumerate(out)
            if isinstance(row, dict) and row.get("role") == "tool"
        ]
        if keep_results > 0
        else []
    )
    for i in tools_at[:-keep_results]:
        text = out[i].get("content")
        if isinstance(text, str) and len(text) > RESULT_CHARS:
            out[i] = {
                **out[i],
                "content": text[:RESULT_CHARS]
                + f" …[older result shortened from {len(text)} chars; re-read with an inspect tool if needed]",
            }
    return out
