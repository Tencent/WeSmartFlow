"""Write and patch a shot's source (write_canvas, patch_canvas); the film freeze after the review limit."""

from __future__ import annotations

import re

from ..... import VideoError
from ...render.canvas import identity
from .common import (
    HANDOFF_VERSIONS,
    MAX_FILM_REVIEWS,
    MAX_VERSIONS_PER_SHOT,
    handoff_shot,
)
from ...core import versions
from ...plugins import record_decision
from .convergence import exhausted_preview_timeout


def _closest_line(old_text, source, occurrences):
    """没命中时把当前源码里最接近的一行摆出来。

    工人拿着旧版本的行去 patch，只被告知"occurs 0 times"时只能猜；制造业那门 shot2 就这样连续失败 6 次、
    被循环守卫停掉。给一行候选，它就能把 old 换成真的那一行。
    """
    if occurrences:
        return ""
    import difflib

    lines = [line.rstrip() for line in source.splitlines() if line.strip()]
    pool = [line.strip() for line in lines]
    # 多行 old 里挑最长的一行去比：拿整块和单行比相似度，几乎必然匹配不上
    probe = max(
        (part.strip() for part in str(old_text).splitlines() if part.strip()),
        key=len,
        default="",
    )
    rows = []
    for hit in difflib.get_close_matches(probe, pool, n=3, cutoff=0.3) if probe else []:
        for line in lines:
            if line.strip() == hit:
                rows.append(line)
                break
    if not rows and probe:
        # 相似度全低于阈值时，退一步：给出含 old 里最长单词的那几行
        words = [
            word
            for word in probe.replace("(", " ")
            .replace(")", " ")
            .replace(",", " ")
            .split()
            if len(word) > 3
        ]
        if words:
            rows = [line for line in lines if words[0] in line][:3]
    if not rows:
        return ""
    body = "\n".join(f"    {row}" for row in rows)
    return (
        "\nThe old text must be copied verbatim from the current source, indentation included."
        "\nClosest lines in the current source:\n"
        + body
        + "\nCopy one of these lines, or include more surrounding lines so the old text occurs exactly once."
    )


def build(c):
    session, director = c.session, c.director

    def film_frozen():
        # After the whole-film review limit, shots are frozen: submit and let
        # the admin decide. Admin notes reopen shots explicitly.
        limit = MAX_FILM_REVIEWS
        if session.state.get("combined_film_review"):
            from ..combined_review import MAX_ROUNDS

            limit = MAX_ROUNDS
        return (
            session.state.get("phase") == "film"
            and sum(
                1
                for r in session.state.get("film_review_ledger", [])
                if not r.get("early")
            )
            >= limit
            and not session.open_feedback()
        )

    def write(shot_id, source, layout_plan=None):
        if layout_plan is not None and (
            not isinstance(layout_plan, str) or len(layout_plan) > 4000
        ):
            raise VideoError(
                "layout_plan must be a concise string of at most 4000 characters"
            )
        result = _write(shot_id, source, "write_canvas")
        if layout_plan:
            session.state.setdefault("layout_plans", {})[shot_id] = {
                "identity": result["identity"],
                "plan": layout_plan,
                "verified": False,
            }
            session.persist()
        return result

    def _write(shot_id, source, via):
        if film_frozen():
            raise VideoError(
                "the whole-film review limit is reached, so shots can no longer be changed. Call submit_film now; "
                "the remaining findings go to the admin, whose frame notes can reopen shots."
            )
        if not session.drawing_allowed(shot_id):
            if session.contract_blockers() or session.state.get("planning_handoff"):
                raise VideoError(
                    "合同/分镜尚有未解决的阻塞，禁止用重画修复上游问题。先看 board-report.json，回合同/分镜更正并独立重审。"
                )
            raise VideoError(
                "plan the whole film first: write_storyboard (every shot: heading, regions, formulas, timed sequence, "
                "color_links, live_values, key_frames, visual_states for new runs; 画数据图形时还要写 data 声明：数独给 grid 与 answer，"
                "分项给 parts 与 total，表格给 rows 与 total_row) and get review_storyboard to pass; "
                "then write drawing code that follows it"
            )
        shot = session.selected_shot(shot_id)
        from .convergence import runnable_shots

        if not runnable_shots([shot_id], session.state):
            raise VideoError(
                f"{shot_id} 已转人工，停止自动修改；保留当前候选和未解决问题，等待明确的新处理意见。"
            )
        from ...robust.waf import violations, message

        found = violations(source) if isinstance(source, str) else []
        if found:
            raise VideoError(message(found))
        # 11-14 (T1): ask for a colour the canvas can paint *before* the frame is drawn — an unpaintable colour
        # is dropped silently and the previous one is kept (soap2 drew black oil chains for 49 versions).
        if isinstance(source, str):
            from .colours import colour_error

            bad_colour = colour_error(source)
            if bad_colour:
                raise VideoError(bad_colour)
        board_keys = shot.get("board_key_frames")
        if (
            not board_keys
            and isinstance(source, str)
            and not re.search(r"\bconst\s+KEY_FRAMES\s*=", source)
        ):
            raise VideoError(
                'declare the review moments at the top of the source: const KEY_FRAMES = [[seconds, "what is fully shown"], ...] '
                "(3–6 moments, each when its elements and subtitle are fully on screen; cover every must_see item). "
                "Review frames are taken exactly there."
            )
        board = session.storyboard_entry(shot_id)
        if (board or {}).get("visual_states"):
            from ...render.canvas import validate_source
            from ..storyboard import validate_source_frame_plan

            parsed = validate_source(source)
            keys = parsed.get("key_frames")
            if keys is None and board_keys and not parsed.get("key_frames_declared"):
                keys = board_keys
            validate_source_frame_plan(shot_id, shot["duration"], board, keys)
        # 11-15: a runaway guard, not a policy. Every path that makes a new version goes through here.
        # 按"这一次运行"计数：账本跨运行累积，拿总数卡会把一个跑过几轮的镜头直接钉死。
        base = (session.state.get("run_version_base") or {}).get(shot_id, 0)
        total = len((session.state.get("versions") or {}).get(shot_id) or []) - base
        # 管理员意见只给"这条意见之后 10 版"的机会：给了方向还改不出来，就还是转人工，
        # 否则"有意见就豁免"会漏出 s6 那种 143 版（fb-2 一直 open，于是一直改）。
        note_rows = [
            row
            for row in (session.state.get("admin_feedback") or [])
            if row.get("shot_id") == shot_id and row.get("status") == "open"
        ]
        all_versions = (session.state.get("versions") or {}).get(shot_id) or []
        reopened = any(
            len(
                [
                    v
                    for v in all_versions
                    if (v.get("at") or 0) >= (note.get("created_at") or 0)
                ]
            )
            < 10
            for note in note_rows
        )
        if not reopened and (total >= HANDOFF_VERSIONS or note_rows):
            # 11-17：到 15 版还没过就转人工，把"最近一版 + 审片意见 + 具体改法"一起交给管理员，
            # 不再让 agent 无限磨（s6 为了"取走令牌"改了 143 版）。
            row = handoff_shot(session, director, shot_id)
            raise VideoError(
                f"{shot_id} 已改 {total} 版仍未过审，转人工处理：{row['suggestion']}。"
                "请把这条连同审片意见交给管理员（按意见改 / 简化要求 / 明确接受），不要继续自动修改这一镜。"
            )
        if total >= MAX_VERSIONS_PER_SHOT and not reopened:
            raise VideoError(
                f"{shot_id} has been rewritten {total} times in this session; that is churn, not iteration. "
                "Stop changing it: film_status to see what the gate still wants, and if the same finding keeps "
                "coming back, report it (it may be the contract, the review budget, or a check that cannot be "
                "satisfied) instead of writing another version."
            )
        current = director.state["components"].get(shot_id, {})
        repeats = session.state.setdefault("unchanged_writes", {})
        if current.get("source") == source and current.get("identity") == identity(
            shot, source
        ):
            # A "revision" that resends the current bytes would silently reuse the
            # old preview and review. Say so, and give the next step for that
            # exact version from the agent's own saved state.
            key = current["identity"]
            repeats[shot_id] = repeats.get(shot_id, 0) + 1
            session.persist()
            preview = director.state["previews"].get(shot_id, {})
            verdict = session.state["shot_review_history"].get(key)
            if preview.get("identity") != key:
                step = exhausted_preview_timeout(session.state, shot_id, key) or (
                    'it has not been previewed yet: call render_preview("'
                    + shot_id
                    + '") to see it'
                )
            elif not preview.get("technical_pass"):
                step = (
                    "the current technical check failed: "
                    + " / ".join(
                        f"[{row.get('kind')}] {str(row.get('evidence') or '')[:220]}"
                        for row in (preview.get("layout_issues") or [])[:4]
                    )
                    + "; change the source to fix these measured issues, then render_preview again; this version is not eligible for review"
                )
            elif verdict is None:
                step = (
                    'it is previewed but not reviewed: call review_preview("'
                    + shot_id
                    + '") or change the source'
                )
            elif session.open_feedback(shot_id):
                step = (
                    "admin feedback is open on this shot: change the source to address it ("
                    + " / ".join(
                        f["note"][:120] for f in session.open_feedback(shot_id)
                    )
                    + ")"
                )
            elif verdict.get("pass"):
                step = (
                    "this prototype candidate already passed its shot review: stop this worker; whole-film approval is separate"
                    if session.state.get("prototype_scope")
                    else "it already passed its review: move on to another shot or review_style"
                )
            else:
                step = (
                    "its review failed on: "
                    + " / ".join(
                        row["evidence"][:160] for row in verdict.get("blockers", [])[:3]
                    )
                    + "; change the source to address that"
                )
            raise VideoError(
                f"source unchanged: this is already the current version of {shot_id} (identity {key[:16]}), "
                f"sent identically {repeats[shot_id]} time(s) in a row — 0 lines differ from the current source, so nothing "
                f"was changed. The earlier write succeeded; {step}."
            )
        repeats.pop(shot_id, None)
        previous = current.get("source")
        key = director.write_component(shot_id, source)
        if session.state.get("phase") != "film":
            session.state["status"] = "crafting_style_shots"
        elif session.state["status"] == "film_ready_for_human_review":
            session.state["status"] = "producing_film"
        version = versions.record_write(
            session.state, shot_id, key, source, previous, via
        )
        result = {"identity": key, "version": version["n"], "next": "render_preview"}
        if version.get("rewrite"):
            # Visible in the trace; a rewrite is how earlier fixes get lost (11-04 vla s1 v10).
            result["rewrite_note"] = (
                f"This write replaced {version['changed']:.0%} of the lines. If you only meant to fix a few problems, use patch_canvas: "
                "a full rewrite loses positions and relations that were already right (render_preview will report lost relations)."
            )
            record_decision(
                session.folder,
                "stages.tools.source",
                shot_id=shot_id,
                identity=key,
                decision="rewrite",
                version=version["n"],
                changed=version["changed"],
                via=via,
            )
        session.persist()
        return result

    def patch(shot_id, edits):
        # Small fixes (move a label, change a size) without resending the whole source.
        current = director.state["components"].get(shot_id, {}).get("source")
        if not current:
            raise VideoError(f"{shot_id} has no source yet; write_canvas first")
        if not isinstance(edits, list) or not edits:
            raise VideoError(
                'edits must be a non-empty list of {"old": exact text, "new": replacement}'
            )
        source = current
        for i, e in enumerate(edits):
            old_text = e.get("old") if isinstance(e, dict) else None
            if not isinstance(old_text, str) or not old_text:
                raise VideoError(
                    f'edit {i}: "old" must be exact text copied from the current source'
                )
            new_text = str(e.get("new", ""))
            if new_text == old_text:
                # 11-11 P&NP s1: 工人连发 6 次"把右下宫的 7 改成 6"，每次都把原文抄进 old 和 new，
                # 结果源码一字未变，工具只在最后说"没变化"。这里当场点名。
                raise VideoError(
                    f'edit {i}: "old" and "new" are the same text, so this edit changes nothing: {old_text[:60]!r}. '
                    "Write the new text you actually want (a different number, a shorter label, moved coordinates)."
                )
            n = source.count(old_text)
            if n != 1:
                raise VideoError(
                    f'edit {i}: "old" occurs {n} times in the current source of {shot_id}; '
                    "it must occur exactly once (include more surrounding text)"
                    + _closest_line(old_text, source, n)
                )
            source = source.replace(old_text, new_text, 1)
        return _write(shot_id, source, "patch_canvas")

    return {"film_frozen": film_frozen, "write": write, "patch": patch}
