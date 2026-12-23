"""Limits and helpers shared by the drawing tools (moved from stages/visual.py, unchanged)."""

from __future__ import annotations

# One shared finite cycle. No independent automatic refresh in preview.py.
from ...checks.findings import COMPOSITION_PROXIES, REVIEW_REQUIRED, canonical

# 11-15: a shot that reaches this many versions in one session is churning, not iterating (pnp2 s5 hit 149 while a
# dead review budget kept answering "budget used up"; soap2 s2 hit 56 chasing one colour). Stop and hand off.
MAX_VERSIONS_PER_SHOT = 40
# 同一镜头连续 4 个不同版本仍未通过程序检查时转人工，不能让 agent 无限磨同一镜头。
MAX_TECHNICAL_FAILURES = 4
# 11-17：到 15 版还没过，就不是"再改一版"的问题了（s6 为了"取走令牌"改了 143 版）。
# 到这一版转人工：把最近一版、审片意见和具体改法一起交给管理员，不再让 agent 无限磨。
HANDOFF_VERSIONS = 15
ISSUE_GROUPS = 20
MAX_CAPTION_CORRECTIONS = 2
MAX_FILM_REVIEWS = 3


def observed(states):
    """Per sampled frame: time, declared key frame, visible text and the returned state (no label geometry)."""
    rows = []
    for st in states or []:
        rows.append(
            {
                "seconds": st.get("seconds"),
                "key_frame": st.get("key_frame"),
                "text": [
                    lx.get("text")
                    for lx in st.get("labels") or []
                    if lx.get("alpha", 1) >= 0.15 and lx.get("role") != "caption"
                ][:14],
                "caption": next(
                    (
                        lx.get("text")
                        for lx in st.get("labels") or []
                        if lx.get("role") == "caption" and lx.get("alpha", 1) >= 0.15
                    ),
                    None,
                ),
                "state": st.get("state"),
            }
        )
    return rows


def review_summary(review):
    """What the agent needs from a stored verdict: pass, blockers and minor notes, not the full perception text."""
    if not isinstance(review, dict):
        return review
    return {
        "pass": review.get("pass"),
        "identity": (review.get("identity") or "")[:16],
        "blockers": [
            {"rule": b.get("rule"), "evidence": str(b.get("evidence", ""))[:240]}
            for b in review.get("blockers", [])
        ],
        "minor": [str(m.get("evidence", ""))[:160] for m in review.get("minor", [])][
            :4
        ],
    }


def repair_priority(issue):
    """Concrete blockers precede findings that need visual judgement."""
    kind = canonical(issue.get("kind", "layout"))
    if issue.get("severity") == "blocker" or kind not in REVIEW_REQUIRED:
        return 0
    return 2 if kind in COMPOSITION_PROXIES else 1


def compact_issues(issues, limit=ISSUE_GROUPS):
    """Group findings by problem, text and known drawing site, retaining time spans.

    The worker reports every overlap at every sampled moment; a shot with many
    small labels can produce hundreds of rows. The agent needs the distinct
    problems, not every sample (full detail stays in worker-result.json).
    """
    groups = {}
    for row in issues:
        texts = row.get("texts") or row.get("elements") or [row.get("text")]
        key = (
            row.get("kind"),
            tuple(str(t) for t in texts),
            row.get("requirement_id"),
            row.get("problem_code"),
            row.get("source_line"),
            row.get("object_id"),
        )
        seconds = [
            x
            for x in (
                row.get("seconds"),
                row.get("first_seconds"),
                row.get("last_seconds"),
            )
            if isinstance(x, (int, float))
        ]
        item = groups.get(key)
        if item is None:
            item = groups[key] = {
                **{
                    k: v
                    for k, v in row.items()
                    if k
                    not in ("seconds", "first_seconds", "last_seconds", "measurements")
                },
                "count": 0,
                "first_seconds": min(seconds) if seconds else None,
                "last_seconds": max(seconds) if seconds else None,
            }
        item["count"] += 1
        if seconds:
            item["first_seconds"] = (
                min([item["first_seconds"]] + seconds)
                if item["first_seconds"] is not None
                else min(seconds)
            )
            item["last_seconds"] = (
                max([item["last_seconds"]] + seconds)
                if item["last_seconds"] is not None
                else max(seconds)
            )
    rows = sorted(
        groups.values(), key=lambda row: (repair_priority(row), -row["count"])
    )
    if len(rows) > limit:
        rest = rows[limit:]
        by_kind = {}
        for r in rest:
            by_kind[r["kind"]] = by_kind.get(r["kind"], 0) + 1
        rows = rows[:limit] + [
            {
                "kind": "more",
                "groups": len(rest),
                "by_kind": by_kind,
                "evidence": f"{len(rest)} more distinct problems of the same kinds; many labels collide or overflow. Use fewer, larger labels (e.g. one text call per line, not one per character).",
            }
        ]
    return rows


def stuck_message(shot_id, row):
    return (
        f"{shot_id} failed the programmatic checks on {row['count']} different versions in a row "
        f"(last: {', '.join(row.get('last_kinds') or []) or 'unknown'}). Its render budget is used up. "
        "Stop working on this shot and report what keeps failing; the shot needs a different approach or a tooling fix."
    )


def record_review(state, shot_id, key, verdict, *, keep=8, source_version=None):
    """Per-shot ledger of fresh reviews, oldest first.

    The author's message window is short; without this, an issue fixed in one
    version can silently return two versions later. The ledger only repeats
    the reviewer's own evidence for the author; it is not given to reviewers.
    """
    ledger = state.setdefault("review_ledger", {}).setdefault(shot_id, [])
    # 'version' counts fresh reviews (the review budget); 'source_version' is the source version reviewed (core.versions).
    ledger.append(
        {
            "version": ledger[-1]["version"] + 1 if ledger else 1,
            "identity": key[:16],
            "source_version": source_version,
            "pass": bool(verdict.get("pass")),
            "issues": [row["evidence"][:220] for row in verdict.get("blockers", [])],
        }
    )
    del ledger[:-keep]


def _plain(text):
    """Same wording, different punctuation: compare on the characters that carry the meaning."""
    import re

    return re.sub(r"[\s，。；：、（）()\[\]「」'\",.!?—–-]", "", str(text or ""))


def regression_of(evidence, holds, window=12):
    """Did this blocker come back after being fixed? Returns the held row, or None.

    11-14 (T7): pnp2's s5 items were resolved, then broken again by a later edit; the publish gate counted them
    as new findings, the author never learned it had broken something, and the film went back to being blocked
    on the same two items. A blocker that shares a decent run of characters with a fixed one is a regression.
    """
    now = _plain(evidence)
    if len(now) < window:
        return None
    for row in holds or []:
        old = _plain(row.get("evidence"))
        if len(old) < window:
            continue
        for start in range(0, len(now) - window + 1):
            if now[start : start + window] in old:
                return row
    return None


def compact_attention(rows, limit=8):
    """一行一条未决意见：作者要知道改什么，不需要整份审查记录。

    11-14 pnp2：`admin_attention` 里每一行都带着历次 blockers 的全文，单镜就有 53k 字符，
    inspect_visual 一次就把上下文顶爆（实测 s1 单镜 61k 字符，整片 283k）。
    """
    out = []
    for row in rows or []:
        if not isinstance(row, dict):
            out.append({"evidence": str(row)[:160]})
            continue
        blockers = [b for b in (row.get("blockers") or []) if isinstance(b, dict)]
        first = blockers[0] if blockers else {}
        out.append(
            {
                "shot_id": row.get("shot_id"),
                "kind": row.get("kind"),
                "rule": row.get("rule") or first.get("rule"),
                "seconds": row.get("seconds") or first.get("seconds"),
                "evidence": str(
                    first.get("evidence")
                    or row.get("evidence")
                    or row.get("note")
                    or ""
                )[:200],
                "more_blockers": len(blockers) - 1 if len(blockers) > 1 else 0,
                "identity": (row.get("identity") or "")[:16],
            }
        )
    return out[:limit]


def handoff_shot(session, director, shot_id):
    """把这一镜连同"为什么改不动"交给管理员：最近一版、审片意见、具体改法。

    返回给调用方的报错文本要直接告诉 agent 停手——它的任务是把这条带给人，不是继续改。
    """
    import time

    review = (session.state.get("shot_reviews") or {}).get(shot_id) or {}
    blockers = review.get("blockers") or []
    versions = (session.state.get("versions") or {}).get(shot_id) or []
    latest = versions[-1] if versions else {}
    suggestion = (review.get("aesthetic") or {}).get("fixes") or [
        str(b.get("evidence") or "") for b in blockers[:3]
    ]
    row = {
        "shot_id": shot_id,
        "version": latest.get("n"),
        "identity": latest.get("identity") or review.get("identity"),
        "at": time.time(),
        "blockers": [
            {"rule": b.get("rule"), "evidence": str(b.get("evidence") or "")[:300]}
            for b in blockers[:4]
        ],
        "suggestion": suggestion,
        "options": ["按审片意见手工改这一镜", "简化这一镜的要求", "明确接受这一版"],
    }
    session.state.setdefault("handoff", {})[shot_id] = row
    session.state["status"] = "needs_human_visual_judgement"
    session.persist()
    return row
