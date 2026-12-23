"""每日课程管理后台：选题批次、候选审核、卡片生成、抽检、发布 / 下架。"""

from __future__ import annotations

import base64
import json
import mimetypes
import re
from pathlib import Path
from typing import Literal, Optional
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field, field_validator, model_validator

from config import CARDS_DIR
from routers.daily_courses import categories_payload
from services.daily_courses import (
    agent_videos,
    community,
    export_jobs,
    pipeline,
    repo,
    videos,
)
from services.explainer_video import VideoError
from services.daily_courses.cover import cover_path
from services.daily_courses.hotboard import base_url as hotboard_base_url
from services.daily_courses.pipeline import DailyCourseError
from utils.admin_auth import require_admin

router = APIRouter(
    prefix="/api/admin/daily-courses",
    tags=["admin"],
    dependencies=[Depends(require_admin)],
)

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ASSET_RE = re.compile(r"/api/documents/([0-9a-f-]{36})/asset/([^\"'\s)]+)")


def _date(value: str) -> str:
    if not _DATE_RE.match(value or ""):
        raise HTTPException(400, "日期格式应为 YYYY-MM-DD")
    return value


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except DailyCourseError as exc:
        raise HTTPException(409, str(exc)) from exc


def _admin_course(course: dict) -> dict:
    data = dict(course)
    data["has_cover"] = bool(course.get("cover_file"))
    data["video"] = videos.present(course["id"])
    if data["video"]:
        # 11-16：后台只显示"全片制作未完成"，管理员看不出发生了什么；附上具体阻塞与故障原因
        data["video"]["diagnosis"] = agent_videos.diagnosis(
            videos.root(), data["video"]["id"]
        )
        if data["video"]["status"] in export_jobs.INSPECTION_STATUSES:
            from services.explainer_video.lab.director.stages.layout_adjustment import (
                shots,
            )

            visual = agent_videos.folder(videos.root(), data["video"]["id"]) / "visual"
            data["video"]["layout_shots"] = shots(visual)
    data["progress"] = {
        "completed": len(course.get("cards") or []),
        "total": len(course.get("outline") or []),
    }
    return data


@router.get("")
def overview(date: str = Query("")):
    date = _date(date) if date else repo.beijing_today()
    return {
        "date": date,
        "today": repo.beijing_today(),
        "run": repo.get_run(date),
        "courses": [_admin_course(c) for c in repo.list_courses(date)],
        "dates": repo.list_run_dates(),
        "categories": categories_payload(),
        "hotboard_url": hotboard_base_url(),
        "schedule": pipeline.schedule_info(),
        "live": pipeline.live_state(),
        "covers_running": pipeline.cover_backfill_running(date),
        "math_problem_running": pipeline.math_problem_running(date),
        "ai_math_running": pipeline.ai_math_running(date),
        "llm_evolution_running": pipeline.llm_evolution_running(date),
        "quant_greenbook_running": pipeline.quant_greenbook_running(date),
        "retry": pipeline.retry_info(date),
        "events": repo.list_events(date, limit=150),
    }


@router.get("/events")
def events(date: str = Query(""), limit: int = Query(150, ge=1, le=500)):
    date = _date(date) if date else repo.beijing_today()
    return {"date": date, "events": repo.list_events(date, limit=limit)}


class ConfigBody(BaseModel):
    auto_run: Optional[bool] = None
    auto_publish: Optional[bool] = None
    hour: Optional[int] = Field(None, ge=0, le=23)
    candidates: Optional[int] = Field(None, ge=1, le=30)
    auto_generate: Optional[int] = Field(None, ge=0, le=30)


@router.put("/config")
def update_config(body: ConfigBody):
    return _call(pipeline.update_config, **body.model_dump())


class RunBody(BaseModel):
    date: str = ""
    force: bool = False


def _body_date(value: str) -> str:
    return _date(value) if value else repo.beijing_today()


@router.post("/run")
async def run_selection(body: RunBody):
    date = _body_date(body.date)
    _call(pipeline.start_selection, date, force=body.force)
    return {"date": date, "run": repo.get_run(date)}


class BatchBody(BaseModel):
    date: str = ""
    limit: int = Field(0, ge=0, le=50)


@router.post("/generate-batch")
async def generate_batch(body: BatchBody):
    """按评分把候选排队生成：limit=0 表示全部候选，否则凑满 limit 门。"""
    date = _body_date(body.date)
    queued = pipeline.queue_top_candidates(date, limit=body.limit)
    if queued:
        pipeline.log_event(date, f"管理员批量排队生成 {queued} 门课程")
    return {"queued": queued}


class DateBody(BaseModel):
    date: str = ""


@router.post("/ai-math")
async def start_ai_math(body: DateBody):
    date = _body_date(body.date)
    return {"started": _call(pipeline.start_ai_math, date)}


@router.post("/math-problem")
async def start_math_problem(body: DateBody):
    date = _body_date(body.date)
    return {"started": _call(pipeline.start_math_problem, date)}


@router.post("/llm-evolution")
async def start_llm_evolution(body: DateBody):
    date = _body_date(body.date)
    return {"started": _call(pipeline.start_llm_evolution, date)}


@router.post("/quant-greenbook")
async def start_quant_greenbook(body: DateBody):
    date = _body_date(body.date)
    return {"started": _call(pipeline.start_quant_greenbook, date)}


@router.post("/retry-failed")
async def retry_failed(body: DateBody):
    date = _body_date(body.date)
    queued = pipeline.retry_failed(date)
    if queued:
        pipeline.log_event(date, f"管理员重试 {queued} 门失败的课程")
    return {"queued": queued}


@router.post("/stop")
async def stop_all(body: DateBody):
    return pipeline.stop_all(_body_date(body.date))


@router.post("/covers")
async def backfill_covers(body: DateBody):
    """后台依次为缺封面的课程补生成封面。"""
    date = _body_date(body.date)
    return {"missing": _call(pipeline.start_cover_backfill, date)}


# ── 社区反馈：受众数据与评论管理（固定前缀，需在 /{course_id} 之前） ──


def _community_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except community.CommunityError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/feedback/overview")
def feedback_overview(days: int = Query(30, ge=1, le=180)):
    """近 N 天已发布课程的学习人数、完成率、喜欢数、评论数和待处理问题。"""
    return community.feedback_overview(days)


@router.get("/feedback/comments")
def feedback_comments(
    course_id: str = Query("", max_length=64),
    kind: str = Query("", max_length=20),
    filter: str = Query("all", max_length=20),  # noqa: A002
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    if kind and kind not in community.KINDS:
        raise HTTPException(400, "未知的评论类型")
    if filter not in community.ADMIN_FILTERS:
        raise HTTPException(400, "未知的筛选条件")
    return community.admin_list_comments(
        course_id=course_id, kind=kind, filter=filter, offset=offset, limit=limit
    )


class CommentActionBody(BaseModel):
    action: str
    note: str = Field("", max_length=500)


@router.post("/feedback/comments/{comment_id}")
def feedback_comment_action(comment_id: str, body: CommentActionBody):
    """hide 隐藏 / restore 恢复 / resolve 标记已处理 / unresolve / note 运营回复。"""
    _community_call(community.admin_update_comment, comment_id, body.action, body.note)
    return {"ok": True}


def _require(course_id: str) -> dict:
    course = repo.get_course(course_id)
    if not course:
        raise HTTPException(404, "课程不存在")
    return course


class MetaBody(BaseModel):
    title: Optional[str] = Field(None, max_length=60)
    summary: Optional[str] = Field(None, max_length=400)
    category: Optional[str] = Field(None, max_length=20)
    cover_scene: Optional[str] = Field(None, max_length=500)


@router.patch("/{course_id}")
def update_meta(course_id: str, body: MetaBody):
    _require(course_id)
    return _admin_course(_call(pipeline.update_meta, course_id, **body.model_dump()))


@router.post("/{course_id}/generate")
async def generate(course_id: str):
    _require(course_id)
    return _admin_course(_call(pipeline.queue_generation, course_id))


@router.post("/{course_id}/stop")
async def stop(course_id: str):
    _require(course_id)
    return _admin_course(_call(pipeline.stop_generation, course_id))


@router.post("/{course_id}/reject")
def reject(course_id: str):
    _require(course_id)
    return _admin_course(_call(pipeline.reject, course_id))


@router.post("/{course_id}/restore")
def restore(course_id: str):
    _require(course_id)
    return _admin_course(_call(pipeline.restore, course_id))


class PublishBody(BaseModel):
    force: bool = False


@router.post("/{course_id}/publish")
def publish(course_id: str, body: PublishBody):
    _require(course_id)
    return _admin_course(_call(pipeline.publish, course_id, force=body.force))


@router.post("/{course_id}/offline")
def offline(course_id: str):
    _require(course_id)
    return _admin_course(_call(pipeline.take_offline, course_id))


@router.post("/{course_id}/cover")
async def regenerate_cover(course_id: str):
    _require(course_id)
    try:
        course = await pipeline.regenerate_cover(course_id)
    except DailyCourseError as exc:
        raise HTTPException(409, str(exc)) from exc
    except Exception as exc:  # pylint: disable=broad-except
        raise HTTPException(502, f"封面生成失败：{type(exc).__name__}: {exc}") from exc
    return _admin_course(course)


@router.post("/{course_id}/moderate")
async def moderate(course_id: str):
    _require(course_id)
    try:
        course = await pipeline.remoderate(course_id)
    except DailyCourseError as exc:
        raise HTTPException(409, str(exc)) from exc
    return _admin_course(course)


class VideoReviewBody(BaseModel):
    video_id: str = Field(..., min_length=32, max_length=32)
    action: Literal["approve", "reject", "unpublish"]
    note: str = Field("", max_length=500)


class FrameNote(BaseModel):
    shot_id: str = Field(
        ..., min_length=2, max_length=48, pattern=r"^[a-z][a-z0-9-]{1,47}$"
    )
    seconds: float = Field(..., ge=0, le=60)
    note: str = Field(..., min_length=2, max_length=500)


class ForcePublishBody(BaseModel):
    video_id: str = Field(..., min_length=32, max_length=32)
    reason: str = Field(..., min_length=4, max_length=500)
    snapshot_key: str | None = Field(None, pattern=r"^[a-f0-9]{64}$")
    # 空表示接受当前全部真问题；否则按 {shot_id, rule} 逐条接受
    items: list[dict] | None = None


class ReleaseExportBody(BaseModel):
    video_id: str = Field(..., min_length=32, max_length=32)
    reason: str = Field("", max_length=500)


class VideoVersionBody(BaseModel):
    video_id: str | None = Field(None, min_length=32, max_length=32)


class VideoFeedbackBody(BaseModel):
    video_id: str = Field(..., min_length=32, max_length=32)
    items: list[FrameNote] = Field(..., min_length=1, max_length=30)


class HandoffBody(BaseModel):
    video_id: str = Field(..., min_length=32, max_length=32)
    shot_id: str = Field(..., min_length=2, max_length=48)
    action: Literal["revise", "simplify", "accept"]
    note: str = Field("", max_length=800)
    use_suggestions: bool = False

    @field_validator("note", mode="before")
    @classmethod
    def trim_note(cls, value):
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def require_direction(self):
        if self.use_suggestions and self.action != "revise":
            raise ValueError("只有返修可以引用系统审片建议")
        if len(self.note) < 2 and not (self.use_suggestions and not self.note):
            raise ValueError("请填写至少 2 个字的处理意见")
        return self


class VideoPauseBody(BaseModel):
    reason: str = Field("管理员暂停视频生成", max_length=200)


@router.post("/{course_id}/video/generate")
async def generate_video(course_id: str, body: VideoVersionBody | None = None):
    _require(course_id)
    video = videos.get(course_id)
    if (
        body
        and "video_id" in body.model_fields_set
        and (video or {}).get("id") != body.video_id
    ):
        raise HTTPException(409, "视频版本已变化，请刷新")
    try:
        videos.queue(course_id, regenerate=video is not None)
    except VideoError as exc:
        raise HTTPException(409, str(exc)) from exc
    return _admin_course(_require(course_id))


@router.post("/{course_id}/video/handoff")
async def handle_video_handoff(course_id: str, body: HandoffBody):
    """处理单镜转人工：打回修改、简化要求，或明确接受当前版本。"""
    from services.explainer_video.lab.director.stages.parallel import RunLock

    _require(course_id)
    video = videos.get(course_id)
    if not video or video["id"] != body.video_id:
        raise HTTPException(409, "视频版本已变化，请刷新")
    if export_jobs.is_running(course_id, body.video_id):
        raise HTTPException(409, "此视频正在导出，请等导出结束")
    allowed = ("needs_admin", "failed")
    if video["status"] not in allowed:
        raise HTTPException(409, "请等待当前制作结束后再处理镜头")
    root = videos.root()
    visual = agent_videos.folder(root, body.video_id) / "visual"
    if not (visual / "visual-session.json").is_file():
        raise HTTPException(409, "镜头制作记录已变化，请刷新")
    try:
        with RunLock(visual):
            if body.action == "revise":
                result = agent_videos.reopen_handoff(
                    root,
                    body.video_id,
                    body.shot_id,
                    body.note,
                    use_suggestions=body.use_suggestions,
                )
            else:
                result = agent_videos.resolve_handoff(
                    root, body.video_id, body.shot_id, body.action, body.note
                )
        if result["remaining"]:
            videos.update(
                course_id,
                body.video_id,
                expect=allowed,
                status="needs_admin",
                error="",
                note=f"已处理 {body.shot_id}；还有 {len(result['remaining'])} 镜需要人工处理",
            )
        else:
            # 11-17：先把「全部处置完」落库并清掉旧失败原因，再启动制作。
            # 以前直接 resume，一旦失败就整个回滚成 409，页面还在显示
            # 「视频任务中断」和已被接受的 s4/s1 旧审片意见。
            videos.update(
                course_id,
                body.video_id,
                expect=allowed,
                error="",
                note=f"已处理 {body.shot_id}：全部转人工镜头均已处置，继续制作",
            )
            try:
                videos.resume(course_id)
            except VideoError as exc:
                videos.update(
                    course_id,
                    body.video_id,
                    expect=allowed,
                    status="needs_admin",
                    error=f"镜头处理已保存，自动续跑未启动：{str(exc)[:160]}",
                    note=f"已处理 {body.shot_id}，全部转人工镜头均已处置",
                )
    except VideoError as exc:
        raise HTTPException(409, str(exc)) from exc
    return _admin_course(_require(course_id))


@router.post("/{course_id}/video/review")
def review_video(course_id: str, body: VideoReviewBody):
    _require(course_id)
    try:
        videos.review(course_id, body.video_id, body.action, body.note)
    except VideoError as exc:
        raise HTTPException(409, str(exc)) from exc
    return _admin_course(_require(course_id))


@router.post("/{course_id}/video/force-publish")
def force_publish_video(course_id: str, body: ForcePublishBody):
    """管理员确认发布已预览的导出版本，或接受常规审核中的遗留问题。"""
    _require(course_id)
    try:
        if export_jobs.is_running(course_id, body.video_id):
            raise VideoError("此视频正在导出，请等导出结束")
        video = videos.get(course_id)
        if not video or video["id"] != body.video_id:
            raise VideoError("视频版本已变化，请刷新")
        if (video.get("result") or {}).get("layout_pending_export"):
            raise VideoError("镜头版式已有调整，请重新导出后再发布")
        if body.snapshot_key:
            videos.publish_inspection_export(
                course_id, body.video_id, body.snapshot_key, body.reason
            )
        else:
            if video["status"] != "pending_review":
                raise VideoError("当前视频状态已变化，请刷新")
            agent_videos.force_publish(
                videos.root(), body.video_id, body.reason, body.items
            )
            videos.review(course_id, body.video_id, "approve", body.reason)
    except VideoError as exc:
        raise HTTPException(409, str(exc)) from exc
    return _admin_course(_require(course_id))


@router.post("/{course_id}/video/export-released")
async def export_released_video(course_id: str, body: ReleaseExportBody):
    """后台按现有分镜导出管理员查看的成片，并记录画面问题。"""
    _require(course_id)
    video = videos.get(course_id)
    if not video or video["id"] != body.video_id:
        raise HTTPException(409, "视频版本已变化，请刷新")
    if video["status"] not in export_jobs.INSPECTION_STATUSES:
        raise HTTPException(409, "请等待当前制作结束后再导出")
    # 没有画面源码要立刻说清楚，不能让管理员等几分钟才发现白等。
    session = (
        agent_videos.folder(videos.root(), body.video_id)
        / "visual"
        / "director-session.json"
    )
    if not session.is_file():
        raise HTTPException(409, "这个视频还没有分镜与画面源码，无法导出")
    await export_jobs.start(course_id, body.video_id, body.reason, inspection=True)
    return _admin_course(_require(course_id))


@router.get("/{course_id}/video/export-progress")
def video_export_progress(course_id: str, video_id: str = Query(...)):
    """轮询放行导出进度；结束后附上最新 course 供页面刷新。"""
    _require(course_id)
    video = videos.get(course_id)
    if not video or video["id"] != video_id:
        raise HTTPException(409, "视频版本已变化，请刷新")
    job = export_jobs.current(course_id, video_id)
    payload = {"job": job}
    if job and job.get("state") in ("done", "failed", "interrupted"):
        payload["course"] = _admin_course(_require(course_id))
    return payload


class BoxAdjustment(BaseModel):
    dx: float = Field(ge=-1280, le=1280)
    dy: float = Field(ge=-720, le=720)
    scale: float = Field(ge=0.65, le=1.7)
    anchor: tuple[float, float]


class LayoutAdjustmentBody(BaseModel):
    video_id: str
    shot_id: str
    source_key: str = Field(pattern=r"^[a-f0-9]{64}$")
    changes: dict[str, BoxAdjustment] = Field(max_length=1000)


def _layout_folder(course_id: str, video_id: str):
    _require(course_id)
    video = videos.get(course_id)
    if not video or video["id"] != video_id:
        raise HTTPException(409, "视频版本已变化，请刷新")
    if video["status"] not in export_jobs.INSPECTION_STATUSES or export_jobs.is_running(
        course_id, video_id
    ):
        raise HTTPException(409, "请等制作或导出结束后再调整版式")
    return agent_videos.folder(videos.root(), video_id) / "visual", video


@router.get("/{course_id}/video/layout")
def video_layout(course_id: str, version: str, shot_id: str):
    from services.explainer_video.lab.director.stages.layout_adjustment import edit_page

    folder, _ = _layout_folder(course_id, version)
    try:
        page = edit_page(folder, shot_id)
    except VideoError as error:
        raise HTTPException(409, str(error)) from error
    return HTMLResponse(
        page,
        headers={
            "Cache-Control": "private, no-store",
            "Content-Security-Policy": (
                "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval'; "
                "img-src data:; style-src 'unsafe-inline'"
            ),
        },
    )


@router.post("/{course_id}/video/layout")
async def save_video_layout(course_id: str, body: LayoutAdjustmentBody):
    from services.explainer_video.lab.director.stages.layout_adjustment import (
        save_boxes,
    )
    from services.explainer_video.lab.director.stages.parallel import RunLock

    folder, _ = _layout_folder(course_id, body.video_id)
    try:
        with RunLock(folder):
            _, video = _layout_folder(course_id, body.video_id)
            changed = save_boxes(
                folder,
                body.shot_id,
                body.source_key,
                {key: value.model_dump() for key, value in body.changes.items()},
            )
            if changed:
                videos.update(
                    course_id,
                    body.video_id,
                    expect=tuple(export_jobs.INSPECTION_STATUSES),
                    result={
                        **(video.get("result") or {}),
                        "layout_pending_export": True,
                    },
                )
    except VideoError as error:
        raise HTTPException(409, str(error)) from error
    return {"saved": True, "course": _admin_course(_require(course_id))}


@router.get("/{course_id}/video/key-frames")
def video_key_frames(course_id: str, version: str = Query(...)):
    """Every shot's sampled key frames, on-screen text, review history and reviewer notes."""
    _require(course_id)
    video = videos.get(course_id)
    if not video or video["id"] != version:
        raise HTTPException(404, "视频版本已变化")
    try:
        data = agent_videos.package(videos.root(), video["id"])
    except VideoError as exc:
        raise HTTPException(404, str(exc)) from exc
    for shot in data["shots"]:
        shot.pop("contact", None)
        for frame in shot["frames"]:
            frame.pop("image", None)
    return data


@router.get("/{course_id}/video/key-frames/{shot_id}/{index}.jpg")
def video_key_frame(
    course_id: str, shot_id: str, index: int, version: str = Query(...)
):
    _require(course_id)
    video = videos.get(course_id)
    if (
        not video
        or video["id"] != version
        or not re.fullmatch(r"[a-z][a-z0-9-]{1,47}", shot_id)
    ):
        raise HTTPException(404, "关键帧不存在或版本已变化")
    try:
        path = agent_videos.frame(videos.root(), video["id"], shot_id, index)
    except VideoError as exc:
        raise HTTPException(404, str(exc)) from exc
    return FileResponse(
        path, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"}
    )


@router.post("/{course_id}/video/feedback")
async def video_feedback(course_id: str, body: VideoFeedbackBody):
    """Reviewer notes tied to shot + time; the agent revises only those shots in the background."""
    _require(course_id)
    try:
        videos.request_revision(
            course_id, body.video_id, [item.model_dump() for item in body.items]
        )
    except VideoError as exc:
        raise HTTPException(409, str(exc)) from exc
    return _admin_course(_require(course_id))


@router.post("/{course_id}/video/resume")
async def resume_video(course_id: str, body: VideoVersionBody | None = None):
    """Continue a failed video from its saved state instead of starting over."""
    _require(course_id)
    if body and body.video_id:
        video = videos.get(course_id)
        if not video or video["id"] != body.video_id:
            raise HTTPException(409, "视频版本已变化，请刷新")
    try:
        videos.resume(course_id)
    except VideoError as exc:
        raise HTTPException(409, str(exc)) from exc
    return _admin_course(_require(course_id))


@router.get("/video/pipeline")
def video_pipeline_state():
    """管理员一眼看到：视频生成是否被暂停、为什么、还有没有活动任务。"""
    return videos.pause_state()


@router.post("/video/pause")
async def pause_video_generation(body: VideoPauseBody):
    """真正停止：落盘开关 + 活动任务标 canceled + 取消内存里的后台 Task。"""
    return await videos.stop_all(body.reason.strip() or "管理员暂停视频生成")


@router.post("/video/unpause")
def unpause_video_generation():
    """只解除开关，不自动复活任何已取消的任务；需要管理员逐部点生成/续跑。"""
    return videos.set_pipeline_paused(False)


@router.get("/{course_id}/video/report-link")
def video_report_link(
    course_id: str,
    version: str = Query(...),
    page: Literal["trace", "key_frames"] = Query(...),
):
    """A short-lived URL for one report page of this video's run (the production trace or the key-frame page).

    The pages link to the run's saved model inputs and outputs by relative path, which an iframe can only follow
    if the URL itself carries the authorisation; the admin bearer token cannot ride on those links.
    """
    _require(course_id)
    video = videos.get(course_id)
    if not video or video["id"] != version:
        raise HTTPException(404, "视频版本已变化")
    built = agent_videos.reports(videos.root(), video["id"])
    if page not in built:
        raise HTTPException(
            404,
            "关键帧审核页还没有生成（成片导出后才有）"
            if page == "key_frames"
            else "这个视频还没有制作记录",
        )
    ticket = report_ticket(course_id, video["id"])
    return {
        "url": f"/api/daily-course-video-reports/{ticket}/{built[page]}",
        "expires_in": REPORT_TICKET_SECONDS,
    }


@router.get("/{course_id}/video/draft")
def video_draft(course_id: str, version: str = Query(...)):
    _require(course_id)
    try:
        path, _ = videos.file(course_id, "draft", video_id=version)
    except VideoError as exc:
        raise HTTPException(404, str(exc)) from exc
    return json.loads(path.read_text(encoding="utf-8"))


@router.get("/{course_id}/video/quality")
def video_quality(course_id: str, version: str = Query(...)):
    _require(course_id)
    video = videos.get(course_id)
    if not video or video["id"] != version:
        raise HTTPException(404, "视频版本已变化")
    folder = videos.root() / video["id"]
    result = {"quality": videos.quality_status(video["id"])}
    for name in (
        "facts",
        "explain",
        "candidates",
        "plan",
        "bible",
        "prop_review",
        "preview_review",
        "stages",
        "visual_review",
    ):
        path = folder / f"{name}.json"
        if path.is_file():
            data = json.loads(path.read_text())
            result[name] = data.get("stages", {}) if name == "stages" else data
    result["sheets"] = {
        kind: f"sheet_{kind}-0.jpg"
        for kind in ("props", "sweep", "preview", "film")
        if (folder / "keyframes" / f"sheet_{kind}-0.jpg").is_file()
    }
    path = folder / "frames.json"
    if path.is_file():
        result["frames"] = {
            key: {
                "files": [Path(p).name for p in row["paths"]],
                "times": row["times"],
                "visible_change": row["visible_change"],
            }
            for key, row in json.loads(path.read_text()).items()
            if not key.startswith("_")
        }
    return result


@router.get("/{course_id}/video/frames/{filename}")
def video_frame(course_id: str, filename: str, version: str = Query(...)):
    _require(course_id)
    video = videos.get(course_id)
    if (
        not video
        or video["id"] != version
        or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}-\d{1,2}\.jpg", filename)
    ):
        raise HTTPException(404, "关键帧不存在或版本已变化")
    path = videos.root() / video["id"] / "keyframes" / filename
    if not path.is_file():
        raise HTTPException(404, "关键帧不存在")
    return FileResponse(
        path, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"}
    )


@router.get("/{course_id}/video/media/{kind}")
def video_preview(
    course_id: str,
    kind: Literal["video", "cover", "subtitles"],
    version: str = Query(...),
):
    _require(course_id)
    try:
        path, media = videos.file(course_id, kind, video_id=version)
    except VideoError as exc:
        raise HTTPException(404, str(exc)) from exc
    return FileResponse(
        path, media_type=media, headers={"Cache-Control": "private, no-store"}
    )


@router.get("/{course_id}/cover")
def cover(course_id: str):
    course = _require(course_id)
    path = cover_path(course.get("cover_file", ""))
    if not path:
        raise HTTPException(404, "封面不存在")
    return FileResponse(path, media_type="image/webp")


@router.get("/{course_id}/cards/{doc_id}", response_class=HTMLResponse)
def card_preview(course_id: str, doc_id: str):
    """抽检用：返回卡片 HTML，配图内联为 data URL（管理员无普通用户 token）。"""
    course = _require(course_id)
    if doc_id not in {c.get("doc_id") for c in course.get("cards") or []}:
        raise HTTPException(404, "卡片不存在")
    card_dir = (CARDS_DIR / doc_id).resolve()
    path = card_dir / "card.html"
    if not path.is_file():
        raise HTTPException(404, "卡片不存在")
    page = path.read_text(encoding="utf-8", errors="ignore")

    def inline(match: re.Match) -> str:
        if match.group(1) != doc_id:
            return match.group(0)
        asset = (card_dir / unquote(match.group(2))).resolve()
        if card_dir not in asset.parents or not asset.is_file():
            return match.group(0)
        mime = mimetypes.guess_type(asset.name)[0] or "application/octet-stream"
        return f"data:{mime};base64,{base64.b64encode(asset.read_bytes()).decode()}"

    return HTMLResponse(_ASSET_RE.sub(inline, page))


# ---- Report pages behind a short-lived ticket (no admin header: they open in an iframe and follow relative links) ----
REPORT_TICKET_SECONDS = 1800
_REPORT_TICKET_AUDIENCE = "wesmartflow:video_report"
report_router = APIRouter(prefix="/api/daily-course-video-reports", tags=["admin"])


def report_ticket(course_id: str, video_id: str) -> str:
    from config import JWT_SECRET
    from utils.jwt_tokens import encode_token

    return encode_token(
        subject=video_id,
        audience=_REPORT_TICKET_AUDIENCE,
        master_secret=JWT_SECRET,
        expires_in_hours=REPORT_TICKET_SECONDS / 3600,
        extra_claims={
            "kind": "video-report",
            "course": course_id,
            "video": video_id,
        },
    )


@report_router.get("/{ticket}/{relative:path}")
def video_report_file(ticket: str, relative: str):
    import jwt
    from config import JWT_SECRET
    from utils.jwt_tokens import decode_token

    try:
        claims = decode_token(
            ticket,
            audience=_REPORT_TICKET_AUDIENCE,
            master_secret=JWT_SECRET,
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(401, "链接已过期，请在后台重新打开") from exc
    if claims.get("kind") != "video-report":
        raise HTTPException(401, "链接无效")
    video = videos.get(claims.get("course") or "")
    if not video or video["id"] != claims.get("video"):
        raise HTTPException(404, "视频版本已变化")
    try:
        path, media = agent_videos.report_file(
            videos.root(), video["id"], unquote(relative)
        )
    except VideoError as exc:
        raise HTTPException(404, str(exc)) from exc
    # Same origin as the app, so the page is sandboxed: scripts may run for the page's own toggles, but it cannot
    # read the admin's storage or call the API as the admin.
    return FileResponse(
        path,
        media_type=media,
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox allow-scripts allow-popups; default-src 'self' data: 'unsafe-inline'",
            "Referrer-Policy": "no-referrer",
        },
    )
