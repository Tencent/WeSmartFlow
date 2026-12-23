"""A run's full trace as one expandable page: run → stage → shot → version → model / tool / review calls.

Built only from files the run already writes (every model call's input and response, the events
files, conversation histories, previews and session state). It reads only, changes no agent
state and is outside every identity, so it can be rebuilt while a run is working (the supervisor
does this about every two minutes).

    python -m services.explainer_video.lab.director.trace RUN_DIR      # writes RUN_DIR/trace.html and trace.json

Each node shows calls, cost (US$, from the gateway's usage.cost_usd), input tokens, cache hit rate
and wall time, summed from the calls below it. Every call links to its full saved input/response.
"""

from __future__ import annotations

import argparse
import collections
import glob
import html
import json
import os
import re
import time
from pathlib import Path

CLIP = 1500  # inline text per block; the full input/output is one link away (v4 audit L10: pages were 4.8 MB)
PHASES = {
    "research": {"search_sources", "read_source", "record_fact", "inspect_editorial"},
    "brief": {"set_brief", "review_brief"},
    "script": {"write_story", "patch_story", "review_story", "submit_story"},
    "storyboard": {"write_storyboard", "review_storyboard", "inspect_visual"},
    "style": {
        "select_style_shots",
        "review_style",
        "submit_visual",
        "read_style_source",
    },
    "film": {"film_status", "review_film", "submit_film", "correct_captions"},
}
PHASE_NAMES = {
    "research": "研究：搜索、读来源、记事实",
    "brief": "聚焦大纲",
    "script": "剧本与审查",
    "storyboard": "分镜",
    "style": "风格样板",
    "film": "整片审查与导出",
    "other": "其他",
}


# ---------- reading ----------


def _load(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def _ns(path):
    m = re.search(r"-(\d{16,})\.json$", str(path))
    return int(m.group(1)) / 1e9 if m else 0.0


def _span(response_path, input_path, meta):
    """(start, end) of one model call: the input file is written just before the call, the response just after
    (v4 audit L2: the editorial stage showed 0 s for every call because both ends came from the response file)."""
    end = max(
        _ns(response_path),
        os.path.getmtime(response_path) if os.path.exists(response_path) else 0,
    )
    start = _ns(input_path) if input_path and os.path.exists(input_path) else 0
    if meta.get("call_seconds") and (not start or start > end):
        start = end - float(meta["call_seconds"])
    return (start if 0 < start <= end else end), end


def _clip(value, limit=CLIP):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + f"… [共 {len(text)} 字]"


def _usage(response):
    u = (response or {}).get("usage") or {}
    return {
        "cost": float(u.get("cost_usd") or 0),
        "prompt": int(u.get("prompt_tokens") or 0),
        "cached": int(u.get("cached_tokens") or 0),
        "output": int(u.get("completion_tokens") or 0),
    }


class Cache:
    """Per-input-file facts that never change (which shot a call belongs to, its role), kept between rebuilds."""

    def __init__(self, run):
        self.path = run / ".trace-cache.json"
        self.data = _load(self.path, {}) or {}

    def get(self, path, fn):
        key = Path(path).name
        if key not in self.data:
            self.data[key] = fn(path)
        return self.data[key]

    def save(self):
        try:
            self.path.write_text(json.dumps(self.data, ensure_ascii=False))
        except OSError:
            pass


def _input_facts(path):
    d = _load(path, {}) or {}
    tools = json.dumps(d.get("tools") or [], ensure_ascii=False)
    m = re.search(r"\[Only for shot ([^\]]+)\]", tools)
    msgs = d.get("messages") or []
    system = str((msgs[0] or {}).get("content") if msgs else "")[:400]
    # The trailing [State] message (core.memory trailer) is the same every turn; show the real last turn.
    rows = [
        x
        for x in msgs
        if not (
            x.get("role") == "user"
            and str(x.get("content") or "").startswith("[State]")
        )
    ]
    last = rows[-1] if rows else {}
    return {
        "shot": m.group(1) if m else None,
        "system": system,
        "messages": len(msgs),
        "last": _clip(
            last.get("content")
            if isinstance(last.get("content"), str)
            else json.dumps(last.get("content"), ensure_ascii=False),
            600,
        ),
    }


def _tool_results(folder):
    results = {}
    for path in glob.glob(str(folder / "*history*.json")):
        rows = _load(path, [])
        rows = rows if isinstance(rows, list) else (rows or {}).get("messages", [])
        for row in rows:
            if (
                isinstance(row, dict)
                and row.get("role") == "tool"
                and row.get("tool_call_id")
            ):
                results[row["tool_call_id"]] = row.get("content")
    return results


def _events(folder, prefix):
    rows = []
    path = Path(folder) / f"{prefix}-events.jsonl"
    if path.exists():
        for line in path.read_text(errors="ignore").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict):
                rows.append(row)
    return rows


def _fill_from_events(rows, events):
    """Tool results the conversation no longer holds (memory compaction drops old turns) are still in the events
    log, without call ids: give each unanswered call the earliest unused event of the same tool after the call."""
    pool = [
        e
        for e in events
        if e.get("kind") in ("tool_result", "tool_error") and e.get("tool")
    ]
    used = set()
    for row in sorted(rows, key=lambda r: r.get("at") or 0):
        for tool in row.get("tools") or []:
            if tool["result"] is not None:
                continue
            for i, e in enumerate(pool):
                if (
                    i in used
                    or e["tool"] != tool["name"]
                    or (row.get("at") and (e.get("at") or 0) < row["at"])
                ):
                    continue
                used.add(i)
                error = e.get("kind") == "tool_error"
                text = e.get("error") if error else e.get("result")
                text = (
                    text
                    if isinstance(text, str)
                    else json.dumps(text, ensure_ascii=False)
                )
                tool.update(
                    result=_clip(("Error: " if error else "") + (text or "")),
                    ok=not error,
                    from_events=True,
                )
                break


def _ok(result):
    if result is None:
        return None
    if isinstance(result, str) and result.startswith("Error"):
        return False
    try:
        data = json.loads(result) if isinstance(result, str) else result
    except ValueError:
        return True
    return bool(data.get("ok")) if isinstance(data, dict) and "ok" in data else True


def model_calls(folder, prefix, cache, role):
    """Author/coordinator calls of one stage, with their tool calls and results."""
    results = _tool_results(folder)
    rows = []
    for path in sorted(glob.glob(str(folder / f"{prefix}-response-*.json")), key=_ns):
        response = _load(path, {}) or {}
        inp = path.replace("-response-", "-input-")
        facts = cache.get(inp, _input_facts) if os.path.exists(inp) else {}
        meta = response.get("metadata") or {}
        at, end = _span(path, inp, meta)
        tools = []
        for call in response.get("tool_calls") or []:
            fn = call.get("function") or {}
            result = results.get(call.get("id"))
            tools.append(
                {
                    "name": fn.get("name"),
                    "args": _clip(fn.get("arguments") or ""),
                    "result": _clip(result) if result is not None else None,
                    "ok": _ok(result),
                }
            )
        rows.append(
            {
                "kind": "model",
                "role": role if not facts.get("shot") else "shot",
                "shot": facts.get("shot"),
                "at": at,
                "end": end,
                "model": meta.get("model"),
                "copies": meta.get("call_copies"),
                "finish": response.get("finish_reason"),
                "error": meta.get("error_message") if meta.get("error") else None,
                "content": _clip(response.get("content") or "", 1500),
                "tools": tools,
                "messages": facts.get("messages"),
                "last": facts.get("last"),
                "input": inp if os.path.exists(inp) else None,
                "response": path,
                **_usage(response),
            }
        )
    _fill_from_events(rows, _events(folder, prefix))
    return rows


def review_calls(folder, prefix, cache):
    rows = []
    for path in sorted(
        glob.glob(str(folder / f"{prefix}-review-response-*.json")), key=_ns
    ):
        response = _load(path, {}) or {}
        inp = path.replace("-response-", "-input-")
        facts = cache.get(inp, _input_facts) if os.path.exists(inp) else {}
        system = facts.get("system") or ""
        kind = (
            "配乐"
            if "作曲" in system
            else "美术审查"
            if "美术指导" in system
            else "分镜审查"
            if "分镜编辑" in system
            else "整片/风格审查"
            if ("整片" in system or "联系表" in system)
            else "审片"
        )
        meta = response.get("metadata") or {}
        at, end = _span(path, inp, meta)
        rows.append(
            {
                "kind": "review",
                "label": kind,
                "at": at,
                "end": end,
                "model": meta.get("model"),
                "copies": meta.get("call_copies"),
                "finish": response.get("finish_reason"),
                "error": meta.get("error_message") if meta.get("error") else None,
                "content": _clip(response.get("content") or "", 1500),
                "system": system,
                "input": inp if os.path.exists(inp) else None,
                "response": path,
                **_usage(response),
            }
        )
    return rows


def eyes_calls(folder):
    rows = []
    for path in sorted(glob.glob(str(folder / "visual-eyes-response-*.json")), key=_ns):
        response = _load(path, {}) or {}
        inp = _load(path.replace("-response-", "-input-"), {}) or {}
        meta = response.get("metadata") or {}
        at, end = _span(path, path.replace("-response-", "-input-"), meta)
        rows.append(
            {
                "kind": "eyes",
                "mode": inp.get("mode") or response.get("mode") or "look",
                "shot": response.get("shot_id") or inp.get("shot_id"),
                "identity": inp.get("identity"),
                "at": at,
                "end": end,
                "model": meta.get("model") or inp.get("model"),
                "copies": meta.get("call_copies"),
                "content": _clip(response.get("content") or "", 2000),
                "images": inp.get("images") or [],
                "input": path.replace("-response-", "-input-"),
                "response": path,
                **_usage(response),
            }
        )
    return rows


def decisions(folder):
    rows = []
    path = Path(folder) / "decisions.jsonl"
    if path.exists():
        for line in path.read_text(errors="ignore").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            rows.append(
                {
                    "kind": "decision",
                    **row,
                    "cost": 0,
                    "prompt": 0,
                    "cached": 0,
                    "output": 0,
                }
            )
    return rows


def previews(visual):
    out = collections.defaultdict(list)
    for path in glob.glob(str(visual / "shots" / "*" / "*" / "preview.json")):
        p = _load(path, {}) or {}
        if not p.get("shot_id"):
            continue
        groups = collections.OrderedDict()
        for issue in p.get("layout_issues") or []:
            g = groups.setdefault(
                issue.get("kind") or "layout",
                {"count": 0, "example": issue, "distinct": set()},
            )
            g["count"] += 1
            g["distinct"].add(
                str(issue.get("text") or issue.get("evidence") or "")[:40]
            )
        for g in groups.values():
            g["texts"] = len(
                g.pop("distinct")
            )  # distinct texts, not frames × texts (v4 audit L4: "×225")
        if p.get("overflow"):
            groups.setdefault(
                "overflow",
                {
                    "count": len(p["overflow"]),
                    "example": {
                        "evidence": json.dumps(p["overflow"][:3], ensure_ascii=False)
                    },
                },
            )
        out[p["shot_id"]].append(
            {
                "identity": p.get("identity"),
                "at": os.path.getmtime(path),
                "pass": bool(p.get("technical_pass")),
                "issues": groups,
                "contact": p.get("contact"),
                "motion": p.get("motion_strip"),
                "source": str(Path(path).parent / "component.js"),
                "errors": (p.get("worker") or {}).get("errors") or [],
            }
        )
    for rows in out.values():
        rows.sort(key=lambda r: r["at"])
    return out


# ---------- shaping ----------


def stats(rows):
    calls = [r for r in rows if r.get("kind") in ("model", "review", "eyes")]
    s = {
        "calls": len(calls),
        "cost": sum(r["cost"] for r in calls),
        "prompt": sum(r["prompt"] for r in calls),
        "cached": sum(r["cached"] for r in calls),
        "output": sum(r["output"] for r in calls),
        "hedged": sum(1 for r in calls if (r.get("copies") or 1) > 1),
        "errors": sum(1 for r in calls if r.get("error") or r.get("finish") == "error"),
    }
    times = [t for r in rows for t in (r.get("at"), r.get("end")) if t]
    s["start"], s["stop"] = (min(times), max(times)) if times else (None, None)
    return s


def phase_of(row, previous):
    names = {t["name"] for t in row.get("tools") or []}
    for phase, tools in PHASES.items():
        if names & tools:
            return phase
    return previous or "other"


def segments(rows):
    out, current, phase = [], [], None
    for row in rows:
        p = phase_of(row, phase) if row["kind"] == "model" else (phase or "other")
        if current and p != phase:
            out.append((phase, current))
            current = []
        phase = p
        current.append(row)
    if current:
        out.append((phase, current))
    return out


def shot_tree(sid, calls, reviews, looks, renders, state):
    """Versions of one shot: each render with the calls that led to it, its checks, reviews and the eyes' look."""
    versions = [{"render": r, "rows": []} for r in renders] or []
    tail = {"render": None, "rows": []}
    for row in calls:
        target = next((v for v in versions if v["render"]["at"] >= row["at"]), tail)
        target["rows"].append(row)
    for row in reviews + looks:
        before = [v for v in versions if v["render"]["at"] <= row["at"]]
        if row.get("identity"):
            before = [
                v for v in versions if v["render"]["identity"] == row["identity"]
            ] or before
        (before[-1] if before else tail)["rows"].append(row)
    for v in versions:
        v["rows"].sort(key=lambda r: r["at"])
        ident = v["render"]["identity"]
        v["verdict"] = (state.get("shot_review_history") or {}).get(ident)
    if tail["rows"]:
        versions.append(tail)
    return versions


def assign_reviews(reviews, shot_calls):
    """A review belongs to the shot whose worker was waiting on review_preview when it started."""
    windows = []
    for sid, rows in shot_calls.items():
        for a, b in zip(rows, rows[1:] + [None]):
            if any(t["name"] == "review_preview" for t in a.get("tools") or []):
                windows.append(
                    (sid, a["end"] - 1, (b["at"] if b else a["end"] + 3600) + 1)
                )
    by_shot, rest = collections.defaultdict(list), []
    for r in reviews:
        if r.get("label") in ("整片/风格审查", "分镜审查", "配乐"):
            rest.append(r)
            continue  # film-level calls (v4 audit L6: a cross-shot review was filed under s7)
        hits = [sid for sid, lo, hi in windows if lo <= r["at"] <= hi]
        if len(hits) > 1 and r.get("input"):
            text = (
                Path(r["input"]).read_text(errors="ignore")
                if os.path.exists(r["input"])
                else ""
            )
            hits = sorted(hits, key=lambda s: -text.count(f'"{s}"'))
        (by_shot[hits[0]] if hits else rest).append(r)
    return by_shot, rest


def build_tree(run):
    run = Path(run)
    cache = Cache(run)
    editorial, visual = run / "editorial", run / "visual"
    ed_calls = model_calls(editorial, "editorial", cache, "editorial") + review_calls(
        editorial, "editorial", cache
    )
    ed_calls.sort(key=lambda r: r["at"])
    v_calls = (
        model_calls(visual, "visual", cache, "coordinator") if visual.exists() else []
    )
    v_reviews = (
        (review_calls(visual, "visual", cache) + review_calls(visual, "sound", cache))
        if visual.exists()
        else []
    )  # sound: the composer
    v_eyes = eyes_calls(visual) if visual.exists() else []
    cache.save()
    vstate = _load(visual / "visual-session.json", {}) or {}
    # eyes text of runs recorded before eyes calls were saved: no cost known, still shown
    legacy_eyes = vstate.get("eyes") or {}
    shot_calls = collections.defaultdict(list)
    coord = []
    for r in v_calls:
        (shot_calls[r["shot"]] if r["shot"] else coord).append(r)
    by_shot, film_reviews = assign_reviews(v_reviews, shot_calls)
    v_decisions = decisions(visual) if visual.exists() else []
    renders = previews(visual) if visual.exists() else {}
    shots = []
    order = [
        s.get("id")
        for s in (
            (_load(visual / "director-session.json", {}) or {}).get("story") or {}
        ).get("shots")
        or []
    ]
    for sid in sorted(
        set(shot_calls) | set(renders),
        key=lambda s: order.index(s) if s in order else 99,
    ):
        looks = [e for e in v_eyes if e["shot"] == sid]
        decided = [d for d in v_decisions if d.get("shot_id") == sid]
        tree = shot_tree(
            sid,
            shot_calls.get(sid, []),
            by_shot.get(sid, []),
            looks + decided,
            renders.get(sid, []),
            vstate,
        )
        for v in tree:
            ident = (v["render"] or {}).get("identity")
            if (
                ident
                and ident in legacy_eyes
                and not any(r["kind"] == "eyes" for r in v["rows"])
            ):
                v["rows"].append(
                    {
                        "kind": "eyes",
                        "legacy": True,
                        "at": v["render"]["at"],
                        "content": legacy_eyes[ident],
                        "cost": 0,
                        "prompt": 0,
                        "cached": 0,
                        "output": 0,
                        "model": vstate.get("shot_eyes_model"),
                    }
                )
        review = (vstate.get("shot_reviews") or {}).get(sid) or {}
        shots.append(
            {
                "id": sid,
                "versions": tree,
                "passed": bool(review.get("pass")),
                "stuck": (vstate.get("stuck_shots") or {}).get(sid),
                "aesthetic_rounds": (vstate.get("aesthetic_rounds") or {}).get(sid),
                "renders": len(renders.get(sid, [])),
                "rows": shot_calls.get(sid, [])
                + by_shot.get(sid, [])
                + looks
                + decided,
            }
        )
    vfilm = coord + film_reviews + [d for d in v_decisions if not d.get("shot_id")]
    vfilm.sort(key=lambda r: r["at"])
    supervisor = []
    for line in (
        (run / "supervisor.log").read_text(errors="ignore").splitlines()
        if (run / "supervisor.log").exists()
        else []
    ):
        m = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (.*)", line)
        if m:
            supervisor.append(
                {
                    "at": time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")),
                    "text": m.group(2),
                }
            )
    return {
        "run": run,
        "result": _load(run / "development-result.json", {}) or {},
        "decisions": len(v_decisions),
        "editorial": {
            "segments": segments(ed_calls),
            "rows": ed_calls,
            "state": _load(editorial / "editorial-session.json", {}) or {},
        },
        "visual": {
            "coordinator": segments(vfilm),
            "rows": vfilm,
            "shots": shots,
            "state": vstate,
        },
        "supervisor": supervisor,
    }


# ---------- overview (v4 audit L1, L3, L5, L7, L8, L9) ----------

IDLE = 120  # seconds without any call or render inside a shot's span count as waiting


def _busy(rows):
    """Merged (start, end) intervals of the calls and renders in rows."""
    spans = []
    for r in rows:
        if (
            r.get("kind") in ("model", "review", "eyes")
            and r.get("at")
            and r.get("end")
        ):
            spans.append((r["at"], r["end"]))
        elif r.get("kind") == "decision" and r.get("render_seconds"):
            spans.append((r["at"] - r["render_seconds"], r["at"]))
    spans.sort()
    out = []
    for a, b in spans:
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


PAUSE = 1500  # seconds; the supervisor's stale limit (supervise.STALE)


def _gaps(spans, limit=IDLE):
    return [
        (b0, a1 - b0) for (_, b0), (a1, _) in zip(spans, spans[1:]) if a1 - b0 > limit
    ]


def shot_overview(shot, vstate):
    rows = sorted(shot["rows"], key=lambda r: r.get("at") or 0)
    dec = [r for r in rows if r.get("kind") == "decision"]
    spans = _busy(rows)
    c = collections.Counter((d.get("plugin"), d.get("decision")) for d in dec)
    first_pass = next(
        (
            d["at"]
            for d in dec
            if d.get("plugin") == "reviews.shot_review" and d.get("decision") == "pass"
        ),
        None,
    )
    handoff = next(
        (
            d["at"]
            for d in dec
            if d.get("plugin") == "reviews.aesthetic_review"
            and d.get("decision") == "pass_to_admin"
        ),
        None,
    )
    crashes = sum(
        1
        for r in rows
        if r.get("kind") == "model"
        for t in r.get("tools") or []
        if t["name"] == "render_preview"
        and t["ok"] is False
        and "Canvas worker failed" in str(t.get("result"))
    )
    rounds, previous = [], set()
    for d in dec:
        if d.get("plugin") == "reviews.shot_review" and d.get("decision") in (
            "pass",
            "fail",
            "accept_with_issues",
            "restore_passed_version",
        ):
            rules = sorted(
                {
                    str(b.get("rule") or "").split(":")[0]
                    for b in d.get("blockers") or []
                }
                if isinstance(d.get("blockers"), list)
                else set()
            )
            rounds.append(
                {
                    "at": d["at"],
                    "who": "审片",
                    "decision": d["decision"],
                    "rules": rules,
                    "repeat": sorted(set(rules) & previous),
                }
            )
            previous = set(rules)
        elif (
            d.get("plugin") == "reviews.aesthetic_review"
            and d.get("decision") != "skip_after_handoff"
        ):
            j = d.get("judges") or {}
            split = bool(j.get("second")) and j["primary"].get("pass") != j[
                "second"
            ].get("pass")
            rounds.append(
                {
                    "at": d["at"],
                    "who": "美术",
                    "decision": d["decision"],
                    "rules": d.get("present") or [],
                    "repeat": [],
                    "conflict": split,
                    "compare": d.get("compare"),
                }
            )
    review = (vstate.get("shot_reviews") or {}).get(shot["id"]) or {}
    return {
        "id": shot["id"],
        "start": spans[0][0] if spans else None,
        "end": spans[-1][1] if spans else None,
        "busy": sum(b - a for a, b in spans),
        "gaps": [x for x in _gaps(spans) if x[1] < PAUSE],
        "paused": [x for x in _gaps(spans) if x[1] >= PAUSE],
        "renders": c[("checks", "pass")] + c[("checks", "fail")],
        "render_fail": c[("checks", "fail")],
        "crashes": crashes,
        "reviews": (
            c[("reviews.shot_review", "pass")],
            c[("reviews.shot_review", "fail")],
        ),
        "aesthetic": (
            c[("reviews.aesthetic_review", "block")],
            c[("reviews.aesthetic_review", "pass_to_admin")],
        ),
        "ladder": max(
            [
                int(str(d.get("decision"))[-1])
                for d in dec
                if d.get("plugin") == "reviews.ladder"
                and str(d.get("decision")).startswith("level_")
            ]
            or [1]
        ),
        "renders_after_pass": sum(
            1
            for d in dec
            if d.get("plugin") == "checks" and first_pass and d["at"] > first_pass
        ),
        "reviews_after_handoff": sum(
            1
            for d in dec
            if d.get("plugin") in ("reviews.shot_review", "reviews.aesthetic_review")
            and handoff
            and d["at"] > handoff
            and d.get("decision") != "skip_after_handoff"
        ),
        "restarted": bool((vstate.get("simplified_restarts") or {}).get(shot["id"])),
        "accepted_with_issues": bool(review.get("accepted_with_issues")),
        "unresolved": review.get("unresolved_blockers") or [],
        "passed": shot["passed"],
        "rounds": rounds,
    }


def overview(tree):
    vi = tree["visual"]
    shots = [shot_overview(s, vi["state"]) for s in vi["shots"]]
    admin = [
        d
        for s in vi["shots"]
        for d in s["rows"]
        if d.get("kind") == "decision" and d.get("plugin") == "admin"
    ] + [
        d
        for d in vi["rows"]
        if d.get("kind") == "decision" and d.get("plugin") == "admin"
    ]
    # Idle is measured inside each stage: a script copied from another run (smoke) or a stage resumed later is not idle
    # time of this run. Gaps longer than PAUSE (the supervisor's stale limit) are the machine asleep or the run stopped;
    # they are reported apart (smoke v5 11-05: "idle 400 min" was the copied script's timestamps plus a lid-closed sleep).
    stage_gaps = [
        g
        for rows in (
            tree["editorial"]["rows"],
            vi["rows"] + [r for s in vi["shots"] for r in s["rows"]],
        )
        for _, g in _gaps(_busy(rows))
    ]
    waste = {
        "idle_minutes": round(
            sum(g for g in stage_gaps if g < PAUSE) / 60, 1
        ),  # nothing running anywhere
        "paused_minutes": round(
            sum(g for g in stage_gaps if g >= PAUSE) / 60, 1
        ),  # asleep or stopped
        "shot_waiting_minutes": round(
            sum(g for s in shots for _, g in s["gaps"]) / 60, 1
        ),  # a shot waiting (restart queue, film review)
        "renders_after_first_pass": sum(s["renders_after_pass"] for s in shots),
        "reviews_after_handoff": sum(s["reviews_after_handoff"] for s in shots),
        "crashed_renders": sum(s["crashes"] for s in shots),
        "failed_renders": sum(s["render_fail"] for s in shots),
        "renders": sum(s["renders"] for s in shots),
        "repeated_review_rules": sum(
            1 for s in shots for r in s["rounds"] if r["repeat"]
        ),
        "judge_conflicts": sum(
            1 for s in shots for r in s["rounds"] if r.get("conflict")
        ),
    }
    return {
        "shots": shots,
        "waste": waste,
        "admin": admin,
        "accepted_with_issues": [
            {"shot_id": s["id"], "blockers": s["unresolved"]}
            for s in shots
            if s["accepted_with_issues"]
        ],
    }


def _overview_html(ov, t0):
    esc = html.escape

    def m(x):
        return f"{(x - t0) / 60:.0f}" if x and t0 else "—"

    rows = []
    for s in ov["shots"]:
        flags = []
        if s["accepted_with_issues"]:
            flags.append("<span class=bad>带问题保留</span>")
        if s["restarted"]:
            flags.append("简化重做")
        if s["gaps"]:
            flags.append(
                "<span class=bad>间隔 "
                + ", ".join(f"{_t(a)} {g / 60:.0f}分" for a, g in s["gaps"])
                + "</span>"
            )
        if s.get("paused"):
            flags.append(
                "<span class=mut>睡眠/停机 "
                + ", ".join(f"{_t(a)} {g / 60:.0f}分" for a, g in s["paused"])
                + "</span>"
            )
        seq = " ".join(
            f"<span class={'ok' if r['decision'] in ('pass',) else 'bad' if r['decision'] in ('fail', 'block') else 'mut'}"
            f" title='{esc(_t(r['at']) + ' ' + r['who'] + ' ' + r['decision'] + ' ' + ', '.join(r['rules']))}'>"
            f"{'审' if r['who'] == '审片' else '美'}{'✓' if r['decision'] == 'pass' else '✗' if r['decision'] in ('fail', 'block') else '→'}"
            f"{'↻' if r['repeat'] else ''}{'⚡' if r.get('conflict') else ''}</span>"
            for r in s["rounds"]
        )
        rows.append(
            f"<tr><td><b>{esc(s['id'])}</b> {'<span class=ok>✓</span>' if s['passed'] else '<span class=bad>✗</span>'}</td>"
            f"<td>{m(s['start'])}–{m(s['end'])}</td><td>{s['busy'] / 60:.0f}</td><td>{s['renders']} / {s['render_fail']} / {s['crashes']}</td>"
            f"<td>{s['reviews'][0]} / {s['reviews'][1]}</td><td>{s['aesthetic'][0]} / {s['aesthetic'][1]}</td><td>{s['ladder']}</td>"
            f"<td>{s['renders_after_pass']}</td><td>{seq}</td><td>{' · '.join(flags)}</td></tr>"
        )
    w = ov["waste"]
    waste = (
        f"全局空闲 <b>{w['idle_minutes']}</b> 分"
        + (
            f"（另有睡眠或停机 {w['paused_minutes']} 分，不计入）"
            if w.get("paused_minutes")
            else ""
        )
        + f" · 镜头间隔合计 {w['shot_waiting_minutes']} 分（等重派、等整片审查） · 首次审片通过后又渲染 <b>{w['renders_after_first_pass']}</b> 次 · 转交管理员后又审 <b>{w['reviews_after_handoff']}</b> 次 · "
        f"渲染崩溃 <b>{w['crashed_renders']}</b> 次 · 程序检查不过 {w['failed_renders']}/{w['renders']} · 审片意见与上一轮同类 {w['repeated_review_rules']} 次 · 两位美术审查员相反 {w['judge_conflicts']} 次"
    )
    admin = "".join(
        f"<div class=bad>⚑ 管理员代操作 {_t(d['at'])} · {esc(str(d.get('shot_id') or ''))} · {esc(str(d.get('decision')))} · {esc(str(d.get('reason') or '')[:120])}</div>"
        for d in ov["admin"]
    )
    awi = "".join(
        f"<details><summary class=bad>⚠ {esc(x['shot_id'])} 带问题保留（{len(x['blockers'])} 条未解决）</summary><pre>{esc(_clip(x['blockers'], 3000))}</pre></details>"
        for x in ov["accepted_with_issues"]
    )
    return (
        f"<details class=stage open><summary>总览 <span class=mut>时间为开始后的分钟；工作 = 有调用或渲染的时间</span></summary>"
        f"<p>{waste}</p>{admin}{awi}"
        "<table class=ov><tr><th>镜头</th><th>起止</th><th>工作</th><th>渲染/不过/崩溃</th><th>审片 ✓/✗</th><th>美术 拦/转交</th><th>梯子</th><th>通过后又渲染</th>"
        "<th>审查序列（审=审片 美=美术，↻同类意见重复，⚡两位相反）</th><th>标记</th></tr>"
        + "".join(rows)
        + "</table></details>"
    )


# ---------- rendering ----------


def _t(ts):
    return time.strftime("%H:%M:%S", time.localtime(ts)) if ts else "—"


def _badge(s, extra=""):
    dur = (s["stop"] - s["start"]) / 60 if s["start"] else 0
    cache = f"{s['cached'] / s['prompt']:.0%}" if s["prompt"] else "—"
    bits = [
        f"{s['calls']} 次调用",
        f"<b>${s['cost']:.3f}</b>",
        f"输入 {s['prompt'] / 1000:.0f}K",
        f"缓存 {cache}",
        f"{dur:.1f} 分钟",
    ]
    if s["hedged"]:
        bits.append(f"对冲 {s['hedged']}")
    if s["errors"]:
        bits.append(f"<span class=bad>失败 {s['errors']}</span>")
    return f"<span class=badge>{' · '.join(bits)}{extra}</span>"


def _rel(path, base):
    try:
        return html.escape(os.path.relpath(path, base))
    except ValueError:
        return html.escape(str(path))


DECISION_NAMES = {
    "checks": "程序检查",
    "reviews.shot_review": "正确性审片",
    "reviews.aesthetic_review": "美术关卡",
    "perceive.eyes": "看图助手",
    "stages.storyboard": "分镜审查",
    "reviews.film": "整片审查",
    "reviews.ladder": "升级梯子",
    "checks.relations": "关系倒退",
    "stages.tools.source": "写源码",
    "core.memory": "记忆压缩",
    "sound.compose": "配乐",
    "stages.parallel": "调度",
}


def _decision(r):
    esc = html.escape
    who = DECISION_NAMES.get(r.get("plugin"), r.get("plugin"))
    d = str(r.get("decision"))
    cls = (
        "ok"
        if d in ("pass", "look")
        else "bad"
        if d in ("fail", "block", "error")
        else "mut"
    )
    detail = {
        k: v
        for k, v in r.items()
        if k
        not in (
            "kind",
            "at",
            "plugin",
            "decision",
            "cost",
            "prompt",
            "cached",
            "output",
            "shot_id",
            "identity",
        )
    }
    brief = (
        r.get("reason")
        or (", ".join(r.get("kinds") or []) if r.get("kinds") else "")
        or (
            f"{r['blockers'] if isinstance(r['blockers'], int) else len(r['blockers'])} 个阻断"
            if r.get("blockers")
            else ""
        )
    )
    extra = f" · 渲染 {r['render_seconds']:.0f}s" if r.get("render_seconds") else ""
    return (
        f"<details class='call decision'><summary>◆ 决定 · {esc(str(who))}：<span class={cls}>{esc(d)}</span> "
        f"<span class=mut>{_t(r['at'])} · {esc(str(brief)[:160])}{extra}</span></summary><pre>{esc(_clip(detail, 4000))}</pre></details>"
    )


def _call(r, base):
    if r["kind"] == "decision":
        return _decision(r)
    esc = html.escape
    cache = f"{r['cached'] / r['prompt']:.0%}" if r.get("prompt") else "—"
    dur = f"{r['end'] - r['at']:.0f}s" if r.get("end") else ""
    head = {
        "model": "作者",
        "review": r.get("label", "审片"),
        "eyes": "看图助手·诊断" if r.get("mode") == "diagnose" else "看图助手",
    }[r["kind"]]
    if r["kind"] == "model":
        tools = (
            ", ".join(
                f"{t['name']}{'' if t['ok'] is not False else ' ✗'}" for t in r["tools"]
            )
            or "（只回复文字）"
        )
        head += f" → {esc(tools)}"
    meta = (
        f"{_t(r['at'])} · {esc(str(r.get('model') or ''))} · {dur} · ${r['cost']:.4f} · 输入 {r['prompt']} (缓存 {cache}) · 输出 {r['output']}"
        + (" · 对冲" if (r.get("copies") or 1) > 1 else "")
        + (" · 旧运行未记录此调用" if r.get("legacy") else "")
    )
    body = []
    if r.get("error"):
        body.append(f"<div class=bad>{esc(str(r['error']))}</div>")
    if r.get("content"):
        body.append(f"<div class=lbl>回复</div><pre>{esc(r['content'])}</pre>")
    for t in r.get("tools") or []:
        body.append(
            f"<details><summary>{esc(t['name'] or '')} {'<span class=bad>失败</span>' if t['ok'] is False else ''}</summary>"
            f"<div class=lbl>参数</div><pre>{esc(t['args'])}</pre><div class=lbl>结果</div><pre>{esc(t['result'] or '（未记录结果）')}</pre></details>"
        )
    for img in r.get("images") or []:
        body.append(f"<img loading=lazy class=thumb src='{_rel(img, base)}'>")
    if r.get("last"):
        body.append(
            f"<div class=lbl>本次输入的最后一条消息</div><pre>{esc(r['last'])}</pre>"
        )
    links = [
        f"<a href='{_rel(r[k], base)}'>{n}</a>"
        for k, n in (("input", "完整输入"), ("response", "完整输出"))
        if r.get(k)
    ]
    if links:
        body.append(
            "<div class=lbl>"
            + " · ".join(links)
            + (f" · 对话 {r['messages']} 条消息" if r.get("messages") else "")
            + "</div>"
        )
    cls = "bad" if r.get("error") else ""
    return f"<details class='call {r['kind']}'><summary class={cls}>{head} <span class=mut>{meta}</span></summary>{''.join(body)}</details>"


def _version(i, v, base):
    esc = html.escape
    r = v["render"]
    rows = v["rows"]
    s = stats(rows)
    if r is None:
        title = "最后一版之后"
        inner = ""
    else:
        status = (
            "<span class=ok>技术检查通过</span>"
            if r["pass"]
            else "<span class=bad>技术检查未通过</span>"
        )
        verdict = v.get("verdict")
        if verdict:
            aest = verdict.get("aesthetic") or {}
            status += " · " + (
                "<span class=ok>审片通过</span>"
                if verdict.get("pass")
                else "<span class=bad>审片不通过</span>"
            )
            if aest:
                status += f" · 美术 {esc(str(aest.get('compare')))}"
        kinds = ", ".join(
            f"{k}×{g.get('texts') or g['count']}" for k, g in r["issues"].items()
        )
        title = (
            f"第 {i} 版 <span class=mut>{esc(r['identity'][:12])} · {_t(r['at'])}</span> · {status}"
            + (f" · <span class=mut>{esc(kinds)}</span>" if kinds else "")
        )
        parts = []
        if r.get("contact") and os.path.exists(r["contact"]):
            parts.append(
                f"<img loading=lazy class=frame src='{_rel(r['contact'], base)}'>"
            )
        for k, g in r["issues"].items():
            ex = g["example"]
            parts.append(
                f"<details><summary>检查 {esc(k)} · {g.get('texts') or g['count']} 处（{g['count']} 次）</summary><pre>{esc(_clip(ex.get('evidence') or ex, 1500))}</pre></details>"
            )
        for e in r["errors"]:
            parts.append(f"<div class=bad>{esc(str(e)[:600])}</div>")
        if verdict:
            blockers = verdict.get("blockers") or []
            parts.append(
                f"<details><summary>审片结论（{len(blockers)} 个阻断）</summary><pre>{esc(_clip({k: verdict.get(k) for k in ('pass', 'blockers', 'minor', 'viewer_takeaway', 'aesthetic', 'unresolved_blockers') if verdict.get(k)}, 2500))}</pre></details>"
            )
        if os.path.exists(r["source"]):
            parts.append(
                f"<div class=lbl><a href='{_rel(r['source'], base)}'>本版源码</a></div>"
            )
        inner = "".join(parts)
    calls = "".join(_call(x, base) for x in rows)
    spans = _busy(rows)
    work = sum(b - a for a, b in spans) / 60
    idle = sum(g for _, g in _gaps(spans)) / 60
    extra = f" · 工作 {work:.1f} 分" + (
        f" · <span class=bad>空等 {idle:.0f} 分</span>" if idle >= 1 else ""
    )
    return f"<details class=version><summary>{title} {_badge(s, extra)}</summary>{inner}{calls}</details>"


def _norm_error(text):
    """Group repeats of one error: drop paths, numbers and keys that differ between otherwise identical failures."""
    text = re.sub(r"/[^\s'\"]+", "<path>", str(text or ""))
    text = re.sub(r"[0-9a-f]{12,}", "<key>", text)
    return re.sub(r"\d+(\.\d+)?", "N", text)[:220]


def stop_report(run):
    """What a reader opening a failed run needs first: the end status, the errors that repeated, the agent's last words."""
    run = Path(run)
    rows = []
    for stage, prefix in (("编剧", "editorial"), ("画面", "visual")):
        folder = run / prefix
        if not folder.exists():
            continue
        state = _load(folder / f"{prefix}-session.json", {}) or {}
        events = _events(folder, prefix)
        errors = [e for e in events if e.get("kind") == "tool_error"]
        groups = collections.OrderedDict()
        for e in errors:
            key = (e.get("tool"), _norm_error(e.get("error")))
            g = groups.setdefault(
                key,
                {
                    "tool": e.get("tool"),
                    "count": 0,
                    "first": e.get("at"),
                    "last": e.get("at"),
                    "example": e.get("error"),
                },
            )
            g["count"] += 1
            g["last"] = e.get("at")
            g["example"] = e.get("error")
        calls = sum(1 for e in events if e.get("kind") in ("tool_result", "tool_error"))
        last_words = ""
        for path in sorted(
            glob.glob(str(folder / f"{prefix}-response-*.json")), key=_ns
        )[-1:]:
            last_words = ((_load(path, {}) or {}).get("content") or "").strip()
        rows.append(
            {
                "stage": stage,
                "status": state.get("status"),
                "calls": calls,
                "errors": len(errors),
                "groups": sorted(groups.values(), key=lambda g: -g["count"]),
                "last_words": last_words,
                "failure": state.get("provider_failure") or state.get("stop_reason"),
            }
        )
    return rows


DONE = {
    "research_ready",  # 按段推进：研究段自己就是一个完成的产物
    "contract_ready",
    "board_ready",
    "canvas_ready",
    "story_ready_for_visual_development",
    "style_ready_for_full_production",
    "film_ready_for_human_review",
}


def _stop_html(rows):
    esc = html.escape
    worth = [
        r
        for r in rows
        if r["status"] not in DONE or any(g["count"] >= 3 for g in r["groups"])
    ]
    if not worth:
        return ""
    parts = []
    for r in worth:
        state = "ok" if r["status"] in DONE else "bad"
        head = (
            f"<b>{esc(r['stage'])}</b>：<span class={state}>{esc(str(r['status']))}</span>"
            f" <span class=mut>· 工具调用 {r['calls']} 次，失败 {r['errors']} 次</span>"
        )
        items = "".join(
            f"<li><b>{esc(str(g['tool']))}</b> 失败 <b class={'bad' if g['count'] >= 3 else ''}>{g['count']}</b> 次"
            f" <span class=mut>{_t(g['first'])}–{_t(g['last'])}</span><pre>{esc(str(g['example'])[:700])}</pre></li>"
            for g in r["groups"][:6]
        )
        failure = (
            f"<div class=lbl>停止原因</div><pre>{esc(json.dumps(r['failure'], ensure_ascii=False)[:600])}</pre>"
            if r["failure"]
            else ""
        )
        words = (
            f"<div class=lbl>agent 最后说的话</div><pre>{esc(r['last_words'][:900])}</pre>"
            if r["last_words"]
            else ""
        )
        parts.append(
            f"<div>{head}{('<div class=lbl>反复出现的工具错误（同一错误归为一组）</div><ul>' + items + '</ul>') if items else ''}{failure}{words}</div>"
        )
    return f"<section class=stop><h2>为什么停下 / 哪里反复出错</h2>{''.join(parts)}</section>"


def render(tree):
    esc = html.escape
    run = tree["run"]
    base = run
    ed, vi = tree["editorial"], tree["visual"]
    all_rows = ed["rows"] + vi["rows"] + [r for s in vi["shots"] for r in s["rows"]]
    total = stats(all_rows)
    by_model = collections.defaultdict(lambda: [0, 0.0])
    by_role = collections.defaultdict(lambda: [0, 0.0])
    for r in all_rows:
        if r.get("kind") in ("model", "review", "eyes"):
            by_model[r.get("model") or "未记录"][0] += 1
            by_model[r.get("model") or "未记录"][1] += r["cost"]
            role = {
                "model": "作者（编剧）"
                if r.get("role") == "editorial"
                else "作者（画镜头）"
                if r.get("shot")
                else "作者（协调）",
                "review": "审片",
                "eyes": "看图助手",
            }[r["kind"]]
            by_role[role][0] += 1
            by_role[role][1] += r["cost"]
    split = " · ".join(
        f"{esc(k)} {n} 次 ${c:.2f}"
        for k, (n, c) in sorted(by_role.items(), key=lambda kv: -kv[1][1])
    )
    split_m = " · ".join(
        f"{esc(k)} {n} 次 ${c:.2f}"
        for k, (n, c) in sorted(by_model.items(), key=lambda kv: -kv[1][1])
    )

    def stage(title, segs, extra=""):
        body = "".join(
            f"<details class=seg><summary>{esc(PHASE_NAMES.get(p, p))} {_badge(stats(rows))}</summary>{''.join(_call(r, base) for r in rows)}</details>"
            for p, rows in segs
        )
        return body + extra

    es = ed["state"]
    ed_head = f"编剧 <span class=mut>{esc(str(es.get('status')))} · 事实 {len(es.get('facts') or {})} 条 · 剧本审查 {len(es.get('review_ledger') or [])} 轮</span>"
    shots_html = []
    for s in vi["shots"]:
        rv = (vi["state"].get("shot_reviews") or {}).get(s["id"]) or {}
        flag = (
            "<span class=bad>带问题保留</span>"
            if rv.get("accepted_with_issues")
            else "<span class=ok>通过</span>"
            if s["passed"]
            else f"<span class=bad>卡住（{esc(str((s['stuck'] or {}).get('reason')))}）</span>"
            if s["stuck"]
            else "<span class=mut>未通过</span>"
        )
        versions = "".join(_version(i, v, base) for i, v in enumerate(s["versions"], 1))
        shots_html.append(
            f"<details class=shot><summary>镜头 {esc(s['id'])} · {flag} · 渲染 {s['renders']} 版"
            + (f" · 美术拦 {s['aesthetic_rounds']} 次" if s["aesthetic_rounds"] else "")
            + f" {_badge(stats(s['rows']))}</summary>{versions}</details>"
        )
    vs = vi["state"]
    vi_rows = vi["rows"] + [r for s in vi["shots"] for r in s["rows"]]
    vi_head = f"画面 <span class=mut>{esc(str(vs.get('status')))} · 阶段 {esc(str(vs.get('phase')))} · 作者 {esc(str(vs.get('agent_model')))} · 看图 {esc(str(vs.get('shot_eyes_model')))}</span>"
    sup = "".join(
        f"<div class=mut>{_t(x['at'])} {esc(x['text'])}</div>"
        for x in tree["supervisor"]
    )
    res = tree["result"]
    return f"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>trace · {esc(run.name)}</title>
<style>:root{{--bg:#f7f4ec;--ink:#1f2f42;--mut:#6a7a8a;--ok:#2b8c83;--bad:#c4513e;--line:#e2dccd;--card:#fffdf8}}
@media (prefers-color-scheme:dark){{:root{{--bg:#141a21;--ink:#e6e1d6;--mut:#94a2b0;--line:#2b343e;--card:#1b232c}}}}
body{{background:var(--bg);color:var(--ink);font:14px/1.55 -apple-system,"PingFang SC",sans-serif;margin:0;padding:18px 22px}}
h1{{font-size:19px;margin:0 0 4px;font-weight:600}}.mut{{color:var(--mut)}}.ok{{color:var(--ok)}}.bad{{color:var(--bad)}}
details{{border-left:2px solid var(--line);margin:4px 0 4px 6px;padding:2px 0 2px 10px}}summary{{cursor:pointer;padding:2px 0}}
details.stage{{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:6px 12px;margin:10px 0}}
details.stage>summary{{font-weight:600;font-size:15px}}details.shot>summary{{font-weight:600}}
.badge{{color:var(--mut);font-size:12px;margin-left:6px;font-variant-numeric:tabular-nums}}.badge b{{color:var(--ink)}}
pre{{white-space:pre-wrap;word-break:break-word;font-size:12px;background:color-mix(in srgb,var(--line) 45%,transparent);padding:6px 8px;border-radius:4px;max-height:420px;overflow:auto}}
.lbl{{font-size:12px;color:var(--mut);margin-top:4px}}img.frame{{max-width:960px;width:100%;border:1px solid var(--line);border-radius:4px;margin:4px 0}}
img.thumb{{max-width:300px;margin:3px;border:1px solid var(--line)}}table.ov{{border-collapse:collapse;font-size:12.5px;margin:6px 0}}
table.ov td,table.ov th{{border-bottom:1px solid var(--line);padding:3px 8px;text-align:left;vertical-align:top;font-variant-numeric:tabular-nums}}details.call>summary{{font-size:13px}}a{{color:var(--ok)}}
section.stop{{background:var(--card);border:1.5px solid var(--bad);border-radius:8px;padding:8px 14px;margin:10px 0}}section.stop h2{{font-size:15px;margin:4px 0 6px;color:var(--bad)}}section.stop ul{{margin:4px 0;padding-left:20px}}</style>
<h1>{esc(str(res.get("topic") or run.name))}</h1>
<div class=mut>{esc(run.name)} · 结果 {esc(str(res.get("status") or vs.get("status")))} · 生成于 {time.strftime("%m-%d %H:%M:%S")}（运行中每 2 分钟刷新，刷新页面查看最新）</div>
<p>{_badge(total)}<br><span class=mut>按角色：{split}<br>按模型：{split_m}</span></p>
{_stop_html(stop_report(run))}
{_overview_html(overview(tree), total["start"])}
<details class=stage><summary>{ed_head} {_badge(stats(ed["rows"]))}</summary>{stage("编剧", ed["segments"])}</details>
<details class=stage><summary>{vi_head} {_badge(stats(vi_rows))}</summary>
<details class=seg><summary>协调、分镜与整片审查 {_badge(stats(vi["rows"]))}</summary>{stage("协调", vi["coordinator"])}</details>
{"".join(shots_html)}</details>
<details class=stage><summary>守护进程 <span class=mut>{len(tree["supervisor"])} 条</span></summary>{sup}</details>"""


def summary_json(tree):
    vi = tree["visual"]
    all_rows = (
        tree["editorial"]["rows"]
        + vi["rows"]
        + [r for s in vi["shots"] for r in s["rows"]]
    )

    def clean(s):
        return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in s.items()}

    return {
        "run": tree["run"].name,
        "total": clean(stats(all_rows)),
        "editorial": clean(stats(tree["editorial"]["rows"])),
        "visual_coordinator": clean(stats(vi["rows"])),
        "shots": {
            s["id"]: {
                **clean(stats(s["rows"])),
                "renders": s["renders"],
                "passed": s["passed"],
            }
            for s in vi["shots"]
        },
        "waste": overview(tree)["waste"],
    }


def build(run, out=None):
    run = Path(run).resolve()
    tree = build_tree(run)
    out = Path(out or run)
    (out / "trace.html").write_text(render(tree))
    data = summary_json(tree)
    (out / "trace.json").write_text(json.dumps(data, ensure_ascii=False, indent=1))
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    data = build(args.run, args.out)
    print(
        json.dumps(
            {"file": str((args.out or args.run) / "trace.html"), **data["total"]},
            ensure_ascii=False,
        )
    )
