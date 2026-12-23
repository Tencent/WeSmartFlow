"""Key-frame review package for human reviewers.

For every shot of the exported film: the sampled frames the renderer actually
drew (with captions), each frame's time within the shot and within the film,
the caption and labels on screen, the shot's review history, and any reviewer
feedback with its status. Paths are relative to the visual folder so the
backend can serve them without exposing the file system.
"""

from __future__ import annotations

import json
from ..reviews.policy import quality_state
import time
from pathlib import Path

from ....common import _save


def _intro_meta(folder):
    path = folder / "candidate" / "intro.json"
    if not path.exists():
        return None
    meta = json.loads(path.read_text())
    return {
        "duration": meta["duration"],
        "still": "candidate/" + meta["still"],
        "title": meta.get("title"),
        "genre": meta.get("genre"),
        "outro_duration": meta.get("outro_duration", 0),
        "outro_still": "candidate/" + meta["outro_still"]
        if meta.get("outro_still")
        else None,
    }


CONTENT_RULES = ("science", "must_see", "viewer", "teach")


def content_blocker(b):
    """A finding about what the film says or shows (a wrong label, a wrong number, a must-see not shown), not about layout."""
    rule = str(b.get("rule") or "").split(":")[0]
    return rule in CONTENT_RULES or bool(b.get("viewer"))


def art_not_met(session):
    """Shots whose picture problems were handed to the admin and never fixed, with their final quality score.

    11-09 (admin, looking at pigeon s2): the aesthetic gate blocks at most MAX_AESTHETIC_ROUNDS times, then records the
    findings and lets the shot through — and nothing downstream ever read that record, so a visibly broken layout
    shipped as "publishable". A film can be finished with those pictures, but it cannot claim to be publishable."""
    from ..reviews import aesthetic_review

    rows = []
    quality = session.state.get("quality") or {}
    for sid in session.state.get("aesthetic_attention") or {}:
        findings = session.state["aesthetic_attention"][sid]
        severe = [
            b
            for b in findings
            if isinstance(b, dict) and b.get("check") in aesthetic_review.SEVERE
        ]
        best = None
        bound = (session.state.get("aesthetic_handoff_identities") or {}).get(sid)
        for row in quality.values():
            if bound and row is not quality.get(bound):
                continue
            if row.get("shot_id") == sid and row.get("mean") is not None:
                if best is None or (row.get("version") or 0) >= (
                    best.get("version") or 0
                ):
                    best = row
        mean = best.get("mean") if best else None
        if not severe and mean is not None and not aesthetic_review.quality_fails(best):
            continue  # the last scored version did clear the floor; nothing to report
        rows.append(
            {
                "shot_id": sid,
                "rule": "aesthetic",
                "score": None if mean is None else round(mean, 2),
                # 11-14: a score a hair under the floor is judge noise, not a broken picture — record it for the
                # admin, do not keep the film unpublishable on it (soap2 s3 sat at 3.43 against a 3.5 floor).
                "within_noise": not severe
                and bool(best)
                and not aesthetic_review.clearly_low(best),
                "findings": severe,
                "evidence": (
                    "严重画面缺陷："
                    + "；".join(
                        str(b.get("evidence") or b.get("check")) for b in severe
                    )
                    if severe
                    else f"美术未达标（{mean:.2f}/5，及格线 {aesthetic_review.QUALITY_FLOOR:g}）"
                    if mean is not None
                    else "美术问题已转交但这一镜没有可用的质量分"
                )
                + "：修图意见已记录，没有在成片前处理；要么按意见改，要么由管理员明确接受。",
            }
        )
    return rows


def _waiver_for(item, waivers):
    """这条阻塞项有没有被管理员显式接受过（同镜头、同规则、同版本）。"""
    rule = str(item.get("rule") or "")
    for row in waivers or []:
        wanted = str(row.get("rule") or "")
        if wanted != rule and wanted != rule.split(":")[0]:
            continue
        if row.get("shot_id") and row.get("shot_id") != item.get("shot_id"):
            continue
        if row.get("identity") and row.get("identity") != item.get("identity"):
            # 镜头改过了：旧的接受失效，不能拿它盖住新错误。
            continue
        return row
    return None


def _unresolved_split(review):
    """把"这一版审片自己提的"和"其他版本提过、这一版没提的"分开。

    `accept_with_issues` 存的是 `blockers + earlier_blockers(...)`：前者是这一版确实还有的，
    后者是别的版本暴露过、保留版没被审到的（"可能还在"）。发布判定只该让前者挡住发布，
    否则一个镜头会因为多轮的历史描述堆成 7 条、整片堆成 27 条（amgm 实测）。
    """
    if "blockers" not in review:
        # 老结构（或手工构造）没有这一层：整份 unresolved 都算"这一版自己的"，
        # 宁可多挡一次，也不把没复核过的内容放过去。
        return list(review.get("unresolved_blockers") or []), []
    now = {
        (b.get("rule"), str(b.get("evidence") or "")[:60])
        for b in review.get("blockers") or []
    }
    keep, maybe = list(review.get("blockers") or []), []
    for b in review.get("unresolved_blockers") or []:
        key = (b.get("rule"), str(b.get("evidence") or "")[:60])
        if key in now:
            if b not in keep:
                keep.append(b)
        else:
            maybe.append(b)
    return keep, maybe


def stale_shots(session):
    """Verify the current render before falling back to write times for legacy previews."""
    from ..render.canvas import identity

    director = session.director
    versions = session.state.get("versions") or {}
    out = []
    for sid, component in (director.state.get("components") or {}).items():
        rows = versions.get(sid) or []
        preview = (director.state.get("previews") or {}).get(sid) or {}
        folder = preview.get("directory")
        if not rows or not folder or not Path(folder).is_dir():
            continue
        source = component.get("source")
        if (
            source
            and preview.get("identity")
            and identity(director.shot(sid), source) == preview["identity"]
        ):
            continue
        rendered = Path(folder).stat().st_mtime
        written = rows[-1].get("at") or 0
        if written > rendered + 1.0:
            out.append(sid)
    return out


def publishability(shots, attention, art=(), waivers=(), holds=None, stale=()):
    """11-08 (admin): a shot kept with issues can carry a real error into the film (maths batch: hs-derivative s6 labels a
    valley 极大值). Such a film is ready for human review but not for publishing until the admin fixes or waives it.
    art: picture problems that were handed to the admin (art_not_met) — finished, but not publishable as-is.
    waivers: 管理员逐条显式接受（人看过、知道是什么、决定就这样发）。豁免绑定当次版本，镜头一改即失效。"""
    # 11-13: the art rows carry no identity of their own, so an admin waiver (bound to the kept version) never
    # matched and "接受这一条" did nothing. Bind them to the shot's current version, so the waiver holds until
    # the picture changes and lapses the moment it does.
    by_shot = {x["shot_id"]: x.get("identity") for x in shots}
    art_rows = [
        {**row, "identity": row.get("identity") or by_shot.get(row.get("shot_id"))}
        for row in art
    ]
    blocking = [row for row in art_rows if not row.get("within_noise")]
    for sid in stale or ():
        blocking.append(
            {
                "shot_id": sid,
                "rule": "stale",
                "identity": by_shot.get(sid),
                "evidence": "this shot was rewritten after its last preview, so the film on disk does not contain "
                "the current source: render_preview → review_preview, then export again",
            }
        )
    unverified = [
        {
            **row,
            "note": "aesthetic score sits inside the judge-noise margin of the floor; shown to the admin, not blocking",
        }
        for row in art_rows
        if row.get("within_noise")
    ]
    for x in shots:
        review = x.get("review") or {}
        state = quality_state(review, x.get("identity"))
        now, maybe = _unresolved_split(review)
        if review.get("accepted_with_issues") or review.get("blockers"):
            blocking += [
                {
                    "shot_id": x["shot_id"],
                    "rule": b.get("rule"),
                    "evidence": str(b.get("evidence"))[:300],
                    "identity": x.get("identity"),
                }
                for b in now
                if str(b.get("evidence") or "").strip()
            ]
            unverified += [
                {
                    "shot_id": x["shot_id"],
                    "rule": b.get("rule"),
                    "evidence": str(b.get("evidence"))[:300],
                    "identity": x.get("identity"),
                    "note": "raised on another reviewed version of this shot; the kept version's own review did not raise it",
                }
                for b in maybe
                if content_blocker(b)
            ]
        has_current = any(row.get("shot_id") == x["shot_id"] for row in blocking)
        if state["verdict"] == "unknown" or (
            state["verdict"] == "failed" and not has_current
        ):
            blocking.append(
                {
                    "shot_id": x["shot_id"],
                    "identity": x.get("identity"),
                    "rule": "review",
                    "evidence": state["reason"],
                }
            )
    for a in attention:
        if a.get("kind") == "film_review" and content_blocker(a):
            blocking.append(
                {
                    "shot_id": a.get("shot_id"),
                    "rule": a.get("rule"),
                    "evidence": str(a.get("evidence"))[:300],
                    "identity": a.get("identity"),
                }
            )
    unique = {}
    for row in blocking:
        unique.setdefault(
            (
                row.get("shot_id"),
                row.get("identity"),
                row.get("rule"),
                row.get("evidence"),
            ),
            row,
        )
    blocking = list(unique.values())
    # 11-14 (T7): mark the ones that were fixed before and came back, so "same two items again" reads as a
    # regression instead of a fresh finding (pnp2 s5 spent the night going in and out of this list).
    from .tools.common import regression_of

    for item in blocking:
        if regression_of(
            item.get("evidence"), (holds or {}).get(item.get("shot_id")) or []
        ):
            item["regression"] = True
    waived, open_items = [], []
    for item in blocking:
        row = _waiver_for(item, waivers)
        (waived if row else open_items).append(
            {
                **item,
                "waived_by": row.get("reviewer"),
                "waived_reason": row.get("reason"),
            }
            if row
            else item
        )
    content = [b for b in open_items if b.get("rule") != "aesthetic"]
    note = (
        "ready to publish after human review"
        if not open_items
        else (
            "NOT publishable: content errors are still open in the shots listed; fix them or waive them explicitly"
            if content
            else "NOT publishable: the picture problems in the shots listed were handed over and never fixed"
        )
    )
    if waived and not open_items:
        note = f"ready to publish: {len(waived)} open finding(s) explicitly accepted by the admin"
    return {
        "publishable": not open_items,
        "blocking": open_items,
        # 只在这几版的历史里出现过、保留版审片没提的：给管理员看，但不挡发布（"可能还在"≠"还在"）。
        "unverified": unverified,
        "waived": waived,
        "note": note,
    }


def within(folder, path):
    """把可能相对/绝对混杂的路径变成"相对 folder"的字符串。

    会话里早期存过相对 CWD 的路径，`relative_to` 会直接抛 ValueError；这里先归一。
    """
    value = Path(path)
    if not value.is_absolute():
        value = (Path.cwd() / value).resolve()
    try:
        return str(value.relative_to(folder))
    except ValueError:
        return str(value)


def build(session):
    director = session.director
    story = director.effective_story()
    folder = Path(session.folder)
    from .intro import offset as intro_offset

    shots = []
    offset = intro_offset(folder / "candidate")
    for shot in story["shots"]:
        sid = shot["id"]
        preview = director.state["previews"][sid]
        review = session.state["shot_reviews"].get(sid, {})
        directory = Path(preview["directory"])
        frames = []
        for i, state in enumerate(preview["worker"]["states"]):
            labels = state.get("labels") or []
            image = directory / f"frame-{i:02}.jpg"
            frames.append(
                {
                    "index": i,
                    "seconds": state["seconds"],
                    "film_seconds": round(offset + state["seconds"], 2),
                    "image": within(folder, image),
                    "key_frame": state.get("key_frame"),
                    "caption": [
                        lx["text"]
                        for lx in labels
                        if lx.get("role") == "caption" and lx.get("alpha", 1) >= 0.15
                    ],
                    "labels": [
                        lx["text"]
                        for lx in labels
                        if lx.get("role") != "caption" and lx.get("alpha", 1) >= 0.15
                    ],
                }
            )
        shots.append(
            {
                "shot_id": sid,
                "start": round(offset, 2),
                "duration": shot["duration"],
                "identity": preview["identity"],
                "must_see": shot.get("must_see"),
                "captions": shot.get("captions", []),
                "contact": within(folder, preview["contact"]),
                "frames": frames,
                "checks": {
                    key: preview.get(key)
                    for key in (
                        "raw_technical_pass",
                        "review_eligible",
                        "check_status",
                        "waived_issues",
                    )
                },
                "review": {
                    "pass": review.get("pass"),
                    "identity": review.get("identity"),
                    "quality": quality_state(review, preview["identity"]),
                    "accepted_action": review.get("accepted_action"),
                    "accepted_reason": review.get("accepted_reason"),
                    "unreviewed_candidate": bool(review.get("unreviewed_candidate")),
                    "aesthetic": review.get("aesthetic"),
                    "accepted_issues": review.get("accepted_issues") or [],
                    "reviewer_model": review.get("reviewer_model"),
                    # kept after the review budget ran out (stages/tools/review.py accept_with_issues): look at these first
                    "accepted_with_issues": bool(review.get("accepted_with_issues")),
                    "blockers": review.get("blockers") or [],
                    "unresolved_blockers": review.get("unresolved_blockers") or [],
                    "versions": [
                        {k: r[k] for k in ("version", "pass", "issues")}
                        for r in session.state.get("review_ledger", {}).get(sid, [])
                    ],
                    "minor": [m["evidence"] for m in review.get("minor", [])],
                },
                "caption_correction": (
                    director.state.get("caption_corrections") or {}
                ).get(sid),
                "feedback": [
                    {
                        k: f.get(k)
                        for k in (
                            "id",
                            "seconds",
                            "note",
                            "status",
                            "reviewer",
                            "resolution",
                        )
                    }
                    for f in session.state.get("admin_feedback", [])
                    if f["shot_id"] == sid
                ],
            }
        )
        offset += shot["duration"]
    from .intro import outro_seconds

    package = {
        "schema": 1,
        "title": story.get("title"),
        "duration": round(offset + outro_seconds(folder / "candidate"), 2),
        "built_at": time.time(),
        "film_version": session.state.get("film_versions", 0) + 1,
        "video": "candidate/film.mp4",
        "shots": shots,
        "intro": _intro_meta(folder),
        "admin_attention": session.state.get("admin_attention") or [],
        "accepted_with_issues": [
            {"shot_id": x["shot_id"], "blockers": x["review"]["unresolved_blockers"]}
            for x in shots
            if x["review"]["accepted_with_issues"]
        ],
        "film_review_rounds": len(session.state.get("film_review_ledger", [])),
        "selected_film_review_key": session.state.get("selected_film_review_key"),
    }
    # 整片审查每一轮都会复核上一轮的问题，只有这一轮仍在提的才算未解决；
    # 旧轮次留在 admin_attention 里的行按版本过期处理，不能再挡住发布（同"豁免绑定版本"的口径）。
    ledger = session.state.get("film_review_ledger") or []
    selected = session.state.get("selected_film_review_key")
    actual = next(
        (row for row in ledger if selected and row.get("key") == selected), None
    )
    latest = (actual or (ledger[-1] if ledger else {})).get("blockers") or []
    still_open = {(b.get("shot_id"), b.get("rule")) for b in latest}
    attention = [
        a
        for a in package["admin_attention"]
        if a.get("kind") != "film_review"
        or (a.get("shot_id"), a.get("rule")) in still_open
    ]
    package["admin_attention"] = attention
    # 11-17：转人工的镜头也要进审核包（最近一版 + 审片意见 + 具体改法），管理员据此改/简化/接受。
    package["handoff"] = list((session.state.get("handoff") or {}).values())
    package["publish"] = publishability(
        shots,
        attention,
        art_not_met(session),
        waivers=session.state.get("admin_waivers") or (),
        holds=session.state.get("shot_holds") or {},
        stale=stale_shots(session),
    )
    path = folder / "candidate" / "review-package.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    _save(path, package)
    return {"path": str(path), "package": package}
