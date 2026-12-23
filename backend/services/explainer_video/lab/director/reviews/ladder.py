"""The escalation ladder: the same kind of problem, failing again and again, gets a different kind of help.

Why (11-04, vla): s1/s2/s3 each failed the same programmatic check 10+ versions in a row (s1: 15 versions with
only text_masks_graphics) — the author nudged coordinates each time and nobody else looked. README rule 5:
  level 1  local fix by the author (the normal loop);
  level 2  diagnosis: after DIAGNOSE consecutive failing versions with the same problem kind, a vision helper
           looks at the frames *with the evidence pack* (source + scene record) and names lines and pixels,
           even when the problem is not a composition one; two models look (flash + luna) and agreement is marked;
  level 3  restructure: after RESTRUCTURE versions, the author is told to stop nudging, to compare with the best
           version so far and to change the layout or drop elements;
  level 3+ also: a version whose only findings are SOFT_KINDS goes to the two image reviewers, who decide;
  level 4  human: core.repair.STOP stops the shot after the restructure attempt.
Each level change is a decision row (plugins.record_decision, plugin 'reviews.ladder').

Problem kinds are the check kinds (text_masks_graphics, stage_sparse, …) and review rules (review:science,
review:aesthetic:contact_wrong, …): subject-free.
"""

from __future__ import annotations

from ..plugins import record_decision

from ..core.repair import DIAGNOSE, RESTRUCTURE, level
from ..checks.findings import REVIEW_REQUIRED, canonical

# Composition and label-placement findings are proxies for "looks wrong". At level 3 (RESTRUCTURE versions in a
# row) a version whose only remaining findings are of these kinds goes to the image reviewers with the findings
# attached, and they decide (smoke 11-05: shot-formula failed 42 versions on diagonals that cross the matrix entries
# they highlight, plus "right side empty"). Hard kinds (collisions, out of bounds, overflow, captions, title band,
# key frame in transition, unknown math, too small text) still block.
SOFT_KINDS = REVIEW_REQUIRED


def waive_level():
    """From which ladder level soft findings go to the reviewers. 2 since 11-05 (smoke v5: 93 of 114 renders failed on
    soft text placement, s1 18 versions on one label's backing box over a faint grid line); the reviewers now score
    readability and composition, so these findings count there instead of blocking more versions.
    EXPLAINER_SOFT_WAIVE_LEVEL=3 restores the old behaviour."""
    import os

    # 1 since 11-07 (admin: cut the render/fix loop; v7 bench: 30 of 71 and 39 of 129 failed renders had only soft findings).
    return int(os.getenv("EXPLAINER_SOFT_WAIVE_LEVEL", "1"))


def waived_before(session, p):
    """The same version was handed to the reviewers before: a re-render of it (a restored best version, an export check)
    gets the same waiver, whatever the ladder level is now (bench harness v6 11-06: s16's restored best version failed
    its re-render on the text_over_graphics that had been waived, and the film could not be exported).
    Older runs only have the decision log, so that is read too."""
    if p.get("technical_pass") or not p.get("identity"):
        return None
    known = (session.state.get("waived_identities") or {}).get(p["identity"])
    if known is None:
        import json

        log = session.folder / "decisions.jsonl"
        if log.exists():
            for line in log.read_text().splitlines():
                if p["identity"] in line and "waive_to_reviewers" in line:
                    row = json.loads(line)
                    if (
                        row.get("identity") == p["identity"]
                        and row.get("decision") == "waive_to_reviewers"
                    ):
                        known = row.get("kinds") or []
    if not known:
        return None
    w = p.get("worker") or {}
    if (
        not w.get("deterministic", True)
        or w.get("errors")
        or p.get("overflow")
        or p.get("caption_issues")
        or p.get("unsupported_numbers")
        or not (p.get("motion") or {}).get("pass", True)
    ):
        return None
    issues = p.get("layout_issues") or []
    return (
        issues
        if issues and {i.get("kind", "layout") for i in issues} <= set(known)
        else None
    )


def waivable(session, sid, p):
    """The findings to hand to the reviewers, or None when the version must still be fixed by the author."""
    if (
        p.get("technical_pass")
        or (session.state.get("ladder") or {}).get(sid, {}).get("level", 1)
        < waive_level()
    ):
        return None
    w = p.get("worker") or {}
    if (
        not w.get("deterministic", True)
        or w.get("errors")
        or p.get("overflow")
        or p.get("caption_issues")
        or p.get("unsupported_numbers")
        or not (p.get("motion") or {}).get("pass", True)
    ):
        return None
    issues = p.get("layout_issues") or []
    kinds = {canonical(i.get("kind", "layout")) for i in issues}
    if not issues or not kinds <= SOFT_KINDS:
        return None
    return issues


REVIEW_DIAGNOSE = 2  # the same review rule failing in consecutive fresh reviews


def _row(state, sid):
    return state.setdefault("ladder", {}).setdefault(
        sid, {"streak": {}, "identities": [], "level": 1, "review_streak": {}}
    )


def level_for(row):
    worst = max([0, *row["streak"].values()])
    review = max([0, *row["review_streak"].values()])
    return level(max(worst, review, row.get("failed_versions", 0)))


def observe_checks(session, sid, identity, kinds):
    """After a render: count consecutive failing versions per problem kind. Returns the ladder row (with 'changed')."""
    row = _row(session.state, sid)
    if identity in row["identities"]:
        return {**row, "changed": False}
    row["identities"] = (row["identities"] + [identity])[-12:]
    kinds = set(kinds or ())
    row["failed_versions"] = row.get("failed_versions", 0) + 1 if kinds else 0
    row["streak"] = {k: row["streak"].get(k, 0) + 1 for k in kinds}
    failures = (session.state.get("technical_failures") or {}).get(sid) or {}
    if (
        kinds
        and failures.get("cause_streaks")
        and failures["identities"][-1] == identity
    ):
        row["streak"] = dict(failures["cause_streaks"])
        row["failed_versions"] = failures["count"]
    return _settle(session, sid, identity, row, "checks")


def observe_review(session, sid, identity, rules):
    """After a fresh review: count consecutive reviews that failed on the same rule (review:<rule>)."""
    row = _row(session.state, sid)
    rules = {f"review:{r}" for r in rules or ()}
    row["review_streak"] = {k: row["review_streak"].get(k, 0) + 1 for k in rules}
    return _settle(session, sid, identity, row, "review")


def _settle(session, sid, identity, row, source):
    before = row.get("level", 1)
    row["level"] = level_for(row)
    changed = row["level"] != before
    if changed:
        kinds = {**row["streak"], **row["review_streak"]}
        top = sorted(kinds.items(), key=lambda kv: -kv[1])[:3]
        folder = getattr(session, "folder", None)
        if folder is not None:
            record_decision(
                folder,
                "reviews.ladder",
                shot_id=sid,
                identity=identity,
                decision=f"level_{row['level']}",
                reason=f"{source}: " + ", ".join(f"{k}×{n}" for k, n in top),
                previous_level=before,
            )
        session.log(
            "ladder", shot_id=sid, level=row["level"], previous=before, streak=dict(top)
        )
    return {**row, "changed": changed}


def stuck_kinds(row, minimum=DIAGNOSE):
    return sorted(
        [
            k
            for k, n in {
                **row.get("streak", {}),
                **row.get("review_streak", {}),
            }.items()
            if n >= (REVIEW_DIAGNOSE if k.startswith("review:") else minimum)
        ]
    )


def restructure_message(sid, row, best):
    kinds = ", ".join(stuck_kinds(row, RESTRUCTURE)) or "the same problem"
    text = (
        f"Escalation level 3 for {sid}: {kinds} failed on {max(row['streak'].values())} versions in a row. Nudging coordinates is not working. "
        "Stop and restructure: remove or merge elements so fewer things compete for the same space, give the problem element its own clear region, "
        "and derive positions of things that belong together from the points the other component returns (anchor principle in component_api)."
    )
    if best:
        text += (
            f" The best version so far is version {best['n']} (identity {best['identity'][:12]}"
            + (
                ", it passed the programmatic checks"
                if best.get("technical_pass")
                else f", its remaining issues: {', '.join(best.get('kinds') or []) or 'none'}"
            )
            + "); compare with it before changing more."
        )
    return text
