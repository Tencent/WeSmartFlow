"""One ordered record of everything a video-agent run did, rebuilt from its own files.

Every model call already saves its full input and response, every tool result
is appended to the stage's events file, and the conversation history keeps
each tool result under its call id. This module joins them into
<run>/actions.jsonl (one line per model call, tool call, review or stage event)
and <run>/timeline.html (readable). It reads only; it changes no agent state and
is outside the editorial/visual identities, so it can run while agents work.
"""

from __future__ import annotations
import argparse
import glob
import html
import json
import re
from pathlib import Path

CLIP = 1200


def _ns(path):
    match = re.search(r"-(\d{16,})\.json$", str(path))
    return int(match.group(1)) / 1e9 if match else 0.0


def _load(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def _clip(value, limit=CLIP):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + f"… [{len(text)} chars]"


def _history_results(folder):
    results = {}
    for path in glob.glob(str(folder / "*history.json")):
        messages = _load(path, [])
        messages = (
            messages if isinstance(messages, list) else messages.get("messages", [])
        )
        for row in messages:
            if (
                isinstance(row, dict)
                and row.get("role") == "tool"
                and row.get("tool_call_id")
            ):
                results[row["tool_call_id"]] = row.get("content")
    return results


def _ok(result):
    if isinstance(result, str) and result.startswith("Error"):
        return False, result.split("\n")[0][7:]
    try:
        data = json.loads(result) if isinstance(result, str) else result
    except ValueError:
        return True, None
    if isinstance(data, dict) and "ok" in data:
        return bool(data["ok"]), data.get("error")
    return True, None


def stage_actions(folder, stage, prefix):
    folder = Path(folder)
    if not folder.exists():
        return []
    rows = []
    by_id = _history_results(folder)
    events = [
        json.loads(line)
        for path in glob.glob(str(folder / f"{prefix}-events.jsonl"))
        for line in open(path)
        if line.strip()
    ]
    pending = list(events)
    for path in sorted(glob.glob(str(folder / f"{prefix}-response-*.json")), key=_ns):
        response = _load(path, {})
        at = _ns(path)
        usage = response.get("usage") or {}
        meta = response.get("metadata") or {}
        rows.append(
            {
                "at": at,
                "stage": stage,
                "kind": "model_call",
                "finish": response.get("finish_reason"),
                "tokens": usage.get("total_tokens"),
                "error": _clip(meta.get("error_message"), 300)
                if meta.get("error")
                else None,
                "says": _clip(response.get("content") or "", 400) or None,
                "file": Path(path).name,
            }
        )
        for call in response.get("tool_calls") or []:
            fn = call.get("function") or {}
            name = fn.get("name")
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except ValueError:
                args = fn.get("arguments")
            result = by_id.get(call.get("id"))
            result_at = None
            # Pair with the first unclaimed event of the same tool for its time
            # (and its result, if the history window no longer holds it).
            for index, event in enumerate(pending):
                if event.get("tool") == name and event.get("at", 0) >= at - 1:
                    event = pending.pop(index)
                    result_at = event.get("at")
                    if result is None:
                        result = json.dumps(
                            {
                                "ok": event.get("kind") == "tool_result",
                                "result": event.get("result"),
                                "error": event.get("error"),
                            },
                            ensure_ascii=False,
                        )
                    break
            ok, error = _ok(result) if result is not None else (None, None)
            rows.append(
                {
                    "at": result_at or at,
                    "stage": stage,
                    "kind": "tool",
                    "tool": name,
                    "call_id": call.get("id"),
                    "arguments": _clip(args, 2000),
                    "ok": ok,
                    "error": _clip(error, 600) if error else None,
                    "result": _clip(result)
                    if result is not None
                    else "no result recorded (run stopped before it returned)",
                }
            )
    for path in sorted(
        glob.glob(str(folder / f"{prefix}-review-response-*.json")), key=_ns
    ):
        response = _load(path, {})
        rows.append(
            {
                "at": _ns(path),
                "stage": stage,
                "kind": "reviewer_call",
                "tokens": (response.get("usage") or {}).get("total_tokens"),
                "result": _clip(response.get("content") or response, 1500),
                "file": Path(path).name,
            }
        )
    session = _load(folder / f"{prefix}-session.json", {}) or {}
    for row in session.get("gateway_refusals", []):
        rows.append(
            {
                "at": row.get("at", 0),
                "stage": stage,
                "kind": "gateway_recovery",
                "sources": row.get("sources"),
                "reference": (row.get("failure") or {}).get("waf_reference"),
            }
        )
    for row in session.get("review_ledger", []) if stage == "editorial" else []:
        rows.append(
            {
                "at": row.get("at", 0),
                "stage": stage,
                "kind": "review_round",
                "round": row["round"],
                "science": row["science"],
                "story": row["story"],
            }
        )
    failure = _load(folder / "provider-failure.json")
    if failure and session.get("status") == "provider_unavailable":
        rows.append(
            {
                "at": (folder / "provider-failure.json").stat().st_mtime,
                "stage": stage,
                "kind": "stopped",
                "reason": failure.get("summary"),
                "category": failure.get("category"),
            }
        )
    return rows


def build(run, *, visual="visual", out=None):
    run = Path(run)
    out = Path(out or run)
    rows = stage_actions(run / "editorial", "editorial", "editorial") + stage_actions(
        run / visual, "visual", "visual"
    )
    rows.sort(key=lambda r: r["at"])
    for seq, row in enumerate(rows, 1):
        row["seq"] = seq
    with open(out / "actions.jsonl", "w") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    (out / "timeline.html").write_text(render(run, rows))
    return {
        "actions": len(rows),
        "tool_calls": sum(r["kind"] == "tool" for r in rows),
        "failed_tool_calls": sum(
            r["kind"] == "tool" and r["ok"] is False for r in rows
        ),
        "model_calls": sum(r["kind"] == "model_call" for r in rows),
        "file": str(out / "timeline.html"),
    }


def render(run, rows):
    import time

    status = _load(run / "development-result.json", {}) or {}
    counts = {}
    for r in rows:
        if r["kind"] == "tool":
            counts[r["tool"]] = counts.get(r["tool"], 0) + 1

    def line(r):
        return {
            "model_call": lambda: (
                f"model call · {r.get('tokens') or '?'} tokens"
                + (
                    f" · <b>error</b> {html.escape(r['error'])}"
                    if r.get("error")
                    else ""
                )
                + (
                    f"<div class=say>{html.escape(r['says'])}</div>"
                    if r.get("says")
                    else ""
                )
            ),
            "tool": lambda: (
                f"<b>{html.escape(r['tool'])}</b> <span class={'ok' if r['ok'] else 'bad' if r['ok'] is False else 'mut'}>{'ok' if r['ok'] else 'failed' if r['ok'] is False else 'no result'}</span>"
                f"<details><summary>arguments · result</summary><pre>{html.escape(r['arguments'])}</pre><pre>{html.escape(r['result'])}</pre></details>"
                + (
                    f"<div class=bad>{html.escape(r['error'])}</div>"
                    if r.get("error")
                    else ""
                )
            ),
            "reviewer_call": lambda: (
                f"independent reviewer · {r.get('tokens') or '?'} tokens<details><summary>verdict</summary><pre>{html.escape(r['result'])}</pre></details>"
            ),
            "review_round": lambda: (
                f"<b>review round {r['round']}</b> science {'pass' if r['science']['pass'] else 'fail'} · story {'pass' if r['story']['pass'] else 'fail'} · blocked by "
                + html.escape(
                    ", ".join(
                        sorted(
                            {
                                i["target_id"]
                                for k in ("science", "story")
                                for i in r[k]["issues"]
                            }
                        )
                    )
                    or "nothing"
                )
            ),
            "gateway_recovery": lambda: (
                f"<b>gateway refusal</b> — withdrew {html.escape(', '.join(r['sources'] or []))}"
            ),
            "stopped": lambda: (
                f"<b class=bad>stopped</b> — {html.escape(str(r.get('reason')))}"
            ),
        }[r["kind"]]()

    body = "".join(
        f"<tr class={r['kind']}><td>{r['seq']}</td><td>{time.strftime('%H:%M:%S', time.localtime(r['at']))}</td><td>{r['stage']}</td><td>{line(r)}</td></tr>"
        for r in rows
    )
    summary = " · ".join(
        f"{k} {v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])
    )
    return f"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Agent Run Timeline</title>
<style>:root{{--bg:#f5f1e8;--ink:#203247;--mut:#657789;--ok:#2b8c83;--bad:#c4513e;--line:#e3dccd}}
@media (prefers-color-scheme:dark){{:root:not([data-theme=light]){{--bg:#151b22;--ink:#e6e1d6;--mut:#9aa7b4;--line:#2a333d}}}}
body{{background:var(--bg);color:var(--ink);font:14px/1.5 -apple-system,"PingFang SC",sans-serif;margin:0;padding:16px}}
h1{{font-size:20px;margin:0 0 4px}}p{{color:var(--mut);margin:0 0 12px}}table{{border-collapse:collapse;width:100%}}
td{{border-top:1px solid var(--line);padding:6px 8px;vertical-align:top}}td:nth-child(-n+3){{color:var(--mut);white-space:nowrap;font-variant-numeric:tabular-nums}}
pre{{white-space:pre-wrap;word-break:break-word;font-size:12px;background:color-mix(in srgb,var(--line) 40%,transparent);padding:6px;border-radius:4px}}
.ok{{color:var(--ok)}}.bad{{color:var(--bad)}}.mut{{color:var(--mut)}}.say{{color:var(--mut);font-size:12px}}tr.review_round td,tr.stopped td,tr.gateway_recovery td{{background:color-mix(in srgb,var(--line) 50%,transparent)}}
summary{{cursor:pointer;color:var(--mut);font-size:12px}}</style>
<h1>{html.escape(str(status.get("topic") or run.name))}</h1><p>{html.escape(run.name)} · status {html.escape(str(status.get("status")))} · {len(rows)} actions · {summary}</p>
<table>{body}</table>"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=Path)
    parser.add_argument("--visual", default="visual")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            build(args.run, visual=args.visual, out=args.out), ensure_ascii=False
        )
    )
