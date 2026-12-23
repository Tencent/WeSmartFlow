"""每日课程社区：喜欢、评论（一级回复）、评论点「有用」/ 举报，以及后台受众统计。

评论类型：
    discuss  讨论      question 提问
    praise   讲得好    issue    指出问题（运营可标记「已处理」并回复）

安全：
    - 发布前过内容审核（敏感词 + LLM 语义审核，审核服务异常时按其自身策略降级）
    - 频率限制：两次发言间隔 ≥ COMMENT_INTERVAL 秒，每天最多 COMMENT_DAILY_MAX 条
    - 被 REPORT_HIDE_THRESHOLD 个不同用户举报后自动隐藏，等待运营复核
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional

import database
from services.daily_courses import repo

KINDS = {
    "discuss": "讨论",
    "question": "提问",
    "praise": "讲得好",
    "issue": "指出问题",
}
SORTS = ("hot", "new")

MIN_LEN = 2
MAX_LEN = 500
COMMENT_INTERVAL = 10
COMMENT_DAILY_MAX = 30
REPORT_HIDE_THRESHOLD = 3
PAGE_SIZE = 20


class CommunityError(ValueError):
    """面向用户的可读错误。"""


# ── 喜欢 ─────────────────────────────────────────────────────────


def set_like(user_id: str, course_id: str, liked: bool) -> dict:
    with database.get_db() as conn:
        if liked:
            conn.execute(
                "INSERT OR IGNORE INTO daily_course_likes(user_id,course_id,created_at) "
                "VALUES(?,?,?)",
                (user_id, course_id, repo.utcnow()),
            )
        else:
            conn.execute(
                "DELETE FROM daily_course_likes WHERE user_id=? AND course_id=?",
                (user_id, course_id),
            )
        count = conn.execute(
            "SELECT COUNT(*) FROM daily_course_likes WHERE course_id=?", (course_id,)
        ).fetchone()[0]
    return {"liked": liked, "likes": count}


def course_stats(course_ids: Iterable[str], user_id: str = "") -> dict[str, dict]:
    """批量统计：{course_id: {likes, comments, liked}}（评论数含回复，只计可见）。"""
    ids = list(dict.fromkeys(course_ids))
    out = {cid: {"likes": 0, "comments": 0, "liked": False} for cid in ids}
    if not ids:
        return out
    marks = ",".join("?" * len(ids))
    with database.get_db() as conn:
        for cid, n in conn.execute(
            f"SELECT course_id, COUNT(*) FROM daily_course_likes "
            f"WHERE course_id IN ({marks}) GROUP BY course_id",
            ids,
        ):
            out[cid]["likes"] = n
        for cid, n in conn.execute(
            f"SELECT course_id, COUNT(*) FROM daily_course_comments "
            f"WHERE course_id IN ({marks}) AND status='visible' GROUP BY course_id",
            ids,
        ):
            out[cid]["comments"] = n
        if user_id:
            for (cid,) in conn.execute(
                f"SELECT course_id FROM daily_course_likes "
                f"WHERE user_id=? AND course_id IN ({marks})",
                [user_id, *ids],
            ):
                out[cid]["liked"] = True
    return out


# ── 评论读取 ─────────────────────────────────────────────────────


def _authors(conn, user_ids: Iterable[str]) -> dict[str, dict]:
    ids = list(dict.fromkeys(user_ids))
    if not ids:
        return {}
    rows = conn.execute(
        f"SELECT id, name, avatar_url FROM users WHERE id IN ({','.join('?' * len(ids))})",
        ids,
    ).fetchall()
    return {
        r["id"]: {
            "name": (r["name"] or "").strip() or "学习者",
            "avatar": r["avatar_url"] or "",
        }
        for r in rows
    }


def _present(row, viewer: str, authors: dict, liked: set[str]) -> dict:
    visible = row["status"] == "visible"
    placeholder = "该评论已删除" if row["status"] == "deleted" else "该评论已被隐藏"
    author = authors.get(row["user_id"], {"name": "学习者", "avatar": ""})
    return {
        "id": row["id"],
        "parent_id": row["parent_id"],
        "kind": row["kind"],
        "kind_label": KINDS.get(row["kind"], ""),
        "card_index": row["card_index"],
        "content": row["content"] if visible else placeholder,
        "removed": not visible,
        "author": author if visible else {"name": "", "avatar": ""},
        "mine": visible and row["user_id"] == viewer,
        "like_count": row["like_count"],
        "liked": row["id"] in liked,
        "resolved": bool(row["resolved"]),
        "admin_note": row["admin_note"] if visible else "",
        "created_at": row["created_at"],
        "replies": [],
    }


def list_comments(
    course_id: str,
    viewer: str,
    *,
    sort: str = "hot",
    kind: str = "",
    card_index: Optional[int] = None,
    offset: int = 0,
    limit: int = PAGE_SIZE,
) -> dict:
    """顶层评论分页 + 各自的全部回复；不可见的顶层评论若仍有可见回复，显示占位。"""
    where = ["course_id=?", "parent_id IS NULL"]
    params: list = [course_id]
    if kind:
        where.append("kind=?")
        params.append(kind)
    if card_index is not None:
        where.append("card_index=?")
        params.append(card_index)
    visible_or_has_replies = (
        "(status='visible' OR EXISTS (SELECT 1 FROM daily_course_comments r "
        "WHERE r.parent_id=daily_course_comments.id AND r.status='visible'))"
    )
    where.append(visible_or_has_replies)
    order = (
        "like_count DESC, (SELECT COUNT(*) FROM daily_course_comments r "
        "WHERE r.parent_id=daily_course_comments.id AND r.status='visible') DESC, "
        "created_at DESC"
        if sort == "hot"
        else "created_at DESC"
    )
    clause = " AND ".join(where)
    with database.get_db() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM daily_course_comments WHERE {clause}", params
        ).fetchone()[0]
        tops = conn.execute(
            f"SELECT * FROM daily_course_comments WHERE {clause} ORDER BY {order} "
            f"LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
        top_ids = [r["id"] for r in tops]
        replies = (
            conn.execute(
                f"SELECT * FROM daily_course_comments WHERE status='visible' AND "
                f"parent_id IN ({','.join('?' * len(top_ids))}) ORDER BY created_at",
                top_ids,
            ).fetchall()
            if top_ids
            else []
        )
        all_ids = top_ids + [r["id"] for r in replies]
        liked = (
            {
                r[0]
                for r in conn.execute(
                    f"SELECT comment_id FROM daily_course_comment_votes WHERE user_id=? "
                    f"AND kind='like' AND comment_id IN ({','.join('?' * len(all_ids))})",
                    [viewer, *all_ids],
                )
            }
            if all_ids
            else set()
        )
        authors = _authors(conn, [r["user_id"] for r in [*tops, *replies]])
        counts = {k: 0 for k in KINDS}
        for k, n in conn.execute(
            "SELECT kind, COUNT(*) FROM daily_course_comments WHERE course_id=? "
            "AND parent_id IS NULL AND status='visible' GROUP BY kind",
            (course_id,),
        ):
            counts[k] = n
        visible_total = conn.execute(
            "SELECT COUNT(*) FROM daily_course_comments WHERE course_id=? "
            "AND status='visible'",
            (course_id,),
        ).fetchone()[0]

    items = {r["id"]: _present(r, viewer, authors, liked) for r in tops}
    for r in replies:
        items[r["parent_id"]]["replies"].append(_present(r, viewer, authors, liked))
    return {
        "comments": [items[i] for i in top_ids],
        "total": total,
        "offset": offset,
        "limit": limit,
        "counts": counts,
        "all": visible_total,
    }


# ── 评论写入 ─────────────────────────────────────────────────────


def _guard():
    from services.content_guard import get_content_guard

    return get_content_guard()


def normalize_text(content: str) -> str:
    """行内空白折叠为一个空格，保留换行但最多连续一个空行。"""
    lines = [" ".join(line.split()) for line in (content or "").strip().splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _check_rate(conn, user_id: str) -> None:
    now = datetime.now(timezone.utc)
    last = conn.execute(
        "SELECT created_at FROM daily_course_comments WHERE user_id=? "
        "ORDER BY created_at DESC LIMIT 1",
        (user_id,),
    ).fetchone()
    if last:
        prev = datetime.fromisoformat(last[0])
        if prev.tzinfo is None:
            prev = prev.replace(tzinfo=timezone.utc)
        if (now - prev).total_seconds() < COMMENT_INTERVAL:
            raise CommunityError("发言太快了，请稍等几秒再试")
    since = (now - timedelta(days=1)).isoformat(timespec="seconds")
    n = conn.execute(
        "SELECT COUNT(*) FROM daily_course_comments WHERE user_id=? AND created_at>=?",
        (user_id, since),
    ).fetchone()[0]
    if n >= COMMENT_DAILY_MAX:
        raise CommunityError(
            f"今天的发言已达上限（{COMMENT_DAILY_MAX} 条），明天再来吧"
        )


async def add_comment(
    user_id: str,
    course: dict,
    content: str,
    *,
    kind: str = "discuss",
    card_index: Optional[int] = None,
    parent_id: Optional[str] = None,
) -> dict:
    text = normalize_text(content)
    if len(text) < MIN_LEN:
        raise CommunityError(f"至少写 {MIN_LEN} 个字吧")
    if len(text) > MAX_LEN:
        raise CommunityError(f"最多 {MAX_LEN} 个字")
    if kind not in KINDS:
        raise CommunityError("未知的评论类型")
    cards = course.get("cards") or []
    if card_index is not None and not 0 <= card_index < len(cards):
        raise CommunityError("关联的卡片不存在")

    with database.get_db() as conn:
        if parent_id:
            parent = conn.execute(
                "SELECT id, parent_id, course_id, status FROM daily_course_comments "
                "WHERE id=?",
                (parent_id,),
            ).fetchone()
            if not parent or parent["course_id"] != course["id"]:
                raise CommunityError("要回复的评论不存在")
            if parent["status"] != "visible":
                raise CommunityError("这条评论已被删除或隐藏，无法回复")
            # 只保留一级楼中楼：回复的回复挂到顶层评论下
            parent_id = parent["parent_id"] or parent["id"]
            kind, card_index = "discuss", None
        _check_rate(conn, user_id)

    guard = _guard()
    if getattr(guard, "enabled", False):
        verdict = await guard.check_input(text)
        if not verdict.is_safe:
            raise CommunityError(verdict.reason or "内容未通过审核，请修改后再发")

    now = repo.utcnow()
    cid = uuid.uuid4().hex
    with database.get_db() as conn:
        _check_rate(conn, user_id)
        conn.execute(
            "INSERT INTO daily_course_comments(id,course_id,user_id,parent_id,kind,"
            "card_index,content,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (cid, course["id"], user_id, parent_id, kind, card_index, text, now, now),
        )
        row = conn.execute(
            "SELECT * FROM daily_course_comments WHERE id=?", (cid,)
        ).fetchone()
        authors = _authors(conn, [user_id])
    return _present(row, user_id, authors, set())


def delete_comment(user_id: str, comment_id: str) -> None:
    with database.get_db() as conn:
        row = conn.execute(
            "SELECT user_id, status FROM daily_course_comments WHERE id=?",
            (comment_id,),
        ).fetchone()
        if not row or row["status"] == "deleted":
            raise CommunityError("评论不存在")
        if row["user_id"] != user_id:
            raise CommunityError("只能删除自己的评论")
        conn.execute(
            "UPDATE daily_course_comments SET status='deleted', updated_at=? WHERE id=?",
            (repo.utcnow(), comment_id),
        )


def _visible_comment(conn, comment_id: str):
    row = conn.execute(
        "SELECT * FROM daily_course_comments WHERE id=?", (comment_id,)
    ).fetchone()
    if not row or row["status"] != "visible":
        raise CommunityError("评论不存在")
    return row


def set_comment_like(user_id: str, comment_id: str, liked: bool) -> dict:
    with database.get_db() as conn:
        _visible_comment(conn, comment_id)
        if liked:
            changed = conn.execute(
                "INSERT OR IGNORE INTO daily_course_comment_votes"
                "(user_id,comment_id,kind,created_at) VALUES(?,?,'like',?)",
                (user_id, comment_id, repo.utcnow()),
            ).rowcount
            delta = 1 if changed else 0
        else:
            delta = -conn.execute(
                "DELETE FROM daily_course_comment_votes WHERE user_id=? "
                "AND comment_id=? AND kind='like'",
                (user_id, comment_id),
            ).rowcount
        if delta:
            conn.execute(
                "UPDATE daily_course_comments SET like_count=MAX(0, like_count+?) "
                "WHERE id=?",
                (delta, comment_id),
            )
        count = conn.execute(
            "SELECT like_count FROM daily_course_comments WHERE id=?", (comment_id,)
        ).fetchone()[0]
    return {"liked": liked, "like_count": count}


def report_comment(user_id: str, comment_id: str) -> dict:
    """举报：同一用户只计一次；达到阈值自动隐藏，等待运营复核。"""
    with database.get_db() as conn:
        row = _visible_comment(conn, comment_id)
        if row["user_id"] == user_id:
            raise CommunityError("不能举报自己的评论")
        added = conn.execute(
            "INSERT OR IGNORE INTO daily_course_comment_votes"
            "(user_id,comment_id,kind,created_at) VALUES(?,?,'report',?)",
            (user_id, comment_id, repo.utcnow()),
        ).rowcount
        if added:
            conn.execute(
                "UPDATE daily_course_comments SET report_count=report_count+1 WHERE id=?",
                (comment_id,),
            )
            conn.execute(
                "UPDATE daily_course_comments SET status='hidden', hidden_reason='reports',"
                " updated_at=? WHERE id=? AND report_count>=? AND status='visible'",
                (repo.utcnow(), comment_id, REPORT_HIDE_THRESHOLD),
            )
    return {"reported": True}


# ── 后台：受众统计与评论管理 ─────────────────────────────────────


def feedback_overview(days: int = 30) -> dict:
    """近 N 天已发布（含已下架）课程的受众数据。"""
    today = datetime.strptime(repo.beijing_today(), "%Y-%m-%d").date()
    since = (today - timedelta(days=days - 1)).isoformat()
    with database.get_db() as conn:
        courses = conn.execute(
            "SELECT id, date, title, category, status, cards FROM daily_courses "
            "WHERE date>=? AND status IN ('published','offline') "
            "ORDER BY date DESC, score DESC",
            (since,),
        ).fetchall()
        ids = [c["id"] for c in courses]
        stats = {
            cid: {
                "learners": 0,
                "completed": 0,
                "likes": 0,
                "comments": 0,
                "kinds": {k: 0 for k in KINDS},
                "open_issues": 0,
                "reported": 0,
            }
            for cid in ids
        }
        if ids:
            marks = ",".join("?" * len(ids))
            for cid, status, n in conn.execute(
                f"SELECT course_id, status, COUNT(*) FROM daily_course_progress "
                f"WHERE course_id IN ({marks}) GROUP BY course_id, status",
                ids,
            ):
                stats[cid]["learners"] += n
                if status == "completed":
                    stats[cid]["completed"] += n
            for cid, n in conn.execute(
                f"SELECT course_id, COUNT(*) FROM daily_course_likes "
                f"WHERE course_id IN ({marks}) GROUP BY course_id",
                ids,
            ):
                stats[cid]["likes"] = n
            for cid, kind, parent, status, resolved, reports in conn.execute(
                f"SELECT course_id, kind, parent_id, status, resolved, report_count "
                f"FROM daily_course_comments WHERE course_id IN ({marks})",
                ids,
            ):
                s = stats[cid]
                if status == "visible":
                    s["comments"] += 1
                    if not parent and kind in s["kinds"]:
                        s["kinds"][kind] += 1
                    if not parent and kind == "issue" and not resolved:
                        s["open_issues"] += 1
                if reports and status != "deleted":
                    s["reported"] += 1

    items = []
    for c in courses:
        s = stats[c["id"]]
        items.append(
            {
                "id": c["id"],
                "date": c["date"],
                "title": c["title"],
                "category": c["category"],
                "status": c["status"],
                **s,
                "completion_rate": round(s["completed"] / s["learners"], 3)
                if s["learners"]
                else 0,
            }
        )
    totals = {
        key: sum(i[key] for i in items)
        for key in (
            "learners",
            "completed",
            "likes",
            "comments",
            "open_issues",
            "reported",
        )
    }
    totals["courses"] = len(items)
    return {"days": days, "since": since, "courses": items, "totals": totals}


ADMIN_FILTERS = ("all", "open_issues", "reported", "hidden")


def admin_list_comments(
    *,
    course_id: str = "",
    kind: str = "",
    filter: str = "all",  # noqa: A002  pylint: disable=redefined-builtin
    offset: int = 0,
    limit: int = 50,
) -> dict:
    where, params = ["c.status!='deleted'"], []
    if course_id:
        where.append("c.course_id=?")
        params.append(course_id)
    if kind:
        where.append("c.kind=?")
        params.append(kind)
    if filter == "open_issues":
        where += [
            "c.kind='issue'",
            "c.parent_id IS NULL",
            "c.resolved=0",
            "c.status='visible'",
        ]
    elif filter == "reported":
        where.append("c.report_count>0")
    elif filter == "hidden":
        where.append("c.status='hidden'")
    clause = " AND ".join(where)
    with database.get_db() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM daily_course_comments c WHERE {clause}", params
        ).fetchone()[0]
        rows = conn.execute(
            f"SELECT c.*, d.title AS course_title, d.date AS course_date, d.cards AS cards "
            f"FROM daily_course_comments c LEFT JOIN daily_courses d ON d.id=c.course_id "
            f"WHERE {clause} ORDER BY c.created_at DESC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
        authors = _authors(conn, [r["user_id"] for r in rows])

    items = []
    for r in rows:
        try:
            cards = json.loads(r["cards"] or "[]")
        except ValueError:
            cards = []
        idx = r["card_index"]
        card_title = (
            cards[idx].get("title", "")
            if idx is not None
            and 0 <= idx < len(cards)
            and isinstance(cards[idx], dict)
            else ""
        )
        items.append(
            {
                "id": r["id"],
                "course_id": r["course_id"],
                "course_title": r["course_title"] or "",
                "course_date": r["course_date"] or "",
                "parent_id": r["parent_id"],
                "kind": r["kind"],
                "kind_label": KINDS.get(r["kind"], ""),
                "card_index": idx,
                "card_title": card_title,
                "content": r["content"],
                "status": r["status"],
                "hidden_reason": r["hidden_reason"],
                "resolved": bool(r["resolved"]),
                "admin_note": r["admin_note"],
                "like_count": r["like_count"],
                "report_count": r["report_count"],
                "author": authors.get(r["user_id"], {"name": "学习者", "avatar": ""}),
                "user_id": r["user_id"],
                "created_at": r["created_at"],
            }
        )
    return {"comments": items, "total": total, "offset": offset, "limit": limit}


ADMIN_ACTIONS = ("hide", "restore", "resolve", "unresolve", "note")


def admin_update_comment(comment_id: str, action: str, note: str = "") -> None:
    if action not in ADMIN_ACTIONS:
        raise CommunityError("未知操作")
    sets = {
        "hide": "status='hidden', hidden_reason='admin'",
        "restore": "status='visible', hidden_reason='', report_count=0",
        "resolve": "resolved=1",
        "unresolve": "resolved=0",
        "note": "admin_note=?",
    }[action]
    params: list = [note.strip()[:MAX_LEN]] if action == "note" else []
    with database.get_db() as conn:
        row = conn.execute(
            "SELECT status FROM daily_course_comments WHERE id=?", (comment_id,)
        ).fetchone()
        if not row or row["status"] == "deleted":
            raise CommunityError("评论不存在或已被作者删除")
        if action == "restore":
            conn.execute(
                "DELETE FROM daily_course_comment_votes WHERE comment_id=? AND kind='report'",
                (comment_id,),
            )
        conn.execute(
            f"UPDATE daily_course_comments SET {sets}, updated_at=? WHERE id=?",
            [*params, repo.utcnow(), comment_id],
        )
