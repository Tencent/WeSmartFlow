"""Review gates that follow the correctness review of a shot.

aesthetic_gate: runs started with the component library (subject_required) get a checklist review
against the reference frames after correctness passes. A failing look blocks the shot at most
MAX_AESTHETIC_ROUNDS times; after that its findings go to the admin instead of blocking forever.

Two judges (11-04, README "双判"): when a second judge of another model family is configured, both review the
same frames. Both fail -> block. Exactly one fails -> the other judge is asked to verify that judge's severe
findings one by one (not to look for new ones); confirmed findings block, unconfirmed ones are recorded as
disputed for the admin and do not block. Calibration (.runtime/step4/confirm_probe.py, 27 frames):
  luna alone: good 9/9, hand-made bad 7/7, real agent bad 9/11;
  two judges + confirmation: good 8/9, bad 7/7, real bad 11/11 (the one "good" it blocks, v31 vla s7, has a weak lower half).
Every outcome is recorded as a decision (plugins.record_decision).
"""

from __future__ import annotations

import asyncio

from .... import VideoError
from ..plugins import record_decision
from . import aesthetic_review

CONFIRM_PROMPT = (
    "另一位美术审查员看了最后一张图（待评镜头的关键帧），认为它有下面这些严重问题。前两张是范例帧和反例帧，供你对照水准。"
    "请你独立核实每一条：只根据图片，判断这条说法是否属实、是否严重到明显不如范例帧。不要附和，也不要另找新问题。\n{claims}\n"
    '只输出 JSON：{{"confirm": {{"<check>": {{"true": true/false, "reason": "..."}}, ...}}}}'
)


# What the author reads when the aesthetic findings went to the admin: the shot is finished (harness 11-05 s3 kept
# editing for 5 versions because it read "aesthetic pass: false" next to "pass: true").
HANDOFF_NOTE = "本版本美术未通过，自动美术修订已停止，意见已转交管理员。不要再修改本镜，结束本镜的自动工作。"


async def _look(critique, text, images):
    return aesthetic_review.normalize(await critique(text, images))


async def _jury_look(critique, text, images):
    """The primary judge's look (one by default; explicit jury size is honored), merged by
    aesthetic_review.merge. A look that fails is dropped; the jury fails only when none answered."""
    from .shot_review import jury_size

    out = await asyncio.gather(
        *[_look(critique, text, images) for _ in range(jury_size())],
        return_exceptions=True,
    )
    looks = [o for o in out if not isinstance(o, BaseException)]
    if not looks:
        raise out[0]
    return aesthetic_review.merge(looks)


async def _confirm(critique, look, images):
    """Ask a judge to verify another judge's severe findings; returns the confirmed check names and the raw answers."""
    claims = [(k, look["findings"][k]["evidence"]) for k in look["severe"]]
    if not claims:
        return [], {}
    text = CONFIRM_PROMPT.format(
        claims="\n".join(
            f"- {k}（{aesthetic_review.CHECKS[k]}）对方看到的：{e}" for k, e in claims
        )
    )
    raw = await critique(text, images)
    answers = raw.get("confirm") if isinstance(raw, dict) else None
    if not isinstance(answers, dict):
        raise VideoError('confirmation must return {"confirm": {...}}')
    missing = [
        k
        for k, _ in claims
        if not isinstance(answers.get(k), dict)
        or not isinstance(answers[k].get("true"), bool)
        or not str(answers[k].get("reason") or "").strip()
    ]
    if missing:
        raise VideoError(
            "confirmation unavailable or incomplete: " + ", ".join(missing)
        )
    confirmed = [
        k
        for k, _ in claims
        if isinstance(answers.get(k), dict) and answers[k].get("true") is True
    ]
    return confirmed, answers


def _prompt(session, shot_id, evidence):
    text = aesthetic_review.prompt(
        session.director.shot(shot_id), session.storyboard_entry(shot_id)
    )
    if evidence:
        text += (
            "\n\n"
            + evidence
            + "\n每条 true 的 evidence 写明涉及的源码行号（如 L56）和像素位置。修改意见只说看到的问题和要达到的效果，不要写具体代码、变量或数值。"
        )
    return text + (
        "\n所有检查和评分项目均需填写。每项证据或理由最多 25 字，"
        "无问题的证据填空串，修改意见最多两条。只返回紧凑 JSON。"
    )


async def looks(session, shot_id, p, critique, evidence=None, second=None):
    """The judges' looks only (no decision). review_preview starts this together with the correctness review so the two
    run at the same time (v4 audit T8); its result is used only when correctness passes."""
    text, images = (
        _prompt(session, shot_id, evidence),
        aesthetic_review.images(p["contact"], p.get("motion_strip")),
    )
    if second is None:
        return await _jury_look(critique, text, images), None
    return tuple(
        await asyncio.gather(
            _jury_look(critique, text, images),
            _look(second, text, images),
            return_exceptions=True,
        )
    )


def handed_off(session, shot_id, identity=None):
    bound = (session.state.get("aesthetic_handoff_identities") or {}).get(shot_id)
    if identity is None:
        identity = ((session.state.get("previews") or {}).get(shot_id) or {}).get(
            "identity"
        )
    return bool(
        bound
        and identity == bound
        and shot_id in (session.state.get("aesthetic_attention") or {})
    )


async def aesthetic_gate(
    session, shot_id, p, verdict, critique, evidence=None, second=None, looked=None
):
    """Mutates verdict: adds verdict['aesthetic'] and, when it blocks, its blockers and pass=False.

    evidence: the evidence pack (perceive/evidence.py) appended to the prompt, so findings can name lines.
    second: the second judge's critique function (another model family), or None for one judge.
    looked: an already started looks(...) task (run alongside the correctness review), or None to look now."""
    if handed_off(session, shot_id, p["identity"]):
        # Handed to the admin already (v4 audit T3: 15 more gate calls and edits after the handoff). Not reviewed
        # again; the author is told the shot is done.
        verdict["aesthetic"] = {
            "pass": False,
            "handed_to_admin": True,
            "present": [],
            "compare": None,
            "fixes": [],
            "note": HANDOFF_NOTE,
        }
        verdict["pass"] = False
        verdict["blockers"] = list(verdict.get("blockers") or []) + list(
            session.state["aesthetic_attention"][shot_id]
        )
        record_decision(
            session.folder,
            "reviews.aesthetic_review",
            shot_id=shot_id,
            identity=p["identity"],
            decision="skip_after_handoff",
        )
        return verdict
    images = aesthetic_review.images(p["contact"], p.get("motion_strip"))
    try:
        look, other = await (
            looked
            if looked is not None
            else looks(session, shot_id, p, critique, evidence, second)
        )
        if isinstance(look, BaseException):
            raise look
        if isinstance(other, BaseException):
            session.log(
                "aesthetic_second_error", shot_id=shot_id, error=str(other)[:300]
            )
            raise VideoError("second aesthetic reviewer unavailable") from other
    except (VideoError, ValueError, KeyError, TypeError) as error:
        session.log("aesthetic_review_error", shot_id=shot_id, error=str(error)[:300])
        record_decision(
            session.folder,
            "reviews.aesthetic_review",
            shot_id=shot_id,
            identity=p["identity"],
            decision="error",
            reason=str(error)[:300],
        )
        raise VideoError(
            "aesthetic reviewer unavailable; no approval recorded: " + str(error)[:300]
        ) from error
    judges = {"primary": {k: look[k] for k in ("pass", "present", "severe", "compare")}}
    if look.get("jury"):
        judges["jury"] = look["jury"]
    failed, blockers, disputed = not look["pass"], list(look["blockers"]), []
    if other is not None:
        judges["second"] = {
            k: other[k] for k in ("pass", "present", "severe", "compare")
        }
        if look["pass"] != other["pass"]:
            failing, verifier, name = (
                (other, critique, "second")
                if look["pass"]
                else (look, second, "primary")
            )
            try:
                confirmed, _answers = await _confirm(verifier, failing, images)
            except (VideoError, ValueError, KeyError, TypeError) as error:
                session.log(
                    "aesthetic_confirm_error", shot_id=shot_id, error=str(error)[:300]
                )
                raise VideoError(
                    "aesthetic confirmation unavailable; no approval recorded: "
                    + str(error)[:300]
                ) from error
            judges["confirmation"] = {
                "failing": name,
                "claims": failing["severe"],
                "confirmed": confirmed,
            }
            if confirmed:
                failed = True
                blockers = [
                    b
                    for b in failing["blockers"]
                    if b.get("check") in confirmed or b.get("check") == "fixes"
                ]
            else:
                failed = False
                disputed = failing["blockers"]
                session.state.setdefault("aesthetic_disputed", {})[shot_id] = {
                    "identity": p["identity"],
                    "failing": name,
                    "findings": failing["present"],
                }
        elif not look["pass"]:
            judges["agreed"] = sorted(set(look["severe"]) & set(other["severe"]))
    q = look.get("quality")
    if q:
        # Every correctness-passed version keeps its score: the polish round and the final pick compare them.
        from ..core import versions

        session.state.setdefault("quality", {})[p["identity"]] = {
            **q,
            "shot_id": shot_id,
            "reasons": look.get("reasons") or {},
            "version": versions.number(session.state, shot_id, p["identity"]),
        }
        low = aesthetic_review.quality_fails(q)
        if low and not failed and not disputed:
            failed = True
        if low:
            blockers = (
                [b for b in blockers if b.get("check") != "fixes"]
                + [aesthetic_review.quality_blocker(q, look.get("reasons") or {})]
                + [b for b in blockers if b.get("check") == "fixes"]
            )
    verdict["aesthetic"] = {k: look[k] for k in ("present", "compare", "fixes")} | {
        "pass": not failed,
        "judges": judges,
        "quality": q,
    }
    rounds = session.state.setdefault("aesthetic_rounds", {})
    if failed:
        from ..core.repair import instruction, level

        failures = rounds.get(shot_id, 0) + 1
        verdict["repair_stage"] = {
            1: "local",
            2: "diagnose",
            3: "restructure",
            4: "stop",
        }[level(failures)]
        verdict["repair_instruction"] = instruction(failures)
    if not failed:
        session.state.get("aesthetic_attention", {}).pop(shot_id, None)
        session.state.get("aesthetic_handoff_identities", {}).pop(shot_id, None)
        decision = "pass"
        reason = (
            "no severe finding and fewer than two minor ones"
            if not disputed
            else f"one judge failed it ({', '.join(judges['confirmation']['claims'])}), the other did not confirm: disputed, recorded for the admin"
        )
    elif rounds.get(shot_id, 0) < aesthetic_review.MAX_AESTHETIC_ROUNDS:
        rounds[shot_id] = rounds.get(shot_id, 0) + 1
        verdict["pass"] = False
        verdict["blockers"] = list(verdict["blockers"]) + blockers
        decision, reason = (
            "block",
            f"round {rounds[shot_id]} of {aesthetic_review.MAX_AESTHETIC_ROUNDS}",
        )
    else:
        verdict["pass"] = False
        verdict["blockers"] = list(verdict.get("blockers") or []) + blockers
        session.state.setdefault("aesthetic_attention", {})[shot_id] = blockers
        session.state.setdefault("aesthetic_handoff_identities", {})[shot_id] = p[
            "identity"
        ]
        verdict["aesthetic"].update(
            {
                "pass": False,
                "handed_to_admin": True,
                "note": HANDOFF_NOTE,
                "admin_findings": look["present"],
            }
        )
        decision, reason = (
            "pass_to_admin",
            f"failed, but its {aesthetic_review.MAX_AESTHETIC_ROUNDS} blocking rounds are used: findings go to the admin",
        )
    record_decision(
        session.folder,
        "reviews.aesthetic_review",
        shot_id=shot_id,
        identity=p["identity"],
        decision=decision,
        reason=reason,
        present=look["present"],
        compare=look["compare"],
        fixes=look.get("fixes"),
        judges=judges,
        quality={k: q[k] for k in ("mean", "groups", "weakest")} if q else None,
    )
    return verdict
