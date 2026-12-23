"""每日课程视频：独立写稿/出片，人工审核后才能对用户展示。"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import re
import threading
import time
import uuid
from datetime import date, datetime, timedelta
from datetime import time as dt_time
from pathlib import Path

import database
from services.explainer_video import VideoError
from services.explainer_video.common import _save

from . import agent_videos, repo, video_state

logger = logging.getLogger(__name__)
ACTIVE = ("queued", "running")
ELIGIBLE = ("ready", "published", "offline")
_TASKS: dict[str, asyncio.Task] = {}
_SEM = None

# 11-17：管理员说「把视频生成都断一下」时，改数据库状态是没用的——内存里的 Task 还在调用
# 大模型，服务重启又会把 running 恢复成 queued。暂停开关必须落盘。
# 语义（21:12 事故后修正）：暂停只挡「后台自动拉起」——定时重试、重启恢复、卡片完成后自动入队；
# 管理员在页面上明确点的生成 / 续跑 / 接受并继续制作属于人工意图，必须照常生效，
# 否则会出现「接受写进会话了，却回了一个 409，页面还显示旧失败文案」的半成功状态。
PAUSE_FILE = ".paused"


def pause_path() -> Path:
    return root() / PAUSE_FILE


def pipeline_paused() -> bool:
    return pause_path().is_file()


def _pause_record() -> dict:
    try:
        data = json.loads(pause_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def pause_state() -> dict:
    """管理员页面能一眼看到：是否暂停、为什么、还有没有活动任务。"""
    active = {"queued": 0, "running": 0}
    with database.get_db() as conn:
        for row in conn.execute(
            "SELECT status,count(*) FROM daily_course_videos "
            "WHERE status IN ('queued','running') GROUP BY status"
        ):
            active[row[0]] = row[1]
    record = _pause_record() if pipeline_paused() else {}
    return {
        "paused": pipeline_paused(),
        "reason": record.get("reason") or "",
        "at": record.get("at") or "",
        "active": active,
        "in_memory_tasks": len(_TASKS),
    }


def set_pipeline_paused(paused: bool, reason: str = "") -> dict:
    path = pause_path()
    if paused:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {"reason": reason or "管理员暂停视频生成", "at": repo.utcnow()},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        logger.warning("每日课程视频生成已暂停 reason=%s", reason)
    else:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        logger.info("每日课程视频生成暂停已解除（不自动复活已取消的任务）")
    return pause_state()


async def stop_all(reason: str = "") -> dict:
    """真正把视频生成断掉：持久开关 + 活动行落库 canceled + 取消内存里的 Task。"""
    note = (reason or "管理员暂停视频生成").strip()[:200]
    set_pipeline_paused(True, note)
    with database.get_db() as conn:
        rows = conn.execute(
            "SELECT course_id,id,status FROM daily_course_videos "
            "WHERE status IN ('queued','running')"
        ).fetchall()
        if rows:
            conn.execute(
                "UPDATE daily_course_videos SET status='canceled',note=?,error='',updated_at=? "
                "WHERE status IN ('queued','running')",
                (note, repo.utcnow()),
            )
    tasks = list(_TASKS.values())
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    _TASKS.clear()
    logger.warning(
        "每日课程视频生成已停止 rows=%s tasks=%s reason=%s",
        len(rows),
        len(tasks),
        note,
    )
    return {
        "paused": True,
        "canceled": len(rows),
        "tasks_cancelled": len(tasks),
        "reason": note,
    }


def _archive_quality_on_resume(video_id: str) -> None:
    """续跑时归档旧的 blocking_issues：管理员已经接受过的问题不能再当成当前阻塞显示。"""
    path = root() / video_id / "quality.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(data, dict):
        return
    issues = data.get("blocking_issues") or []
    if isinstance(issues, str):
        issues = [issues]
    if not isinstance(issues, list):
        issues = []
    if not issues and data.get("status") == "checking":
        return
    if issues:
        history = data.get("accepted_blocking_issues")
        history = history if isinstance(history, list) else []
        data["accepted_blocking_issues"] = history + [
            {"issue": text, "at": repo.utcnow()} for text in issues[-10:]
        ]
    data["blocking_issues"] = []
    data["status"] = "checking"
    note = "正在从检查点继续制作与复查。"
    notes = data.get("notes")
    if isinstance(notes, list):
        data["notes"] = notes if note in notes else [*notes, note]
    else:
        old_note = notes.strip() if isinstance(notes, str) else ""
        data["notes"] = old_note if note in old_note else f"{old_note} {note}".strip()
    try:
        from services.explainer_video.common import _save

        _save(path, data)
    except OSError:
        logger.warning("续跑时归档制作检查旧问题失败 video=%s", video_id)


TIMEOUT_MARK = "超过单次尝试的时长上限"


def _generation_requested_at(video: dict) -> str:
    return (video.get("result") or {}).get("generation_requested_at") or video[
        "created_at"
    ]


def _env_float(name: str, default: float, low: float) -> float:
    try:
        return max(low, float(os.getenv(name, str(default))))
    except ValueError:
        return default


def _video_timeout() -> float:
    return _env_float("DAILY_COURSES_VIDEO_TIMEOUT_MIN", 360, 0.005) * 60


def _retry_gap() -> float:
    return _env_float("DAILY_COURSES_VIDEO_RETRY_GAP_MIN", 10, 0) * 60


def _max_attempts() -> int:
    """Zero leaves retries bounded by time only."""
    return int(_env_float("DAILY_COURSES_VIDEO_MAX_ATTEMPTS", 0, 0))


def retry_deadline(course: dict) -> datetime:
    day = date.fromisoformat(course["date"]) + timedelta(days=1)
    return datetime.combine(day, dt_time(0, 0), tzinfo=repo.BEIJING)


FILES = {
    "video": ("final.mp4", "video/mp4"),
    "cover": ("cover.jpg", "image/jpeg"),
    "subtitles": ("final.srt", "application/x-subrip"),
    "draft": ("draft.json", "application/json"),
}


def generator() -> str:
    """每日课程视频统一使用研究型 Code2Video agent 引擎（旧 harness 已退役）。"""
    value = os.getenv("DAILY_COURSES_VIDEO_GENERATOR", "agent").strip().lower()
    if value != "agent":
        raise VideoError(
            "旧版 legacy 视频流水线已退役，DAILY_COURSES_VIDEO_GENERATOR 仅支持 agent"
        )
    return "agent"


def video_engine() -> str:
    """每日课程视频底层制作引擎：默认 quick_long（5 镜 ~110s 快速并发），可设 director 回退旧重型导演。"""
    value = os.getenv("DAILY_COURSES_VIDEO_ENGINE", "quick_long").strip().lower()
    return "director" if value == "director" else "quick_long"


def root() -> Path:
    from config import DATA_DIR

    return Path(DATA_DIR) / "daily_course_videos"


def _write_quality(workdir: Path, **fields) -> dict:
    path = workdir / "quality.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict) or not data:
        data = {
            "generator": "agent",
            "status": "checking",
            "gates": {},
            "blocking_issues": [],
            "notes": [],
        }
    data.update(fields)
    _save(path, data)
    return data


def quality_status(video_id: str) -> dict:
    path = root() / video_id / "quality.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {
            "status": "unchecked",
            "gates": {},
            "blocking_issues": ["旧版视频未执行完整制作检查，需重新生成"],
        }
    if data.get("generator") == "agent":
        if data.get("status") == "passed" and (
            any(data.get("gates", {}).get(k) != "passed" for k in agent_videos.GATES)
            or data.get("blocking_issues")
        ):
            return {
                **data,
                "status": "blocked",
                "blocking_issues": data.get("blocking_issues") or ["制作检查不完整"],
            }
        return data
    return {
        **data,
        "status": "blocked",
        "blocking_issues": ["旧版视频格式已退役，请重新生成"],
    }


def _generator_of(video: dict) -> str:
    """A failed agent run has an empty result, so look at its folder rather than defaulting to the old harness."""
    named = video["result"].get("generator")
    if named:
        return named
    return "agent" if agent_videos.folder(root(), video["id"]).is_dir() else "legacy"


def get(course_id: str) -> dict | None:
    with database.get_db() as conn:
        row = conn.execute(
            "SELECT * FROM daily_course_videos WHERE course_id=?", (course_id,)
        ).fetchone()
    if not row:
        return None
    data = dict(row)
    data["result"] = json.loads(data["result"] or "{}")
    return data


def update(course_id: str, video_id: str, *, expect: tuple = (), **fields) -> bool:
    allowed = {
        "status",
        "stage",
        "progress",
        "note",
        "error",
        "result",
        "review_note",
        "reviewed_at",
    }
    fields = {key: value for key, value in fields.items() if key in allowed}
    fields["updated_at"] = repo.utcnow()
    if "result" in fields:
        fields["result"] = json.dumps(fields["result"], ensure_ascii=False)
    sql = (
        "UPDATE daily_course_videos SET "
        + ",".join(f"{key}=?" for key in fields)
        + " WHERE course_id=? AND id=?"
    )
    args = [*fields.values(), course_id, video_id]
    if expect:
        sql += " AND status IN (" + ",".join("?" for _ in expect) + ")"
        args.extend(expect)
    with database.get_db() as conn:
        return bool(conn.execute(sql, args).rowcount)


def _projection(video: dict) -> dict:
    """所有页面与队列判断的唯一入口，禁止各自解释内部状态。"""
    states = agent_videos.internal_states(root(), video["id"])
    return video_state.project(video, **states)


def _inspection_export(video: dict) -> dict | None:
    result = video["result"]
    key = result.get("snapshot_key")
    if (
        not result.get("review_draft")
        or not isinstance(key, str)
        or not re.fullmatch(r"[0-9a-f]{64}", key)
    ):
        return None
    visual = agent_videos.folder(root(), video["id"]) / "visual"
    path = visual / "review-drafts" / key[:20] / "draft-result.json"
    try:
        export = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if (
        export.get("snapshot_key") == key
        and "export_findings" in export
        and (export.get("technical_verification") or {}).get("technical_pass") is True
        and export.get("video_sha256")
    ):
        return export
    return None


def _published_by_admin(video: dict) -> bool:
    result = video["result"]
    publication = result.get("admin_publication") or {}
    return bool(
        publication.get("snapshot_key")
        and publication["snapshot_key"] == result.get("snapshot_key")
    )


def _placeholder_shots(report: dict) -> list[str]:
    return list(
        dict.fromkeys(
            str(row["shot_id"])
            for row in report.get("export_findings") or []
            if isinstance(row, dict)
            and row.get("kind") == "placeholder"
            and row.get("shot_id")
        )
    )


def _is_severe_canvas_overflow(finding: dict) -> bool:
    if not isinstance(finding, dict):
        return False
    if finding.get("kind") != "scene_region_box_violation":
        return False
    if "extends outside the canvas" not in str(finding.get("evidence") or ""):
        return False
    for box in finding.get("bounds") or []:
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        if any(isinstance(v, bool) for v in box):
            continue
        try:
            x0, y0, x1, y1 = (float(v) for v in box)
        except (TypeError, ValueError):
            continue
        if not all(math.isfinite(v) for v in (x0, y0, x1, y1)):
            return True
        lx, rx = (x0, x1) if x0 <= x1 else (x1, x0)
        ty, by = (y0, y1) if y0 <= y1 else (y1, y0)
        if (
            lx < -1000
            or ty < -1000
            or rx > 2280
            or by > 1720
            or (rx - lx) > 2500
            or (by - ty) > 2500
        ):
            return True
    return False


def _severe_overflow_shots(report: dict) -> list[str]:
    return list(
        dict.fromkeys(
            str(row["shot_id"])
            for row in report.get("export_findings") or []
            if _is_severe_canvas_overflow(row) and row.get("shot_id")
        )
    )


def queue_position(course_id: str) -> dict:
    """只数真正可运行的队列；转人工的任务不占位、不显示成正在生成。"""
    with database.get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM daily_course_videos WHERE status IN ('queued','running') ORDER BY updated_at,created_at"
        ).fetchall()
    projected = [(dict(row), _projection(dict(row))) for row in rows]
    ids = [row["course_id"] for row, state in projected if state["status"] == "queued"]
    running = sum(
        1 for _, state in projected if state["active"] and state["status"] != "queued"
    )
    return {
        "position": ids.index(course_id) + 1 if course_id in ids else 0,
        "queued": len(ids),
        "running": running,
    }


def present(course_id: str, *, public: bool = False) -> dict | None:
    video = get(course_id)
    if not video:
        return None
    if public:
        course = repo.get_course(course_id)
        approved_by_admin = _published_by_admin(video)
        if (
            video["status"] != "approved"
            or not course
            or course["status"] != "published"
        ):
            return None
        if approved_by_admin:
            inspection = _inspection_export(video)
            if (
                inspection is None
                or _placeholder_shots(inspection)
                or _severe_overflow_shots(inspection)
            ):
                return None
        else:
            q = quality_status(video["id"])
            if (
                q.get("status") != "passed"
                or q.get("review_draft")
                or _placeholder_shots(q)
                or _severe_overflow_shots(q)
            ):
                return None
        return {
            "id": video["id"],
            "title": video["result"].get("title"),
            "duration": video["result"].get("duration"),
            "width": video["result"].get("width"),
            "height": video["result"].get("height"),
        }
    result = {
        key: video[key]
        for key in (
            "id",
            "status",
            "stage",
            "progress",
            "note",
            "error",
            "result",
            "review_note",
            "reviewed_at",
            "created_at",
            "updated_at",
        )
    }
    projection = _projection(video)
    result.update(
        status=projection["status"],
        raw_status=projection["raw_status"],
        internal_status=projection["internal_status"],
        needs_admin=projection["needs_admin"],
        status_label=projection["label"],
        handoff=projection["handoff"],
    )
    result["stage_label"] = (
        projection["label"]
        if projection["status"] in video_state.LABELS
        else agent_videos.LABELS.get(video["stage"], "")
    )
    if projection["status"] == "queued":
        result["queue"] = queue_position(course_id)
    q = quality_status(video["id"])
    if projection["needs_admin"]:
        # 11-18：转人工后制作已经停下等人，不能再因为「还没有 quality.json」显示「检查中」。
        # 旧实现只看数据库原始状态 running，把 unchecked 兜底成 checking，页面于是同时
        # 出现「检查中」和「需要人工处理」两套说法。质量口径必须跟随统一状态投影。
        q = {
            **q,
            "status": "needs_admin",
            "blocking_issues": [],
            "notes": (
                "自动制作已停止，已有候选预览片可观看；内容尚未通过验收，请逐镜处置后重新导出。"
                if video.get("result", {}).get("review_draft")
                else "剩余镜头已全部转人工，制作检查暂停；按镜处置完才会继续出片。"
            ),
        }
    elif projection["active"] and q.get("status") == "unchecked":
        q = {"status": "checking", "gates": {}, "blocking_issues": []}
    result["quality"] = {
        k: q.get(k)
        for k in (
            "version",
            "status",
            "gates",
            "blocking_issues",
            "notes",
            "audio",
            "manual_review",
            "export_findings",
            "review_score",
            "min_shot_score",
            "auto_review",
        )
    }
    result["has_draft"] = (root() / video["id"] / "draft.json").is_file()
    result["generator"] = _generator_of(video)
    base = agent_videos.folder(root(), video["id"])
    result["has_key_frames"] = (
        base / "visual" / "candidate" / "review-package.json"
    ).is_file()
    # The production trace exists from the first research step, so a failed or running agent video can be inspected.
    result["has_trace"] = (
        result["generator"] == "agent" and (base / "editorial").is_dir()
    )
    result["can_resume"] = (
        (projection["retryable"] and video["status"] == "failed")
        or (video["status"] == "needs_admin" and not projection["handoff"])
    ) and (
        agent_videos.has_checkpoint(root(), video["id"])
        if result["generator"] == "agent"
        else (root() / video["id"] / "materials.json").is_file()
    )
    result["has_video"] = (
        video["status"] in ("pending_review", "approved", "rejected")
        or (
            video["status"] == "needs_admin"
            and video.get("result", {}).get("review_draft")
        )
    ) and (root() / video["id"] / "final.mp4").is_file()
    if result["has_video"] and video["status"] in ("needs_admin", "pending_review"):
        inspection = _inspection_export(video)
        result["publishable_export"] = (
            not video["result"].get("layout_pending_export")
            and inspection is not None
            and not _placeholder_shots(inspection)
            and not _severe_overflow_shots(inspection)
        )
    return result


def file(
    course_id: str, kind: str, *, public: bool = False, video_id: str = ""
) -> tuple[Path, str]:
    video = get(course_id)
    if not video or kind not in FILES or (video_id and video["id"] != video_id):
        raise VideoError("视频资源不存在或版本已经变化")
    if public and (kind == "draft" or present(course_id, public=True) is None):
        raise VideoError("视频尚未审核发布")
    is_review_draft = (
        not public
        and video["status"] == "needs_admin"
        and video.get("result", {}).get("review_draft")
    )
    if (
        kind in ("video", "cover", "subtitles")
        and not is_review_draft
        and video["status"]
        not in (
            "pending_review",
            "approved",
            "rejected",
        )
    ):
        raise VideoError("视频尚未生成完成")
    name, media = FILES[kind]
    path = root() / video["id"] / name
    if not path.is_file():
        raise VideoError("视频资源尚未生成")
    return path, media


def queue(course_id: str, *, regenerate: bool = False, auto_retry: int = 0) -> dict:
    from . import export_jobs

    course = repo.get_course(course_id)
    if not course or course["status"] not in ELIGIBLE or not course.get("cards"):
        raise VideoError("请先完成课程知识卡片")
    if len(course["cards"]) < len(course.get("outline") or []):
        raise VideoError("课程卡片尚未完整")
    existing = get(course_id) if regenerate else None
    if existing and export_jobs.is_running(course_id, existing["id"]):
        raise VideoError("此视频正在导出，请等导出结束")
    loop = asyncio.get_running_loop()
    video_id, now = uuid.uuid4().hex, repo.utcnow()
    with database.get_db() as conn:
        if regenerate:
            recovery, note = {}, ""
            condition, args = "status NOT IN ('queued','running')", ()
            if auto_retry:
                previous = get(course_id)
                if not previous or previous["status"] != "failed":
                    raise VideoError("视频已离开待重试状态")
                recovery = {
                    "auto_retry": auto_retry,
                    "generation_requested_at": _generation_requested_at(previous),
                }
                note = f"上次失败且没有可续的进度，重新开始（第 {auto_retry} 次）"
                condition, args = (
                    "id=? AND status='failed' AND updated_at=?",
                    (previous["id"], previous["updated_at"]),
                )
            claimed = conn.execute(
                "UPDATE daily_course_videos SET id=?,status='queued',stage='',progress=0,note=?,error='',"
                "result=?,review_note='',reviewed_at=NULL,created_at=?,updated_at=? "
                "WHERE course_id=? AND " + condition,
                (video_id, note, json.dumps(recovery), now, now, course_id, *args),
            ).rowcount
        else:
            claimed = conn.execute(
                "INSERT OR IGNORE INTO daily_course_videos(course_id,id,created_at,updated_at) VALUES(?,?,?,?)",
                (course_id, video_id, now, now),
            ).rowcount
    if not claimed:
        existing = get(course_id)
        if regenerate:
            raise VideoError("视频正在生成，请稍后再试")
        return existing
    _TASKS[course_id] = loop.create_task(
        _run(course_id, video_id), name=f"course-video-{course_id}"
    )
    logger.info(
        "每日课程视频排队 course=%s video=%s regenerate=%s",
        course_id,
        video_id,
        regenerate,
    )
    repo.add_event(
        course["date"],
        "视频已排队：独立编剧后生成，完成后等待人工审核",
        course_id=course_id,
    )
    return get(course_id)


def resume(
    course_id: str, *, cache_day: str | None = None, auto_retry: int = 0
) -> dict:
    from . import export_jobs

    course, video = repo.get_course(course_id), get(course_id)
    if (
        not course
        or course["status"] not in ELIGIBLE
        or not video
        or video["status"] not in ("failed", "needs_admin")
    ):
        raise VideoError("仅能恢复失败或已完成人工处置的视频任务")
    if export_jobs.is_running(course_id, video["id"]):
        raise VideoError("此视频正在导出，请等导出结束")
    if _generator_of(video) == "agent":
        if not agent_videos.has_checkpoint(root(), video["id"]):
            raise VideoError("这个视频还没有保存任何制作进度，请重新生成")
    elif not (root() / video["id"] / "materials.json").is_file():
        raise VideoError("视频任务没有可恢复的素材记录，请重新生成")
    loop = asyncio.get_running_loop()
    recovery = {"cache_day": cache_day} if cache_day else {}
    recovery["generation_requested_at"] = (
        _generation_requested_at(video) if auto_retry else repo.utcnow()
    )
    if auto_retry:
        recovery["auto_retry"] = auto_retry
        if key := (video.get("result") or {}).get("editorial_stall_key"):
            recovery["editorial_stall_key"] = key
    note = (
        f"上次失败，已排到队尾自动续跑（第 {auto_retry} 次）"
        if auto_retry
        else "从持久化检查点恢复"
    )
    if not update(
        course_id,
        video["id"],
        expect=(video["status"],),
        status="queued",
        stage="",
        progress=0,
        error="",
        result=recovery,
        note=note,
    ):
        raise VideoError("视频任务状态已经变化，请刷新")
    _TASKS[course_id] = loop.create_task(
        _run(course_id, video["id"]), name=f"course-video-{course_id}"
    )
    _archive_quality_on_resume(video["id"])
    repo.add_event(
        course["date"],
        "视频续跑已排队：从已保存的进度继续（已通过的事实、剧本与镜头会复用），仍须完成全部制作与发布检查",
        course_id=course_id,
    )
    return get(course_id)


def publish_inspection_export(
    course_id: str, video_id: str, snapshot_key: str, reason: str
) -> None:
    from services.explainer_video.lab.director.stages.parallel import RunLock
    from services.explainer_video.common import file_digest

    from . import export_jobs

    reason = reason.strip()
    if len(reason) < 4:
        raise VideoError("请填写发布理由")
    video = get(course_id)
    if (
        not video
        or video["id"] != video_id
        or video["status"] not in ("needs_admin", "pending_review")
    ):
        raise VideoError("当前视频状态已变化，请刷新")
    visual = agent_videos.folder(root(), video_id) / "visual"
    if not visual.is_dir():
        raise VideoError("成片制作记录不存在")
    with RunLock(visual):
        video = get(course_id)
        if (
            not video
            or video["id"] != video_id
            or video["result"].get("snapshot_key") != snapshot_key
        ):
            raise VideoError("成片版本已变化，请重新打开预览")
        if export_jobs.is_running(course_id, video_id):
            raise VideoError("成片正在导出，请在导出完成后重新打开预览")
        if video["result"].get("layout_pending_export"):
            raise VideoError("镜头版式已有调整，请重新导出后再发布")
        export = _inspection_export(video)
        if export is None:
            raise VideoError("请先使用「导出成片」生成可发布的版本")
        placeholders = _placeholder_shots(export)
        if placeholders:
            raise VideoError(
                f"镜头 {'、'.join(placeholders)} 仍是占位画面，请重新导出后发布"
            )
        overflows = _severe_overflow_shots(export)
        if overflows:
            raise VideoError(
                f"镜头 {'、'.join(overflows)} 存在严重越界几何（超出画布 >1000px），请修复并重新导出后再发布"
            )
        movie, _ = file(course_id, "video", video_id=video_id)
        if file_digest(movie) != export["video_sha256"]:
            raise VideoError("成片文件已变化，请重新导出")
        now = repo.utcnow()
        publication = {
            "snapshot_key": snapshot_key,
            "video_sha256": export["video_sha256"],
            "reason": reason[:500],
            "at": now,
        }
        if not update(
            course_id,
            video_id,
            expect=("needs_admin", "pending_review"),
            status="approved",
            result={**video["result"], "admin_publication": publication},
            note="管理员已确认发布成片",
            review_note=reason[:500],
            reviewed_at=now,
        ):
            raise VideoError("当前视频状态已变化，请刷新")
    course = repo.get_course(course_id)
    repo.add_event(
        course["date"], f"管理员发布导出成片 · {reason[:200]}", course_id=course_id
    )


def review(course_id: str, video_id: str, action: str, note: str = "") -> None:
    from . import export_jobs

    video = get(course_id)
    if not video or video["id"] != video_id:
        raise VideoError("视频版本已变化，请刷新后审核")
    if export_jobs.is_running(course_id, video_id):
        raise VideoError("此视频正在导出，请等导出结束后再审核")
    if action == "approve":
        if (video.get("result") or {}).get("layout_pending_export"):
            raise VideoError("镜头版式已有调整，请重新导出后再发布")
        file(course_id, "video", video_id=video_id)
        q = quality_status(video_id)
        if q.get("review_draft") or (video.get("result") or {}).get("review_draft"):
            raise VideoError("这是未通过验收的预览片，不能通过常规审核直接发布")
        if q.get("status") != "passed":
            raise VideoError(
                "制作质量检查未通过或旧版未检查，请重新生成后审核；不能只因有MP4就发布"
            )
        inspection = _inspection_export(video)
        for report in (q, inspection):
            if not report:
                continue
            placeholders = _placeholder_shots(report)
            if placeholders:
                raise VideoError(
                    f"镜头 {'、'.join(placeholders)} 仍是占位画面，请修复并重新导出后再发布"
                )
            overflows = _severe_overflow_shots(report)
            if overflows:
                raise VideoError(
                    f"镜头 {'、'.join(overflows)} 存在严重越界几何（超出画布 >1000px），请修复并重新导出后再发布"
                )
        target, states = "approved", ("pending_review",)
    elif action == "reject":
        if not note.strip():
            raise VideoError("请填写驳回原因")
        target, states = "rejected", ("pending_review", "approved")
    elif action == "unpublish":
        target, states = "pending_review", ("approved",)
    else:
        raise VideoError("不支持的审核操作")
    if not update(
        course_id,
        video_id,
        expect=states,
        status=target,
        review_note=note[:500],
        reviewed_at=repo.utcnow(),
    ):
        raise VideoError("当前状态不允许该操作，请刷新")
    course = repo.get_course(course_id)
    logger.info(
        "每日课程视频审核 course=%s video=%s action=%s status=%s",
        course_id,
        video_id,
        action,
        target,
    )
    repo.add_event(
        course["date"],
        f"视频审核：{action}" + (f" · {note[:200]}" if note else ""),
        course_id=course_id,
    )


def request_revision(
    course_id: str, video_id: str, items: list, reviewer: str = "admin"
) -> dict:
    """Frame-tied reviewer notes reopen only those shots; the agent revises them in the background."""
    from . import export_jobs

    video = get(course_id)
    if not video or video["id"] != video_id:
        raise VideoError("视频版本已变化，请刷新后再提意见")
    if export_jobs.is_running(course_id, video_id):
        raise VideoError("此视频正在导出，请等导出结束后再提交意见")
    if video["result"].get("generator") != "agent":
        raise VideoError("该视频由旧流程生成，不支持按帧修改；请重新生成")
    if video["status"] not in ("pending_review", "rejected"):
        raise VideoError("只有待审核或已驳回的视频可以按意见修改")
    added = agent_videos.request_revision(root(), video_id, items, reviewer)
    note = "；".join(
        f"{row['shot_id']}@{row['seconds']}s：{row['note']}" for row in added
    )[:500]
    if not update(
        course_id,
        video_id,
        expect=("pending_review", "rejected"),
        status="queued",
        stage="agent_revision",
        progress=0,
        error="",
        review_note=note,
        reviewed_at=repo.utcnow(),
    ):
        raise VideoError("当前状态不允许该操作，请刷新")
    course = repo.get_course(course_id)
    _TASKS[course_id] = asyncio.get_running_loop().create_task(
        _run(course_id, video_id, revision=True),
        name=f"course-video-revise-{course_id}",
    )
    repo.add_event(
        course["date"],
        f"视频按审核意见修改已排队：{len(added)} 条逐帧意见",
        course_id=course_id,
    )
    return get(course_id)


def _materials(course: dict, *, full_cards: bool = False) -> dict:
    from .pipeline import card_text

    cards = []
    for card in course.get("cards") or []:
        text = card_text(card["doc_id"])
        if full_cards:
            cards.append({**card, "text": text})
        else:
            cards.append(
                {
                    "doc_id": card["doc_id"],
                    "title": card.get("title"),
                    "text": text[:6000],
                }
            )
    category = course.get("category") or ""
    is_problem = category in (repo.MATH_PROBLEM_CATEGORY, repo.QUANT_GREENBOOK_CATEGORY)
    return {
        "title": course["title"],
        "category": category,
        "genre": "problem" if is_problem else "concept",
        "summary": course.get("summary"),
        "knowledge_point": course.get("knowledge_point"),
        "outline": course.get("outline"),
        **(
            {
                "math_problem": {
                    "statement": course["knowledge_point"],
                    "solution": course["reason"],
                }
            }
            if is_problem
            else {}
        ),
        "sources": course.get("sources"),
        "cards": cards,
    }


async def _run(course_id: str, video_id: str, *, revision: bool = False) -> None:
    global _SEM

    course = repo.get_course(course_id)
    last_saved = 0.0
    last_stage = ""
    last_prog = 0.0
    last_bucket = -1
    report_lock = threading.Lock()

    def report(stage, fraction, note):
        nonlocal last_saved, last_stage, last_prog, last_bucket
        fraction = max(0.0, min(1.0, fraction))
        bucket = int(fraction * 4)
        with report_lock:
            changed = stage != last_stage
            now = time.monotonic()
            progress = agent_videos.progress(stage, fraction)
            if not revision and stage != "done":
                progress = max(last_prog, progress)
            if changed or now - last_saved >= 1 or fraction == 0 or stage == "done":
                update(
                    course_id,
                    video_id,
                    expect=("running",),
                    stage=stage,
                    progress=progress,
                    note=note,
                )
                last_saved = now
                last_prog = progress
            if changed or bucket > last_bucket:
                logger.info(
                    "每日课程视频进度 course=%s video=%s stage=%s label=%s stage_progress=%.0f%% progress=%.1f%%",
                    course_id,
                    video_id,
                    stage,
                    agent_videos.LABELS.get(stage, stage),
                    fraction * 100,
                    progress * 100,
                )
                last_stage, last_bucket = stage, bucket

    retry_later = False
    try:
        video = get(course_id)
        if not video or video["id"] != video_id or video["status"] != "queued":
            return
        if _SEM is None:
            try:
                concurrent = int(os.getenv("DAILY_COURSES_VIDEO_CONCURRENT", "1"))
            except ValueError as exc:
                raise VideoError("DAILY_COURSES_VIDEO_CONCURRENT 必须为整数") from exc
            _SEM = asyncio.Semaphore(max(1, concurrent))

        async with _SEM:
            if not update(course_id, video_id, expect=("queued",), status="running"):
                return
            try:
                await asyncio.wait_for(
                    _work(course, course_id, video_id, revision, report),
                    _video_timeout(),
                )
            except asyncio.TimeoutError as exc:
                raise VideoError(
                    f"{TIMEOUT_MARK}（{_video_timeout() / 3600:g} 小时），先跳过，"
                    "稍后回到队尾从已保存的进度继续"
                ) from exc
    except asyncio.CancelledError:
        # 11-18：优雅停机时若制作现场已全部转人工，落 needs_admin 而不是 failed。
        # 旧实现无条件写 failed，重启后 start_background 又会把「中断」的行送回队尾，
        # 于是停下等人的片子被重新拉起来空转。字段口径与 except Exception 分支一致。
        current = get(course_id)
        handed_over = bool(current and _projection(current)["needs_admin"])
        update(
            course_id,
            video_id,
            expect=ACTIVE,
            status="needs_admin" if handed_over else "failed",
            error="" if handed_over else "视频任务中断；可单独重新生成",
            note=(
                "镜头已全部转人工，后台任务已停止，等待管理员按镜处置"
                if handed_over
                else "视频任务中断"
            ),
        )
        logger.warning(
            "每日课程视频任务中断 course=%s video=%s handed_over=%s",
            course_id,
            video_id,
            handed_over,
        )
        raise
    except Exception as error:  # pylint: disable=broad-except
        logger.exception("每日课程视频失败 course=%s video=%s", course_id, video_id)
        message = (
            str(error)
            if isinstance(error, VideoError)
            else f"视频生成异常：{type(error).__name__}"
        )
        current = get(course_id)
        if not current or current["id"] != video_id:
            return
        # 编剧无进展区别于逐镜转人工：仍可显式断点续跑，但不再自动烧额度。
        stall = isinstance(error, agent_videos.EditorialStalled)
        result = dict(current.get("result") or {})
        repeated = stall and result.get("editorial_stall_key") == error.key
        fields = {}
        if stall:
            result["editorial_stall_key"] = error.key
            fields["result"] = result
        elif result.pop("editorial_stall_key", None) is not None:
            fields["result"] = result
        if repeated:
            result["editorial_retry_stopped"] = True
            fields["note"] = (
                "同一份草稿连续卡在相同问题，已停止自动重试；修复后可手动续跑"
            )
        target = "needs_admin" if _projection(current)["needs_admin"] else "failed"
        if not update(
            course_id,
            video_id,
            expect=ACTIVE,
            status=target,
            error=message[:800],
            **fields,
        ):
            return
        workdir = root() / video_id
        workdir.mkdir(parents=True, exist_ok=True)
        _write_quality(workdir, status="blocked", blocking_issues=[message[:800]])
        agent_videos.reports(
            root(), video_id, fresh_seconds=0
        )  # what the agent did before it stopped
        if course:
            repo.add_event(
                course["date"], message[:500], course_id=course_id, level="error"
            )
        retry_later = not revision and target == "failed" and not repeated
    finally:
        _TASKS.pop(course_id, None)
    if retry_later:
        _retry_at_tail(course_id, video_id)


def _retry_at_tail(course_id: str, video_id: str, delay: float | None = None) -> None:
    """Return an unfinished generation to the queue during the course’s retry day."""
    if pipeline_paused():
        return
    video, course = get(course_id), repo.get_course(course_id)
    if (
        not video
        or not course
        or video["id"] != video_id
        or video["status"] != "failed"
    ):
        return
    if (video.get("result") or {}).get("editorial_retry_stopped"):
        return
    if _projection(video)["needs_admin"]:
        update(
            course_id,
            video_id,
            expect=("failed", "queued", "running"),
            status="needs_admin",
            note="需要人工处理：已停止自动重试",
        )
        return
    done = int((video.get("result") or {}).get("auto_retry") or 0)
    if datetime.now(repo.BEIJING) >= retry_deadline(course):
        logger.info(
            "每日课程视频已过当天重试期限，停止自动重试 course=%s attempts=%s",
            course_id,
            done,
        )
        return
    if _max_attempts() and done >= _max_attempts():
        return
    gap = _retry_gap() if delay is None else delay
    update(
        course_id,
        video_id,
        expect=("failed",),
        note=f"失败后将在 {gap / 60:g} 分钟后回到队尾重试（第 {done + 1} 次）",
    )
    asyncio.get_running_loop().call_later(
        gap, _requeue, course_id, video_id, done + 1, _generation_requested_at(video)
    )


def _requeue(
    course_id: str, video_id: str, attempt: int, requested_at: str | None = None
) -> None:
    from . import export_jobs

    if pipeline_paused():
        return
    video, course = get(course_id), repo.get_course(course_id)
    if (
        not video
        or not course
        or video["id"] != video_id
        or video["status"] != "failed"
    ):
        return  # already retried by hand, regenerated, or approved meanwhile
    if (video.get("result") or {}).get("editorial_retry_stopped"):
        return
    if datetime.now(repo.BEIJING) >= retry_deadline(course):
        return
    if requested_at is not None and _generation_requested_at(video) != requested_at:
        return
    if export_jobs.is_running(course_id, video_id):
        asyncio.get_running_loop().call_later(
            30, _requeue, course_id, video_id, attempt, requested_at
        )
        return
    saved = agent_videos.has_checkpoint(root(), video_id)
    try:
        if saved:
            resume(course_id, auto_retry=attempt)  # continue from saved progress
        else:
            queue(course_id, regenerate=True, auto_retry=attempt)
        logger.info("每日课程视频回到队尾重试 course=%s attempt=%s", course_id, attempt)
    except (
        VideoError
    ) as exc:  # the course itself is no longer eligible (cards removed, rejected, …)
        logger.info("每日课程视频无法重试，停止 course=%s reason=%s", course_id, exc)


async def _work(
    course: dict, course_id: str, video_id: str, revision: bool, report
) -> None:
    workdir = root() / video_id
    workdir.mkdir(parents=True, exist_ok=True)
    if revision:
        result = await agent_videos.revise(root(), video_id, report)
    else:
        mats = await asyncio.to_thread(_materials, course, full_cards=True)
        if isinstance(mats, dict):
            mats = {**mats, "engine": video_engine()}
        _save_json(workdir / "materials.json", mats)
        result = await agent_videos.produce(root(), video_id, course["title"], report)
    from . import pipeline as _pipeline

    q = quality_status(video_id)
    held = q.get("status") != "passed"
    if held and not q.get("film_ready"):
        raise VideoError(
            "制作检查未通过：" + "；".join(q.get("blocking_issues") or [])[:600]
        )
    auto_review = q.get("auto_review") if isinstance(q.get("auto_review"), dict) else {}
    auto_approved = (
        not held
        and not result.get("review_draft")
        and _pipeline.auto_publish_enabled()
        and auto_review.get("passed") is True
        and not _placeholder_shots(q)
        and not _severe_overflow_shots(q)
    )
    if auto_approved:
        summary = str(auto_review.get("summary") or "自动审片通过，已自动发布")
        update(
            course_id,
            video_id,
            expect=("running",),
            status="approved",
            stage="done",
            progress=1,
            result=result,
            note=summary[:300],
            review_note=summary[:500],
            reviewed_at=repo.utcnow(),
            error="",
        )
        agent_videos.reports(root(), video_id, fresh_seconds=0)
        latest_course = repo.get_course(course_id)
        if (
            latest_course
            and latest_course["status"] == "ready"
            and not (latest_course.get("moderation") or {}).get("flagged")
        ):
            try:
                _pipeline.publish(course_id)
            except _pipeline.DailyCourseError:
                logger.warning(
                    "视频自动发布后顺带发布课程跳过 course=%s", course_id, exc_info=True
                )
        logger.info(
            "每日课程视频自动审片通过并已自动发布 course=%s video=%s score=%s duration=%s",
            course_id,
            video_id,
            auto_review.get("avg_score"),
            result.get("duration"),
        )
        repo.add_event(
            course["date"],
            f"视频自动审片通过并已自动发布 · {summary[:200]}",
            course_id=course_id,
        )
        return

    # A finished film the agent judged not publishable still goes to review: the admin can watch it and
    # leave frame notes, but approval stays blocked until quality passes.
    auto_note = (
        str(auto_review.get("summary") or "")[:300]
        if auto_review.get("passed") is False
        else ""
    )
    update(
        course_id,
        video_id,
        expect=("running",),
        status="needs_admin" if result.get("review_draft") else "pending_review",
        stage="done",
        progress=1,
        result=result,
        note="已有候选预览片可观看；自动修改已停止，等待逐镜处理"
        if result.get("review_draft")
        else auto_note,
        error=(
            "成片已导出但未通过发布判定："
            + "；".join(q.get("blocking_issues") or [])[:700]
        )
        if held
        else "",
    )
    agent_videos.reports(root(), video_id, fresh_seconds=0)
    logger.info(
        "每日课程视频（agent）待人工审核 course=%s video=%s film_version=%s",
        course_id,
        video_id,
        result.get("film_version"),
    )
    repo.add_event(
        course["date"],
        (
            "视频已按意见修改完成，等待复审"
            if revision
            else (
                f"视频自动审片未通过，转人工审核 · {auto_note[:180]}"
                if auto_note
                else "视频生成完成，等待管理员检查画面、配音和事实后发布"
            )
        ),
        course_id=course_id,
        level="warning" if auto_note else "info",
    )


def _save_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def start_background() -> None:
    """After a restart: an interrupted agent run goes back to the front of the queue and continues from disk (its
    progress is saved); old-harness runs cannot, and are marked failed. Queued runs keep their order."""
    if pipeline_paused():
        logger.info("每日课程视频生成处于暂停状态，启动时不恢复任何视频任务")
        return
    loop = asyncio.get_running_loop()
    with database.get_db() as conn:
        running = conn.execute(
            "SELECT course_id,id,result FROM daily_course_videos WHERE status='running'"
        ).fetchall()
    for row in running:
        video = {"id": row["id"], "result": json.loads(row["result"] or "{}")}
        saved = agent_videos.has_checkpoint(root(), row["id"])
        if _generator_of(video) == "agent" and saved:
            # An updated_at earlier than every queued row, so it is the first to run again.
            with database.get_db() as conn:
                conn.execute(
                    "UPDATE daily_course_videos SET status='queued',note='服务重启，从已保存的进度继续',updated_at='0000' "
                    "WHERE course_id=? AND id=? AND status='running'",
                    (row["course_id"], row["id"]),
                )
        else:
            update(
                row["course_id"],
                row["id"],
                expect=("running",),
                status="failed",
                error="服务重启导致视频中断，可单独重试",
            )
    with database.get_db() as conn:
        queued = conn.execute(
            "SELECT course_id,id,stage FROM daily_course_videos WHERE status='queued' ORDER BY updated_at,created_at"
        ).fetchall()
        failed = conn.execute(
            "SELECT course_id,id,stage,error FROM daily_course_videos WHERE status='failed' ORDER BY updated_at"
        ).fetchall()
    # 转人工的任务不参与启动恢复；否则每次重启都会把已经要求人工判断的视频重新跑起来。
    for row in list(queued) + list(failed):
        current = get(row["course_id"])
        if current and _projection(current)["needs_admin"]:
            update(
                row["course_id"],
                row["id"],
                expect=("queued", "running", "failed"),
                status="needs_admin",
                note="需要人工处理：服务重启也不自动重试",
            )
    queued = [row for row in queued if get(row["course_id"])["status"] == "queued"]
    failed = [row for row in failed if get(row["course_id"])["status"] == "failed"]
    # Failed runs still inside their day go back in: the retry timers did not survive the restart, and a graceful
    # shutdown cancels the running video, which marks it failed (so the 'running' branch above never sees it).
    for row in failed:
        if row["stage"] == "agent_revision":
            continue
        interrupted = "视频任务中断" in (row["error"] or "")
        loop.call_soon(
            _retry_at_tail, row["course_id"], row["id"], 0 if interrupted else None
        )
    for row in queued:
        _TASKS[row["course_id"]] = loop.create_task(
            _run(row["course_id"], row["id"], revision=row["stage"] == "agent_revision")
        )


async def stop_background() -> None:
    tasks = list(_TASKS.values())
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    _TASKS.clear()
