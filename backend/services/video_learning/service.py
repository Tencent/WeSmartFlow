"""个性化视频学习核心服务：排队、分段编剧/制作、草稿平滑降级、单镜意见返修与产物服务。"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from models.session import SessionCreate, SessionFile
from repositories import SessionRepository
from services.daily_courses import agent_videos
from services.explainer_video import VideoError
from services.explainer_video.common import _save
from services.explainer_video.lab.director import workflow
from services.explainer_video.lab.director.core import tenant
from services.explainer_video.lab.director.render.sandbox import (
    require_os_sandbox_for_user,
)
from services.usage_meter import bind_usage_session

from . import access, learner_context, micro, postprocess, quick_film, repo

logger = logging.getLogger(__name__)

_TASKS: dict[str, asyncio.Task] = {}
_SEM: Optional[asyncio.Semaphore] = None
_MICRO_SEM: Optional[asyncio.Semaphore] = None
_USER_LOCKS: dict[str, asyncio.Lock] = {}


def _user_lock(user_id: str) -> asyncio.Lock:
    lock = _USER_LOCKS.get(user_id)
    if lock is None:
        lock = asyncio.Lock()
        _USER_LOCKS[user_id] = lock
    return lock


def _micro_sem() -> asyncio.Semaphore:
    global _MICRO_SEM
    if _MICRO_SEM is None:
        raw = os.getenv("MICRO_VIDEO_CONCURRENT", "2").strip() or "2"
        try:
            n = max(1, int(raw))
        except ValueError:
            n = 2
        _MICRO_SEM = asyncio.Semaphore(n)
    return _MICRO_SEM


async def _guard_long_text(text: str, *, user_id: str, label: str) -> None:
    """分片审核长上下文文本（每片 <= 480 字），避免截断绕过内容安全检测。"""
    clean = (text or "").strip()
    if not clean:
        return
    step = 480
    for offset in range(0, len(clean), step):
        chunk = clean[offset : offset + step]
        if chunk.strip():
            await tenant.guard_input_text(
                chunk, user_id=user_id, label=label, explicit=True
            )


STAGE_LABELS = {
    "queued": "排队等待制作",
    "agent_story": "结合你的画像研究与编剧",
    "awaiting_script": "剧本已就绪，等待确认",
    "agent_style": "分镜设计与关键画面验证",
    "agent_film": "逐镜渲染、程序校验与审片",
    "agent_revision": "按你的意见重做指定镜头",
    "export": "合成字幕、配乐与导出成片",
    "done": "制作完成",
}

FILES = {
    "video": ("final.mp4", "video/mp4"),
    "cover": ("cover.jpg", "image/jpeg"),
    "subtitles": ("final.srt", "application/x-subrip"),
}


def root() -> Path:
    from config import DATA_DIR

    path = Path(DATA_DIR) / "user_videos"
    path.mkdir(parents=True, exist_ok=True)
    return path


def lesson_dir(lesson_id: str) -> Path:
    if not lesson_id or not lesson_id.replace("-", "").isalnum() or len(lesson_id) > 64:
        raise VideoError("视频学习任务不存在")
    return root() / lesson_id


def _agent_base(lesson_id: str) -> Path:
    return agent_videos.folder(root(), lesson_id)


def _sem() -> asyncio.Semaphore:
    global _SEM
    if _SEM is None:
        raw = os.getenv("VIDEO_LEARNING_CONCURRENT", "1").strip() or "1"
        try:
            n = max(1, int(raw))
        except ValueError:
            n = 1
        _SEM = asyncio.Semaphore(n)
    return _SEM


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _credits_spent(lesson_id: str) -> int:
    base = _agent_base(lesson_id)
    total = 0
    for rel in (
        ("editorial", "editorial-session.json"),
        ("visual", "visual-session.json"),
    ):
        state = _read_json(base.joinpath(*rel))
        total += int((state.get("budget") or {}).get("credits") or 0)
    micro_task = _read_json(lesson_dir(lesson_id) / "micro-task.json")
    total += int(micro_task.get("credits_spent") or 0)
    quick_task = _read_json(lesson_dir(lesson_id) / "quick-task.json")
    total += int(quick_task.get("credits_spent") or 0)
    return total


def _uses_quick_film(lesson_id: str, lesson: dict[str, Any]) -> bool:
    """判断任务是否走两阶段多镜精讲引擎（quick 与 long 均走此引擎，兼容旧库已有 editorial-session 的历史 quick 任务）。"""
    mode = lesson.get("mode") or ""
    if mode == "long":
        return True
    if mode != "quick":
        return False
    if (lesson_dir(lesson_id) / "quick-plan.json").is_file():
        return True
    if (_agent_base(lesson_id) / "editorial" / "editorial-session.json").is_file():
        return False
    return True


def _quick_film_spec(lesson: dict[str, Any]) -> tuple[tuple[int, int], tuple[int, int]]:
    """根据档位规格返回 (target_shots, shot_dur_range)。"""
    mode = lesson.get("mode") or "quick"
    spec = access.MODE_SPECS.get(mode) or access.MODE_SPECS["quick"]
    prod = spec.get("production") or {}
    shots = prod.get("shots") or [quick_film.MIN_QUICK_SHOTS, 4]
    shot_secs = prod.get("shot_seconds") or ([20, 24] if mode == "long" else [12, 18])
    min_s = quick_film.MIN_QUICK_SHOTS if mode == "quick" else int(shots[0])
    return (min_s, int(shots[1])), (int(shot_secs[0]), int(shot_secs[1]))


def _load_story(lesson_id: str) -> dict[str, Any]:
    ed = _read_json(_agent_base(lesson_id) / "editorial" / "editorial-session.json")
    story = ed.get("story")
    if isinstance(story, dict) and story.get("shots"):
        return story
    draft = _read_json(lesson_dir(lesson_id) / "draft.json")
    if isinstance(draft.get("story"), dict) and draft["story"].get("shots"):
        return draft["story"]
    return draft


def _extract_shots_summary(lesson_id: str) -> list[dict[str, Any]]:
    story = _load_story(lesson_id)
    shots = story.get("shots") or []
    if not shots:
        return []
    pkg: dict[str, Any] = {}
    try:
        pkg = agent_videos.package(root(), lesson_id) or {}
    except Exception:  # pylint: disable=broad-except
        pkg = {}
    pkg_shots = {
        s.get("id"): s for s in (pkg.get("shots") or []) if isinstance(s, dict)
    }
    intro_offset = 0.0
    if isinstance(pkg.get("intro"), dict):
        try:
            intro_offset = float(pkg["intro"].get("duration") or 0.0)
        except (TypeError, ValueError):
            intro_offset = 0.0
    if intro_offset <= 0:
        try:
            from services.explainer_video.lab.director.stages.intro import (
                offset as _intro_offset,
            )

            intro_offset = _intro_offset(
                _agent_base(lesson_id) / "visual" / "candidate"
            )
        except Exception:  # pylint: disable=broad-except
            intro_offset = 0.0
    offset = intro_offset
    out: list[dict[str, Any]] = []
    for idx, shot in enumerate(shots):
        if not isinstance(shot, dict):
            continue
        sid = str(shot.get("id") or f"s{idx + 1}")
        dur = float(shot.get("duration") or 0)
        pinfo = pkg_shots.get(sid) or {}
        frames = [
            f"/api/video-learning/{lesson_id}/frames/{sid}/{i}"
            for i in range(len(pinfo.get("frames") or []))
        ]
        captions = [
            {
                "start": cap.get("start"),
                "end": cap.get("end"),
                "zh": cap.get("zh", ""),
                "en": cap.get("en", ""),
            }
            for cap in (shot.get("captions") or [])
            if isinstance(cap, dict)
        ]
        out.append(
            {
                "id": sid,
                "index": idx + 1,
                "title": shot.get("title")
                or shot.get("new_understanding")
                or f"镜头 {idx + 1}",
                "new_understanding": shot.get("new_understanding") or "",
                "why_here": shot.get("why_here") or "",
                "start": round(offset, 2),
                "end": round(offset + dur, 2),
                "duration": round(dur, 2),
                "captions": captions,
                "status": pinfo.get("status") or ("ready" if frames else "pending"),
                "issues": pinfo.get("issues") or [],
                "frames": frames,
            }
        )
        offset += dur
    return out


def _has_checkpoint(lesson_id: str) -> bool:
    base = _agent_base(lesson_id)
    workdir = lesson_dir(lesson_id)
    return (
        (base / "editorial" / "editorial-session.json").is_file()
        or (base / "visual" / "director-session.json").is_file()
        or (workdir / "micro-task.json").is_file()
        or (workdir / "quick-plan.json").is_file()
        or (workdir / "quick-task.json").is_file()
    )


def _has_shot_sources(lesson_id: str) -> bool:
    ds = _read_json(_agent_base(lesson_id) / "visual" / "director-session.json")
    comps = ds.get("components")
    if not isinstance(comps, dict):
        return False
    return any(
        isinstance(row, dict) and bool((row.get("source") or "").strip())
        for row in comps.values()
    )


def _diagnose_workflow_stop(lesson_id: str, res: dict[str, Any]) -> str:
    """从 workflow 结果与 editorial/visual 检查点提取面向用户的具体失败原因。"""
    status = str(res.get("status") or "unknown")
    reason = str(res.get("reason") or "").strip()
    final = res.get("final") if isinstance(res.get("final"), dict) else {}
    final_detail = str(final.get("detail") or "").strip()
    stuck = [str(s) for s in (res.get("stuck_shots") or []) if s]
    base = _agent_base(lesson_id)

    # 1. 编剧阶段中止：提取工具连续失败或审校阻塞项
    if res.get("stage") in ("editorial", "contract") or (
        not stuck
        and (base / "editorial" / "editorial-session.json").is_file()
        and not _has_shot_sources(lesson_id)
    ):
        ed = _read_json(base / "editorial" / "editorial-session.json")
        streaks = ed.get("tool_failure_streak") or {}
        if isinstance(streaks, dict) and streaks:
            top_tool, top_row = max(
                streaks.items(),
                key=lambda kv: (
                    int((kv[1] or {}).get("n") or 0) if isinstance(kv[1], dict) else 0
                ),
            )
            streak_n = (
                int((top_row or {}).get("n") or 0) if isinstance(top_row, dict) else 0
            )
            err = (
                str((top_row or {}).get("error") or "")[:160]
                if isinstance(top_row, dict)
                else ""
            )
            if streak_n >= 2 or final.get("reason") == "stuck":
                if top_tool == "set_teaching_model":
                    return (
                        f"编剧阶段的教学数学模型数值预检未通过（{err or final_detail[:120]}）。"
                        "已检索资料与大纲已保留，可点击「从断点继续制作」清空卡死对话后重新建模"
                    )
                if err:
                    return (
                        f"编剧阶段在 {top_tool} 连续未通过（{err}）。"
                        "可点击「从断点继续制作」重试，或补充更具体的主题描述"
                    )
        val = ed.get("draft_validation") or {}
        issues = val.get("issues") if isinstance(val, dict) else None
        if isinstance(issues, list) and issues:
            return (
                f"个性化剧本未通过审校：{str(issues[0])[:180]}。"
                "可点击「从断点继续制作」继续修订"
            )
        if final_detail:
            return (
                f"编剧阶段中止（{final_detail[:180]}）。"
                "可点击「从断点继续制作」继续，或微调主题后重试"
            )

    vis = _read_json(base / "visual" / "visual-session.json")
    last_errors = vis.get("last_render_error") or {}
    handoff = vis.get("handoff") or {}

    if stuck:
        timeout_shots = []
        sample_err = ""
        for sid in stuck:
            err = str(last_errors.get(sid) or "")
            if not err and isinstance(handoff.get(sid), dict):
                blockers = handoff[sid].get("blockers") or []
                if blockers and isinstance(blockers[0], dict):
                    err = str(blockers[0].get("evidence") or "")
            if "timed out" in err.lower() or "超时" in err:
                timeout_shots.append(sid)
            if err and not sample_err:
                sample_err = err[:160]
        if timeout_shots:
            return (
                f"以下镜头渲染超时（{len(timeout_shots)}/{len(stuck)}）："
                f"{'、'.join(timeout_shots[:4])}。"
                "可点击「立即导出草稿片」直接查看已有画面，或点击「从断点继续制作」续跑"
            )
        if sample_err:
            return f"以下镜头未通过自动校验（{'、'.join(stuck[:4])}）：{sample_err}"
        return (
            f"以下镜头达到自动迭代上限（{'、'.join(stuck[:4])}），"
            "可尝试导出草稿片或从断点续跑"
        )
    if reason or final_detail:
        return f"制作在 {status} 阶段中止：{(reason or final_detail)[:200]}"
    return f"自动制作中止（{status}）：可点击「从断点继续制作」或简化主题后重试"


def present(lesson: dict[str, Any]) -> dict[str, Any]:
    lid = lesson["id"]
    workdir = lesson_dir(lid)
    has_video = (workdir / "final.mp4").is_file()
    has_cover = (workdir / "cover.jpg").is_file()
    has_subtitles = (workdir / "final.srt").is_file()
    story = _load_story(lid)
    shots = _extract_shots_summary(lid)
    session = SessionRepository().get_by_id(lesson["session_id"])
    node_ids = list(session.node_ids_covered or []) if session else []
    mode_meta = (
        access.MODE_SPECS.get(lesson.get("mode") or "quick")
        or access.MODE_SPECS["quick"]
    )
    style_meta = (
        access.STYLE_SPECS.get(lesson.get("style") or "auto")
        or access.STYLE_SPECS["auto"]
    )
    genre_val = str((lesson.get("learner_profile") or {}).get("genre") or "concept")
    genre_meta = access.GENRE_SPECS.get(genre_val) or access.GENRE_SPECS["concept"]
    problem_solution: Optional[dict[str, Any]] = None
    if genre_meta["id"] == "problem" and lesson["status"] in (
        "ready",
        "draft_ready",
        "awaiting_script",
    ):
        raw_sol = (lesson.get("result") or {}).get("problem_solution") or _read_json(
            workdir / "problem-solution.json"
        )
        if isinstance(raw_sol, dict) and (
            raw_sol.get("final_answer") or raw_sol.get("verified_facts")
        ):
            problem_solution = {
                "final_answer": str(raw_sol.get("final_answer") or ""),
                "python_verified": bool(raw_sol.get("python_verified")),
                "verified_facts": raw_sol.get("verified_facts") or "",
                "intuition_trap": str(raw_sol.get("intuition_trap") or ""),
                "aha_insight": str(raw_sol.get("aha_insight") or ""),
            }
    credits_spent = max(int(lesson.get("credits_spent") or 0), _credits_spent(lid))
    return {
        "id": lid,
        "user_id": lesson["user_id"],
        "session_id": lesson["session_id"],
        "document_id": lesson.get("document_id"),
        "topic": lesson["topic"],
        "title": story.get("title") or lesson["topic"],
        "logline": story.get("logline") or "",
        "mode": lesson.get("mode") or "quick",
        "mode_label": mode_meta["label"],
        "style": lesson.get("style") or "auto",
        "style_label": style_meta["label"],
        "genre": genre_meta["id"],
        "genre_label": genre_meta["label"],
        "problem_solution": problem_solution,
        "confirm_script": bool(lesson.get("confirm_script")),
        "status": lesson["status"],
        "stage": lesson.get("stage") or "",
        "stage_label": STAGE_LABELS.get(
            lesson.get("stage") or "", lesson.get("stage") or ""
        ),
        "progress": float(lesson.get("progress") or 0.0),
        "note": lesson.get("note") or "",
        "error": lesson.get("error") or "",
        "credits_spent": credits_spent,
        "cost_yuan": round(credits_spent / 1_000_000, 4),
        "learner_profile": lesson.get("learner_profile") or {},
        "narrative_design": story.get("narrative_design") or {},
        "learning_goals": story.get("learning_goals") or [],
        "shots": shots,
        "node_ids": node_ids,
        "has_video": has_video,
        "has_cover": has_cover,
        "has_subtitles": has_subtitles,
        "has_checkpoint": _has_checkpoint(lid),
        "has_shot_sources": _has_shot_sources(lid),
        "duration": (lesson.get("result") or {}).get("duration")
        or round(sum(s["duration"] for s in shots), 1),
        "is_draft": lesson["status"] == "draft_ready",
        "created_at": lesson["created_at"],
        "updated_at": lesson["updated_at"],
    }


def _own(user_id: str, lesson_id: str) -> dict[str, Any]:
    lesson = repo.get(lesson_id)
    if not lesson or lesson["user_id"] != user_id:
        raise VideoError("视频学习任务不存在")
    return lesson


def get_lesson(user_id: str, lesson_id: str) -> dict[str, Any]:
    return present(_own(user_id, lesson_id))


def get_lesson_by_session(user_id: str, session_id: str) -> Optional[dict[str, Any]]:
    lesson = repo.get_by_session(session_id)
    if not lesson or lesson["user_id"] != user_id:
        return None
    return present(lesson)


def list_lessons(user_id: str, limit: int = 40) -> list[dict[str, Any]]:
    return [present(row) for row in repo.list_by_user(user_id, limit=limit)]


def media_file(user_id: str, lesson_id: str, kind: str) -> tuple[Path, str]:
    _own(user_id, lesson_id)
    if kind not in FILES:
        raise VideoError("不支持的媒体类型")
    name, media = FILES[kind]
    path = lesson_dir(lesson_id) / name
    if not path.is_file():
        raise VideoError("媒体文件尚未生成")
    return path, media


def frame_file(user_id: str, lesson_id: str, shot_id: str, index: int) -> Path:
    _own(user_id, lesson_id)
    return agent_videos.frame(root(), lesson_id, shot_id, index)


async def create_lesson(
    *,
    user_id: str,
    topic: str,
    mode: str = "quick",
    style: str = "auto",
    genre: str = "concept",
    confirm_script: bool = False,
    use_profile: bool = True,
    custom_background: str = "",
) -> dict[str, Any]:
    """创建一次个性化视频学习任务并异步启动制作。"""
    allowed, reason = access.can_access(user_id)
    if not allowed:
        raise VideoError(reason)
    clean_topic = (topic or "").strip()
    if not 2 <= len(clean_topic) <= 240:
        raise VideoError("学习主题长度需在 2–240 个字符之间")
    clean_bg = (custom_background or "").strip()[:240]
    if mode not in ("quick", "long", "deep"):
        raise VideoError(f"不支持的视频档位：{mode}")
    if style not in access.STYLE_SPECS:
        raise VideoError(f"不支持的讲解风格：{style}")
    clean_genre = genre if genre in access.GENRE_SPECS else "concept"
    if repo.has_active_for_user(user_id, mode_group="full"):
        raise VideoError("你当前已有正在制作的视频学习任务，请等待完成或先取消后再创建")

    # 1. 安全沙箱前置 + 余额前置 + 主题内容安全审核
    require_os_sandbox_for_user()
    from services.credit_quota import CreditsExceeded, assert_available

    try:
        assert_available(user_id, "llm")
    except CreditsExceeded as exc:
        raise VideoError(f"可用积分不足，无法启动视频生成：{exc}") from exc
    await tenant.guard_input_text(
        clean_topic, user_id=user_id, label="视频学习主题", explicit=True
    )
    if clean_bg:
        await tenant.guard_input_text(
            clean_bg, user_id=user_id, label="自定义学习背景", explicit=True
        )

    # 2. 构建个性化学习者画像
    profile = learner_context.build_learner_profile(
        user_id,
        clean_topic,
        mode=mode,
        style=style,
        use_profile=use_profile,
        custom_background=clean_bg,
    )
    profile["genre"] = clean_genre

    # 3. 创建标准学习会话（融入全站学习历史与用量归因）
    session_repo = SessionRepository()
    session = session_repo.create(
        user_id,
        SessionCreate(topic=clean_topic),
    )
    session_repo.set_title(session.id, f"{access.VIDEO_SESSION_PREFIX} {clean_topic}")

    # 4. 落盘 learner-video-task.json + 数据库记录
    lesson_id = uuid.uuid4().hex
    agent_base = _agent_base(lesson_id)
    agent_base.mkdir(parents=True, exist_ok=True)
    mode_spec = access.MODE_SPECS[mode]
    _save(
        agent_base / "learner-video-task.json",
        {
            "schema": 1,
            "lesson_id": lesson_id,
            "session_id": session.id,
            "topic": clean_topic,
            "mode": mode,
            "style": style,
            "genre": clean_genre,
            "production": mode_spec["production"],
            "learner_profile": profile,
            "user_script_feedback": "",
        },
    )

    lesson = repo.create(
        lesson_id=lesson_id,
        user_id=user_id,
        session_id=session.id,
        topic=clean_topic,
        mode=mode,
        style=style,
        confirm_script=confirm_script,
        learner_profile=profile,
    )
    postprocess.record_topic_interest(user_id, clean_topic, style)

    # 5. 启动后台异步任务
    _spawn(lesson_id, action="script" if confirm_script else "full")
    return present(lesson)


async def create_micro_lesson(
    *,
    user_id: str,
    topic: str,
    context_summary: str = "",
    style: str = "auto",
    session_id: Optional[str] = None,
    duration: int = 16,
    use_profile: bool = True,
    custom_background: str = "",
) -> dict[str, Any]:
    """创建并异步启动 15 秒内嵌微动画（供自由对话、沉浸课程与视频学习页调用，立即返回 lesson_id）。"""
    allowed, reason = access.can_access(user_id)
    if not allowed:
        raise VideoError(reason)
    clean_topic = (topic or "").strip()
    if not 2 <= len(clean_topic) <= 120:
        raise VideoError("微动画主题长度需在 2–120 个字符之间")
    clean_ctx = (context_summary or "").strip()[:1200]
    clean_bg = (custom_background or "").strip()[:240]
    if style not in access.STYLE_SPECS:
        style = "auto"
    dur = max(10, min(24, int(duration or 16)))

    require_os_sandbox_for_user()
    from services.credit_quota import CreditsExceeded, assert_available

    try:
        assert_available(user_id, "llm")
    except CreditsExceeded as exc:
        raise VideoError(f"可用积分不足，无法启动微动画生成：{exc}") from exc
    await tenant.guard_input_text(
        clean_topic, user_id=user_id, label="微动画主题", explicit=True
    )
    if clean_bg:
        await tenant.guard_input_text(
            clean_bg, user_id=user_id, label="学习背景说明", explicit=True
        )
    if clean_ctx:
        await _guard_long_text(clean_ctx, user_id=user_id, label="微动画上下文")

    profile = learner_context.build_learner_profile(
        user_id,
        clean_topic,
        mode="micro",
        style=style,
        use_profile=bool(use_profile),
        custom_background=clean_bg,
    )

    async with _user_lock(user_id):
        if repo.has_active_for_user(user_id, mode_group="micro"):
            raise VideoError("你当前已有正在生成的微动画，请等待几秒完成后再发起下一个")

        session_repo = SessionRepository()
        resolved_sid = ""
        if session_id:
            existing = session_repo.get_by_id(session_id)
            if existing and existing.user_id == user_id:
                resolved_sid = existing.id
        if not resolved_sid:
            session = session_repo.create(user_id, SessionCreate(topic=clean_topic))
            session_repo.set_title(
                session.id, f"{access.VIDEO_SESSION_PREFIX} {clean_topic}"
            )
            resolved_sid = session.id

        lesson_id = uuid.uuid4().hex
        workdir = lesson_dir(lesson_id)
        workdir.mkdir(parents=True, exist_ok=True)
        _save(
            workdir / "micro-task.json",
            {
                "schema": 1,
                "lesson_id": lesson_id,
                "session_id": resolved_sid,
                "topic": clean_topic,
                "context_summary": clean_ctx,
                "duration": dur,
                "revision_note": "",
            },
        )

        lesson = repo.create(
            lesson_id=lesson_id,
            user_id=user_id,
            session_id=resolved_sid,
            topic=clean_topic,
            mode="micro",
            style=style,
            confirm_script=False,
            learner_profile=profile,
        )
        if session_id and resolved_sid == session_id:
            try:
                session_repo.append_session_file(
                    resolved_sid,
                    SessionFile(
                        file_id=lesson_id,
                        title=clean_topic,
                        file_type="micro_video",
                    ),
                )
            except Exception:  # pylint: disable=broad-except
                logger.debug("挂载微动画到会话文件列表跳过", exc_info=True)
        postprocess.record_topic_interest(user_id, clean_topic, style)
        _spawn(lesson_id, action="micro")
        return present(lesson)


def _spawn(lesson_id: str, *, action: str) -> None:
    loop = asyncio.get_running_loop()
    task = loop.create_task(
        _run(lesson_id, action=action), name=f"user-video-{lesson_id[:8]}"
    )
    _TASKS[lesson_id] = task


async def confirm_script_and_produce(user_id: str, lesson_id: str) -> dict[str, Any]:
    """用户确认个性化剧本后，进入渲染与出片阶段。"""
    lesson = _own(user_id, lesson_id)
    if lesson["status"] != "awaiting_script":
        raise VideoError("当前状态不可确认剧本（仅等待确认剧本状态支持此操作）")
    if repo.has_active_for_user(user_id, exclude_id=lesson_id):
        raise VideoError("你当前有其他正在制作的视频任务，请等待完成")
    repo.update(
        lesson_id,
        status="queued",
        stage="agent_style",
        note="剧本已确认，排队进入画面制作",
        error="",
    )
    _spawn(lesson_id, action="full")
    return present(repo.get(lesson_id) or lesson)


async def revise_script(user_id: str, lesson_id: str, feedback: str) -> dict[str, Any]:
    """用户对已生成剧本提出修改意见，保留研究证据并按意见重修剧本。"""
    lesson = _own(user_id, lesson_id)
    if (lesson.get("mode") or "") == "micro":
        raise VideoError(
            "15 秒微动画为单镜极速模式，请直接使用「改一下这镜」提交修改意见"
        )
    if lesson["status"] not in ("awaiting_script", "failed"):
        raise VideoError("仅在剧本待确认或失败状态可提交剧本修改意见")
    clean = (feedback or "").strip()
    if not 2 <= len(clean) <= 500:
        raise VideoError("修改意见需在 2–500 个字符之间")
    await tenant.guard_input_text(
        clean, user_id=user_id, label="剧本修改意见", explicit=True
    )
    if repo.has_active_for_user(user_id, exclude_id=lesson_id):
        raise VideoError("你当前有其他正在制作的视频任务，请等待完成")

    # 记录用户显式偏好到 L2 画像，下一部视频自动吸收
    postprocess.record_user_feedback_preference(
        user_id, lesson["topic"], clean, scope="script"
    )

    task_path = _agent_base(lesson_id) / "learner-video-task.json"
    task_data = _read_json(task_path)
    task_data["user_script_feedback"] = clean
    _save(task_path, task_data)

    # 重开 editorial 状态以便重新修订与双审，保留已检索来源与事实卡
    ed_path = _agent_base(lesson_id) / "editorial" / "editorial-session.json"
    if ed_path.is_file():
        from services.explainer_video.lab.director.stages.editorial import (
            editorial_identity,
        )

        ed = _read_json(ed_path)
        ed["identity"] = editorial_identity()
        ed["status"] = "researching"
        ed["reviews"] = {}
        ed["reviewed_keys"] = []
        _save(ed_path, ed)

    repo.update(
        lesson_id,
        status="queued",
        stage="agent_story",
        progress=0.1,
        note="正在按你的意见修订个性化剧本",
        error="",
    )
    _spawn(lesson_id, action="script")
    return present(repo.get(lesson_id) or lesson)


async def request_shot_revision(
    user_id: str,
    lesson_id: str,
    *,
    shot_id: str,
    note: str,
    time_sec: Optional[float] = None,
) -> dict[str, Any]:
    """针对单个镜头提交自然语言修改意见，仅重做该镜头并重导成片。"""
    lesson = _own(user_id, lesson_id)
    if lesson["status"] not in ("ready", "draft_ready"):
        raise VideoError("成片或草稿就绪后才能针对单个镜头提交修改意见")
    clean_note = (note or "").strip()
    if not 2 <= len(clean_note) <= 400:
        raise VideoError("镜头修改意见需在 2–400 个字符之间")
    await tenant.guard_input_text(
        clean_note, user_id=user_id, label="镜头修改意见", explicit=True
    )
    is_micro = (lesson.get("mode") or "") == "micro"
    mode_group = "micro" if is_micro else "full"
    require_os_sandbox_for_user()
    from services.credit_quota import CreditsExceeded, assert_available

    try:
        assert_available(user_id, "llm")
    except CreditsExceeded as exc:
        raise VideoError(f"可用积分不足，无法重绘镜头：{exc}") from exc

    async with _user_lock(user_id):
        if repo.has_active_for_user(
            user_id, exclude_id=lesson_id, mode_group=mode_group
        ):
            raise VideoError("你当前有其他正在制作的同类视频任务，请等待完成")

        postprocess.record_user_feedback_preference(
            user_id, lesson["topic"], f"镜头 {shot_id}：{clean_note}", scope="shot"
        )
        if is_micro:
            task_path = lesson_dir(lesson_id) / "micro-task.json"
            task_data = _read_json(task_path)
            task_data["revision_note"] = clean_note
            _save(task_path, task_data)
            repo.update(
                lesson_id,
                status="queued",
                stage="agent_revision",
                progress=0.15,
                note="正在按你的意见重新生成这镜 15 秒微动画",
                error="",
            )
            _spawn(lesson_id, action="revise_micro")
            return present(repo.get(lesson_id) or lesson)

        if _uses_quick_film(lesson_id, lesson):
            task_path = lesson_dir(lesson_id) / "quick-task.json"
            task_data = _read_json(task_path)
            task_data["revision_shot_id"] = shot_id
            task_data["revision_note"] = clean_note
            _save(task_path, task_data)
            repo.update(
                lesson_id,
                status="queued",
                stage="agent_revision",
                progress=0.15,
                note=f"正在按你的意见重做精讲快片镜头 {shot_id}",
                error="",
            )
            _spawn(lesson_id, action="revise_quick")
            return present(repo.get(lesson_id) or lesson)

        agent_videos.request_revision(
            root(),
            lesson_id,
            [
                {
                    "shot_id": shot_id,
                    "note": clean_note,
                    **({"seconds": float(time_sec)} if time_sec is not None else {}),
                }
            ],
            reviewer=f"user:{user_id}",
        )
        repo.update(
            lesson_id,
            status="queued",
            stage="agent_revision",
            progress=0.1,
            note=f"正在按你的意见重做镜头 {shot_id}",
            error="",
        )
        _spawn(lesson_id, action="revise")
        return present(repo.get(lesson_id) or lesson)


async def accept_draft(user_id: str, lesson_id: str) -> dict[str, Any]:
    """用户确认接受当前草稿预览片，升级为正式成片并同步文档与知识大脑。"""
    from services.daily_courses.videos import (
        _placeholder_shots,
        _severe_overflow_shots,
    )

    lesson = _own(user_id, lesson_id)
    if lesson["status"] != "draft_ready":
        raise VideoError("当前状态不是待确认草稿")
    workdir = lesson_dir(lesson_id)
    result = lesson.get("result") or {}
    findings: list[dict[str, Any]] = []
    found_findings_source = False

    if isinstance(result.get("export_findings"), list):
        findings.extend(
            row for row in result["export_findings"] if isinstance(row, dict)
        )
        found_findings_source = True

    quality_data = _read_json(workdir / "quality.json")
    if isinstance(quality_data.get("export_findings"), list):
        findings.extend(
            row for row in quality_data["export_findings"] if isinstance(row, dict)
        )
        found_findings_source = True

    export_findings_data = _read_json(workdir / "export-findings.json")
    if isinstance(export_findings_data.get("findings"), list):
        findings.extend(
            row for row in export_findings_data["findings"] if isinstance(row, dict)
        )
        found_findings_source = True

    # 兼容 quick_film（quick/long 模式）已有草稿：从 draft.json 或 review-package.json 读取每镜质量记录
    if not found_findings_source:
        draft_data = _read_json(workdir / "draft.json")
        if draft_data.get("generator") == "quick_film" and isinstance(
            draft_data.get("shot_issues"), dict
        ):
            for sid, msgs in draft_data["shot_issues"].items():
                if isinstance(msgs, list):
                    for msg in msgs:
                        findings.append(
                            {
                                "shot_id": sid,
                                "severity": "warning",
                                "detail": str(msg)[:240],
                            }
                        )
            found_findings_source = True
        else:
            pkg_data = _read_json(
                _agent_base(lesson_id) / "visual" / "candidate" / "review-package.json"
            )
            if pkg_data.get("generator") == "quick_film" and isinstance(
                pkg_data.get("shots"), list
            ):
                found_findings_source = True

    snapshot_key = result.get("snapshot_key")
    if isinstance(snapshot_key, str) and re.fullmatch(r"[0-9a-f]{64}", snapshot_key):
        draft_result = _read_json(
            _agent_base(lesson_id)
            / "visual"
            / "review-drafts"
            / snapshot_key[:20]
            / "draft-result.json"
        )
        if isinstance(draft_result.get("export_findings"), list):
            findings.extend(
                row for row in draft_result["export_findings"] if isinstance(row, dict)
            )
            found_findings_source = True

    if (
        (lesson.get("mode") or "") != "micro"
        and result.get("review_draft")
        and not found_findings_source
    ):
        raise VideoError("草稿缺少导出质量记录，请重新导出草稿后再确认成片")

    report = {"export_findings": findings}
    placeholders = _placeholder_shots(report)
    if placeholders:
        raise VideoError(
            f"草稿包含未生成的占位镜头（{'、'.join(placeholders)}），请先对缺失镜头提交修改或从断点继续制作后再确认成片"
        )
    severe_overflows = _severe_overflow_shots(report)
    if severe_overflows:
        raise VideoError(
            f"草稿镜头（{'、'.join(severe_overflows)}）存在严重越界爆炸几何（超出画布 >1000px），请先提交镜头修改后再确认成片"
        )
    if not (workdir / "final.mp4").is_file():
        raise VideoError("尚未生成可播放的视频文件")
    story = _load_story(lesson_id)
    doc_id = postprocess.register_video_document(
        lesson=lesson,
        video_path=workdir / "final.mp4",
        title=f"{access.VIDEO_SESSION_PREFIX} {story.get('title') or lesson['topic']}",
    )
    postprocess.extract_and_link_nodes(lesson=lesson, story=story, doc_id=doc_id)
    repo.update(
        lesson_id,
        status="ready",
        stage="done",
        progress=1.0,
        note="已确认为正式学习视频",
        error="",
        credits_spent=_credits_spent(lesson_id),
    )
    return present(repo.get(lesson_id) or lesson)


async def resume_lesson(user_id: str, lesson_id: str) -> dict[str, Any]:
    """从磁盘检查点续跑已中止/失败的视频制作任务，避免重复消耗已完成阶段积分。"""
    lesson = _own(user_id, lesson_id)
    if lesson["status"] not in ("failed", "canceled"):
        raise VideoError("仅失败或已取消的任务支持断点续跑")
    is_micro = (lesson.get("mode") or "") == "micro"
    if repo.has_active_for_user(
        user_id,
        exclude_id=lesson_id,
        mode_group="micro" if is_micro else "full",
    ):
        raise VideoError("你当前有其他正在制作的同类视频任务，请等待完成")
    require_os_sandbox_for_user()
    from services.credit_quota import CreditsExceeded, assert_available

    try:
        assert_available(user_id, "llm")
    except CreditsExceeded as exc:
        raise VideoError(f"可用积分不足，无法继续制作：{exc}") from exc

    if is_micro:
        task_data = _read_json(lesson_dir(lesson_id) / "micro-task.json")
        keep_revision = lesson.get("stage") == "agent_revision" and bool(
            str(task_data.get("revision_note") or "").strip()
        )
        repo.update(
            lesson_id,
            status="queued",
            stage="agent_revision" if keep_revision else "agent_film",
            progress=0.15 if keep_revision else 0.1,
            note="正在按你的修改意见重试生成微动画"
            if keep_revision
            else "正在重新生成 15 秒微动画",
            error="",
        )
        _spawn(lesson_id, action="revise_micro" if keep_revision else "micro")
        return present(repo.get(lesson_id) or lesson)

    if _uses_quick_film(lesson_id, lesson):
        qdata = _read_json(lesson_dir(lesson_id) / "quick-task.json")
        keep_rev = (
            lesson.get("stage") == "agent_revision"
            and bool(str(qdata.get("revision_shot_id") or "").strip())
            and bool(str(qdata.get("revision_note") or "").strip())
        )
        has_plan = (lesson_dir(lesson_id) / "quick-plan.json").is_file()
        next_act = (
            "revise_quick"
            if keep_rev
            else "script"
            if lesson.get("confirm_script") and not has_plan
            else "full"
        )
        repo.update(
            lesson_id,
            status="queued",
            stage="agent_revision"
            if next_act == "revise_quick"
            else "agent_story"
            if next_act == "script"
            else "agent_film",
            progress=0.15,
            note="正在从已有分镜与已完成镜头断点续跑精讲快片",
            error="",
        )
        _spawn(lesson_id, action=next_act)
        return present(repo.get(lesson_id) or lesson)

    # 若之前在编剧阶段因重复调用同一工具卡死，续跑前清掉失败计数并归档陷入循环的对话历史
    # （保留 editorial-session.json 中的所有已检索来源、事实卡与大纲，避免重复花钱）
    ed_dir = _agent_base(lesson_id) / "editorial"
    ed_path = ed_dir / "editorial-session.json"
    if ed_path.is_file():
        ed = _read_json(ed_path)
        if ed.get("status") != "story_ready_for_visual_development":
            had_streak = bool(ed.get("tool_failure_streak"))
            if had_streak or ed.get("status") == "needs_agent_work":
                from services.explainer_video.lab.director.stages.editorial import (
                    editorial_identity,
                )

                ed["identity"] = editorial_identity()
                ed["tool_failure_streak"] = {}
                ed["status"] = "researching"
                _save(ed_path, ed)
                if had_streak:
                    ts = int(time.time())
                    for hist_name in (
                        "editorial-history.json",
                        "editorial-history-memory.json",
                    ):
                        hp = ed_dir / hist_name
                        if hp.is_file():
                            try:
                                hp.rename(ed_dir / f"{hp.stem}.stuck-{ts}.json")
                            except OSError:
                                pass

    # 若之前因多次渲染超时触发了技术失败计数上限，续跑前重置超时计数以便重新尝试
    vis_path = _agent_base(lesson_id) / "visual" / "visual-session.json"
    if vis_path.is_file():
        vis = _read_json(vis_path)
        changed = False
        for key in ("render_timeouts", "render_timeout_attempts", "technical_failures"):
            if vis.get(key):
                vis[key] = {}
                changed = True
        if changed:
            _save(vis_path, vis)

    # 若开启了「先确认剧本」且剧本其实已经审校通过（例如历史状态误判），直接进入待确认剧本状态（0 耗时、0 额外积分）
    if lesson.get("confirm_script") and ed_path.is_file():
        ed_now = _read_json(ed_path)
        story = ed_now.get("story")
        if (
            ed_now.get("status") == "story_ready_for_visual_development"
            and isinstance(story, dict)
            and story.get("shots")
            and not _has_shot_sources(lesson_id)
        ):
            workdir = lesson_dir(lesson_id)
            workdir.mkdir(parents=True, exist_ok=True)
            _save(workdir / "draft.json", story)
            repo.update(
                lesson_id,
                status="awaiting_script",
                stage="awaiting_script",
                progress=0.32,
                note="个性化剧本已生成，审阅满意后点击开始制作画面",
                error="",
                credits_spent=_credits_spent(lesson_id),
            )
            return present(repo.get(lesson_id) or lesson)

    next_action = (
        "script"
        if lesson.get("confirm_script") and not _load_story(lesson_id)
        else "full"
    )
    repo.update(
        lesson_id,
        status="queued",
        stage="agent_story" if next_action == "script" else "agent_film",
        note="正在从已有进度断点续跑（已完成剧本与镜头将自动复用）",
        error="",
    )
    _spawn(lesson_id, action=next_action)
    return present(repo.get(lesson_id) or lesson)


async def export_draft_lesson(user_id: str, lesson_id: str) -> dict[str, Any]:
    """直接将已有镜头源码导出为可观看草稿预览片（不额外调用 LLM，零模型积分消耗）。"""
    lesson = _own(user_id, lesson_id)
    if lesson["status"] not in ("failed", "canceled", "draft_ready"):
        raise VideoError("当前状态不支持导出草稿预览片")
    if not _has_shot_sources(lesson_id):
        raise VideoError("当前任务尚未生成镜头源码，请点击「从断点继续制作」")
    if repo.has_active_for_user(user_id, exclude_id=lesson_id):
        raise VideoError("你当前有其他正在制作的视频任务，请等待完成")
    require_os_sandbox_for_user()
    repo.update(
        lesson_id,
        status="queued",
        stage="export",
        progress=0.85,
        note="正在将已有镜头直接渲染并合成可观看草稿预览片（不消耗模型积分）",
        error="",
    )
    _spawn(lesson_id, action="export_draft")
    return present(repo.get(lesson_id) or lesson)


async def cancel_lesson(user_id: str, lesson_id: str) -> dict[str, Any]:
    lesson = _own(user_id, lesson_id)
    if lesson["status"] not in repo.ACTIVE_STATUSES:
        raise VideoError("任务未在运行中，无需取消")
    repo.update(
        lesson_id,
        status="canceled",
        note="已由用户取消",
        error="",
        credits_spent=_credits_spent(lesson_id),
    )
    task = _TASKS.pop(lesson_id, None)
    if task and not task.done():
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):  # pylint: disable=broad-except
            pass
    return present(repo.get(lesson_id) or lesson)


def _stage_limits_for(lesson: dict[str, Any]) -> dict[str, Any]:
    mode = lesson.get("mode") or "quick"
    spec = access.MODE_SPECS.get(mode) or access.MODE_SPECS["quick"]
    cap = min(
        spec["default_max_credits"],
        tenant.default_user_credit_cap() or spec["default_max_credits"],
    )
    timeout = 1800 if mode in ("quick", "long") else 3600
    return {"total": {"max_credits": cap, "timeout": timeout}}


async def _run(lesson_id: str, *, action: str) -> None:
    lesson = repo.get(lesson_id)
    if not lesson:
        return
    user_id = lesson["user_id"]
    session_id = lesson["session_id"]
    bind_usage_session(session_id)

    last_saved = 0.0
    last_stage = ""
    last_prog = 0.0
    last_note = ""
    lock = threading.Lock()

    def report(stage: str, fraction: float, note: str) -> None:
        nonlocal last_saved, last_stage, last_prog, last_note
        fraction = max(0.0, min(1.0, float(fraction)))
        if stage == "export":
            prog = round(0.90 + 0.09 * fraction, 4)
        else:
            prog = agent_videos.progress(stage, fraction)
        clean_note = (note or "").strip()[:200]
        now = time.monotonic()
        with lock:
            if stage != "done":
                prog = max(last_prog, prog)
            changed = (
                stage != last_stage
                or clean_note != last_note
                or abs(prog - last_prog) >= 0.01
            )
            if (
                stage == "done"
                or stage != last_stage
                or (changed and now - last_saved >= 1.0)
            ):
                status_val = (
                    "revising"
                    if action in ("revise", "revise_micro", "revise_quick")
                    else "scripting"
                    if stage == "agent_story"
                    else "producing"
                )
                repo.update(
                    lesson_id,
                    expect=repo.ACTIVE_STATUSES,
                    status=status_val,
                    stage=stage,
                    progress=prog,
                    note=clean_note,
                    credits_spent=_credits_spent(lesson_id),
                )
                last_saved = now
                last_stage = stage
                last_prog = prog
                last_note = clean_note

    sem = _micro_sem() if action in ("micro", "revise_micro") else _sem()
    try:
        async with sem:
            current = repo.get(lesson_id)
            if not current or current["status"] not in repo.ACTIVE_STATUSES:
                return
            repo.update(
                lesson_id,
                expect=repo.ACTIVE_STATUSES,
                status="revising"
                if action in ("revise", "revise_micro", "revise_quick")
                else "scripting"
                if action == "script"
                else "producing",
                stage="export"
                if action == "export_draft"
                else "agent_revision"
                if action in ("revise", "revise_micro", "revise_quick")
                else "agent_story",
                note="正在合成已有镜头为草稿预览片"
                if action == "export_draft"
                else "正在按你的意见重新渲染微动画"
                if action == "revise_micro"
                else "正在按你的意见重做指定镜头"
                if action == "revise_quick"
                else "正在初始化个性化制作环境",
            )
            with tenant.bind_user(user_id):
                await _execute_action(current, action=action, report=report)
    except asyncio.CancelledError:
        repo.update(
            lesson_id,
            expect=repo.ACTIVE_STATUSES,
            status="canceled",
            note="制作任务已取消",
            credits_spent=_credits_spent(lesson_id),
        )
        raise
    except Exception as error:  # pylint: disable=broad-except
        logger.exception("用户视频学习任务失败 lesson=%s action=%s", lesson_id, action)
        msg = (
            str(error)
            if isinstance(error, VideoError)
            else f"视频制作遇到异常：{type(error).__name__}"
        )
        repo.update(
            lesson_id,
            expect=repo.ACTIVE_STATUSES,
            status="failed",
            error=msg[:800],
            note="制作中止，可检查提示后重试",
            credits_spent=_credits_spent(lesson_id),
        )
    finally:
        _TASKS.pop(lesson_id, None)


async def _execute_action(lesson: dict[str, Any], *, action: str, report) -> None:
    lesson_id = lesson["id"]
    user_id = lesson["user_id"]
    base = _agent_base(lesson_id)
    workdir = lesson_dir(lesson_id)
    workdir.mkdir(parents=True, exist_ok=True)
    limits = _stage_limits_for(lesson)

    if action == "script":
        if _uses_quick_film(lesson_id, lesson):
            task_data = _read_json(base / "learner-video-task.json")
            target_shots, shot_dur_range = _quick_film_spec(lesson)
            resolved_genre = str(
                task_data.get("genre")
                or (lesson.get("learner_profile") or {}).get("genre")
                or "concept"
            )
            await quick_film.plan_quick_story(
                lesson=lesson,
                workdir=workdir,
                user_script_feedback=str(task_data.get("user_script_feedback") or ""),
                report=report,
                max_credits=int((limits.get("total") or {}).get("max_credits") or 0),
                target_shots=target_shots,
                shot_dur_range=shot_dur_range,
                genre=resolved_genre,
            )
            script_note = (
                "长镜头精讲片 5 镜剧本已生成，审阅满意后点击开始制作画面"
                if lesson.get("mode") == "long"
                else "精讲快片 3–4 镜剧本已生成，审阅满意后点击开始制作画面"
            )
            repo.update(
                lesson_id,
                expect=repo.ACTIVE_STATUSES,
                status="awaiting_script",
                stage="awaiting_script",
                progress=0.32,
                note=script_note,
                error="",
                credits_spent=_credits_spent(lesson_id),
            )
            return
        res = await workflow.run(
            base,
            lesson["topic"],
            until="contract",
            report=report,
            limits=limits,
            user_id=user_id,
            moderate=True,
        )
        status = res.get("status")
        if status not in ("contract_ready", "story_ready_for_visual_development"):
            raise VideoError(_diagnose_workflow_stop(lesson_id, res))
        story = _load_story(lesson_id)
        if story:
            _save(workdir / "draft.json", story)
        repo.update(
            lesson_id,
            expect=repo.ACTIVE_STATUSES,
            status="awaiting_script",
            stage="awaiting_script",
            progress=0.32,
            note="个性化剧本已生成，审阅满意后点击开始制作画面",
            error="",
            credits_spent=_credits_spent(lesson_id),
        )
        return

    if action in ("micro", "revise_micro"):
        task_data = _read_json(workdir / "micro-task.json")
        result = await micro.run_micro_generation(
            lesson=lesson,
            workdir=workdir,
            context_summary=str(task_data.get("context_summary") or ""),
            duration=int(task_data.get("duration") or 16),
            revision_note=str(task_data.get("revision_note") or "")
            if action == "revise_micro"
            else "",
            report=report,
            max_credits=int((limits.get("total") or {}).get("max_credits") or 0),
        )
        await _finalize_media(lesson, result, as_draft=bool(result.get("review_draft")))
        return

    if action == "revise_quick":
        task_data = _read_json(base / "learner-video-task.json")
        qdata = _read_json(workdir / "quick-task.json")
        target_shots, shot_dur_range = _quick_film_spec(lesson)
        resolved_genre = str(
            task_data.get("genre")
            or (lesson.get("learner_profile") or {}).get("genre")
            or "concept"
        )
        result = await quick_film.run_quick_film(
            lesson=lesson,
            workdir=workdir,
            revision_shot_id=str(qdata.get("revision_shot_id") or ""),
            revision_note=str(qdata.get("revision_note") or ""),
            report=report,
            max_credits=int((limits.get("total") or {}).get("max_credits") or 0),
            target_shots=target_shots,
            shot_dur_range=shot_dur_range,
            genre=resolved_genre,
        )
        await _finalize_media(lesson, result, as_draft=bool(result.get("review_draft")))
        return

    if action == "revise":
        result = await agent_videos.revise(root(), lesson_id, report)
        await _finalize_media(lesson, result)
        return

    if action == "export_draft":
        report(
            "export", 0.05, "正在准备将已有镜头渲染并合成草稿预览片（不消耗模型积分）"
        )
        exported, export_err = await _try_export_draft(
            lesson,
            "已直接导出已有镜头的草稿预览片（未经完整自动验收，可观看并点名任意镜头修改）",
            report=report,
        )
        if exported:
            return
        raise VideoError(f"草稿预览片导出失败：{export_err or '请稍后重试'}")

    if _uses_quick_film(lesson_id, lesson):
        task_data = _read_json(base / "learner-video-task.json")
        target_shots, shot_dur_range = _quick_film_spec(lesson)
        resolved_genre = str(
            task_data.get("genre")
            or (lesson.get("learner_profile") or {}).get("genre")
            or "concept"
        )
        result = await quick_film.run_quick_film(
            lesson=lesson,
            workdir=workdir,
            user_script_feedback=str(task_data.get("user_script_feedback") or ""),
            report=report,
            max_credits=int((limits.get("total") or {}).get("max_credits") or 0),
            target_shots=target_shots,
            shot_dur_range=shot_dur_range,
            genre=resolved_genre,
        )
        await _finalize_media(lesson, result, as_draft=bool(result.get("review_draft")))
        return

    # action == "full": 跑完完整链路，若触及迭代上限但有可看画面则平滑降级为草稿片
    try:
        res = await workflow.run(
            base,
            lesson["topic"],
            until="cut",
            report=report,
            limits=limits,
            user_id=user_id,
            moderate=True,
        )
    except VideoError as exc:
        # 若已有渲染镜头，尽量导出草稿供用户观看和局部调整
        exported, _ = await _try_export_draft(lesson, str(exc), report=report)
        if exported:
            return
        raise

    if res.get("status") == "film_ready_for_human_review":
        from services.explainer_video.lab.director.core.progress import (
            make_export_progress,
        )

        report("export", 0.05, "正在导出高清成片与双语字幕")
        export_cb = make_export_progress(
            "export", 0.08, 0.98, prefix="成片导出：", reporter=report
        )
        export_kw = (
            {"on_progress": export_cb}
            if _accepts_kwarg(agent_videos.export_released, "on_progress")
            else {}
        )
        result = await asyncio.to_thread(
            agent_videos.export_released, root(), lesson_id, **export_kw
        )
        await _finalize_media(lesson, result, as_draft=False)
        return

    # 达到预算/人工裁决门禁：平滑导出可观看草稿片（不阻塞事件循环，保留全部未通过诊断）
    diag = _diagnose_workflow_stop(lesson_id, res)
    if _has_shot_sources(lesson_id):
        report("export", 0.05, "自动迭代已达上限，正在导出已有镜头为草稿预览片")
        exported, export_err = await _try_export_draft(lesson, diag, report=report)
        if exported:
            return
        raise VideoError(f"{diag}（草稿导出异常：{export_err[:180]}）")
    raise VideoError(diag)


def _accepts_kwarg(fn: Any, name: str) -> bool:
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return False
    return name in sig.parameters or any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
    )


async def _try_export_draft(
    lesson: dict[str, Any], note: str, *, report=None
) -> tuple[bool, str]:
    from services.explainer_video.lab.director.core.progress import make_export_progress

    lesson_id = lesson["id"]
    export_cb = (
        make_export_progress("export", 0.08, 0.98, prefix="草稿导出：", reporter=report)
        if report is not None
        else None
    )
    kwargs: dict[str, Any] = {"inspection": True}
    if export_cb is not None and _accepts_kwarg(
        agent_videos.review_draft, "on_progress"
    ):
        kwargs["on_progress"] = export_cb
    try:
        result = await asyncio.to_thread(
            agent_videos.review_draft,
            root(),
            lesson_id,
            **kwargs,
        )
    except Exception as exc:  # pylint: disable=broad-except
        logger.warning(
            "导出草稿预览片失败 lesson=%s: %s", lesson_id, exc, exc_info=True
        )
        return False, str(exc)
    workdir = lesson_dir(lesson_id)
    if not (workdir / "final.mp4").is_file():
        return False, "草稿导出未产生视频文件"
    story = _load_story(lesson_id)
    doc_id = postprocess.register_video_document(
        lesson=lesson,
        video_path=workdir / "final.mp4",
        title=f"{access.VIDEO_SESSION_PREFIX} {story.get('title') or lesson['topic']}",
    )
    postprocess.extract_and_link_nodes(lesson=lesson, story=story, doc_id=doc_id)
    repo.update(
        lesson_id,
        expect=repo.ACTIVE_STATUSES,
        status="draft_ready",
        stage="done",
        progress=1.0,
        note="已生成可观看草稿片；你可以直接确认完成，或针对不满意的镜头提修改意见",
        error=note[:500],
        result=result or {},
        credits_spent=_credits_spent(lesson_id),
    )
    return True, ""


async def _finalize_media(
    lesson: dict[str, Any], result: dict[str, Any], *, as_draft: bool = False
) -> None:
    lesson_id = lesson["id"]
    workdir = lesson_dir(lesson_id)
    story = _load_story(lesson_id)
    doc_id = postprocess.register_video_document(
        lesson=lesson,
        video_path=workdir / "final.mp4",
        title=f"{access.VIDEO_SESSION_PREFIX} {story.get('title') or lesson['topic']}",
    )
    postprocess.extract_and_link_nodes(lesson=lesson, story=story, doc_id=doc_id)
    target_status = (
        "draft_ready" if (as_draft or result.get("review_draft")) else "ready"
    )
    is_micro = lesson.get("mode") == "micro"
    ready_note = (
        "15 秒微动画已就绪，支持随时追问或点「改一下这镜」微调"
        if is_micro
        else "个性化讲解视频已就绪，已沉淀至文档中心与知识大脑"
    )
    draft_note = (
        "微动画草稿已就绪，可直接观看或点「改一下这镜」优化画面"
        if is_micro
        else "已生成草稿预览片，可确认完成或针对单镜提修改意见"
    )
    repo.update(
        lesson_id,
        expect=repo.ACTIVE_STATUSES,
        status=target_status,
        stage="done",
        progress=1.0,
        note=ready_note if target_status == "ready" else draft_note,
        error="",
        result=result or {},
        credits_spent=_credits_spent(lesson_id),
    )


def start_background() -> None:
    """服务重启时清理中断的用户视频任务（标记 failed，保留磁盘检查点）。"""
    for row in repo.list_active():
        repo.update(
            row["id"],
            expect=repo.ACTIVE_STATUSES,
            status="failed",
            note="服务重启导致任务中断",
            error="服务重启导致任务中断，请重新发起或继续",
        )


async def stop_background() -> None:
    tasks = list(_TASKS.values())
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    _TASKS.clear()
