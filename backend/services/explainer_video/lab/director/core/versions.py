"""Per-shot version history: version numbers, how much each write changed, and the best version so far.

Why (11-04, vla s1): version 9 had fixed a spatial relation, but it never reached review because a text issue
remained; version 10 rewrote the whole shot after reading a review written about version 1, and the fix was
lost for 12 versions without anyone noticing. Three things were missing, all subject-free:
  - a review note must say which version it was about and how many versions came after it;
  - a write that replaces most of the source should be visible as such;
  - the best version so far should be known, so a regression can be compared with it (checks/relations.py).

State lives in the visual session state under 'versions' (persisted with it).
"""

from __future__ import annotations

import difflib
import time

REWRITE = 0.6  # share of changed lines from which a write counts as a rewrite


def _rows(state, sid):
    return state.setdefault("versions", {}).setdefault(sid, [])


def record_write(state, sid, identity, source, previous, via):
    """Number the new version (an identical identity keeps its number) and measure how much changed."""
    rows = _rows(state, sid)
    for row in rows:
        if row["identity"] == identity:
            return {**row, "repeat": True}
    old, new = (previous or "").splitlines(), (source or "").splitlines()
    ratio = (
        difflib.SequenceMatcher(None, old, new, autojunk=False).ratio() if old else 0.0
    )
    changed = round(1 - ratio, 2) if old else 1.0
    row = {
        "n": len(rows) + 1,
        "identity": identity,
        "at": time.time(),
        "via": via,
        "changed": changed,
        "rewrite": bool(old) and changed >= REWRITE,
        "lines": len(new),
    }
    rows.append(row)
    return row


def number(state, sid, identity):
    for row in _rows(state, sid):
        if row["identity"] == identity:
            return row["n"]
    return None


def current(state, sid):
    rows = _rows(state, sid)
    return rows[-1]["n"] if rows else 0


def note_preview(state, sid, identity, *, technical_pass, kinds, directory):
    for row in _rows(state, sid):
        if row["identity"] == identity:
            row.update(
                previewed=True,
                technical_pass=bool(technical_pass),
                kinds=sorted(kinds),
                directory=str(directory) if directory else None,
            )
            return row
    return None


def note_review(state, sid, identity, *, passed, blockers):
    for row in _rows(state, sid):
        if row["identity"] == identity:
            row.update(
                reviewed=True, review_pass=bool(passed), review_blockers=int(blockers)
            )
            return row
    return None


def _score(row):
    return (
        bool(row.get("review_pass")),
        bool(row.get("reviewed")) and -row.get("review_blockers", 99),
        bool(row.get("technical_pass")),
        -len(row.get("kinds") or []),
        row["n"],
    )


def best(state, sid, *, before=None):
    """The best previewed version (passed review > fewer review blockers > passed checks > fewer issue kinds > newer)."""
    rows = [
        r
        for r in _rows(state, sid)
        if r.get("previewed") and (before is None or r["n"] < before)
    ]
    return max(rows, key=_score) if rows else None


def review_note(state, sid, reviewed_identity):
    """How a stored review relates to the current version: 'about version n; k versions since; not re-checked'."""
    n, now = number(state, sid, reviewed_identity), current(state, sid)
    if n is None:
        return {
            "reviewed_version": None,
            "current_version": now,
            "note": "this review is about an earlier version that is no longer tracked",
        }
    since = now - n
    return {
        "reviewed_version": n,
        "current_version": now,
        "versions_since": since,
        "note": (
            "about the current version"
            if since == 0
            else f"about version {n}; the source changed {since} time(s) since and this review was not re-checked. "
            "Do not rewrite the shot to fix these from memory: check whether each issue is still visible in the current "
            "preview (scene record, helper notes) and change only what is still wrong."
        ),
    }
