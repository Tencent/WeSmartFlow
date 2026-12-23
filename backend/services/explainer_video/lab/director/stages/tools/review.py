"""review_preview: correctness review of the current preview, then the aesthetic gate; style review."""

from __future__ import annotations

import asyncio
import json
import os
import time
from copy import deepcopy
from functools import partial
from pathlib import Path

from ..... import VideoError
from .....common import parse_json
from .....common import _save, digest
from ...plugins import record_decision
from ...render.canvas import identity
from ...reviews.policy import POLICY_KEY, review_passed
from ...reviews import shot_review
from ..editorial import aesthetic
from .common import record_review
from .convergence import fallback_candidates, observe_findings
from ...core import versions
from ...reviews import ladder


def aesthetic_second():
    """Second aesthetic judge: off by default since the v4 audit (11-05). flash failed 77 of 82 real frames (vla 27/27,
    harness 27/29) while luna passed many of them, so it only added confirmation calls and blocks; its 27-frame
    calibration did not predict this. EXPLAINER_AESTHETIC_SECOND=1 turns it back on."""
    return os.getenv("EXPLAINER_AESTHETIC_SECOND", "0") == "1"


def second_deadline():
    """Seconds the second-family judge may take, queue time included (11-11, admin: 200 s). On the daily-course run of
    11-10 haiku answered in a median 300 s (p90 1409 s) while luna took 43 s, and every jury round waited for it."""
    try:
        return max(30.0, float(os.getenv("EXPLAINER_SECOND_JUDGE_DEADLINE", "200")))
    except ValueError:
        return 200.0


def note_contract_escalation(state, shot_id, accepted):
    """同一条 must_see 连续两轮被同一理由拦下：这是合同（节拍）问题，不是画面问题。

    11-11（管理员）：P&NP 的 s6 节拍同时要求「两个点 x₀、x₁」和「箭头 A→B 和 ¬B→¬A」，自相矛盾；
    工人按后半句画，审片员按前半句验收，重画十几版也过不去。这里把话说清，并把计数留在状态里。
    """
    if accepted.get("pass"):
        return None
    counters = state.setdefault("blocked_rule_counts", {})
    shot_counts = counters.setdefault(shot_id, {})
    rules = {
        str(b.get("rule")) for b in accepted.get("blockers") or [] if b.get("rule")
    }
    for rule in list(shot_counts):
        if rule not in rules:
            shot_counts[rule] = 0
    for rule in sorted(rules):
        shot_counts[rule] = shot_counts.get(rule, 0) + 1
    stuck = sorted(
        rule
        for rule, n in shot_counts.items()
        if n >= 2 and rule.startswith("must_see")
    )
    if not stuck:
        return None
    accepted["contract_note"] = (
        "这一条已经连续两轮用同一个理由被拦："
        + "、".join(stuck)
        + "。先怀疑合同本身：这一拍的 see 是否自相矛盾（例如同时要求两个点和四个点），"
        "或要求了画面上无法判定的东西。确认是合同问题时不要再调颜色和位置：把画面改成只满足这一条，"
        "并在最后的说明里写出需要回剧本改的那一句。"
    )
    return accepted["contract_note"]


def note_hold(state, shot_id, row):
    """记下这一镜已经改好的意见，下一轮要求审片员确认它们仍然成立。

    11-14（管理员：为什么修 B 会把 A 改坏没人拦）：`prior` 只带上一次的 blocker，已满足的条目根本不进下一轮，
    所以回归只能等审片员自己重新撞见。pnp2 s5 的第三流程框在 v3 修好、v6 又退回去，中间隔了三个版本。
    """
    rule = str(row.get("rule") or "")
    evidence = str(row.get("evidence") or "").strip()[:160]
    if not evidence:
        return
    holds = state.setdefault("shot_holds", {}).setdefault(shot_id, [])
    key = (rule, evidence[:60])
    if any((h.get("rule"), str(h.get("evidence") or "")[:60]) == key for h in holds):
        return
    holds.append({"rule": rule, "evidence": evidence, "at": time.time()})
    del holds[:-8]


def waived_kinds_of(preview):
    """程序放行给审片员的问题类型（要求作者/审片员逐条表态的那一份）。"""
    return {
        str(issue.get("kind"))
        for issue in (preview or {}).get("waived_issues") or []
        if issue.get("kind")
    }


def unsigned_waivers(verdict, preview):
    """通过结论里没有逐条表态的放行项。

    11-11 制造业那门：shot3 的预演后来才报出 text_over_graphics，而审片结论是按 identity 缓存的
    （同一份源码 → 同一个 identity），缓存里没有签字记录，这一镜就带着未表态的软问题过了。
    复用时必须把放行清单一起比。
    """
    if not verdict or not verdict.get("pass"):
        return set()
    signed = {
        str(issue.get("kind"))
        for issue in verdict.get("accepted_issues") or []
        if issue.get("kind")
    }
    return waived_kinds_of(preview) - signed


def demote_verbatim_carryovers(verdict, prior):
    """原句照抄、没有新证据的"仍未解决"，不算复核过。

    11-12 制造业那门：shot2 的 QC/QA 表早就移到右侧了，审片员连续三轮用同一句"在左侧 x=87–249"（旧版坐标）
    判 still_present，成片判定里的阻塞项因此从 7 条涨到 14 条——已修好的问题变成永远发不出去。
    这样的项降级为"待人工确认"（进 minor，带 unverified 标记），不再挡发布。
    """
    moved, kept = [], []
    for blocker in verdict.get("blockers") or []:
        if blocker.get("carried_over"):
            index = blocker.get("prior_index")
            old = ""
            if isinstance(index, int) and 0 <= index < len(prior):
                old = str(prior[index].get("evidence") or "").strip()
            if old and old == str(blocker.get("evidence") or "").strip():
                moved.append(
                    {
                        **blocker,
                        "unverified": True,
                        "note": "与上一轮是同一句话、没有给出当前帧的新证据：降级为待人工确认",
                    }
                )
                continue
        kept.append(blocker)
    if not moved:
        return verdict
    verdict["blockers"] = kept
    verdict["minor"] = list(verdict.get("minor") or []) + moved
    verdict["unverified_blockers"] = moved
    verdict["pass"] = not kept
    return verdict


PROVIDER_GIVE_UP = 3


def provider_exhausted(session):
    """After this many provider errors in one run, stop asking: retrying a down service only burns budget.

    11-16: the reviewer went down and the author kept calling review_preview until the loop-breaker killed the
    topic. The threshold and the message live here so they can be tested without a live model.
    """
    failure = session.state.get("provider_failure") or {}
    return int(failure.get("count") or 0) >= PROVIDER_GIVE_UP


def provider_message():
    return (
        "the visual reviewer is down for this run (3 provider errors); stop reviewing and resume later — "
        "do not change the picture and do not retry review_preview in this run"
    )


def truncated_message():
    return (
        "the reviewer ran out of output tokens (finish_reason=length): this shot's contract asks for more "
        "answers than one review fits. That is a contract-size problem, not a picture problem — the fix is "
        "fewer must_see items, not another render."
    )


def approved_alternatives(state, shot_id, current_identity, rejected):
    """Only actually approved versions can replace an approved current picture."""
    versions_by_id = {
        row["identity"]
        for row in (state.get("versions") or {}).get(shot_id) or []
        if row.get("directory")
    }
    history = state.get("shot_review_history") or {}
    return [
        (ident, score)
        for ident, score in (state.get("quality") or {}).items()
        if score.get("shot_id") == shot_id
        and ident != current_identity
        and ident in versions_by_id
        and review_passed(history.get(ident))
        and not rejected(ident)
    ]


def build(c):
    session, director, llm, calibrate_fn = c.session, c.director, c.llm, c.calibrate_fn
    from .....common import image_message

    async def critique(prompt, paths, *, aesthetic=False):
        if provider_exhausted(session):
            raise VideoError(provider_message())
        await calibrate_fn(llm, session.folder / "vision-cache", session.folder)
        response = await llm.async_think(
            image_message(
                prompt,
                paths,
                jpeg_quality=82 if aesthetic else None,
                reference_images=2 if aesthetic else 0,
            ),
            config={
                "max_tokens": 5000 if aesthetic else 9000,
                "temperature": 0.1,
                "reasoning_effort": "none",
            },
        )
        if response.finish_reason == "length":
            if aesthetic:
                raise VideoError(
                    "aesthetic reviewer output was truncated; review the same preview again"
                )
            raise VideoError(truncated_message())
        if response.is_error or response.finish_reason != "stop":
            # 11-15 average: the vision provider went down, the tool retried six times and the run was filed as
            # "stuck" — i.e. as if the shot were the problem. Say it is the provider, so nobody edits a picture
            # because an API hiccuped.
            previous = session.state.get("provider_failure") or {}
            session.state["provider_failure"] = {
                "at": time.time(),
                "what": "visual reviewer",
                "count": int(previous.get("count") or 0) + 1,
                "detail": str(getattr(response, "error", "") or response.finish_reason)[
                    :200
                ],
            }
            session.persist()
            raise VideoError(
                "visual reviewer unavailable (provider error, not a picture problem); no approval recorded — "
                "retry later instead of changing the shot"
            )
        return parse_json(response.content)

    second = getattr(c, "second_llm", None)

    art_critique = partial(critique, aesthetic=True)

    async def second_critique(prompt, paths, *, aesthetic=False):
        # The second judge (another model family) at key gates; None when not configured.
        try:
            response = await asyncio.wait_for(
                second.async_think(
                    image_message(
                        prompt,
                        paths,
                        jpeg_quality=82 if aesthetic else None,
                        reference_images=2 if aesthetic else 0,
                    ),
                    config={
                        "max_tokens": 6500,
                        "temperature": 0.1,
                        "reasoning_effort": "none",
                    },
                ),
                second_deadline(),
            )
        except asyncio.TimeoutError as exc:
            raise VideoError(
                f"second reviewer timed out after {second_deadline():g}s"
            ) from exc
        if response.is_error or response.finish_reason != "stop":
            raise VideoError("second reviewer unavailable")
        return parse_json(response.content)

    def provenance(verdict, p, previous, reused):
        # Returned to the agent only; stored verdicts are left unchanged.
        prior = previous.get("identity")
        # What the agent acts on; perception notes and observations stay in the stored verdict.
        slim = {
            k: v
            for k, v in verdict.items()
            if k not in ("perception", "observations", "physical_consistency")
        }
        if not (verdict.get("physical_consistency") or {}).get("consistent", True):
            slim["physical_consistency"] = verdict["physical_consistency"]
        if any(b.get("fix_in") == "captions" for b in verdict.get("blockers") or []):
            # v4 audit Q1: a caption/fact problem was "fixed" in the picture for 31 versions; route it to the subtitles.
            slim["captions_note"] = (
                "Some blockers are in the subtitles or the fact itself (fix_in: captions): changing the picture cannot fix them. "
                "Use correct_captions for this shot (it is checked against the verified facts), then render and review again."
            )
        aes = verdict.get("aesthetic") or {}
        from ...core.repair import instruction, level

        progress = (session.state.get("finding_progress") or {}).get(
            p.get("shot_id")
        ) or {}
        count = max(
            [0, *[item.get("count", 0) for item in progress.get("items") or []]]
        )
        if count and not verdict.get("pass"):
            slim["repair_stage"] = {
                1: "local",
                2: "diagnose",
                3: "restructure",
                4: "stop",
            }[level(count)]
            slim["repair_instruction"] = instruction(count)
        if aes.get("handed_to_admin"):
            slim["done_note"] = aes.get("note")
        return {
            **slim,
            "review_provenance": {
                "reviewed_identity": p["identity"][:16],
                "reused_existing_verdict": reused,
                "previous_review_identity": prior[:16]
                if prior and prior != p["identity"]
                else None,
                "note": (
                    "Reused: this exact version was already reviewed."
                    if reused
                    else "Fresh: produced now from the current frames of this version; recurring issues are current observations, not a cached result."
                ),
            },
        }

    def note_verdict(shot_id, layer, identity, passed, rules=()):
        """版本账本：哪一层（shot/style/film）、在哪个版本上、过了没有。

        回退的目标函数必须看全部三层——单镜过了不代表整片过。11-13 soap2 的闭环就是
        `restore_passed` 只看单镜，把镜头退回到"跨镜审美点名要改"的那一版，于是改→退→改。
        """
        session.note_version_verdict(shot_id, layer, identity, passed, rules)

    def higher_layer_rejected(identity):
        """这个版本有没有被更高层（跨镜审美 / 整片审查）否过。"""
        return session.version_rejected_by_higher_layer(identity)

    def accept(shot_id, p, verdict):
        # Same version binding DirectorSession checks (identity, policy, feedback);
        # the verdict itself follows shot_review's contract protocol.
        source = director.state["components"].get(shot_id, {}).get("source", "")
        if identity(director.shot(shot_id), source) != p["identity"]:
            raise VideoError("review requires current actual preview")
        accepted = {
            **verdict,
            "identity": p["identity"],
            "policy_key": POLICY_KEY,
            "feedback_key": director.feedback_key(shot_id),
            "pass": bool(review_passed(verdict) and p["technical_pass"]),
        }
        aes = accepted.get("aesthetic") or {}
        if not accepted["pass"] and (
            aes.get("handed_to_admin") or accepted.get("accepted_with_issues")
        ):
            blockers = list(
                accepted.get("blockers") or accepted.get("unresolved_blockers") or []
            )
            accepted.update(
                blockers=blockers, disposition="needs_human_visual_judgement"
            )
            session.state.setdefault("handoff", {})[shot_id] = {
                "shot_id": shot_id,
                "identity": p["identity"],
                "version": versions.number(session.state, shot_id, p["identity"]),
                "at": time.time(),
                "stop_reason": "aesthetic_review_exhausted"
                if aes.get("handed_to_admin")
                else "review_exhausted",
                "blockers": blockers,
                "suggestion": aes.get("fixes")
                or [str(b.get("evidence") or "") for b in blockers[:3]],
            }
            record_decision(
                session.folder,
                "reviews.shot_review",
                shot_id=shot_id,
                identity=p["identity"],
                decision="handoff_without_approval",
                blockers=blockers,
            )
        director.state["reviews"][shot_id] = accepted
        director.persist()
        note_verdict(
            shot_id,
            "shot",
            p["identity"],
            accepted["pass"],
            [b.get("rule") for b in accepted.get("blockers") or []],
        )
        return accepted

    async def restore_passed(shot_id, current):
        """Review budget used up: go back to the newest earlier version that passed review (its verdict is reused, no new
        review). Smoke 11-05: shot-sign passed four times and was edited again each time; the budget ran out on an
        unreviewed edit. Returns the review result, or None when no passing version can be restored."""
        import inspect

        history = session.state.get("shot_review_history") or {}
        skipped = []
        for row in reversed((session.state.get("versions") or {}).get(shot_id) or []):
            cached = history.get(row["identity"])
            if (
                row["identity"] == current["identity"]
                or not review_passed(cached)
                or not row.get("directory")
            ):
                continue
            if higher_layer_rejected(row["identity"]):
                # 单镜通过、但被跨镜审美或整片审查否过的版本，不是"更好的版本"。
                # 退回它会把更高层的意见抹掉，下一轮又原样触发（11-13 soap2 的闭环）。
                skipped.append(row["identity"][:16])
                continue
            try:
                old_source = (Path(row["directory"]) / "component.js").read_text()
            except OSError:
                continue
            if identity(director.shot(shot_id), old_source) != row["identity"]:
                continue  # the harness changed since: it would need a new review
            done = c.write(shot_id, old_source)
            if inspect.isawaitable(done):
                await done
            await c.preview(shot_id)
            p = session.current_preview(shot_id)
            if p["identity"] != row["identity"] or not p["technical_pass"]:
                continue
            accepted = accept(shot_id, p, cached)
            accepted["restored_from"] = row["identity"][:16]
            accepted["note"] = (
                "review budget is used up: restored version "
                + row["identity"][:16]
                + " (it passed review and was not rejected by cross-shot or film review)."
                + (
                    " Skipped versions rejected by a higher layer: "
                    + ", ".join(skipped)
                    if skipped
                    else ""
                )
                + " Continue from THIS source, not from the version you were editing."
            )
            session.state["shot_reviews"][shot_id] = accepted
            record_decision(
                session.folder,
                "reviews.shot_review",
                shot_id=shot_id,
                identity=p["identity"],
                decision="restore_passed_version",
                version=row.get("n"),
                discarded_from=versions.number(
                    session.state, shot_id, current["identity"]
                ),
            )
            session.persist()
            return {
                **provenance(accepted, p, {}, True),
                "restored_version": row.get("n"),
                "restored_from": row["identity"][:16],
                "skipped_rejected": skipped,
                "note": (
                    f"The review budget for {shot_id} is used up. Version {row.get('n')} had passed review "
                    "and was not rejected by cross-shot or film review, so it was restored and its verdict reused; "
                    "later edits were discarded. The shot is done: stop editing it."
                    + (
                        " Skipped versions that a higher layer had rejected: "
                        + ", ".join(skipped)
                        + "."
                        if skipped
                        else ""
                    )
                    + " Continue from THIS source, not from the version you were editing."
                ),
            }
        return None

    def earlier_blockers(shot_id, kept, listed):
        """Science / must_see / hard-failure blockers raised on other reviewed versions of the shot and not raised on the kept
        one (v4 audit Q2: the kept harness s1 v18 still showed 70× next to 3.5k/292k because its own review only
        mentioned the missing source). They may be fixed in the kept version or not: listed for the human reviewer."""
        history = session.state.get("shot_review_history") or {}
        seen = {b["evidence"][:60] for b in listed}
        out = []
        for row in (session.state.get("versions") or {}).get(shot_id) or []:
            if row["identity"] == kept:
                continue
            for b in (history.get(row["identity"]) or {}).get("blockers") or []:
                rule = str(b.get("rule") or "")
                if rule.split(":")[0] not in ("science", "must_see", "hard_failure"):
                    continue
                key = str(b.get("evidence"))[:60]
                if key in seen:
                    continue
                seen.add(key)
                out.append(
                    {
                        "rule": rule,
                        "evidence": str(b.get("evidence"))[:400],
                        "raised_on_version": row.get("n"),
                        "status": "raised on another version; not checked on the kept one",
                    }
                )
        return out[:6]

    def correctness_extension(shot_id, verdict):
        """The last fresh review failed on content (science / must_see): one more review for this shot (11-06, admin).
        Composition never earns it (it is scored, not blocked); other rules end at the normal cap as before."""
        if verdict.get("pass"):
            return
        rules = {
            str(b.get("rule") or "").split(":")[0]
            for b in verdict.get("blockers") or []
            if b.get("check") != "fixes"
        }
        if not rules & {"science", "must_see"}:
            return
        ext = session.state.setdefault("review_budget_extensions", {}).setdefault(
            shot_id, {"extra": 0, "grants": []}
        )
        if any(g.get("reviewer") == "correctness" for g in ext["grants"]):
            return
        used = (
            session.state.get("review_ledger", {}).get(shot_id) or [{"version": 0}]
        )[-1]["version"]
        if used < shot_review.MAX_FRESH_REVIEWS + ext["extra"]:
            return
        ext["extra"] += 1
        ext["grants"].append(
            {
                "extra": 1,
                "reviewer": "correctness",
                "reason": "budget used up with content blockers: "
                + ", ".join(sorted(rules & {"science", "must_see"})),
                "at": time.time(),
            }
        )
        record_decision(
            session.folder,
            "reviews.shot_review",
            shot_id=shot_id,
            identity=verdict.get("identity"),
            decision="correctness_extension",
            rules=sorted(rules & {"science", "must_see"}),
        )
        verdict["budget_note"] = (
            f"Your review budget for {shot_id} was used up, but the remaining blockers are about content "
            "(science or must_see), so you get ONE more review. Fix exactly those blockers, render, and review once more."
        )

    async def keep_least_bad(shot_id):
        """After a focused fix that did not pass: keep the reviewed version with the fewest blockers again (the fix's own
        versions compete), replacing the earlier accepted_with_issues note for this shot."""
        session.state["admin_attention"] = [
            a
            for a in session.state.get("admin_attention") or []
            if not (
                a.get("shot_id") == shot_id and a.get("kind") == "accepted_with_issues"
            )
        ]
        try:
            current = session.current_preview(shot_id)
        except VideoError:
            current = {"identity": ""}
        return await accept_with_issues(shot_id, current)

    async def accept_with_issues(shot_id, current):
        """No version ever passed and the budget is used up: finish the film with the reviewed version that had the fewest
        blockers, and list its blockers for the human reviewer (review package admin_attention). An unattended run then
        ends with a film to look at instead of a stalled shot (vla 11-05: 4 of 8 shots stalled for an hour).
        EXPLAINER_ACCEPT_WITH_ISSUES=0 keeps the old behaviour (stop for a human)."""
        import inspect

        history = session.state.get("shot_review_history") or {}
        rows = [
            r
            for r in (session.state.get("versions") or {}).get(shot_id) or []
            if r.get("reviewed")
            and r.get("technical_pass")
            and r.get("directory")
            and history.get(r["identity"])
        ]
        if not rows:
            # A saved candidate is useful only if its exact source is restored,
            # re-rendered and checked. Never pair the best version number with
            # the unrelated current preview.
            for candidate in fallback_candidates(session.state, shot_id):
                try:
                    source = (Path(candidate["directory"]) / "component.js").read_text()
                except OSError:
                    continue
                if identity(director.shot(shot_id), source) != candidate.get(
                    "identity"
                ):
                    continue
                if (
                    director.state["components"].get(shot_id, {}).get("source")
                    != source
                ):
                    # Restoring saved bytes is not a new authoring attempt and
                    # must work after the write/version budget is exhausted.
                    director.write_component(shot_id, source)
                session.state.get("technical_failures", {}).pop(shot_id, None)
                session.state.get("stuck_shots", {}).pop(shot_id, None)
                try:
                    await c.preview(shot_id)
                    p = session.current_preview(shot_id)
                except VideoError:
                    continue
                if (
                    not p.get("technical_pass")
                    or p.get("identity") != candidate["identity"]
                ):
                    continue
                previous = (session.state.get("shot_reviews") or {}).get(shot_id) or {}
                blockers = (
                    list(previous.get("blockers") or [])
                    if previous.get("identity") == p["identity"]
                    else []
                )
                # Absence of a review is not evidence of correctness. Preserve
                # that unknown in the human package and publication gate.
                blockers.append(
                    {
                        "rule": "viewer",
                        "finding_id": "unreviewed-candidate",
                        "evidence": "保留版尚未完成独立内容审查，请管理员完整核对后决定。",
                    }
                )
                accepted = accept(
                    shot_id,
                    p,
                    {
                        "protocol": shot_review.PROTOCOL,
                        "pass": True,
                        "accepted_with_issues": True,
                        "unreviewed_candidate": True,
                        "unresolved_blockers": blockers,
                        "blockers": blockers,
                    },
                )
                session.state["shot_reviews"][shot_id] = accepted
                session.state.setdefault("admin_attention", []).append(
                    {
                        "shot_id": shot_id,
                        "kind": "accepted_with_issues",
                        "version": candidate["n"],
                        "identity": p["identity"][:16],
                        "blockers": blockers,
                        "why": "restored exact technically passing candidate; content review remains open",
                    }
                )
                session.persist()
                return {
                    **provenance(accepted, p, {}, False),
                    "accepted_version": candidate["n"],
                    "note": "Candidate restored for human inspection; content approval remains open.",
                }
        for row in sorted(rows, key=lambda r: (r.get("review_blockers", 99), -r["n"])):
            cached = history[row["identity"]]
            if row["identity"] != current["identity"]:
                try:
                    old_source = (Path(row["directory"]) / "component.js").read_text()
                except OSError:
                    continue
                if identity(director.shot(shot_id), old_source) != row["identity"]:
                    continue
                done = c.write(shot_id, old_source)
                if inspect.isawaitable(done):
                    await done
                await c.preview(shot_id)
            p = session.current_preview(shot_id)
            if p["identity"] != row["identity"] or not p["technical_pass"]:
                continue
            blockers = [
                {"rule": b.get("rule"), "evidence": str(b.get("evidence"))[:400]}
                for b in cached.get("blockers") or []
            ]
            blockers += earlier_blockers(shot_id, row["identity"], blockers)
            accepted = accept(
                shot_id,
                p,
                {
                    **cached,
                    "pass": True,
                    "accepted_with_issues": True,
                    "unresolved_blockers": blockers,
                },
            )
            session.state["shot_reviews"][shot_id] = accepted
            note = {
                "shot_id": shot_id,
                "kind": "accepted_with_issues",
                "version": row.get("n"),
                "identity": p["identity"][:16],
                "blockers": blockers,
                "why": "review budget used up and no version passed; the version with the fewest blockers was kept for the human reviewer",
            }
            session.state.setdefault("admin_attention", []).append(note)
            record_decision(
                session.folder,
                "reviews.shot_review",
                shot_id=shot_id,
                identity=p["identity"],
                decision="accept_with_issues",
                version=row.get("n"),
                blockers=len(blockers),
            )
            session.persist()
            return {
                **provenance(accepted, p, {}, True),
                "accepted_version": row.get("n"),
                "note": f"The review budget for {shot_id} is used up and no version passed. Version {row.get('n')} (fewest blockers) is kept; "
                "its open issues are listed for the human reviewer. "
                f"The shot is done: stop editing {shot_id} — but the segment is not over. "
                "Move on to the remaining selected shots; when they all pass, review_style, then submit_visual.",
            }
        closing = session.state.setdefault("closing_reviews", {})
        if rows and not closing.get(shot_id):
            # The reviewed versions were rendered by an older harness (their identity no longer matches): bring back the
            # least-bad one, give it one closing review under the current harness, then keep it either way.
            closing[shot_id] = {"at": time.time()}
            row = min(rows, key=lambda r: (r.get("review_blockers", 99), -r["n"]))
            try:
                old_source = (Path(row["directory"]) / "component.js").read_text()
            except OSError:
                return None
            done = c.write(shot_id, old_source)
            if inspect.isawaitable(done):
                await done
            await c.preview(shot_id)
            if not session.current_preview(shot_id)["technical_pass"]:
                return None
            extra = session.state.setdefault("review_budget_extensions", {}).setdefault(
                shot_id, {"extra": 0, "grants": []}
            )
            extra["extra"] += 1
            extra["grants"].append(
                {
                    "extra": 1,
                    "reviewer": "harness",
                    "reason": "closing review: earlier reviews were made under an older harness",
                    "at": time.time(),
                }
            )
            record_decision(
                session.folder,
                "reviews.shot_review",
                shot_id=shot_id,
                decision="closing_review",
                from_version=row.get("n"),
            )
            verdict = await review(shot_id)
            if verdict.get("pass"):
                return verdict
            return await accept_with_issues(shot_id, session.current_preview(shot_id))
        return None

    async def review(shot_id):
        p = session.current_preview(shot_id)
        scope = session.state.get("prototype_scope") or {}
        if (scope.get("seeded_previews") or {}).get(shot_id) == p["identity"]:
            raise VideoError(
                "Revise the seeded drawing to address its open storyboard findings, then render the revision for independent review."
            )
        previous = session.state["shot_reviews"].get(shot_id, {})
        feedback = session.open_feedback(shot_id)
        cached = (
            None
            if feedback
            else session.state["shot_review_history"].get(p["identity"])
        )
        if cached and unsigned_waivers(cached, p):
            # 缓存里的结论没有覆盖现在被放行的问题：这张票不能复用，重新审一次。
            cached = None
        if cached:
            accepted = accept(shot_id, p, cached)
            session.state["shot_reviews"][shot_id] = accepted
            session.persist()
            return provenance(accepted, p, previous, True)
        if (
            previous.get("identity") == p["identity"]
            and not feedback
            and not unsigned_waivers(previous, p)
        ):
            return provenance(previous, p, previous, True)
        if any(f.get("reported_identity") == p["identity"] for f in feedback):
            raise VideoError(
                "reviewer feedback was given on this exact version of "
                + shot_id
                + "; change the source to address it before review"
            )
        if not p["technical_pass"]:
            raise VideoError(
                f"{shot_id} still fails programmatic checks ({', '.join(sorted({i.get('kind', 'layout') for i in p.get('layout_issues') or []})) or 'see render_preview'}); fix those first, then review"
            )
        done = (
            session.state.get("review_ledger", {}).get(shot_id) or [{"version": 0}]
        )[-1]["version"]
        if done >= shot_review.MAX_FRESH_REVIEWS + session.state.get(
            "review_budget_extensions", {}
        ).get(shot_id, {}).get("extra", 0):
            restored = await restore_passed(shot_id, p)
            if (
                restored is None
                and os.getenv("EXPLAINER_ACCEPT_WITH_ISSUES", "1") != "0"
            ):
                restored = await accept_with_issues(shot_id, p)
            if restored is not None:
                return restored
            session.state["status"] = "needs_human_visual_judgement"
            session.persist()
            raise VideoError(
                f"review budget for {shot_id} is used up ({done} fresh reviews). Stop and report: this shot needs a human visual decision; the review ledger lists what remains."
            )
        spec = shot_review.contract(
            director.shot(shot_id),
            director.effective_story(),
            aesthetic(),
            session.facts,
        )
        if session.storyboard_entry(shot_id):
            spec["storyboard"] = session.storyboard_entry(shot_id)
        if findings := (scope.get("open_findings") or {}).get(shot_id):
            spec["prototype_open_findings"] = {
                "findings": findings,
                "instruction": "逐条核对当前帧是否解决相应分镜意见。引用具体时间和可见证据，仍影响讲解的画面问题按现有 must_see、timing 或 hard_failure 规则阻塞。",
            }
        # Aesthetic blockers are re-checked by the aesthetic gate itself, not by the correctness reviewer.
        # The learner check is re-answered by every review (learner), so its blocker is not carried over either.
        kept = [
            row
            for row in previous.get("blockers", [])
            if row.get("rule") not in ("aesthetic", "teach")
        ]
        prior = (
            [
                {
                    "index": i,
                    "rule": row.get("rule"),
                    "evidence": row["evidence"],
                    "finding_id": row.get("finding_id"),
                }
                for i, row in enumerate(kept)
            ]
            if previous.get("protocol") == shot_review.PROTOCOL
            and previous.get("identity") != p["identity"]
            else []
        )
        # Human reviewer notes are blockers the image reviewer must confirm fixed.
        prior += [
            {
                "index": len(prior) + i,
                "rule": "admin",
                "feedback_id": f["id"],
                "evidence": f"{f['note']}（审核员标注于 {f['seconds']}s）",
            }
            for i, f in enumerate(feedback)
        ]
        prompt = shot_review.prompt(
            spec,
            prior,
            p["worker"]["states"],
            held=(session.state.get("shot_holds") or {}).get(shot_id) or [],
        )
        # Evidence pack: the reviewer also gets this version's source and scene record, so its blockers can name lines and pixels.
        source = director.state["components"].get(shot_id, {}).get("source", "")
        from ...perceive.evidence import aesthetic_evidence, pack

        evidence = pack(
            source,
            p["worker"]["states"],
            calculation_source=director.shot(shot_id).get("calculation_source"),
        )
        visual_evidence = aesthetic_evidence(source, p["worker"]["states"])
        if p.get("waived_issues"):
            evidence += (
                "\n\n程序检查仍报告下面这些构图/标签问题（作者已经连续多版改不掉，交给你在图上判断）：\n"
                + "\n".join(
                    f"- {i.get('kind')}: {str(i.get('evidence') or i.get('text') or '')[:240]}"
                    for i in p["waived_issues"][:8]
                )
                + "\n对上面每一条，你必须二选一：把它写成 blocker（确实影响观看，例如字被线划得看不清、主体小得看不出、画面大片空着），"
                "或者在 accepted_issues 里逐条写 {kind, why} 说明为什么可以接受（例如高亮对角线正好穿过它要强调的字母）。"
                "通过而不逐条表态，结论会被退回。"
            )
        # On-screen arithmetic (jury replay 11-05: harness s1 still passed 4 of 16 jury verdicts with 3.5k / 292k / 70×,
        # judges trusting the fact card). The program computes it; a hint, not a blocker, because one frame can hold
        # two different multipliers (放大 2 倍，面积 4 倍) that the text check cannot tell apart.
        from ...checks.factcheck import ratio_issues

        found = []
        for st in p["worker"]["states"] or []:
            labels = [
                lx.get("text")
                for lx in st.get("labels") or []
                if lx.get("alpha", 1) >= 0.15 and lx.get("text")
            ]
            for issue in ratio_issues(" / ".join(labels)):
                if issue not in found:
                    found.append(issue)
        if found:
            prompt += (
                "\n\n程序核算了同一帧里画出的文字（字幕和画面标签），发现倍数与数字对不上："
                + "；".join(found[:4])
                + "。请在图上确认这些数字是否同时出现、说的是不是同一组比较：是的话，这是 science blocker（fix_in: captions），"
                "和事实卡一致也不能免；如果是两组不同的比较（例如长度放大 2 倍、面积放大 4 倍），说明理由，不要拦。"
            )
        prompt += (
            "\n\n"
            + evidence
            + "\n写 blocker 的 evidence 时，在看到的现象后面写明涉及的源码行号（如 L56）和像素位置；行号只用来帮作者定位，判断仍以图片为准。"
        )
        from ...render.motion_evidence import capture_focused_motion

        focused_motion = None
        if p.get("directory") and p.get("motion_strip"):
            try:
                focused_motion = await asyncio.to_thread(
                    capture_focused_motion, p, director.shot(shot_id), source
                )
            except VideoError as error:
                session.log(
                    "focused_motion_unavailable", shot_id=shot_id, error=str(error)
                )
        if focused_motion:
            p = {**p, "motion_strip": str(focused_motion)}
            visual_evidence += (
                "\n动作图按画面时间标签顺序排列，末段动作加密采样，帧间隔可不同。"
            )
        images = [Path(p["contact"])]
        if p.get("motion_strip") and Path(p["motion_strip"]).exists():
            images.append(Path(p["motion_strip"]))
            prompt += (
                "\n第二张图是动作过程。按画面时间标签从左上到右下读 8 帧，关键动作段可能加密采样。"
                "逐帧检查：移动的物体是否落到它应到达的位置或容器内；标签/文字框是否始终贴着它标注的对象、有没有怪异漂移；"
                "有没有元素穿过标题或其他文字；有没有无动机的跳变。这些问题按对应的 hard_failure 判为 blocker。"
            )
        from ...reviews import gate

        second_fn = (
            partial(second_critique, aesthetic=True)
            if second is not None and aesthetic_second()
            else None
        )
        content_key = digest(
            {
                "identity": p["identity"],
                "prompt": prompt,
                "waived": sorted(waived_kinds_of(p)),
                "reviewer": getattr(llm, "model_name", None),
                "jury_size": shot_review.jury_size(),
                "second_reviewer": getattr(second, "model_name", None)
                if second is not None
                else None,
                "workflow_binding": session.state.get("binding"),
            }
        )
        look_task = None
        if (
            director.state.get("subject_required")
            and not gate.handed_off(session, shot_id, p["identity"])
            and os.getenv("EXPLAINER_PARALLEL_LOOK", "1") != "0"
        ):
            # The aesthetic look runs alongside the correctness review (v4 audit T8, ~20 s per round); used only if correctness passes.
            look_task = asyncio.ensure_future(
                gate.looks(
                    session, shot_id, p, art_critique, visual_evidence, second_fn
                )
            )
        try:
            return await finish_review(
                shot_id,
                p,
                previous,
                feedback,
                spec,
                prior,
                prompt,
                images,
                visual_evidence,
                second_fn,
                look_task,
                content_key,
            )
        finally:
            if look_task is not None:
                if not look_task.done():
                    look_task.cancel()
                await asyncio.gather(look_task, return_exceptions=True)

    async def finish_review(
        shot_id,
        p,
        previous,
        feedback,
        spec,
        prior,
        prompt,
        images,
        evidence,
        second_fn,
        look_task,
        content_key,
    ):
        checkpoints = session.state.setdefault("pending_aesthetic_reviews", {})
        saved = checkpoints.get(shot_id) or {}
        if saved.get("key") == content_key:
            verdict = deepcopy(saved["content_verdict"])
        else:
            verdict = await review_content(shot_id, p, spec, prior, prompt, images)
        if verdict["pass"] and director.state.get("subject_required"):
            from ...reviews.gate import aesthetic_gate

            checkpoints[shot_id] = {
                "key": content_key,
                "identity": p["identity"],
                "content_verdict": deepcopy(verdict),
            }
            session.persist()
            await aesthetic_gate(
                session,
                shot_id,
                p,
                verdict,
                art_critique,
                evidence=evidence,
                second=second_fn,
                looked=look_task,
            )
        checkpoints.pop(shot_id, None)
        return await save_review(shot_id, p, previous, feedback, prior, verdict)

    async def review_content(shot_id, p, spec, prior, prompt, images):
        waived_kinds = waived_kinds_of(p)

        async def judge(ask=None):
            ask = ask or critique
            raw = await ask(prompt, images)
            try:
                return shot_review.normalize(raw, spec, prior, waived=waived_kinds)
            except VideoError as error:
                # An incomplete answer (e.g. two must_see items merged into one) is
                # completed once by the same reviewer instead of discarding the review.
                follow = (
                    prompt
                    + "\n你上一次的回答不完整："
                    + str(error)
                    + "。上一次回答："
                    + json.dumps(raw, ensure_ascii=False)[:4000]
                    + "\n请重新给出完整 JSON。"
                )
                return shot_review.normalize(
                    await ask(follow, images),
                    spec,
                    prior,
                    waived=waived_kinds,
                )

        # One primary content verdict by default. An explicitly configured jury
        # can still use another family, with a third vote only on disagreement.
        # Removing a side judge does not manufacture replacement votes.
        jury_second = second_critique if second is not None else None
        asks = [critique] + ([jury_second] if jury_second is not None else [])
        asks = (asks + [critique] * shot_review.jury_size())[: shot_review.jury_size()]
        results = await asyncio.gather(
            *[judge(a) for a in asks], return_exceptions=True
        )
        judges = [r for r in results if not isinstance(r, BaseException)]
        if not judges:
            raise results[0]
        missing = [
            a
            for a, r in zip(asks, results)
            if isinstance(r, BaseException) and a is jury_second
        ]
        if missing:
            # The second family did not answer in time: a fresh vote from the first reviewer replaces it, so the round
            # still has two votes (weaker independence for this round, but no 18%-flip single verdict and no wait).
            record_decision(
                session.folder,
                "reviews.shot_review",
                shot_id=shot_id,
                identity=p["identity"],
                decision="second_replaced",
                reason=str(results[asks.index(jury_second)])[:200],
            )
            try:
                judges.append(await judge())
            except VideoError:
                pass
        if shot_review.needs_tiebreak(judges, spec):
            try:
                judges.append(await judge())
            except VideoError:
                pass
        verdict = demote_verbatim_carryovers(
            shot_review.merge(judges, spec, prior), prior
        )
        if verdict.get("jury"):
            record_decision(
                session.folder,
                "reviews.shot_review",
                shot_id=shot_id,
                identity=p["identity"],
                decision="jury",
                size=verdict["jury"]["size"],
                judges_pass=verdict["jury"]["judges_pass"],
                unanimous=verdict["jury"]["unanimous"],
            )
        verdict["reviewer_model"] = getattr(llm, "model_name", None)
        record_decision(
            session.folder,
            "reviews.shot_review",
            shot_id=shot_id,
            identity=p["identity"],
            decision="pass" if verdict["pass"] else "fail",
            blockers=[
                {"rule": b.get("rule"), "evidence": str(b.get("evidence"))[:300]}
                for b in verdict.get("blockers") or []
            ],
            reviewer=verdict["reviewer_model"],
        )
        learner = verdict.get("learner") or {}
        if learner.get("can_follow") is False and spec.get("teaches"):
            # Learner check (v4 audit Q6: determinant s4 stated "底 = a−bc/d" without showing it; kakeya s2's numbers fell while
            # the figure did not shrink). Keep an unresolved teaching gap a
            # blocker; the existing iteration budget handles stopping the loop.
            taught = session.state.setdefault("learner_blocked", {})
            item = {
                "rule": "teach",
                "seconds": None,
                "evidence": "新手跟不上这一步："
                + str(learner.get("missing_step") or "").strip(),
            }
            taught[shot_id] = p["identity"][:16]
            verdict["blockers"] = list(verdict["blockers"]) + [item]
            verdict["pass"] = False
        return verdict

    async def save_review(shot_id, p, previous, feedback, prior, verdict):
        for row, status in zip(prior, verdict["previous_blockers"]):
            if status["status"] != "fixed":
                continue
            if row.get("feedback_id"):
                for f in feedback:
                    if f["id"] == row["feedback_id"]:
                        f.update(
                            status="resolved",
                            resolved_identity=p["identity"],
                            resolution=status.get("evidence"),
                        )
            note_hold(session.state, shot_id, row)
        accepted = accept(shot_id, p, verdict)
        observe_findings(
            session.state, shot_id, p["identity"], accepted.get("blockers") or [], prior
        )
        note_contract_escalation(session.state, shot_id, accepted)
        session.state["shot_reviews"][shot_id] = accepted
        session.state["shot_review_history"][p["identity"]] = accepted
        record_review(
            session.state,
            shot_id,
            p["identity"],
            accepted,
            source_version=versions.number(session.state, shot_id, p["identity"]),
        )
        versions.note_review(
            session.state,
            shot_id,
            p["identity"],
            passed=accepted["pass"],
            blockers=len(accepted.get("blockers") or []),
        )
        correctness_extension(shot_id, accepted)
        ladder.observe_review(
            session,
            shot_id,
            p["identity"],
            []
            if accepted["pass"]
            else sorted(
                {
                    (b.get("rule") or "other")
                    + (":" + b["check"] if b.get("check") else "")
                    for b in accepted.get("blockers") or []
                    if b.get("check") != "fixes"
                }
            ),
        )
        session.persist()
        _save(Path(p["directory"]) / "visual-review.json", accepted)
        if accepted["pass"] and (session.state.get("aesthetic_rounds") or {}).get(
            shot_id
        ):
            chosen = await select_best(shot_id, p)
            if chosen is not None:
                return chosen
        return provenance(accepted, p, previous, False)

    async def select_best(shot_id, p):
        """After the polish round (11-05, admin: limit iterations, keep the best version): compare the polished version
        with the best-scored earlier version that also passed correctness, side by side and blind, twice with the order
        swapped (position bias cancels). The earlier one is restored only when it wins more comparisons (a tie goes to the
        higher quality mean, then to the current version). Either way the shot is done."""
        import inspect
        from ...reviews import aesthetic_review

        scores = session.state.get("quality") or {}
        cur = scores.get(p["identity"])
        rows = {
            r["identity"]: r
            for r in (session.state.get("versions") or {}).get(shot_id) or []
            if r.get("directory")
        }
        others = approved_alternatives(
            session.state, shot_id, p["identity"], higher_layer_rejected
        )
        if not cur or not others:
            return None
        ident, best = max(others, key=lambda x: x[1]["mean"])
        row = rows[ident]
        d = Path(row["directory"])
        try:
            old_source = (d / "component.js").read_text()
        except OSError:
            return None
        if identity(director.shot(shot_id), old_source) != ident:
            return None  # rendered by an older harness: not comparable

        def pics(contact, motion):
            return [Path(contact)] + (
                [Path(motion)] if motion and Path(motion).exists() else []
            )

        mine = pics(p["contact"], p.get("motion_strip"))
        theirs = pics(d / "contact.jpg", d / "motion.jpg")
        text = aesthetic_review.compare_prompt(director.shot(shot_id))

        async def ask(a_is):
            try:
                return aesthetic_review.compare_result(
                    await critique(
                        text, mine + theirs if a_is == "current" else theirs + mine
                    ),
                    a_is,
                )
            except (VideoError, ValueError, KeyError, TypeError):
                return None

        votes = [v for v in await asyncio.gather(ask("current"), ask("other")) if v]
        won = {k: sum(v["better"] == k for v in votes) for k in ("current", "other")}
        restore = won["other"] > won["current"] or (
            won["other"] == won["current"] and best["mean"] > cur["mean"]
        )
        record_decision(
            session.folder,
            "reviews.quality",
            shot_id=shot_id,
            identity=p["identity"],
            decision="restore_better" if restore else "keep_current",
            current={"version": cur.get("version"), "mean": cur["mean"]},
            other={"version": best.get("version"), "mean": best["mean"]},
            votes=[
                {"better": v["better"], "wins": v["wins"], "reason": v["reason"][:200]}
                for v in votes
            ],
        )
        if not restore:
            return None
        new_source = director.state["components"].get(shot_id, {}).get("source", "")
        done = c.write(shot_id, old_source)
        if inspect.isawaitable(done):
            await done
        await c.preview(shot_id)
        q = session.current_preview(shot_id)
        if q["identity"] != ident or not q["technical_pass"]:
            done = c.write(
                shot_id, new_source
            )  # could not bring it back cleanly: keep the polished version
            if inspect.isawaitable(done):
                await done
            await c.preview(shot_id)
            return None
        old = session.state["shot_review_history"][ident]
        aes = {
            **(old.get("aesthetic") or {}),
            "selected": f"version {best.get('version')} won the side-by-side comparison with version {cur.get('version')}",
        }
        kept = accept(
            shot_id,
            q,
            {
                **old,
                "aesthetic": aes,
            },
        )
        session.state["shot_reviews"][shot_id] = kept
        session.persist()
        return {
            **provenance(kept, q, {}, True),
            "restored_version": best.get("version"),
            "note": f"Version {best.get('version')} was compared side by side with the polished version {cur.get('version')} and judged better, "
            "so it was restored. The shot is done: stop editing it.",
        }

    async def handoff(shot_id):
        """The render budget ran out again after the simplified restart and no version ever passed the programmatic checks
        (bench determinant v6 11-06: s7 collapses a parallelogram to a line by design; every version kept caption-band or
        collision findings, and the coordinator stopped the whole film). Keep the version with the fewest finding kinds,
        give it one review with the findings shown, then keep it for the human reviewer either way (admin_attention)."""
        import inspect
        from .common import compact_issues

        rows = [
            r
            for r in (session.state.get("versions") or {}).get(shot_id) or []
            if r.get("previewed") and r.get("directory")
        ]
        for row in sorted(rows, key=lambda r: (len(r.get("kinds") or []), -r["n"])):
            try:
                src = (Path(row["directory"]) / "component.js").read_text()
            except OSError:
                continue
            if identity(director.shot(shot_id), src) != row["identity"]:
                continue
            session.state.get("technical_failures", {}).pop(shot_id, None)
            session.state.get("stuck_shots", {}).pop(shot_id, None)
            if director.state["components"].get(shot_id, {}).get("source") != src:
                done = c.write(shot_id, src)
                if inspect.isawaitable(done):
                    await done
            try:
                await c.preview(shot_id)
            except VideoError:
                continue
            p = session.current_preview(shot_id)
            w = p.get("worker") or {}
            if (
                p["identity"] != row["identity"]
                or w.get("errors")
                or not w.get("deterministic", True)
            ):
                continue
            issues = (
                list(p.get("layout_issues") or [])
                + [
                    {"kind": "caption", "evidence": str(x)[:200]}
                    for x in p.get("caption_issues") or []
                ]
                + (
                    [{"kind": "overflow", "evidence": str(p.get("overflow"))[:200]}]
                    if p.get("overflow")
                    else []
                )
            )
            if not p["technical_pass"]:
                p = {
                    **p,
                    "technical_pass": True,
                    "waived_issues": compact_issues(issues),
                    "forced_handoff": True,
                }
                director.state["previews"][shot_id] = p
                director.persist()
            ext = session.state.setdefault("review_budget_extensions", {}).setdefault(
                shot_id, {"extra": 0, "grants": []}
            )
            used = (
                session.state.get("review_ledger", {}).get(shot_id) or [{"version": 0}]
            )[-1]["version"]
            if used >= shot_review.MAX_FRESH_REVIEWS + ext["extra"]:
                ext["extra"] += 1
                ext["grants"].append(
                    {
                        "extra": 1,
                        "reviewer": "harness",
                        "reason": "technical handoff: one look at the kept version",
                        "at": time.time(),
                    }
                )
            session.persist()
            try:
                verdict = await review(shot_id)
            except VideoError as error:
                verdict = {
                    "pass": False,
                    "blockers": [{"rule": "review", "evidence": str(error)[:300]}],
                }
            stored = session.state["shot_reviews"].get(shot_id) or {}
            if not (stored.get("pass") and stored.get("identity") == p["identity"]):
                blockers = [
                    {"rule": b.get("rule"), "evidence": str(b.get("evidence"))[:400]}
                    for b in verdict.get("blockers") or []
                ]
                base = session.state["shot_review_history"].get(p["identity"]) or {}
                stored = accept(
                    shot_id,
                    p,
                    {
                        **base,
                        "pass": True,
                        "accepted_with_issues": True,
                        "unresolved_blockers": blockers,
                    },
                )
                session.state["shot_reviews"][shot_id] = stored
            note = {
                "shot_id": shot_id,
                "kind": "technical_handoff",
                "version": row.get("n"),
                "identity": p["identity"][:16],
                "technical_issues": compact_issues(issues, 6) if issues else [],
                "blockers": stored.get("unresolved_blockers") or [],
                "why": "render budget used up after a simplified restart and no version passed the programmatic checks; "
                "the version with the fewest finding kinds was kept for the human reviewer",
            }
            session.state.setdefault("admin_attention", []).append(note)
            record_decision(
                session.folder,
                "reviews.ladder",
                shot_id=shot_id,
                identity=p["identity"],
                decision="technical_handoff",
                version=row.get("n"),
                kinds=sorted({i.get("kind") for i in issues}),
                review_pass=bool(verdict.get("pass")),
            )
            session.persist()
            return {
                "shot_id": shot_id,
                "version": row.get("n"),
                "review_pass": bool(verdict.get("pass")),
            }
        return None

    async def style():
        key = session.style_key()
        if key in session.state["style_reviews"]:
            return session.state["style_reviews"][key]
        selected = list(session.state["selected"])
        prompt = shot_review.style_prompt(
            aesthetic(), director.effective_story(), selected
        )
        verdict = shot_review.normalize_style(
            await critique(
                prompt,
                [Path(session.current_preview(sid)["contact"]) for sid in selected],
            ),
            selected,
            aesthetic(),
        )
        verdict["reviewer_model"] = getattr(llm, "model_name", None)
        session.state["style_reviews"][key] = verdict
        # 跨镜结论按镜头记进版本账本：被点名的版本从此不能作为回退目标。
        for sid in selected:
            try:
                current = session.current_preview(sid)["identity"]
            except VideoError:
                continue
            rules = [
                b.get("rule")
                for b in verdict.get("blockers") or []
                if b.get("shot_id") == sid
            ]
            note_verdict(sid, "style", current, not rules, rules)
        session.persist()
        return verdict

    return {
        "critique": critique,
        "second_critique": second_critique,
        "provenance": provenance,
        "accept": accept,
        "review": review,
        "style": style,
        "handoff": handoff,
        "restore_passed_shot": lambda shot_id: restore_passed(
            shot_id, {"identity": ""}
        ),
        "keep_least_bad_shot": keep_least_bad,
    }
