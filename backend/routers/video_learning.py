"""个性化视频学习路由（/api/video-learning）。

所有业务接口严格校验登录用户归属与灰度准入；媒体与关键帧接口支持
``Authorization: Bearer`` 或仅绑定单任务 ID 的短时签名 ``media_token``，
避免无鉴权公开链接泄露个人视频。
"""

from __future__ import annotations

from typing import Literal, Optional

import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from config import JWT_SECRET
from dependencies import decode_access_token, get_current_user
from services.explainer_video import VideoError
from services.video_learning import access, postprocess, service
from utils.jwt_tokens import decode_token, encode_token

router = APIRouter(prefix="/api/video-learning", tags=["video-learning"])

_MEDIA_TOKEN_MINUTES = 60
_VIDEO_MEDIA_AUDIENCE = "wesmartflow:video_media"


def _issue_media_token(user_id: str, lesson_id: str) -> str:
    return encode_token(
        subject=user_id,
        audience=_VIDEO_MEDIA_AUDIENCE,
        master_secret=JWT_SECRET,
        expires_in_hours=_MEDIA_TOKEN_MINUTES / 60,
        extra_claims={
            "scope": "video_learning_media",
            "lesson_id": lesson_id,
        },
    )


def _verify_media_user(
    request: Request, lesson_id: str, media_token: Optional[str]
) -> str:
    auth = request.headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        return decode_access_token(auth.split(" ", 1)[1].strip())
    if media_token:
        try:
            payload = decode_token(
                media_token,
                audience=_VIDEO_MEDIA_AUDIENCE,
                master_secret=JWT_SECRET,
            )
        except jwt.InvalidTokenError as exc:
            raise HTTPException(401, "媒体访问凭证无效或已过期") from exc
        if (
            payload.get("scope") != "video_learning_media"
            or payload.get("lesson_id") != lesson_id
            or not payload.get("sub")
        ):
            raise HTTPException(403, "无权访问该视频媒体")
        return str(payload["sub"])
    raise HTTPException(401, "需要登录或有效的媒体访问凭证")


def _with_media_urls(data: dict) -> dict:
    lid = data["id"]
    token = _issue_media_token(data["user_id"], lid)
    q = f"?media_token={token}"
    out = dict(data)
    out["media_token"] = token
    out["video_url"] = (
        f"/api/video-learning/{lid}/media/video{q}" if data.get("has_video") else None
    )
    out["cover_url"] = (
        f"/api/video-learning/{lid}/media/cover{q}" if data.get("has_cover") else None
    )
    out["subtitles_url"] = (
        f"/api/video-learning/{lid}/media/subtitles{q}"
        if data.get("has_subtitles")
        else None
    )
    out["shots"] = [
        {**s, "frames": [f"{u}{q}" for u in (s.get("frames") or [])]}
        for s in (data.get("shots") or [])
    ]
    return out


class CreateLessonBody(BaseModel):
    topic: str = Field(..., min_length=2, max_length=240)
    mode: Literal["micro", "quick", "long", "deep"] = "micro"
    style: Literal["auto", "intuitive", "rigorous"] = "auto"
    genre: Literal["concept", "problem"] = "concept"
    confirm_script: bool = False
    use_profile: bool = True
    custom_background: str = Field("", max_length=240)


class CreateMicroLessonBody(BaseModel):
    topic: str = Field(..., min_length=2, max_length=120)
    context_summary: str = Field("", max_length=1200)
    style: Literal["auto", "intuitive", "rigorous"] = "auto"
    session_id: Optional[str] = Field(None, max_length=128)
    duration: int = Field(16, ge=10, le=24)


class ReviseScriptBody(BaseModel):
    feedback: str = Field(..., min_length=2, max_length=500)


class ReviseShotBody(BaseModel):
    shot_id: str = Field(..., min_length=1, max_length=64)
    note: str = Field(..., min_length=2, max_length=400)
    time_sec: Optional[float] = Field(None, ge=0, le=300)


class WatchCompleteBody(BaseModel):
    minutes: Optional[int] = Field(None, ge=1, le=60)


@router.get("/access", operation_id="video_learning_access")
def get_access(user_id: str = Depends(get_current_user)):
    return access.access_status(user_id)


@router.get("", operation_id="video_learning_list")
def list_my_lessons(
    limit: int = Query(40, ge=1, le=100),
    user_id: str = Depends(get_current_user),
):
    items = [
        _with_media_urls(item) for item in service.list_lessons(user_id, limit=limit)
    ]
    return {"items": items}


@router.post("", operation_id="video_learning_create")
async def create_lesson(
    body: CreateLessonBody,
    user_id: str = Depends(get_current_user),
):
    try:
        if body.mode == "micro":
            item = await service.create_micro_lesson(
                user_id=user_id,
                topic=body.topic,
                style=body.style,
                use_profile=body.use_profile,
                custom_background=body.custom_background,
            )
        else:
            item = await service.create_lesson(
                user_id=user_id,
                topic=body.topic,
                mode=body.mode,
                style=body.style,
                genre=body.genre,
                confirm_script=body.confirm_script,
                use_profile=body.use_profile,
                custom_background=body.custom_background,
            )
    except VideoError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _with_media_urls(item)


@router.post("/micro", operation_id="video_learning_create_micro")
async def create_micro_lesson(
    body: CreateMicroLessonBody,
    user_id: str = Depends(get_current_user),
):
    try:
        item = await service.create_micro_lesson(
            user_id=user_id,
            topic=body.topic,
            context_summary=body.context_summary,
            style=body.style,
            session_id=body.session_id,
            duration=body.duration,
        )
    except VideoError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _with_media_urls(item)


@router.get("/by-session/{session_id}", operation_id="video_learning_by_session")
def get_by_session(
    session_id: str,
    user_id: str = Depends(get_current_user),
):
    item = service.get_lesson_by_session(user_id, session_id)
    if not item:
        raise HTTPException(404, "该会话未关联视频学习任务")
    return _with_media_urls(item)


@router.get("/{lesson_id}", operation_id="video_learning_detail")
def get_lesson(
    lesson_id: str,
    user_id: str = Depends(get_current_user),
):
    try:
        item = service.get_lesson(user_id, lesson_id)
    except VideoError as exc:
        raise HTTPException(404, str(exc)) from exc
    return _with_media_urls(item)


@router.post(
    "/{lesson_id}/confirm-script", operation_id="video_learning_confirm_script"
)
async def confirm_script(
    lesson_id: str,
    user_id: str = Depends(get_current_user),
):
    try:
        item = await service.confirm_script_and_produce(user_id, lesson_id)
    except VideoError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _with_media_urls(item)


@router.post("/{lesson_id}/revise-script", operation_id="video_learning_revise_script")
async def revise_script(
    lesson_id: str,
    body: ReviseScriptBody,
    user_id: str = Depends(get_current_user),
):
    try:
        item = await service.revise_script(user_id, lesson_id, body.feedback)
    except VideoError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _with_media_urls(item)


@router.post("/{lesson_id}/revise-shot", operation_id="video_learning_revise_shot")
async def revise_shot(
    lesson_id: str,
    body: ReviseShotBody,
    user_id: str = Depends(get_current_user),
):
    try:
        item = await service.request_shot_revision(
            user_id,
            lesson_id,
            shot_id=body.shot_id,
            note=body.note,
            time_sec=body.time_sec,
        )
    except VideoError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _with_media_urls(item)


@router.post("/{lesson_id}/accept-draft", operation_id="video_learning_accept_draft")
async def accept_draft(
    lesson_id: str,
    user_id: str = Depends(get_current_user),
):
    try:
        item = await service.accept_draft(user_id, lesson_id)
    except VideoError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _with_media_urls(item)


@router.post("/{lesson_id}/resume", operation_id="video_learning_resume")
async def resume_lesson(
    lesson_id: str,
    user_id: str = Depends(get_current_user),
):
    try:
        item = await service.resume_lesson(user_id, lesson_id)
    except VideoError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _with_media_urls(item)


@router.post("/{lesson_id}/export-draft", operation_id="video_learning_export_draft")
async def export_draft(
    lesson_id: str,
    user_id: str = Depends(get_current_user),
):
    try:
        item = await service.export_draft_lesson(user_id, lesson_id)
    except VideoError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _with_media_urls(item)


@router.post("/{lesson_id}/cancel", operation_id="video_learning_cancel")
async def cancel_lesson(
    lesson_id: str,
    user_id: str = Depends(get_current_user),
):
    try:
        item = await service.cancel_lesson(user_id, lesson_id)
    except VideoError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _with_media_urls(item)


@router.post(
    "/{lesson_id}/watch-complete", operation_id="video_learning_watch_complete"
)
def watch_complete(
    lesson_id: str,
    body: WatchCompleteBody,
    user_id: str = Depends(get_current_user),
):
    try:
        lesson = service._own(user_id, lesson_id)  # noqa: SLF001
    except VideoError as exc:
        raise HTTPException(404, str(exc)) from exc
    return postprocess.record_watch_study_log(lesson, minutes=body.minutes)


@router.get("/{lesson_id}/media/{kind}", operation_id="video_learning_media")
def get_media(
    lesson_id: str,
    kind: Literal["video", "cover", "subtitles"],
    request: Request,
    media_token: Optional[str] = Query(None),
):
    user_id = _verify_media_user(request, lesson_id, media_token)
    try:
        path, media_type = service.media_file(user_id, lesson_id, kind)
    except VideoError as exc:
        raise HTTPException(404, str(exc)) from exc
    return FileResponse(
        path,
        media_type=media_type,
        headers={"Cache-Control": "private, max-age=300"},
    )


@router.get(
    "/{lesson_id}/frames/{shot_id}/{index}", operation_id="video_learning_frame"
)
def get_frame(
    lesson_id: str,
    shot_id: str,
    index: int,
    request: Request,
    media_token: Optional[str] = Query(None),
):
    user_id = _verify_media_user(request, lesson_id, media_token)
    try:
        path = service.frame_file(user_id, lesson_id, shot_id, index)
    except VideoError as exc:
        raise HTTPException(404, str(exc)) from exc
    return FileResponse(
        path,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=300"},
    )
