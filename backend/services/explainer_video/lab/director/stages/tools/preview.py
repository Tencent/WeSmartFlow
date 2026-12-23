"""render_preview: real render, programmatic checks, failure counting and budget refresh."""

from __future__ import annotations

import asyncio
import subprocess
import time

from ..... import VideoError
from ...plugins import record_decision
from ...render.canvas import identity
from .common import MAX_TECHNICAL_FAILURES, compact_issues, observed, stuck_message
from .convergence import exhausted_preview_timeout, repeat_preview
from ...core import versions
from ...reviews import ladder


def _states(preview):
    """Review-moment states of a stored preview (in memory, else its worker-result.json)."""
    import json
    from pathlib import Path

    if not preview:
        return None
    states = (preview.get("worker") or {}).get("states")
    if states is None and preview.get("directory"):
        path = Path(preview["directory"]) / "worker-result.json"
        try:
            states = json.loads(path.read_text()).get("states")
        except (OSError, ValueError):
            states = None
    return states


def _source(directory):
    from pathlib import Path

    try:
        return (Path(directory) / "component.js").read_text() if directory else None
    except OSError:
        return None


def evidence_after_render(session, shot_id, p, prev, source, result):
    """Version bookkeeping, the scene record for the author, and relations lost against the previous and the best version."""
    from ...perceive.evidence import compact_scene
    from ...checks.relations import compare_versions, source_diff

    kinds = (
        {i.get("kind", "layout") for i in p.get("layout_issues") or []}
        | ({"overflow"} if p.get("overflow") else set())
        | ({"caption"} if p.get("caption_issues") else set())
    )
    row = versions.note_preview(
        session.state,
        shot_id,
        p["identity"],
        technical_pass=p["technical_pass"],
        kinds=kinds,
        directory=p.get("directory"),
    )
    if row:
        result["version"] = row["n"]
    states = (p.get("worker") or {}).get("states")
    scene = compact_scene(states, source)
    if scene:
        result["scene"] = scene
    if not row:
        return
    compared = []
    if prev and prev.get("identity") != p["identity"]:
        compared.append(
            (
                "previous",
                versions.number(session.state, shot_id, prev["identity"]),
                prev.get("directory"),
                _states(prev),
            )
        )
    best = versions.best(session.state, shot_id, before=row["n"])
    if best and best.get("directory") and not any(c[1] == best["n"] for c in compared):
        compared.append(
            (
                "best",
                best["n"],
                best["directory"],
                _states({"directory": best["directory"]}),
            )
        )
    lost = []
    for role, n, directory, old_states in compared:
        if not old_states:
            continue
        old_source = _source(directory)
        for item in compare_versions(old_states, states, old_source, source)[:3]:
            lost.append(
                {
                    "compared_with": f"{role} version {n}",
                    "evidence": item["evidence"],
                    "diff": source_diff(old_source, source, 30),
                }
            )
    if lost:
        result["relations_lost"] = lost[:4]
        result["relations_note"] = (
            "Advice (not a failed check): an earlier version had these objects touching or one inside the other, and this one does not. "
            "If that relation is intended, restore it: compute the position of the held/attached object from the point the other component returns "
            "(anchor principle in component_api), and compare with the diff shown."
        )
        record_decision(
            session.folder,
            "checks.relations",
            shot_id=shot_id,
            identity=p["identity"],
            decision="relation_lost",
            version=row["n"],
            lost=[x["evidence"] for x in lost[:4]],
        )


# What each A.layout(...) field is (mirrors canvas_host layoutOf). Bench kakeya v6 11-06: s7 read
# A.layout("timeline").line.x0 / .y; line is the array [x0, x1, y], so both were undefined, every render crashed on NaN,
# and two conversations retried 6 times each without finding the field. Kept here (not in the host) so the hint does
# not change render identities.
LAYOUT_FIELDS = {
    "hero": "stage box, side box, divider (one number: x)",
    "hero-wide": "stage box, strip box",
    "compare": "panels (array of boxes), titles (array of [x, y]), baseline (one number: y), scale (text)",
    "timeline": "line = [x0, x1, y], an array of THREE numbers: read line[0], line[1], line[2] (line.x0, line.x1, line.y are undefined); above box, below box",
    "inset": "main box, lens {x, y, r}, note box",
    "quadrant": "center [x, y], cells (array of 4 boxes), xAxis [x0, y, x1, y], yAxis [x, y0, x, y1]",
    "cycle": "center [x, y], r (one number), points (array of [x, y]), side box",
    "flow": "boxes (array of boxes), y (one number)",
}


def layout_hint(error, source):
    """A NaN/undefined crash in a source that uses A.layout: name the shape of every field of the layouts it uses."""
    import re

    if "NaN" not in error and "undefined" not in error:
        return ""
    names = [
        n
        for n in dict.fromkeys(re.findall(r'A\.layout\(\s*["\']([\w-]+)["\']', source))
        if n in LAYOUT_FIELDS
    ]
    if not names:
        return ""
    return (
        " | A.layout fields in this source — "
        + "; ".join(f'A.layout("{n}"): {LAYOUT_FIELDS[n]}' for n in names)
        + '. A "box" is [x0, y0, x1, y1] and also reads as .x0 .y0 .x1 .y1 .cx .cy .w .h .left .top .right .bottom .width .height; any other array is read by index only. '
        "Check every field you read from the layout against this list."
    )


FOCUSED_RENDERS = 6  # renders for a focused fix of a shot kept with content errors (stages/parallel.py)
REOPEN_RENDERS = 6  # renders for a passed shot reopened by the whole-film review


def build(c):
    session, director, capture_fn = c.session, c.director, c.capture_fn
    preview_locks = {}

    async def preview(shot_id):
        async with preview_locks.setdefault(shot_id, asyncio.Lock()):
            return await render(shot_id)

    async def render(shot_id):
        shot = session.selected_shot(shot_id)
        source = director.state["components"].get(shot_id, {}).get("source")
        if not source:
            raise VideoError(f"{shot_id} has no source yet; write_canvas it first")
        # 11-14 (T1): a colour the canvas cannot paint is dropped silently (strokeStyle keeps the previous value).
        from .colours import colour_error

        bad_colour = colour_error(source)
        if bad_colour:
            raise VideoError(f"{shot_id}: {bad_colour}")
        failures = session.state.setdefault("technical_failures", {})
        row = failures.get(shot_id) or {"count": 0, "identities": []}
        if row["count"] >= MAX_TECHNICAL_FAILURES:
            raise VideoError(stuck_message(shot_id, row))
        key = identity(shot, source)
        refusal = exhausted_preview_timeout(session.state, shot_id, key)
        if refusal:
            raise VideoError(refusal)
        fixing = (session.state.get("focused_fix") or {}).get(shot_id)
        if fixing and fixing.get("active"):
            if fixing["renders"] >= FOCUSED_RENDERS:
                raise VideoError(
                    f"the focused fix of {shot_id} has used its {FOCUSED_RENDERS} renders. Stop: the version with the "
                    "fewest blockers will be kept and its open errors go to the admin."
                )
            fixing["renders"] += 1
            session.persist()
        reopened = (session.state.get("reopened") or {}).get(shot_id)
        if reopened:
            # A shot that had passed and was sent back by the whole-film review gets a short rework (bench determinant v8
            # 11-07: s5 passed at 13 min, was reopened for a caption nuance and redrawn for 17 more minutes, 31 renders).
            if reopened["renders"] >= REOPEN_RENDERS:
                raise VideoError(
                    f"{shot_id} had passed and was reopened by the whole-film review; its rework budget "
                    f"({REOPEN_RENDERS} renders) is used up. Stop: the version that passed will be kept and the "
                    "whole-film findings go to the admin."
                )
            reopened["renders"] += 1
            session.persist()
        started = time.time()
        try:
            p = await asyncio.to_thread(capture_fn, session.folder, shot, source)
        except VideoError as error:
            text = str(error) + layout_hint(str(error), source)
            session.state.setdefault("last_render_error", {})[shot_id] = text[:600]
            session.persist()
            raise VideoError(text) from None
        except subprocess.TimeoutExpired as error:
            # Maths batch 11-07 ug-clt s3: draw() recomputed a double convolution integral over 200 points on every frame;
            # the worker timed out 58 times, reported as "could not use these arguments", and the author kept re-rendering.
            slow = session.state.setdefault("render_timeouts", {})
            slow[shot_id] = slow.get(shot_id, 0) + 1
            attempts = session.state.setdefault(
                "render_timeout_attempts", {}
            ).setdefault(shot_id, {})
            attempts[key] = attempts.get(key, 0) + 1
            text = (
                f"render_preview timed out after {int(error.timeout or 0)} s "
                f"(timeout {slow[shot_id]} for {shot_id}); the worker did not finish measuring this version. "
                "Check renderer load and, if a serial render also times out, inspect per-frame work in draw(ctx, t). "
                "Move repeated heavy calculations out of draw or use a shared, bounded calculation. "
                "Use completed render findings to decide what to change."
            )
            hint = exhausted_preview_timeout(session.state, shot_id, key)
            if hint:
                text += " " + hint
            session.state.setdefault("last_render_error", {})[shot_id] = text[:600]
            if slow[shot_id] >= 3:
                row = failures.setdefault(shot_id, {"count": 0, "identities": []})
                row["count"] += 1
            session.persist()
            raise VideoError(text) from None
        session.state.get("render_timeout_attempts", {}).get(shot_id, {}).pop(key, None)
        session.state.get("last_render_error", {}).pop(shot_id, None)
        render_seconds = round(time.time() - started, 2)
        from ...checks.factcheck import screen_issues

        evidence = getattr(session, "fact_evidence", None) or {
            "plain": [],
            "counts": [],
            "percents": [],
            "years": set(),
        }
        from ...checks.data import declared_numbers

        declared = (
            session.declared_data(shot_id)
            if hasattr(session, "declared_data")
            else shot.get("data")
        )
        declared_nums = declared_numbers(declared)
        if declared_nums:
            # 声明过的数就是有出处：图上写 73% 而声明里就是 73，不该报"没有来源"。
            evidence = {
                **evidence,
                "counts": list(evidence.get("counts") or []) + declared_nums,
                "percents": list(evidence.get("percents") or []) + declared_nums,
            }
        unbacked = screen_issues(
            (p.get("worker") or {}).get("states"),
            shot.get("captions"),
            evidence,
            shot_id=shot_id,
        )
        if unbacked:
            # A figure or date on screen that no cited source gives fails like a layout problem.
            p = {
                **p,
                "layout_issues": unbacked + list(p.get("layout_issues") or []),
                "technical_pass": False,
                "unsupported_numbers": unbacked,
            }
        from ...checks.data import declaration_issues

        if isinstance(declared, dict) and declared.get("kind"):
            wrong = declaration_issues(declared)
            if wrong:
                # 声明了数据就按声明算：数独行列宫冲突、分项加不满、表格合计对不上，都在这拦下，
                # 不必等审片员看 18 个版本（P&NP s1 的真错）。
                p = {
                    **p,
                    "layout_issues": list(p.get("layout_issues") or []) + wrong,
                    "technical_pass": False,
                    "data_issues": wrong,
                }
        from ...checks.contract import contract_symbol_issues

        unspoken = contract_symbol_issues((p.get("worker") or {}).get("states"), shot)
        if unspoken:
            # 11-11 管理员：节拍写到的符号画面里没有（s6 的 x₀/x₁），不必等审片员发现。
            p = {
                **p,
                "layout_issues": list(p.get("layout_issues") or []) + unspoken,
                "contract_issues": unspoken,
            }
        from ...checks.geometry import relation_issues

        comp = relation_issues((p.get("worker") or {}).get("states"), shot)
        if comp:
            # 11-16：主视觉太小、大片空白、空框，以及 storyboard 里声明过的几何关系。
            # 这些是程序能算的东西，不该让看图模型每轮指出一次；不通过就不送审。
            p = {
                **p,
                "layout_issues": list(p.get("layout_issues") or []) + comp,
                "composition_issues": comp,
                "technical_pass": False,
            }
        from ..storyboard import completion_evidence_issues, formula_evidence_issues

        entry = session.storyboard_entry(shot_id)
        states = (p.get("worker") or {}).get("states")
        unobserved = completion_evidence_issues(entry, states)
        if getattr(session, "course_materials", None):
            unobserved += formula_evidence_issues(entry, states)
        if unobserved:
            p = {
                **p,
                "layout_issues": list(p.get("layout_issues") or []) + unobserved,
                "technical_pass": False,
                "completion_issues": unobserved,
            }
        from ...checks.findings import normalize

        from ...core.relation_progress import observe as observe_relations

        requirements = list(shot.get("geometry") or []) + list(
            shot.get("model_relations") or []
        )
        relation_report = observe_relations(
            session.state,
            shot_id,
            p["identity"],
            requirements,
            (p.get("worker") or {}).get("relation_observations") or [],
        )
        p["relation_progress"] = relation_report
        from ...checks.model_relations import feedback as binding_feedback

        p["binding_feedback"] = binding_feedback(
            shot.get("model_relations") or [],
            (p.get("worker") or {}).get("states") or [],
            (p.get("worker") or {}).get("relation_observations") or [],
        )
        missing = [
            {
                "kind": "relation_evidence_missing",
                "requirement_id": row["id"],
                "severity": "blocker",
                "evidence": f"关系 {row['id']} 在本版没有实际采样证据；不能把缺测当通过。检查合同时间窗与实际绘图绑定。",
            }
            for row in relation_report["current"]
            if not row["samples"]
        ]
        if missing:
            p["layout_issues"] = list(p.get("layout_issues") or []) + missing
            p["technical_pass"] = False
        if relation_report["regressions"]:
            p["layout_issues"] = (
                list(p.get("layout_issues") or []) + relation_report["regressions"]
            )
            p["technical_pass"] = False
        if requirements:
            record_decision(
                session.folder,
                "core.relation_progress",
                shot_id=shot_id,
                identity=p["identity"],
                decision="pass"
                if all(row["status"] == "passed" for row in relation_report["current"])
                else "fail",
                current=relation_report["current"],
                regressions=relation_report["regressions"],
                scope=relation_report["scope"],
            )

        combined = bool(session.state.get("combined_film_review"))
        p["layout_issues"] = normalize(p.get("layout_issues") or [], combined=combined)
        p["raw_technical_pass"] = p["technical_pass"]
        waived = ladder.waivable(session, shot_id, p) or ladder.waived_before(
            session, p
        )
        if combined:
            waived = [
                row
                for row in p["layout_issues"]
                if row["severity"] == "review_required"
            ]
            worker = p.get("worker") or {}
            p["technical_pass"] = bool(
                p["technical_pass"]
                or (
                    waived
                    and len(waived) == len(p["layout_issues"])
                    and worker.get("deterministic", True)
                    and not worker.get("errors")
                    and not p.get("overflow")
                    and not p.get("caption_issues")
                )
            )
            if not p["technical_pass"]:
                waived = []
        if waived:
            session.state.setdefault("waived_identities", {})[p["identity"]] = sorted(
                {i.get("kind") for i in waived}
            )
            # Level 3: the remaining findings are composition/placement proxies; the image reviewers judge them.
            p = {**p, "technical_pass": True, "waived_issues": compact_issues(waived)}
            record_decision(
                session.folder,
                "reviews.ladder",
                shot_id=shot_id,
                identity=p["identity"],
                decision="waive_to_reviewers",
                kinds=sorted({i.get("kind") for i in waived}),
            )
        p["review_eligible"] = p["technical_pass"]
        p["check_status"] = (
            "passed"
            if p["raw_technical_pass"]
            else "review_required"
            if p["review_eligible"]
            else "blocked"
        )
        prev = director.state["previews"].get(shot_id)
        from ...checks.readability import observe

        p["readability"] = observe(session.state, shot_id, p)
        director.state["previews"][shot_id] = p
        director.persist()
        result = {
            key: p.get(key)
            for key in (
                "identity",
                "contact",
                "technical_pass",
                "raw_technical_pass",
                "review_eligible",
                "check_status",
                "motion",
                "overflow",
                "caption_issues",
            )
        } | {
            "relation_progress": relation_report,
            "binding_feedback": p["binding_feedback"],
            "layout_issues": compact_issues(p.get("layout_issues") or []),
            "observed_states": observed(p["worker"]["states"]),
            "readability": p["readability"],
        }
        from ...core.relation_progress import preservation

        result["preserve_relations"] = preservation(
            session.state, shot_id, requirements
        )
        if p.get("unsupported_numbers"):
            result["unsupported_numbers"] = p["unsupported_numbers"]
        fitted = {}
        for st in p["worker"]["states"]:
            for lx in st.get("labels") or []:
                if lx.get("fitted") and lx.get("text") not in fitted:
                    fitted[lx["text"]] = lx["fitted"]
        if fitted:
            # The host moved/shrank these into the safe area (canvas_host text auto-fit); positions in the source are unchanged.
            result["text_auto_fitted"] = [
                {"text": str(t)[:30], **f} for t, f in list(fitted.items())[:6]
            ]
            result["text_auto_fitted_note"] = (
                "These labels crossed the safe area and were moved inside (moved = device px). Fix the source position when convenient; it is not an error."
            )
        if p.get("waived_issues"):
            result["waived_issues"] = p["waived_issues"]
            result["waiver_note"] = (
                "These measurements are available to the combined film reviewer."
                if combined
                else "Escalation level 3: the only remaining findings are composition/placement ones, so this version may go to review_preview. "
                "The two image reviewers see these findings and decide whether they really hurt the frame; fix them if they say so."
            )
        # Timed beats: a beat with no key frame inside its window cannot be judged on its own frame (11-10).
        from ...stages.session import must_see_windows

        windows = must_see_windows(shot.get("must_see"))
        keys = [
            st.get("seconds") for st in p["worker"]["states"] if st.get("key_frame")
        ]
        empty = [
            f"{w[0]:g}–{w[1]:g}s"
            for w in windows
            if w and keys and not any(w[0] - 0.05 <= t <= w[1] + 0.05 for t in keys)
        ]
        if empty:
            result["beats_without_key_frame"] = empty
            result["beats_note"] = (
                "Each beat of the contract is judged only on frames inside its window. Add a KEY_FRAMES entry inside "
                + ", ".join(empty)
                + " at the moment that beat is complete."
            )
        # Text eyes: what each key frame looks like, measured (16×9 picture: █ drawn, ▒ text or light drawing, · empty).
        from ...checks.composition import composition_summary

        frames = composition_summary(p["worker"].get("states"))
        if frames:
            result["composition"] = frames
        evidence_after_render(session, shot_id, p, prev, source, result)
        # 11-18：原来「同一指纹不算新尝试」只跳过计数，既不算失败也不停机，
        # agent 于是把同一份源码反复渲染（s1 同参 10 次）。现在明确停手。
        repeats = session.state.setdefault("repeated_renders", {})
        if p["technical_pass"]:
            repeats.pop(shot_id, None)
        elif row["count"] and repeat_preview(session.state, shot_id, p["identity"]):
            # 第一次同参重渲染仍按「不算新尝试」处理，保留 technical_attempts_left
            # 给作者看；连续重复两次才停机，避免把正常的重取预览判死。
            repeats[shot_id] = repeats.get(shot_id, 0) + 1
            if repeats[shot_id] >= 2:
                session.state.setdefault("stuck_shots", {})[shot_id] = {
                    "reason": "identical_render",
                    "count": row["count"],
                    "last_kinds": row.get("last_kinds") or [],
                }
                result["stop"] = (
                    f"{shot_id} re-rendered the identical source ({p['identity'][:12]}). "
                    "Repeating it cannot fix a programmatic check. Change the layout, "
                    "or let this shot be handed to the admin."
                )
        if p["technical_pass"]:
            failures.pop(shot_id, None)
        elif p["identity"] not in row["identities"]:
            # Count distinct failing versions in a row; a re-render of the same
            # version is not a new attempt.
            kinds = sorted(
                {i.get("kind", "layout") for i in p.get("layout_issues") or []}
                | ({"caption"} if p.get("caption_issues") else set())
                | ({"overflow"} if p.get("overflow") else set())
                | (
                    {"motion"}
                    if not (p.get("motion") or {}).get("pass", True)
                    else set()
                )
            )
            from .convergence import technical_failure_row

            row = technical_failure_row(
                row, p["identity"], kinds, p.get("layout_issues") or []
            )
            failures[shot_id] = row
            if row["count"] >= MAX_TECHNICAL_FAILURES:
                session.state.setdefault("stuck_shots", {})[shot_id] = {
                    "reason": "technical_failures",
                    "count": row["count"],
                    "last_kinds": kinds,
                }
                session.log(
                    "shot_stuck", shot_id=shot_id, count=row["count"], kinds=kinds
                )
                result["stop"] = stuck_message(shot_id, row)
        issue_kinds = sorted(
            {i.get("kind", "layout") for i in p.get("layout_issues") or []}
            | ({"overflow"} if p.get("overflow") else set())
            | ({"caption"} if p.get("caption_issues") else set())
        )
        step = ladder.observe_checks(
            session, shot_id, p["identity"], [] if p["technical_pass"] else issue_kinds
        )
        from ...core.repair import instruction

        result["repair_stage"] = {
            1: "local",
            2: "diagnose",
            3: "restructure",
            4: "stop",
        }[step["level"]]
        result["repair_instruction"] = instruction(
            max([step.get("failed_versions", 0), *step["streak"].values()], default=0)
        )
        if p["review_eligible"]:
            result["next"] = (
                "finish the shot for combined film review"
                if combined
                else "review_preview"
            )
            result["repair_instruction"] = (
                "已通过可读性硬检查，完成本镜。几何与构图提示将交给整片审查。"
                if combined
                else "可以送独立图审。构图测量是待核查线索，不是要求添加填色、网格或文字；"
                "先 review_preview，由图审逐条给当前帧证据，不要只为像素密度继续重画。"
            )
        if step["level"] >= 2 and not p["technical_pass"]:
            result["escalation_level"] = step["level"]
            if step["level"] >= 3:
                result["escalation"] = ladder.restructure_message(
                    shot_id,
                    step,
                    versions.best(
                        session.state,
                        shot_id,
                        before=versions.number(session.state, shot_id, p["identity"]),
                    ),
                )
            else:
                result["escalation"] = (
                    f"Escalation level 2 for {shot_id}: {', '.join(ladder.stuck_kinds(step))} failed on {ladder.DIAGNOSE}+ versions in a row. "
                    "A vision helper looks at this version together with your source and the scene record and names lines and pixels; "
                    "follow it instead of guessing again."
                )
        record_decision(
            session.folder,
            "checks",
            shot_id=shot_id,
            identity=p["identity"],
            decision="pass" if p["technical_pass"] else "fail",
            kinds=issue_kinds,
            render_seconds=render_seconds,
            failures_in_a_row=row["count"],
            ladder_level=step["level"],
            version=versions.number(session.state, shot_id, p["identity"]),
            escalation=(
                "stuck"
                if "stop" in result
                else "budget_refreshed"
                if result.get("budget_refreshed")
                else None
            ),
        )
        if not p["technical_pass"] and "stop" not in result:
            result["technical_attempts_left"] = MAX_TECHNICAL_FAILURES - row["count"]
            kinds = {i.get("kind") for i in p.get("layout_issues") or []} | (
                {"overflow"} if p.get("overflow") else set()
            )
            placement = sorted(
                kinds
                & {
                    "text_over_graphics",
                    "text_collision",
                    "text_out_of_bounds",
                    "overflow",
                    "text_masks_graphics",
                    "text_too_small",
                    "text_cut_by_heading_band",
                }
            )
            if placement:
                # Label placement is the usual cause of repeated renders: let the host place labels instead of guessing coordinates.
                result["how_to_fix"] = (
                    "These are label-placement problems ("
                    + ", ".join(placement)
                    + "). For successive values in one readout, fix when each value is visible. "
                    "For labels meant to be visible together, draw each object label with "
                    'A.label(ctx, text, anchorX, anchorY, {side: "right"}) AFTER drawing the shapes it must avoid; it puts the label in the nearest '
                    "free spot (no lines under it, no other label, inside the region, below the title band, at least 18 px) and adds a short leader. "
                    "Change only the affected lines with patch_canvas instead of rewriting the shot."
                )
        if p["readability"]["repair_strategy"] == "restructure":
            result.pop("how_to_fix", None)
            result["repair_direction"] = (
                "这是信息编排/布局问题，不要只微调坐标。按每个节拍重排：一个主图、相邻标签、独立说明区，"
                "旧节拍整组退出；使用 A.textBlock 先测文字区域，图形和连线不得占用它。"
                "保持必要事实和过程；不通过缩字、长期半透明、挡底色来隐藏重叠。"
                "新出现的可见性问题不能覆盖此前较好的候选。"
            )
        session.persist()
        return result

    return {"preview": preview}
