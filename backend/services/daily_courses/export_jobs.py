"""放行导出的后台任务与可轮询进度。

11-18：管理员点「直接导出成片」后，同步请求跑了 4 分 35 秒，页面只有一个
转圈按钮。导出本身每一步都在磁盘上留下产物（逐镜渲染目录、拼接、校验、
片头、收尾），只是没有接口把它们读给页面。

这里把导出改成后台任务：请求立即返回，进度快照原子写到
`<video_id>/export-progress.json`，前端按阶段轮询。进度是**磁盘事实**，
不是估算，也不依赖内存状态；服务重启丢了 task 时，陈旧/孤儿的 running
会明确标成 interrupted，绝不假装还在跑。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

from services.daily_courses import agent_videos, videos

logger = logging.getLogger(__name__)

PROGRESS_FILE = "export-progress.json"
STALE_SECONDS = 20 * 60

STAGES = {
    "queued": ("已排队，等待开始", 0),
    "render_shots": ("按当前源码逐镜渲染", 0),
    "concat": ("拼接画面轨", 74),
    "sound": ("配乐与正片合成", 80),
    "verify": ("逐帧技术校验", 86),
    "composed": ("字幕、片头片尾与审核包", 90),
    "finalize": ("写入成片与质量状态", 96),
    "done": ("成片已就绪", 100),
}

_LOCK = threading.RLock()  # read() 会在 mark()/finish() 持锁时被调用
_TASKS: dict[str, asyncio.Task] = {}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


def progress_path(root: Path, video_id: str) -> Path:
    return Path(root) / video_id / PROGRESS_FILE


def percent_for(stage: str, shots_done: int = 0, shots_total: int = 0) -> int:
    """阶段百分比。只有 render_shots 有真实分母（镜头数），其余是阶段刻度。"""
    if stage == "render_shots":
        if shots_total > 0:
            return max(0, min(70, round(70 * shots_done / shots_total)))
        return 5
    return STAGES.get(stage, ("", 0))[1]


def _write(root: Path, video_id: str, job: dict) -> dict:
    path = progress_path(root, video_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)  # 轮询永远读到完整的一份快照
    return job


def read(root: Path, video_id: str) -> dict | None:
    path = progress_path(root, video_id)
    try:
        job = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if job.get("state") == "running":
        try:
            updated = datetime.fromisoformat(job["updated_at"])
        except (KeyError, ValueError):
            updated = _now()
        if (_now() - updated).total_seconds() > STALE_SECONDS:
            job.update(
                state="interrupted",
                error="导出长时间没有进展（服务可能已重启），请重新点「直接导出成片」",
                finished_at=_iso(_now()),
            )
            with _LOCK:
                return _write(root, video_id, job)
    return job


def begin(root: Path, video_id: str, *, shots_total: int = 0, reason: str = "") -> dict:
    now = _iso(_now())
    job = {
        "job": "released-export",
        "video_id": video_id,
        "state": "running",
        "stage": "queued",
        "label": STAGES["queued"][0],
        "percent": 0,
        "shots_done": 0,
        "shots_total": shots_total,
        "current_shot": "",
        "note": "准备渲染",
        "error": "",
        "reason": reason,
        "started_at": now,
        "updated_at": now,
        "finished_at": None,
    }
    with _LOCK:
        return _write(root, video_id, job)


def mark(
    root: Path,
    video_id: str,
    stage: str,
    *,
    shot: str | None = None,
    shots_done: int | None = None,
    shots_total: int | None = None,
    note: str = "",
) -> dict:
    with _LOCK:
        job = read(root, video_id) or begin(root, video_id)
        if job.get("state") != "running":
            return job
        done = max(job.get("shots_done") or 0, int(shots_done or 0))
        total = max(job.get("shots_total") or 0, int(shots_total or 0))
        percent = max(job.get("percent") or 0, percent_for(stage, done, total))
        job.update(
            stage=stage,
            label=STAGES.get(stage, (stage, percent))[0],
            percent=percent,
            shots_done=done,
            shots_total=total,
            current_shot=shot or job.get("current_shot") or "",
            note=note
            or (
                f"已渲染 {done}/{total} 镜"
                if stage == "render_shots"
                else STAGES.get(stage, (stage, ""))[0]
            ),
            updated_at=_iso(_now()),
        )
        return _write(root, video_id, job)


def _finish(root: Path, video_id: str, state: str, error: str = "") -> dict:
    with _LOCK:
        job = read(root, video_id) or begin(root, video_id)
        job.update(
            state=state,
            error=error,
            percent=100 if state == "done" else (job.get("percent") or 0),
            label="成片已就绪"
            if state == "done"
            else ("导出失败" if state == "failed" else "导出已中断"),
            finished_at=_iso(_now()),
            updated_at=_iso(_now()),
        )
        return _write(root, video_id, job)


def finish(root: Path, video_id: str) -> dict:
    return _finish(root, video_id, "done")


def fail(root: Path, video_id: str, error: str) -> dict:
    return _finish(root, video_id, "failed", str(error)[:800])


def _key(course_id: str, video_id: str) -> str:
    return f"{course_id}:{video_id}"


def is_running(course_id: str, video_id: str) -> bool:
    task = _TASKS.get(_key(course_id, video_id))
    return bool(task and not task.done())


INSPECTION_STATUSES = frozenset({"failed", "needs_admin", "pending_review"})


def execute(
    root: Path, course_id: str, video_id: str, reason: str, *, inspection=False
) -> None:
    """后台线程里跑完整个导出；DB 只在成片确实存在之后才落 pending_review。"""

    def progress(stage, **detail):
        mark(
            root,
            video_id,
            stage,
            shot=detail.get("shot"),
            shots_done=detail.get("shots_done"),
            shots_total=detail.get("shots_total"),
            note=detail.get("note", ""),
        )

    try:
        initial = videos.get(course_id) if inspection else None
        if inspection and (
            not initial
            or initial["id"] != video_id
            or initial["status"] not in INSPECTION_STATUSES
        ):
            fail(root, video_id, "视频版本或制作状态已变化，请刷新")
            return
        mark(root, video_id, "render_shots", note="开始按当前源码渲染")
        if inspection:
            result = agent_videos.review_draft(
                root, video_id, inspection=True, on_progress=progress
            )
        else:
            result = agent_videos.export_released(
                root, video_id, reason=reason, on_progress=progress
            )
        video = videos.get(course_id)
        if inspection and (not video or video["id"] != video_id):
            fail(root, video_id, "视频版本已变化，请刷新")
            return
        if video and video["id"] == video_id:
            updated = videos.update(
                course_id,
                video_id,
                expect=(initial["status"] if inspection else video["status"],),
                status="needs_admin" if inspection else "pending_review",
                stage="done",
                progress=1,
                error="",
                note="已导出，可观看整片并查看问题记录"
                if inspection
                else "管理员放行后直接导出成片，等待人工完整观看",
                **({"result": result} if inspection else {}),
            )
            if inspection and not updated:
                fail(root, video_id, "视频状态已变化，请刷新")
                return
        finish(root, video_id)
    except Exception as error:  # pylint: disable=broad-except
        logger.exception("放行导出失败 course=%s video=%s", course_id, video_id)
        fail(root, video_id, str(error))


async def start(
    course_id: str, video_id: str, reason: str = "", *, inspection=False
) -> dict:
    """立即返回：只写一份初始进度并把耗时渲染丢到后台，不阻塞 HTTP 请求。"""
    key = _key(course_id, video_id)
    running = _TASKS.get(key)
    if running and not running.done():
        return read(videos.root(), video_id) or {"state": "running"}
    root = videos.root()
    job = begin(root, video_id, reason=reason)

    async def runner():
        try:
            await asyncio.to_thread(
                execute, root, course_id, video_id, reason, inspection=inspection
            )
        finally:
            _TASKS.pop(key, None)

    _TASKS[key] = asyncio.create_task(runner())
    return job


async def wait_for(course_id: str, video_id: str) -> None:
    """等某个导出结束：测试与优雅停机用，不是给页面轮询用的。"""
    task = _TASKS.get(_key(course_id, video_id))
    if task:
        await task


async def stop_all() -> None:
    """优雅停机：取消仍在运行中的视频导出后台任务。"""
    tasks = [t for t in _TASKS.values() if not t.done()]
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    _TASKS.clear()


def current(course_id: str, video_id: str) -> dict | None:
    job = read(videos.root(), video_id)
    if (
        job
        and job.get("state") == "running"
        and _key(course_id, video_id) not in _TASKS
    ):
        # 服务重启会丢掉内存 task；磁盘上却还写着 running。
        return _finish(
            videos.root(),
            video_id,
            "interrupted",
            "导出任务已中断（服务重启或任务丢失），请重新点「直接导出成片」",
        )
    return job
