"""Fine-grained, non-invasive progress reporting across editorial, storyboard, parallel shots, and export.

Uses a task-local ContextVar so stage runners and test doubles keep their exact
signatures while real workflow/revision/export runs stream live 1%-resolution
progress and human-readable sub-stage notes to the UI.
"""

from __future__ import annotations

import logging
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[str, float, str], None]

_REPORTER: ContextVar[Optional[ProgressCallback]] = ContextVar(
    "explainer_progress_reporter", default=None
)
_FLOOR_STATE: ContextVar[Optional[dict[str, Any]]] = ContextVar(
    "explainer_progress_floor", default=None
)

_SHOT_ACTION_LABELS = {
    "inspect_shot": "读取分镜",
    "read_canvas_reference": "查阅画布规范",
    "read_style_source": "参考先行镜头",
    "write_calculation": "推导数值模型",
    "read_calculation_evidence": "核验计算结果",
    "write_canvas": "编写动画代码",
    "patch_canvas": "微调画面代码",
    "render_preview": "沙箱渲染预演",
    "review_preview": "AI 视觉审片",
    "correct_captions": "修订镜头字幕",
}

_EDITORIAL_TOOL_LABELS = {
    "search_sources": "检索权威资料",
    "read_source": "精读来源正文",
    "record_fact": "整理核实事实卡",
    "set_brief": "制定课程大纲",
    "review_brief": "课程编辑审核大纲",
    "set_teaching_model": "建立共享教学模型",
    "write_story": "撰写分镜剧本",
    "patch_story": "精修剧本与读速",
    "review_story": "科学/故事双审中",
    "submit_story": "提交正式剧本",
}

_BOARD_TOOL_LABELS = {
    "write_storyboard": "绘制分镜方案",
    "patch_storyboard": "修订分镜方案",
    "review_storyboard": "独立分镜审校中",
    "select_style_shots": "选定代表试画镜头",
}


@contextmanager
def bind_progress(
    report: Optional[ProgressCallback], *, stage_override: Optional[str] = None
):
    """Bind a report(stage, fraction, note) callback for the current async task tree."""
    if report is None:
        yield
        return
    floor_box = {
        "lock": threading.Lock(),
        "stage": None,
        "fraction": 0.0,
        "stage_override": stage_override,
    }
    t_rep = _REPORTER.set(report)
    t_flr = _FLOOR_STATE.set(floor_box)
    try:
        yield
    finally:
        _REPORTER.reset(t_rep)
        _FLOOR_STATE.reset(t_flr)


def has_reporter() -> bool:
    return _REPORTER.get() is not None


def emit_progress(
    stage: str, fraction: float, note: str, *, monotonic: bool = True
) -> None:
    """Emit a sub-stage progress update if a reporter is bound."""
    try:
        cb = _REPORTER.get()
        if cb is None:
            return
        frac = max(0.0, min(1.0, float(fraction)))
        floor_box = _FLOOR_STATE.get()
        effective_stage = stage
        if floor_box is not None:
            if floor_box.get("stage_override"):
                effective_stage = str(floor_box["stage_override"])
            if monotonic:
                with floor_box["lock"]:
                    if floor_box["stage"] == effective_stage:
                        frac = max(floor_box["fraction"], frac)
                    floor_box["stage"] = effective_stage
                    floor_box["fraction"] = frac
        cb(effective_stage, round(frac, 4), (note or "").strip()[:200])
    except Exception:  # pylint: disable=broad-except
        logger.debug("progress callback ignored error", exc_info=True)


def make_export_progress(
    stage: str = "export",
    start: float = 0.0,
    end: float = 1.0,
    *,
    prefix: str = "",
    reporter: Optional[ProgressCallback] = None,
) -> Callable[..., None]:
    """Build an export.py `on_progress(step, **detail)` callback safe to call from worker threads."""
    cb = reporter or _REPORTER.get()
    floor_box = _FLOOR_STATE.get() if reporter is None else None
    seen_shots: set[str] = set()

    def _emit_local(local_frac: float, note: str) -> None:
        if cb is None:
            return
        try:
            mapped = start + (end - start) * max(0.0, min(1.0, float(local_frac)))
            effective_stage = stage
            if floor_box is not None:
                if floor_box.get("stage_override"):
                    effective_stage = str(floor_box["stage_override"])
                with floor_box["lock"]:
                    if floor_box["stage"] == effective_stage:
                        mapped = max(floor_box["fraction"], mapped)
                    floor_box["stage"] = effective_stage
                    floor_box["fraction"] = mapped
            cb(effective_stage, round(max(0.0, min(1.0, mapped)), 4), note[:200])
        except Exception:  # pylint: disable=broad-except
            logger.debug("export progress callback ignored error", exc_info=True)

    def on_progress(step: str, **detail: Any) -> None:
        try:
            if step == "render_shots":
                done = int(detail.get("shots_done") or 0)
                total = max(1, int(detail.get("shots_total") or 1))
                shot = str(detail.get("shot") or "").strip()
                ratio = min(1.0, done / total)
                local = 0.05 + 0.68 * ratio
                if shot and shot in seen_shots:
                    note = f"{prefix}已完成 {min(done, total)}/{total} 镜高清编码（{shot}）"
                elif shot:
                    seen_shots.add(shot)
                    note = f"{prefix}正在高清编码第 {min(done + 1, total)}/{total} 镜（{shot}）"
                else:
                    note = f"{prefix}已完成 {min(done, total)}/{total} 镜高清编码"
                _emit_local(local, note)
            elif step == "concat":
                _emit_local(0.78, f"{prefix}正在拼接全部镜头与片头片尾")
            elif step == "sound":
                _emit_local(0.86, f"{prefix}正在合成配乐与双语字幕")
            elif step == "verify":
                _emit_local(0.94, f"{prefix}正在校验音画同步与导出质量")
            elif step == "composed":
                _emit_local(0.99, f"{prefix}成片导出完成，正在收尾")
        except Exception:  # pylint: disable=broad-except
            logger.debug("export progress step ignored error", exc_info=True)

    return on_progress


def report_editorial_progress(session: Any, *, last_tool: str = "") -> None:
    """Compute fine-grained progress (0..1 within agent_story) from EditorialSession state."""
    if not has_reporter():
        return
    try:
        state = getattr(session, "state", None) or {}
        if not isinstance(state, dict):
            return
        status = str(state.get("status") or "")
        sources = state.get("sources") or {}
        read_n = sum(
            1
            for row in (sources.values() if isinstance(sources, dict) else [])
            if isinstance(row, dict) and row.get("status") == "read"
        )
        facts_n = len(state.get("facts") or {})
        brief = state.get("brief")
        brief_reviews = state.get("brief_reviews") or []
        brief_ok = any(isinstance(r, dict) and r.get("pass") for r in brief_reviews)
        model_ok = bool(state.get("teaching_model"))
        story = state.get("story")
        folder = getattr(session, "folder", None)
        draft_exists = False
        if folder:
            try:
                draft_exists = (Path(folder) / "editorial-draft.json").is_file()
            except OSError:
                draft_exists = False
        has_draft = bool(story) or draft_exists
        reviews = state.get("reviews") or {}
        ledger = state.get("review_ledger") or []
        shots_n = (
            len((story or {}).get("shots") or []) if isinstance(story, dict) else 0
        )

        if (
            status == "story_ready_for_visual_development"
            or last_tool == "submit_story"
        ):
            emit_progress("agent_story", 1.0, "剧本双审通过，准备进入分镜设计")
            return

        if last_tool == "review_story" or reviews or ledger:
            frac = min(0.94, 0.84 + 0.03 * min(3, len(ledger)))
            note = "独立科学编辑与故事编辑双审中"
        elif last_tool in ("write_story", "patch_story") or has_draft:
            frac = 0.76 if last_tool == "patch_story" else 0.68
            action_txt = (
                "精修剧本与字幕读速" if last_tool == "patch_story" else "撰写分镜剧本"
            )
            note = f"{action_txt}（{shots_n} 镜）" if shots_n else action_txt
        elif last_tool == "set_teaching_model" or model_ok:
            frac = 0.56
            note = "已建立共享教学模型与数值验算"
        elif last_tool in ("set_brief", "review_brief") or brief:
            frac = 0.50 if brief_ok else 0.43
            note = (
                "课程大纲已审定，准备构建教学模型"
                if brief_ok
                else "正在制定并审核课程大纲"
            )
        else:
            research_ratio = min(
                1.0, (min(read_n, 3) / 3.0) * 0.5 + (min(facts_n, 4) / 4.0) * 0.5
            )
            frac = 0.06 + 0.30 * research_ratio
            action_txt = _EDITORIAL_TOOL_LABELS.get(last_tool, "研究取证")
            note = f"{action_txt}：已读 {read_n} 篇来源、整理 {facts_n} 条事实卡"

        emit_progress("agent_story", frac, note)
    except Exception:  # pylint: disable=broad-except
        logger.debug("report_editorial_progress ignored error", exc_info=True)


def report_board_progress(session: Any, *, last_tool: str = "") -> None:
    """Compute fine-grained progress (0.04..0.52 within agent_style) during storyboard planning."""
    if not has_reporter():
        return
    try:
        state = getattr(session, "state", None) or {}
        if not isinstance(state, dict):
            return
        director = getattr(session, "director", None)
        story = (getattr(director, "state", None) or {}).get("story") or {}
        total = max(1, len(story.get("shots") or [])) if isinstance(story, dict) else 1
        sb = state.get("storyboard") or {}
        sb_n = len(sb.get("shots") or []) if isinstance(sb, dict) else 0
        selected = state.get("selected") or {}

        if last_tool == "select_style_shots" or selected:
            emit_progress(
                "agent_style",
                0.52,
                f"已选定 {len(selected) or 1} 个代表镜头，准备试画定调",
            )
            return
        if last_tool == "review_storyboard":
            emit_progress("agent_style", 0.44, f"独立分镜审校中（共 {total} 镜）")
            return
        ratio = min(1.0, sb_n / total) if sb_n else 0.15
        frac = 0.06 + 0.32 * ratio
        label = _BOARD_TOOL_LABELS.get(last_tool, "规划分镜方案")
        note = (
            f"{label}（已规划 {sb_n}/{total} 镜）"
            if sb_n
            else f"{label}（共 {total} 镜）"
        )
        emit_progress("agent_style", frac, note)
    except Exception:  # pylint: disable=broad-except
        logger.debug("report_board_progress ignored error", exc_info=True)


def report_parallel_shots_progress(
    session: Any,
    scope_ids: Iterable[str],
    *,
    stage: str,
    start: float,
    end: float,
    active_shot: str = "",
    active_action: str = "",
    active_map: Optional[dict[str, str]] = None,
) -> None:
    """Compute weighted per-shot progress across all shots in `scope_ids`."""
    if not has_reporter():
        return
    try:
        ids = list(dict.fromkeys(scope_ids))
        if not ids:
            return
        state = getattr(session, "state", None) or {}
        director_state = (
            getattr(getattr(session, "director", None), "state", None) or {}
        )
        if not isinstance(state, dict) or not isinstance(director_state, dict):
            return
        previews = (
            director_state.get("previews")
            if isinstance(director_state.get("previews"), dict)
            else {}
        )
        components = (
            director_state.get("components")
            if isinstance(director_state.get("components"), dict)
            else {}
        )
        versions = (
            state.get("versions") if isinstance(state.get("versions"), dict) else {}
        )
        shot_reviews = (
            state.get("shot_reviews")
            if isinstance(state.get("shot_reviews"), dict)
            else {}
        )
        handoff = state.get("handoff") if isinstance(state.get("handoff"), dict) else {}
        calcs = (
            state.get("calculations")
            if isinstance(state.get("calculations"), dict)
            else {}
        )
        combined = bool(state.get("combined_film_review")) and not bool(
            state.get("prototype_scope")
        )

        passed_ids: list[str] = []
        handoff_ids: list[str] = []
        scores: list[float] = []

        for sid in ids:
            prev = previews.get(sid) if isinstance(previews.get(sid), dict) else {}
            rev = (
                shot_reviews.get(sid) if isinstance(shot_reviews.get(sid), dict) else {}
            )
            vers = versions.get(sid) if isinstance(versions.get(sid), list) else []
            comp = components.get(sid) if isinstance(components.get(sid), dict) else {}
            is_handoff = sid in handoff and isinstance(handoff.get(sid), dict)
            if combined:
                is_passed = bool(
                    prev.get("technical_pass")
                    and comp.get("identity")
                    and prev.get("identity") == comp.get("identity")
                )
            else:
                is_passed = bool(
                    rev.get("pass")
                    and prev.get("identity")
                    and rev.get("identity") == prev.get("identity")
                )

            if is_passed:
                passed_ids.append(sid)
                scores.append(1.0)
            elif is_handoff:
                handoff_ids.append(sid)
                scores.append(1.0)
            else:
                act = (active_map or {}).get(sid) or (
                    active_action if sid == active_shot else ""
                )
                if act == "review_preview" or rev:
                    score = 0.86
                elif prev.get("technical_pass"):
                    score = 0.78
                elif prev or vers:
                    score = min(0.72, 0.44 + 0.06 * max(1, len(vers)))
                elif act in ("write_canvas", "patch_canvas"):
                    score = 0.30
                elif sid in calcs or act == "write_calculation":
                    score = 0.16
                elif act:
                    score = 0.08
                else:
                    score = 0.02
                scores.append(score)

        avg = sum(scores) / len(scores)
        mapped = start + (end - start) * avg
        done_n = len(passed_ids) + len(handoff_ids)
        total_n = len(ids)

        phase_prefix = "代表镜头试画" if stage == "agent_style" else "逐镜渲染与审片"
        parts = [f"{phase_prefix}（已完成 {done_n}/{total_n} 镜）"]
        if active_shot:
            act_label = _SHOT_ACTION_LABELS.get(
                active_action, active_action or "制作中"
            )
            v_list = (
                versions.get(active_shot)
                if isinstance(versions.get(active_shot), list)
                else []
            )
            v_count = len(v_list)
            ver_suffix = (
                f" v{v_count}"
                if v_count > 0
                and active_action
                in ("render_preview", "review_preview", "patch_canvas")
                else ""
            )
            parts.append(f"{active_shot} {act_label}{ver_suffix}")
        elif passed_ids:
            parts.append(f"已通过 {'/'.join(passed_ids[:4])}")
        emit_progress(stage, mapped, " · ".join(parts))
    except Exception:  # pylint: disable=broad-except
        logger.debug("report_parallel_shots_progress ignored error", exc_info=True)
