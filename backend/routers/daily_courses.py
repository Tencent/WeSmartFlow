"""每日课程（用户端）：今日课程、往期课程、学习进度、封面。

只返回已发布的课程，且不返回任何热点来源信息。

  GET  /api/daily-courses/today              今日课程（今天未发布时回退到最近一期）
  GET  /api/daily-courses/dates?month=       有课程的日期
  GET  /api/daily-courses/by-date/{date}     某一天的课程
  GET  /api/daily-courses/library            往期课程（类别 / 搜索 / 分页）
  GET  /api/daily-courses/{id}               课程详情（含知识卡片列表）
  POST /api/daily-courses/{id}/progress      记录学习状态
  GET  /api/daily-courses/{id}/cover         封面图（无需登录，仅已发布课程）

  社区：
  POST   /api/daily-courses/{id}/like                 喜欢 / 取消喜欢
  GET    /api/daily-courses/{id}/comments             评论列表（sort / kind / card / 分页）
  POST   /api/daily-courses/{id}/comments             发表评论或回复
  DELETE /api/daily-courses/comments/{cid}            删除自己的评论
  POST   /api/daily-courses/comments/{cid}/like       评论点「有用」/ 取消
  POST   /api/daily-courses/comments/{cid}/report     举报评论
"""

from __future__ import annotations

import json
import re
from typing import Iterable, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from database import get_db
from dependencies import get_current_user
from services.daily_courses import community, repo, videos
from services.explainer_video import VideoError
from services.daily_courses.cover import cover_path
from services.daily_courses.selector import (
    CATEGORIES,
    HOT_CATEGORIES,
    SERIES_CATEGORIES,
)

router = APIRouter(prefix="/api/daily-courses", tags=["daily-courses"])

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MONTH_RE = re.compile(r"^\d{4}-\d{2}$")


def _scope_categories(scope: str) -> tuple[str, ...]:
    if scope == "hot":
        return HOT_CATEGORIES
    if scope == "series":
        return SERIES_CATEGORIES
    return ()


def categories_payload(scope: str = "all") -> list[dict]:
    allowed = _scope_categories(scope)
    if allowed:
        return [{"key": k, "label": CATEGORIES[k]} for k in allowed if k in CATEGORIES]
    return [{"key": k, "label": v} for k, v in CATEGORIES.items()]


def cover_url(course: dict) -> str:
    if not course.get("cover_file"):
        return ""
    return f"/api/daily-courses/{course['id']}/cover?v={course['cover_file']}"


def _interests(user_id: str) -> list[str]:
    with get_db() as conn:
        row = conn.execute(
            "SELECT preferences FROM users WHERE id=?", (user_id,)
        ).fetchone()
    try:
        prefs = json.loads(row[0] or "{}") if row else {}
    except ValueError:
        prefs = {}
    values = prefs.get("interests") if isinstance(prefs, dict) else None
    return [str(v).strip().lower() for v in values or [] if str(v).strip()]


def _matches(course: dict, interests: Iterable[str]) -> bool:
    text = " ".join(
        [
            course.get("title") or "",
            course.get("summary") or "",
            course.get("knowledge_point") or "",
            CATEGORIES.get(course.get("category") or "", ""),
        ]
    ).lower()
    return any(word in text for word in interests)


def public_course(
    course: dict,
    *,
    progress: str = "",
    recommended: bool = False,
    social: Optional[dict] = None,
) -> dict:
    """用户可见字段：不含热点来源、选题理由、审核结果等后台信息。"""
    cards = course.get("cards") or []
    chapters = [c.get("title", "") for c in cards if isinstance(c, dict)] or [
        c.get("title", "") for c in course.get("outline") or [] if isinstance(c, dict)
    ]
    return {
        "id": course["id"],
        "date": course["date"],
        "category": course.get("category") or "",
        "category_label": CATEGORIES.get(course.get("category") or "", ""),
        "title": course["title"],
        "summary": course.get("summary") or "",
        "knowledge_point": course.get("knowledge_point") or "",
        "score": round(float(course.get("score") or 0), 1),
        "est_minutes": course.get("est_minutes") or 0,
        "chapters": chapters,
        "chapter_count": len(chapters),
        "cover_url": cover_url(course),
        "video": videos.present(course["id"], public=True),
        "session_id": course.get("session_id"),
        "progress": progress,
        "recommended": recommended,
        "likes": (social or {}).get("likes", 0),
        "liked": (social or {}).get("liked", False),
        "comment_count": (social or {}).get("comments", 0),
    }


def _present(
    user_id: str, courses: list[dict], *, sort_recommended: bool
) -> list[dict]:
    ids = [c["id"] for c in courses]
    progress = repo.progress_map(user_id, ids)
    social = community.course_stats(ids, user_id)
    interests = _interests(user_id)
    items = [
        public_course(
            c,
            progress=progress.get(c["id"], ""),
            recommended=_matches(c, interests),
            social=social.get(c["id"]),
        )
        for c in courses
    ]
    if sort_recommended:
        items.sort(
            key=lambda course: (
                course["category"]
                not in (repo.AI_MATH_CATEGORY, repo.MATH_PROBLEM_CATEGORY),
                not course["recommended"],
            )
        )
    return items


def _validate_date(date: str) -> str:
    if not _DATE_RE.match(date):
        raise HTTPException(400, "日期格式应为 YYYY-MM-DD")
    return date


@router.get("/math-problem/today")
def latest_math_problem():
    course = repo.daily_math_problem(repo.beijing_today(), published=True)
    if not course:
        return {"course": None}
    video = videos.present(course["id"], public=True)
    return {
        "course": {
            "id": course["id"],
            "title": course["title"],
            "summary": course["summary"],
            "cover_url": cover_url(course),
            "video_url": (
                f"/api/daily-courses/math-problem/{course['id']}/video?version={video['id']}"
                if video
                else ""
            ),
        }
    }


@router.get("/math-problem/{course_id}/video")
def math_problem_video(course_id: str, version: str = Query(...)):
    course = repo.get_course(course_id)
    if (
        not course
        or course["category"] != repo.MATH_PROBLEM_CATEGORY
        or course["status"] != "published"
    ):
        raise HTTPException(404, "每日一题尚未发布")
    try:
        path, media = videos.file(course_id, "video", public=True, video_id=version)
    except VideoError as exc:
        raise HTTPException(404, "视频尚未发布或已下架") from exc
    return FileResponse(path, media_type=media, headers={"Cache-Control": "no-cache"})


@router.get("/today")
def today(
    scope: Literal["all", "hot", "series"] = Query("all"),
    user_id: str = Depends(get_current_user),
):
    today_str = repo.beijing_today()
    cats = _scope_categories(scope)
    date = repo.latest_published_date(today_str, categories=cats)
    courses = repo.list_courses(date, ["published"], categories=cats) if date else []
    return {
        "today": today_str,
        "date": date,
        "is_today": date == today_str,
        "courses": _present(user_id, courses, sort_recommended=True),
        "categories": categories_payload(scope),
    }


@router.get("/dates")
def dates(
    month: str = Query("", max_length=7),
    scope: Literal["all", "hot", "series"] = Query("all"),
    _user: str = Depends(get_current_user),
):
    if month and not _MONTH_RE.match(month):
        raise HTTPException(400, "月份格式应为 YYYY-MM")
    return {
        "dates": repo.published_dates(month, categories=_scope_categories(scope)),
        "today": repo.beijing_today(),
    }


@router.get("/by-date/{date}")
def by_date(
    date: str,
    scope: Literal["all", "hot", "series"] = Query("all"),
    user_id: str = Depends(get_current_user),
):
    _validate_date(date)
    cats = _scope_categories(scope)
    courses = repo.list_courses(date, ["published"], categories=cats)
    return {
        "date": date,
        "courses": _present(user_id, courses, sort_recommended=True),
        "categories": categories_payload(scope),
    }


@router.get("/library")
def library(
    category: str = Query("", max_length=24),
    scope: Literal["all", "hot", "series"] = Query("all"),
    q: str = Query("", max_length=50),
    offset: int = Query(0, ge=0),
    limit: int = Query(24, ge=1, le=60),
    user_id: str = Depends(get_current_user),
):
    if category and category not in CATEGORIES:
        raise HTTPException(400, "未知的类别")
    cats = _scope_categories(scope)
    rows, total = repo.library(
        category=category,
        categories=cats,
        q=q.strip(),
        offset=offset,
        limit=limit,
    )
    return {
        "courses": _present(user_id, rows, sort_recommended=False),
        "total": total,
        "offset": offset,
        "limit": limit,
        "categories": categories_payload(scope),
    }


def _published(course_id: str) -> dict:
    course = repo.get_course(course_id)
    if not course or course["status"] != "published":
        raise HTTPException(404, "课程不存在或已下架")
    return course


def _community(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except community.CommunityError as exc:
        raise HTTPException(400, str(exc)) from exc


# ── 评论（固定前缀路由，需声明在 /{course_id} 之前） ──────────────


@router.delete("/comments/{comment_id}")
def delete_comment(comment_id: str, user_id: str = Depends(get_current_user)):
    _community(community.delete_comment, user_id, comment_id)
    return {"deleted": True}


class LikeBody(BaseModel):
    liked: bool = True


@router.post("/comments/{comment_id}/like")
def like_comment(
    comment_id: str, body: LikeBody, user_id: str = Depends(get_current_user)
):
    return _community(community.set_comment_like, user_id, comment_id, body.liked)


@router.post("/comments/{comment_id}/report")
def report_comment(comment_id: str, user_id: str = Depends(get_current_user)):
    return _community(community.report_comment, user_id, comment_id)


@router.get("/{course_id}")
def detail(course_id: str, user_id: str = Depends(get_current_user)):
    course = _published(course_id)
    progress = repo.progress_map(user_id, [course_id]).get(course_id, "")
    data = public_course(
        course,
        progress=progress,
        recommended=_matches(course, _interests(user_id)),
        social=community.course_stats([course_id], user_id)[course_id],
    )
    data["cards"] = [
        {"doc_id": c["doc_id"], "title": c.get("title") or ""}
        for c in course.get("cards") or []
        if isinstance(c, dict) and c.get("doc_id")
    ]
    return data


class ProgressBody(BaseModel):
    status: Literal["learning", "completed"]


@router.post("/{course_id}/progress")
def progress(
    course_id: str, body: ProgressBody, user_id: str = Depends(get_current_user)
):
    course = repo.get_course(course_id)
    if not course or course["status"] != "published":
        raise HTTPException(404, "课程不存在")
    return {"status": repo.set_progress(user_id, course_id, body.status)}


@router.post("/{course_id}/like")
def like_course(
    course_id: str, body: LikeBody, user_id: str = Depends(get_current_user)
):
    _published(course_id)
    return community.set_like(user_id, course_id, body.liked)


@router.get("/{course_id}/comments")
def list_comments(
    course_id: str,
    sort: Literal["hot", "new"] = Query("hot"),
    kind: str = Query("", max_length=20),
    card: Optional[int] = Query(None, ge=0, le=50),
    offset: int = Query(0, ge=0),
    limit: int = Query(community.PAGE_SIZE, ge=1, le=50),
    user_id: str = Depends(get_current_user),
):
    _published(course_id)
    if kind and kind not in community.KINDS:
        raise HTTPException(400, "未知的评论类型")
    data = community.list_comments(
        course_id,
        user_id,
        sort=sort,
        kind=kind,
        card_index=card,
        offset=offset,
        limit=limit,
    )
    data["kinds"] = [{"key": k, "label": v} for k, v in community.KINDS.items()]
    return data


class CommentBody(BaseModel):
    content: str = Field(..., max_length=2000)
    kind: str = "discuss"
    card_index: Optional[int] = Field(None, ge=0, le=50)
    parent_id: Optional[str] = Field(None, max_length=64)


@router.post("/{course_id}/comments")
async def post_comment(
    course_id: str, body: CommentBody, user_id: str = Depends(get_current_user)
):
    course = _published(course_id)
    try:
        return await community.add_comment(
            user_id,
            course,
            body.content,
            kind=body.kind,
            card_index=body.card_index,
            parent_id=body.parent_id,
        )
    except community.CommunityError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/{course_id}/video/{kind}")
def course_video(
    course_id: str,
    kind: Literal["video", "cover", "subtitles"],
    version: str = Query(...),
    user_id: str = Depends(get_current_user),
):
    try:
        path, media = videos.file(course_id, kind, public=True, video_id=version)
    except VideoError as exc:
        raise HTTPException(404, "视频尚未发布或已下架") from exc
    return FileResponse(
        path, media_type=media, headers={"Cache-Control": "private, no-store"}
    )


@router.get("/{course_id}/cover")
def cover(course_id: str):
    """封面用于 <img>，无法附带登录头；只对已发布课程开放，ID 为随机 UUID。"""
    course = repo.get_course(course_id)
    path = cover_path(course.get("cover_file", "")) if course else None
    if not course or course["status"] != "published" or not path:
        raise HTTPException(404, "封面不存在")
    return FileResponse(
        path,
        media_type="image/webp",
        headers={"Cache-Control": "public, max-age=86400"},
    )
