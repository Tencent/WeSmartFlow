"""用户个性化视频学习表（user_video_lessons）持久化层。"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Optional

from database import get_db

SCHEMA = """
CREATE TABLE IF NOT EXISTS user_video_lessons (
    id                   TEXT PRIMARY KEY,
    user_id              TEXT NOT NULL,
    session_id           TEXT NOT NULL,
    document_id          TEXT,
    topic                TEXT NOT NULL,
    mode                 TEXT NOT NULL DEFAULT 'quick',
    style                TEXT NOT NULL DEFAULT 'auto',
    confirm_script       INTEGER NOT NULL DEFAULT 0,
    status               TEXT NOT NULL DEFAULT 'queued',
    stage                TEXT NOT NULL DEFAULT '',
    progress             REAL NOT NULL DEFAULT 0.0,
    note                 TEXT NOT NULL DEFAULT '',
    error                TEXT NOT NULL DEFAULT '',
    learner_profile_json TEXT NOT NULL DEFAULT '{}',
    result_json          TEXT NOT NULL DEFAULT '{}',
    credits_spent        INTEGER NOT NULL DEFAULT 0,
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id),
    FOREIGN KEY (session_id) REFERENCES sessions(id)
);
CREATE INDEX IF NOT EXISTS idx_uvl_user_created
    ON user_video_lessons(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_uvl_session
    ON user_video_lessons(session_id);
CREATE INDEX IF NOT EXISTS idx_uvl_status
    ON user_video_lessons(status);
"""

ACTIVE_STATUSES = ("queued", "scripting", "producing", "revising")


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


def _loads(raw: Any, default: Any) -> Any:
    try:
        return json.loads(raw) if raw else default
    except (TypeError, ValueError):
        return default


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    data["confirm_script"] = bool(data.get("confirm_script"))
    data["learner_profile"] = _loads(data.pop("learner_profile_json", "{}"), {})
    data["result"] = _loads(data.pop("result_json", "{}"), {})
    return data


def create(
    *,
    lesson_id: str,
    user_id: str,
    session_id: str,
    topic: str,
    mode: str,
    style: str,
    confirm_script: bool,
    learner_profile: dict[str, Any],
) -> dict[str, Any]:
    now = utcnow()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO user_video_lessons (
                id, user_id, session_id, topic, mode, style, confirm_script,
                status, stage, progress, note, error,
                learner_profile_json, result_json, credits_spent,
                created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', 'queued', 0.0, '已加入制作队列', '', ?, '{}', 0, ?, ?)
            """,
            (
                lesson_id,
                user_id,
                session_id,
                topic,
                mode,
                style,
                1 if confirm_script else 0,
                json.dumps(learner_profile, ensure_ascii=False),
                now,
                now,
            ),
        )
    return get(lesson_id)  # type: ignore[return-value]


def get(lesson_id: str) -> Optional[dict[str, Any]]:
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM user_video_lessons WHERE id=?", (lesson_id,)
        ).fetchone()
    return _row_to_dict(row) if row else None


def get_by_session(session_id: str) -> Optional[dict[str, Any]]:
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM user_video_lessons WHERE session_id=? ORDER BY created_at DESC LIMIT 1",
            (session_id,),
        ).fetchone()
    return _row_to_dict(row) if row else None


def list_by_user(user_id: str, limit: int = 40) -> list[dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM user_video_lessons WHERE user_id=? ORDER BY created_at DESC LIMIT ?",
            (user_id, max(1, min(100, int(limit)))),
        ).fetchall()
    return [_row_to_dict(r) for r in rows]


def list_active() -> list[dict[str, Any]]:
    placeholders = ",".join("?" for _ in ACTIVE_STATUSES)
    with get_db() as conn:
        rows = conn.execute(
            f"SELECT * FROM user_video_lessons WHERE status IN ({placeholders}) ORDER BY created_at ASC",
            ACTIVE_STATUSES,
        ).fetchall()
    return [_row_to_dict(r) for r in rows]


def has_active_for_user(
    user_id: str,
    *,
    exclude_id: Optional[str] = None,
    mode_group: Optional[str] = None,
) -> bool:
    placeholders = ",".join("?" for _ in ACTIVE_STATUSES)
    params: list[Any] = [user_id, *ACTIVE_STATUSES]
    sql = f"SELECT 1 FROM user_video_lessons WHERE user_id=? AND status IN ({placeholders})"
    if mode_group == "micro":
        sql += " AND mode = 'micro'"
    elif mode_group == "full":
        sql += " AND mode != 'micro'"
    if exclude_id:
        sql += " AND id != ?"
        params.append(exclude_id)
    sql += " LIMIT 1"
    with get_db() as conn:
        return conn.execute(sql, params).fetchone() is not None


def update(
    lesson_id: str,
    *,
    expect: Optional[tuple[str, ...]] = None,
    **fields: Any,
) -> bool:
    if not fields:
        return True
    cols = []
    params: list[Any] = []
    for k, v in fields.items():
        if k == "learner_profile":
            cols.append("learner_profile_json=?")
            params.append(json.dumps(v, ensure_ascii=False))
        elif k == "result":
            cols.append("result_json=?")
            params.append(json.dumps(v, ensure_ascii=False))
        elif k == "confirm_script":
            cols.append("confirm_script=?")
            params.append(1 if v else 0)
        else:
            cols.append(f"{k}=?")
            params.append(v)
    cols.append("updated_at=?")
    params.append(utcnow())
    sql = f"UPDATE user_video_lessons SET {', '.join(cols)} WHERE id=?"
    params.append(lesson_id)
    if expect:
        placeholders = ",".join("?" for _ in expect)
        sql += f" AND status IN ({placeholders})"
        params.extend(expect)
    with get_db() as conn:
        cur = conn.execute(sql, params)
    return cur.rowcount > 0
