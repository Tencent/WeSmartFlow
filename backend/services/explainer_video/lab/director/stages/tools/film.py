"""review_film and submit_film: whole-film review rounds, export and the review package."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

from ..... import VideoError
from ...plugins import record_decision
from ...reviews import shot_review
from ..editorial import aesthetic
from .common import MAX_FILM_REVIEWS


def continuity_context(story):
    """Keep authored motion and the cut boundary available to the continuity judge."""
    rows = [
        {
            "shot_id": shot["id"],
            "start_image": shot.get("start_image"),
            "end_image": shot.get("end_image"),
            "transition_to_next": shot.get("transition_to_next"),
            "actions": [
                {"at": row.get("at"), "action": str(row.get("action", ""))[:160]}
                for row in (shot.get("action_timeline") or [])[:8]
            ],
        }
        for shot in story["shots"]
    ]
    return (
        "\n跨镜时比较同一对象在可比状态下的实际帧，写出两镜秒数和变化的尺度、轮廓、支撑或相对位置。"
        "固定机位限制的是相机。把获批的物体运动与相机或装置无故变化分别核对。"
        "遇到镜内有转动、平移或变形，先用相邻镜头的衔接状态或回到同一姿势的帧核对不变量。"
        "以下计划仅用于识别预期变化，结论以附图为准。\n"
        + json.dumps(rows, ensure_ascii=False)
    )


def build(c):
    session, director, llm, critique, export_fn = (
        c.session,
        c.director,
        c.llm,
        c.critique,
        c.export_fn,
    )

    async def film_review(early=False):
        if session.state.get("combined_film_review"):
            from ..combined_review import review_cut

            if early:
                raise VideoError("combined review requires the complete cut")
            return await review_cut(session, critique)
        key = session.film_key(allow_open=early)
        if key in session.state.setdefault("film_reviews", {}):
            return session.state["film_reviews"][key]
        shots = [row["id"] for row in director.state["story"]["shots"]]
        ledger = session.state.setdefault("film_review_ledger", [])
        if not ledger and session.state["film_reviews"]:
            # Runs started before the ledger existed: count their earlier rounds.
            ledger.extend(
                {
                    "round": i + 1,
                    "key": k,
                    "pass": v.get("pass"),
                    "blockers": v.get("blockers", []),
                    "at": None,
                }
                for i, (k, v) in enumerate(session.state["film_reviews"].items())
            )

        # Continuity: each reviewer re-checks its own previous findings instead
        # of starting from scratch (a moving target never converges).
        def carry(kind):
            prior = [
                b
                for b in (ledger[-1]["blockers"] if ledger else [])
                if (b.get("rule") == "viewer") == (kind == "viewer")
            ]
            if not prior:
                return ""
            return (
                "\n上一轮你提出的阻塞问题（先逐条确认是否已在当前画面/字幕中解决；已解决的不要换个说法再提）："
                + json.dumps(prior, ensure_ascii=False)
                + "\n只有当前修改造成的新问题，或会让观众得到错误科学认识的问题，才可以新增为 blocker；其余新发现一律标 minor。"
            )

        story = director.effective_story()
        prompt = (
            shot_review.style_prompt(aesthetic(), story, shots)
            + continuity_context(story)
            + carry("style")
        )
        contacts = [Path(session.current_preview(sid)["contact"]) for sid in shots]

        async def checked(text, normalize):
            # A malformed reviewer answer is not a review: ask once more with the format error, then give up.
            try:
                return normalize(await critique(text, contacts))
            except VideoError as error:
                return normalize(
                    await critique(
                        text
                        + "\n上一次回答不符合格式："
                        + str(error)
                        + "。请按要求重新给出完整 JSON。",
                        contacts,
                    )
                )

        # Both reviews use the same cut, with independent prompts and verdicts.
        types = session.point_types()
        viewer_prompt = shot_review.viewer_prompt(story, session.facts, types) + carry(
            "viewer"
        )
        explained = shot_review.explained_shots(story, types)
        # Shots normally populate the calibration cache before the film review.
        # A resumed cut with a cold cache warms it once before issuing both calls.
        await c.calibrate_fn(llm, session.folder / "vision-cache", session.folder)
        continuity_task = asyncio.create_task(
            checked(
                prompt, lambda raw: shot_review.normalize_style(raw, shots, aesthetic())
            )
        )
        viewer_task = asyncio.create_task(
            checked(
                viewer_prompt,
                lambda raw: shot_review.normalize_viewer(raw, shots, explained),
            )
        )
        reviews = (continuity_task, viewer_task)
        try:
            verdict, viewer = await asyncio.gather(*reviews)
        finally:
            for task in reviews:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*reviews, return_exceptions=True)
        second_opinion = None
        if (
            getattr(c, "second_critique", None) is not None
            and getattr(c, "second_llm", None) is not None
        ):
            # Shadow mode (README rule 4: no calibration set for whole-film review yet): the second judge's
            # cross-shot findings are recorded next to the primary ones and do not change the outcome.
            try:
                other = shot_review.normalize_style(
                    await c.second_critique(prompt, contacts), shots, aesthetic()
                )
                mine = {
                    (b.get("shot_id"), b.get("rule"))
                    for b in verdict.get("blockers") or []
                }
                theirs = {
                    (b.get("shot_id"), b.get("rule"))
                    for b in other.get("blockers") or []
                }
                second_opinion = {
                    "model": getattr(c.second_llm, "model_name", None),
                    "pass": other.get("pass"),
                    "agreed": sorted(map(str, mine & theirs)),
                    "only_primary": sorted(map(str, mine - theirs)),
                    "only_second": sorted(map(str, theirs - mine)),
                    "blockers": [
                        {
                            "shot_id": b.get("shot_id"),
                            "rule": b.get("rule"),
                            "evidence": str(b.get("evidence"))[:300],
                        }
                        for b in other.get("blockers") or []
                    ],
                }
            except (VideoError, ValueError, KeyError, TypeError) as error:
                second_opinion = {"error": str(error)[:200]}
        verdict["viewer"] = viewer
        if viewer["blockers"]:
            verdict["blockers"] = verdict["blockers"] + viewer["blockers"]
            verdict["pass"] = False
        verdict["reviewer_model"] = getattr(llm, "model_name", None)
        ledger.append(
            {
                "round": len(ledger) + 1,
                "key": key,
                "pass": verdict["pass"],
                "blockers": verdict["blockers"],
                "at": time.time(),
            }
        )
        verdict["round"] = len(ledger)
        counted = sum(1 for r in ledger if not r.get("early"))
        if not verdict["pass"]:
            verdict["rounds_left"] = max(0, MAX_FILM_REVIEWS - counted)
            if counted >= MAX_FILM_REVIEWS:
                verdict["next"] = (
                    "Whole-film review limit reached. Fix what you clearly can, then call submit_film: the film goes to human review "
                    "and these remaining findings are listed for the admin."
                )
        session.state["film_reviews"][key] = verdict
        session.persist()
        # 整片审查也进版本账本：被它点名过的镜头版本，不能再被"回退到最近通过版本"选中。
        by_shot = {}
        for blocker in verdict.get("blockers") or []:
            sid = blocker.get("shot_id")
            if sid:
                by_shot.setdefault(sid, []).append(blocker.get("rule"))
        for sid in session.state.get("shot_reviews") or {}:
            current = (director.state["previews"].get(sid) or {}).get("identity")
            rules = by_shot.get(sid, [])
            session.note_version_verdict(sid, "film", current, not rules, rules)
        if second_opinion is not None:
            session.state.setdefault("film_second_opinions", {})[key] = (
                second_opinion  # not shown to the author
            )
        record_decision(
            session.folder,
            "reviews.film",
            decision="pass" if verdict["pass"] else "fail",
            round=verdict["round"],
            second_opinion=second_opinion,
            blockers=[
                {
                    "shot_id": b.get("shot_id"),
                    "rule": b.get("rule"),
                    "evidence": str(b.get("evidence"))[:300],
                }
                for b in verdict.get("blockers") or []
            ],
        )
        return verdict

    async def submit_film():
        key = session.film_key()
        verdict = session.state.get("film_reviews", {}).get(key)
        rounds = sum(
            1 for r in session.state.get("film_review_ledger", []) if not r.get("early")
        )
        if not verdict:
            raise VideoError("run review_film on the current shots first")
        if (
            session.state.get("combined_film_review")
            and session.state.get("selected_film_review_key") != key
        ):
            raise VideoError(
                "the current cut must be selected by the combined review coordinator"
            )
        # film_review_waived: every shot the review flagged has no review left (stages/parallel.py); the findings go to the admin.
        if (
            not verdict.get("pass")
            and rounds < MAX_FILM_REVIEWS
            and session.state.get("selected_film_review_key") != key
            and session.state.get("film_review_waived") != key
        ):
            raise VideoError(
                f"review_film found blockers (round {rounds} of {MAX_FILM_REVIEWS}); resolve them and review again"
            )
        # After the round limit the film goes to the human gate with its open findings.
        # Shot-level notes (accepted_with_issues, technical_handoff, ...) stay; the whole-film findings replace only the
        # previous whole-film findings (bench v6 11-06: the handoff notes with their technical issues were overwritten).
        kept = [a for a in session.state.get("admin_attention") or [] if a.get("kind")]
        session.state["admin_attention"] = kept + (
            []
            if verdict.get("pass")
            else [{**b, "kind": "film_review"} for b in verdict.get("blockers", [])]
        )
        from ...core.progress import emit_progress, make_export_progress

        sound_llm = getattr(c, "sound_llm", None)
        if sound_llm is not None:
            # The pictures are final: the agent writes the score now (sound/compose.py); it never blocks the export.
            from ...sound.compose import compose

            emit_progress("agent_film", 0.88, "正在为成片编排背景配乐")
            try:
                await compose(
                    session.folder,
                    director.effective_story(),
                    director.state.get("previews") or {},
                    sound_llm,
                    log=session.log,
                )
            except Exception as error:
                session.log(
                    "sound_compose_error",
                    error=f"{type(error).__name__}: {error}"[:300],
                )
        from ..export import export
        from ..review_package import build

        if export_fn is not None:
            result = await asyncio.to_thread(export_fn, session.folder)
        else:
            export_cb = make_export_progress(
                "agent_film", 0.89, 0.99, prefix="成片导出："
            )
            result = await asyncio.to_thread(
                export, session.folder, on_progress=export_cb
            )
        package = build(session)
        session.state.update(
            status="film_ready_for_human_review",
            accepted_film_key=key,
            film_versions=session.state.get("film_versions", 0) + 1,
        )
        session.persist()
        return {
            "status": session.state["status"],
            "video": result.get("video"),
            "review_package": package["path"],
            "next": "Stop. Human reviewers watch the film; their frame notes may reopen specific shots later.",
        }

    return {"film_review": film_review, "submit_film": submit_film}
