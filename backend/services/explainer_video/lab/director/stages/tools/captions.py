"""correct_captions: a science-checked subtitle fix for one shot."""

from __future__ import annotations

import copy
import json
import time

from ..... import VideoError
from .....common import parse_json
from .common import MAX_CAPTION_CORRECTIONS


def build(c):
    session, director, llm, film_frozen = c.session, c.director, c.llm, c.film_frozen

    async def correct_captions(shot_id, captions, reason):
        if film_frozen():
            raise VideoError(
                "the whole-film review limit is reached, so subtitles can no longer be changed. Call submit_film now; "
                "the remaining findings go to the admin."
            )
        shot = session.selected_shot(shot_id)
        fixes = director.state.setdefault("caption_corrections", {})
        done = (fixes.get(shot_id) or {}).get("count", 0)
        if done >= MAX_CAPTION_CORRECTIONS + session.state.get(
            "caption_budget_extensions", {}
        ).get(shot_id, 0):
            raise VideoError(
                f"{shot_id} already had {done} subtitle corrections; stop and report what is still wrong"
            )
        if not isinstance(reason, str) or len(reason.strip()) < 10:
            raise VideoError(
                "reason must say what is scientifically wrong in the current subtitles (at least 10 characters)"
            )
        current = next(
            row for row in director.effective_story()["shots"] if row["id"] == shot_id
        ).get("captions", [])
        if not isinstance(captions, list) or len(captions) != len(current):
            # A correction fixes wording (and timing); it must not silently drop the shot's other subtitles.
            raise VideoError(
                f"{shot_id} has {len(current)} captions; send all {len(current)} (corrected and unchanged ones, in order), "
                f"not {len(captions) if isinstance(captions, list) else 0}. Corrections change wording or timing only."
            )
        candidate = copy.deepcopy(director.effective_story())
        for row in candidate["shots"]:
            if row["id"] == shot_id:
                row["captions"] = captions
        from ..session import validate_story, reading_units

        try:
            validate_story(
                candidate, director.limits()
            )  # same timing / reading-speed rules as the script
        except VideoError as error:
            if "caption" not in str(error):
                raise
            # Show the whole shot's caption timing at once: the shot length is fixed here, so
            # a slow caption must lose words or take time from a neighbour that still fits.
            rows = []
            for i, cap in enumerate(captions):
                if not isinstance(cap, dict) or not all(
                    isinstance(cap.get(k), (int, float)) for k in ("start", "end")
                ):
                    rows.append(f"caption {i}: needs numeric start and end")
                    continue
                span = cap["end"] - cap["start"]
                nz = reading_units(cap.get("zh", ""))
                ne = len(str(cap.get("en", "")).split())
                cz, ce = int(span * 7), int(span * 3.8)
                rows.append(
                    f"caption {i} ({cap['start']}–{cap['end']}s, {span:g}s): {nz:g} zh units / {ne} en words; fits {cz} units / {ce} words"
                    + (" — TOO LONG" if nz > cz or ne > ce else " — ok")
                )
            raise VideoError(
                f"{error}\nAll captions of {shot_id} (the shot stays {shot['duration']}s; captions must fit inside it, in order, without overlap):\n- "
                + "\n- ".join(rows)
                + "\nFix every TOO LONG caption in this one call: cut words (each Chinese character and punctuation mark counts 1), "
                "or move a boundary so it takes time from a neighbour that still fits."
            ) from None
        if session.state.get("combined_film_review"):
            if current == captions:
                raise VideoError(
                    "caption correction did not change the current captions"
                )
            verdict = {"pass": True, "programmatic": True, "review_pending": True}
        else:
            facts = [
                {
                    "id": f,
                    "claim": session.facts.get(f, {}).get("claim"),
                    "limitations": session.facts.get(f, {}).get("limitations"),
                }
                for f in shot.get("fact_ids") or []
                if f in session.facts
            ]
            # Which rows the author actually changed: a correction may only touch the row its reason names. The 11-09 run
            # fixed one row's direction and silently flipped the next row's symbol with it, turning a correct fx into fy.
            changed = [
                i
                for i, (old, new) in enumerate(zip(current, captions))
                if isinstance(new, dict)
                and (
                    str(old.get("zh")) != str(new.get("zh"))
                    or str(old.get("en")) != str(new.get("en"))
                    or old.get("start") != new.get("start")
                    or old.get("end") != new.get("end")
                )
            ]
            prompt = "\n".join(
                [
                    "你是独立科学编辑。制作中发现某镜已审定的字幕有科学问题，agent 提议修改字幕。只判断：新字幕是否科学正确、与已核实事实一致，并且只修正问题而不夸大、不引入新主张。观众只看字幕与画面。",
                    "镜头："
                    + json.dumps(
                        {
                            "shot_id": shot_id,
                            "must_see": shot.get("must_see"),
                            "scientific_boundary": shot.get("scientific_boundary"),
                        },
                        ensure_ascii=False,
                    ),
                    "原字幕：" + json.dumps(shot.get("captions"), ensure_ascii=False),
                    "新字幕：" + json.dumps(captions, ensure_ascii=False),
                    "修改理由：" + reason,
                    "已核实事实：" + json.dumps(facts, ensure_ascii=False),
                    f"程序对比：共 {len(captions)} 条字幕，实际改动的是第 {changed if changed else '（无）'} 条。",
                    "只允许改修改理由点名的那一条：其余条目必须逐字不变。若程序对比显示还改了别的条目，而理由没有为每一条分别说明科学原因，判 pass:false"
                    "（连带修改会把本来正确的符号或方向一起改错，而这类错误在下游极难发现）。",
                    "引用事实卡时必须逐字复制 claim 与 limitations 的原文，不要改写或复述；如果你认为事实卡本身与字幕矛盾，写“事实卡与字幕冲突：<卡 id> 原文是……，而字幕是……”，判 pass:false，不要替事实卡下新结论。",
                    '只返回 JSON：{"pass":true/false,"evidence":"具体理由"}',
                ]
            )
            response = await llm.async_think(
                [{"role": "user", "content": prompt}],
                config={
                    "max_tokens": 6500,
                    "temperature": 0.1,
                    "reasoning_effort": "none",
                },
            )
            if response.is_error or response.finish_reason != "stop":
                raise VideoError("science check unavailable; correction not applied")
            verdict = parse_json(response.content)
            if not isinstance(verdict, dict) or type(verdict.get("pass")) is not bool:
                raise VideoError(
                    "science check returned no decision; correction not applied"
                )
        session.log(
            "caption_correction", shot_id=shot_id, reason=reason, verdict=verdict
        )
        if not verdict["pass"]:
            raise VideoError(
                "science check rejected the corrected subtitles: "
                + str(verdict.get("evidence", ""))[:400]
            )
        fixes[shot_id] = {
            "captions": captions,
            "original": shot.get("captions"),
            "reason": reason,
            "science_check": verdict,
            "reviewer_model": None
            if verdict.get("programmatic")
            else getattr(llm, "model_name", None),
            "count": done + 1,
            "at": time.time(),
        }
        director.persist()
        if (
            session.state.get("phase") == "film"
            and session.state["status"] == "film_ready_for_human_review"
        ):
            session.state["status"] = "producing_film"
        session.persist()
        return {
            "corrected": shot_id,
            "next": f'render_preview("{shot_id}")'
            if verdict.get("programmatic")
            else f'render_preview("{shot_id}") then review_preview; other shots keep their approvals',
        }

    return {"correct_captions": correct_captions}
