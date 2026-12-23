"""每日课程数据访问层。

日期一律为北京时间 ``YYYY-MM-DD``；时间戳为 UTC ISO 字符串。

每门课程 = 一组知识卡片：``outline`` 为卡片计划（标题 / 学习目标 / 内容要点），
``cards`` 为已生成的卡片 ``[{"index", "doc_id", "title"}]``，与计划按 index 对应，
重试时只补齐缺失的卡片。

课程状态机::

    candidate ──勾选──▶ queued ──▶ generating ──▶ ready ──发布──▶ published ──下架──▶ offline
        │                              │                              ▲                 │
        └──驳回──▶ rejected             └──▶ failed ──重试──▶ queued    └──────重新发布────┘
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Iterable, Optional
from zoneinfo import ZoneInfo

import database

BEIJING = ZoneInfo("Asia/Shanghai")
MATH_PROBLEM_CATEGORY = "math_problem"
AI_MATH_CATEGORY = "ai_math"
LLM_EVOLUTION_CATEGORY = "llm_evolution"
QUANT_GREENBOOK_CATEGORY = "quant_greenbook"
SPECIAL_CATEGORIES: tuple[str, ...] = (
    AI_MATH_CATEGORY,
    MATH_PROBLEM_CATEGORY,
    LLM_EVOLUTION_CATEGORY,
    QUANT_GREENBOOK_CATEGORY,
)

DAILY_COURSES_SCHEMA = """
CREATE TABLE IF NOT EXISTS daily_course_runs (
    date        TEXT PRIMARY KEY,
    status      TEXT NOT NULL,
    message     TEXT NOT NULL DEFAULT '',
    stats       TEXT NOT NULL DEFAULT '{}',
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    auto_retries INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS daily_courses (
    id              TEXT PRIMARY KEY,
    date            TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'candidate',
    category        TEXT NOT NULL DEFAULT '',
    title           TEXT NOT NULL,
    summary         TEXT NOT NULL DEFAULT '',
    knowledge_point TEXT NOT NULL DEFAULT '',
    reason          TEXT NOT NULL DEFAULT '',
    score           REAL NOT NULL DEFAULT 0,
    est_minutes     INTEGER NOT NULL DEFAULT 0,
    outline         TEXT NOT NULL DEFAULT '[]',
    cards           TEXT NOT NULL DEFAULT '[]',
    sources         TEXT NOT NULL DEFAULT '[]',
    cover_file      TEXT NOT NULL DEFAULT '',
    cover_scene     TEXT NOT NULL DEFAULT '',
    session_id      TEXT,
    error           TEXT NOT NULL DEFAULT '',
    moderation      TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    published_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_daily_courses_date ON daily_courses(date, status);
CREATE INDEX IF NOT EXISTS idx_daily_courses_session ON daily_courses(session_id);

CREATE TABLE IF NOT EXISTS daily_course_videos (
    course_id TEXT PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'queued',
    stage TEXT NOT NULL DEFAULT '',
    progress REAL NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    result TEXT NOT NULL DEFAULT '{}',
    review_note TEXT NOT NULL DEFAULT '',
    reviewed_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS daily_course_config (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS daily_course_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    date       TEXT NOT NULL,
    course_id  TEXT,
    level      TEXT NOT NULL DEFAULT 'info',
    message    TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_daily_course_events_date ON daily_course_events(date, id);

CREATE TABLE IF NOT EXISTS daily_course_progress (
    user_id    TEXT NOT NULL,
    course_id  TEXT NOT NULL,
    status     TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, course_id)
);

CREATE TABLE IF NOT EXISTS daily_course_likes (
    user_id    TEXT NOT NULL,
    course_id  TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, course_id)
);
CREATE INDEX IF NOT EXISTS idx_daily_course_likes_course ON daily_course_likes(course_id);

CREATE TABLE IF NOT EXISTS daily_course_comments (
    id            TEXT PRIMARY KEY,
    course_id     TEXT NOT NULL,
    user_id       TEXT NOT NULL,
    parent_id     TEXT,
    kind          TEXT NOT NULL DEFAULT 'discuss',
    card_index    INTEGER,
    content       TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'visible',
    hidden_reason TEXT NOT NULL DEFAULT '',
    resolved      INTEGER NOT NULL DEFAULT 0,
    admin_note    TEXT NOT NULL DEFAULT '',
    like_count    INTEGER NOT NULL DEFAULT 0,
    report_count  INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_daily_course_comments_course
    ON daily_course_comments(course_id, status, created_at);
CREATE INDEX IF NOT EXISTS idx_daily_course_comments_user
    ON daily_course_comments(user_id, created_at);

CREATE TABLE IF NOT EXISTS daily_course_comment_votes (
    user_id    TEXT NOT NULL,
    comment_id TEXT NOT NULL,
    kind       TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, comment_id, kind)
);
"""

STATUSES = (
    "candidate",
    "rejected",
    "queued",
    "generating",
    "ready",
    "failed",
    "published",
    "offline",
)
_JSON_FIELDS = {"outline": [], "cards": [], "sources": [], "moderation": {}}
_UPDATABLE = {
    "status",
    "category",
    "title",
    "summary",
    "knowledge_point",
    "reason",
    "score",
    "est_minutes",
    "outline",
    "cards",
    "sources",
    "cover_file",
    "cover_scene",
    "session_id",
    "error",
    "moderation",
    "published_at",
}


INTERRUPTED_ERROR = "服务重启导致生成中断"

# 后续新增的列：老库通过 ALTER TABLE 补齐
_ADDED_COLUMNS = {
    "daily_courses": {
        "category": "TEXT NOT NULL DEFAULT ''",
        "cards": "TEXT NOT NULL DEFAULT '[]'",
        "auto_retries": "INTEGER NOT NULL DEFAULT 0",
    },
    "daily_course_runs": {"auto_retries": "INTEGER NOT NULL DEFAULT 0"},
}


def ensure_schema(conn) -> None:
    conn.executescript(DAILY_COURSES_SCHEMA)
    for table, columns in _ADDED_COLUMNS.items():
        existing = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        for name, ddl in columns.items():
            if name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_daily_math_problem_date ON daily_courses(date) "
        "WHERE category='math_problem'"
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_daily_ai_math_date ON daily_courses(date) "
        "WHERE category='ai_math'"
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_daily_llm_evolution_date ON daily_courses(date) "
        "WHERE category='llm_evolution'"
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_daily_quant_greenbook_date ON daily_courses(date) "
        "WHERE category='quant_greenbook'"
    )


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def beijing_today() -> str:
    return datetime.now(BEIJING).date().isoformat()


def _row(row) -> Optional[dict]:
    if row is None:
        return None
    data = dict(row)
    for key, default in _JSON_FIELDS.items():
        if key in data:
            try:
                data[key] = json.loads(data[key] or "null") or default
            except (TypeError, ValueError):
                data[key] = default
    return data


def _dump(key: str, value: Any) -> Any:
    if key in _JSON_FIELDS:
        return json.dumps(value, ensure_ascii=False)
    return value


# ── 选题批次 ─────────────────────────────────────────────────────


def claim_run(date: str, *, force: bool = False, auto_retry: bool = False) -> bool:
    """原子地占用某天的选题批次；多进程部署时只有一个进程能拿到。

    已存在且正在运行时一律返回 False；已结束的批次只有 ``force`` 才能重跑。
    ``auto_retry`` 表示失败后的自动重试：只重跑失败的批次，并累计重试次数。
    """
    if auto_retry:
        with database.get_db() as conn:
            cur = conn.execute(
                "UPDATE daily_course_runs SET status='running',message='',stats='{}',"
                "started_at=?,finished_at=NULL,auto_retries=auto_retries+1 "
                "WHERE date=? AND status='failed'",
                (utcnow(), date),
            )
            return bool(cur.rowcount)
    now = utcnow()
    with database.get_db() as conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO daily_course_runs(date,status,started_at) VALUES(?,?,?)",
            (date, "running", now),
        )
        if cur.rowcount:
            return True
        if not force:
            return False
        cur = conn.execute(
            "UPDATE daily_course_runs SET status='running',message='',stats='{}',"
            "started_at=?,finished_at=NULL WHERE date=? AND status!='running'",
            (now, date),
        )
        return bool(cur.rowcount)


def finish_run(date: str, status: str, message: str = "", stats: Optional[dict] = None):
    with database.get_db() as conn:
        conn.execute(
            "UPDATE daily_course_runs SET status=?,message=?,stats=?,finished_at=? WHERE date=?",
            (
                status,
                message[:1000],
                json.dumps(stats or {}, ensure_ascii=False),
                utcnow(),
                date,
            ),
        )


def get_run(date: str) -> Optional[dict]:
    with database.get_db() as conn:
        row = conn.execute(
            "SELECT * FROM daily_course_runs WHERE date=?", (date,)
        ).fetchone()
    if not row:
        return None
    data = dict(row)
    try:
        data["stats"] = json.loads(data.get("stats") or "{}")
    except ValueError:
        data["stats"] = {}
    return data


def update_run(
    date: str, *, message: Optional[str] = None, stats: Optional[dict] = None
):
    """运行中更新阶段说明 / 统计，供后台实时展示。"""
    sets, params = [], []
    if message is not None:
        sets.append("message=?")
        params.append(message[:1000])
    if stats is not None:
        sets.append("stats=?")
        params.append(json.dumps(stats, ensure_ascii=False))
    if not sets:
        return
    with database.get_db() as conn:
        conn.execute(
            f"UPDATE daily_course_runs SET {','.join(sets)} WHERE date=? AND status='running'",
            [*params, date],
        )


def list_run_dates(limit: int = 60) -> list[str]:
    with database.get_db() as conn:
        rows = conn.execute(
            "SELECT date FROM daily_course_runs UNION SELECT DISTINCT date FROM daily_courses "
            "ORDER BY date DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [r[0] for r in rows]


# ── 课程 ─────────────────────────────────────────────────────────


def insert_course(
    date: str,
    *,
    keep_daily_math_problem: bool = False,
    keep_daily_ai_math: bool = False,
    keep_daily_llm_evolution: bool = False,
    keep_daily_quant_greenbook: bool = False,
    **fields,
) -> str | None:
    course_id = str(uuid.uuid4())
    now = utcnow()
    data = {k: v for k, v in fields.items() if k in _UPDATABLE}
    data.setdefault("status", "candidate")
    cols = ["id", "date", "created_at", "updated_at", *data.keys()]
    values = [course_id, date, now, now, *(_dump(k, v) for k, v in data.items())]
    with database.get_db() as conn:
        conflict = ""
        if keep_daily_math_problem:
            conflict = " ON CONFLICT(date) WHERE category='math_problem' DO NOTHING"
        elif keep_daily_ai_math:
            conflict = " ON CONFLICT(date) WHERE category='ai_math' DO NOTHING"
        elif keep_daily_llm_evolution:
            conflict = " ON CONFLICT(date) WHERE category='llm_evolution' DO NOTHING"
        elif keep_daily_quant_greenbook:
            conflict = " ON CONFLICT(date) WHERE category='quant_greenbook' DO NOTHING"
        inserted = conn.execute(
            f"INSERT INTO daily_courses({','.join(cols)}) VALUES({','.join('?' * len(cols))})"
            + conflict,
            values,
        ).rowcount
    return course_id if inserted else None


def recent_math_titles(before_date: str) -> list[str]:
    with database.get_db() as conn:
        rows = conn.execute(
            "SELECT title FROM daily_courses WHERE category=? AND date<? ORDER BY date DESC LIMIT 90",
            (MATH_PROBLEM_CATEGORY, before_date),
        ).fetchall()
    return [row[0] for row in rows]


def daily_math_problem(date: str, *, published: bool = False) -> Optional[dict]:
    condition = " AND status='published'" if published else ""
    with database.get_db() as conn:
        row = conn.execute(
            "SELECT * FROM daily_courses WHERE date=? AND category=?" + condition,
            (date, MATH_PROBLEM_CATEGORY),
        ).fetchone()
    return _row(row)


def recent_ai_math(before_date: str) -> list[dict]:
    return recent_by_category(AI_MATH_CATEGORY, before_date)


def recent_by_category(category: str, before_date: str, limit: int = 45) -> list[dict]:
    with database.get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM daily_courses WHERE category=? AND date<? "
            "ORDER BY date DESC LIMIT ?",
            (category, before_date, int(limit)),
        ).fetchall()
    return [_row(row) for row in rows]


def get_course(course_id: str) -> Optional[dict]:
    with database.get_db() as conn:
        row = conn.execute(
            "SELECT * FROM daily_courses WHERE id=?", (course_id,)
        ).fetchone()
    return _row(row)


def update_course(course_id: str, *, expect: Iterable[str] = (), **fields) -> bool:
    """更新课程；``expect`` 非空时只在当前状态属于其中时才更新（乐观并发）。"""
    data = {k: v for k, v in fields.items() if k in _UPDATABLE}
    if not data:
        return False
    sets = ", ".join(f"{k}=?" for k in data) + ", updated_at=?"
    params: list[Any] = [_dump(k, v) for k, v in data.items()] + [utcnow(), course_id]
    sql = f"UPDATE daily_courses SET {sets} WHERE id=?"
    expect = tuple(expect)
    if expect:
        sql += f" AND status IN ({','.join('?' * len(expect))})"
        params.extend(expect)
    with database.get_db() as conn:
        return bool(conn.execute(sql, params).rowcount)


def list_courses(
    date: str,
    statuses: Iterable[str] = (),
    *,
    categories: Iterable[str] = (),
) -> list[dict]:
    sql = "SELECT * FROM daily_courses WHERE date=?"
    params: list[Any] = [date]
    statuses = tuple(statuses)
    if statuses:
        sql += f" AND status IN ({','.join('?' * len(statuses))})"
        params.extend(statuses)
    cats = tuple(categories)
    if cats:
        sql += f" AND category IN ({','.join('?' * len(cats))})"
        params.extend(cats)
    sql += " ORDER BY score DESC, created_at ASC"
    with database.get_db() as conn:
        return [_row(r) for r in conn.execute(sql, params).fetchall()]


def bump_course_retries(course_id: str) -> int:
    """记录这门课被自动重试了几次，返回累计次数。"""
    with database.get_db() as conn:
        conn.execute(
            "UPDATE daily_courses SET auto_retries=auto_retries+1 WHERE id=?",
            (course_id,),
        )
        row = conn.execute(
            "SELECT auto_retries FROM daily_courses WHERE id=?", (course_id,)
        ).fetchone()
    return int(row[0]) if row else 0


def delete_unreviewed(date: str) -> int:
    """重跑选题前清掉当天尚未处理的候选（已勾选 / 已生成 / 已发布的保留）。"""
    placeholders = ",".join("?" * len(SPECIAL_CATEGORIES))
    with database.get_db() as conn:
        return conn.execute(
            f"DELETE FROM daily_courses WHERE date=? AND category NOT IN ({placeholders}) "
            "AND status IN ('candidate','rejected')",
            (date, *SPECIAL_CATEGORIES),
        ).rowcount


def published_dates(month: str = "", *, categories: Iterable[str] = ()) -> list[str]:
    sql = "SELECT DISTINCT date FROM daily_courses WHERE status='published'"
    params: list[Any] = []
    if month:
        sql += " AND date LIKE ?"
        params.append(f"{month}%")
    cats = tuple(categories)
    if cats:
        sql += f" AND category IN ({','.join('?' * len(cats))})"
        params.extend(cats)
    sql += " ORDER BY date DESC"
    with database.get_db() as conn:
        return [r[0] for r in conn.execute(sql, params).fetchall()]


def latest_published_date(
    on_or_before: str, *, categories: Iterable[str] = ()
) -> Optional[str]:
    sql = "SELECT MAX(date) FROM daily_courses WHERE status='published' AND date<=?"
    params: list[Any] = [on_or_before]
    cats = tuple(categories)
    if cats:
        sql += f" AND category IN ({','.join('?' * len(cats))})"
        params.extend(cats)
    with database.get_db() as conn:
        row = conn.execute(sql, params).fetchone()
    return row[0] if row and row[0] else None


def library(
    *,
    category: str = "",
    categories: Iterable[str] = (),
    q: str = "",
    offset: int = 0,
    limit: int = 24,
) -> tuple[list[dict], int]:
    where = ["status='published'"]
    params: list[Any] = []
    if category:
        where.append("category=?")
        params.append(category)
    elif categories:
        cats = tuple(categories)
        where.append(f"category IN ({','.join('?' * len(cats))})")
        params.extend(cats)
    if q:
        pattern = (
            "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        )
        where.append(
            "(title LIKE ? ESCAPE '\\' OR summary LIKE ? ESCAPE '\\' "
            "OR knowledge_point LIKE ? ESCAPE '\\')"
        )
        params.extend([pattern] * 3)
    cond = " AND ".join(where)
    with database.get_db() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM daily_courses WHERE {cond}", params
        ).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM daily_courses WHERE {cond} "
            "ORDER BY date DESC, score DESC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
    return [_row(r) for r in rows], int(total)


def recent_titles(before_date: str, days: int = 21) -> list[str]:
    """最近已入选（非候选 / 驳回）的课程标题，用于避免重复选题。"""
    with database.get_db() as conn:
        rows = conn.execute(
            "SELECT title FROM daily_courses WHERE date<? AND date>=date(?, ?) "
            "AND status NOT IN ('candidate','rejected')",
            (before_date, before_date, f"-{int(days)} days"),
        ).fetchall()
    return [r[0] for r in rows]


def is_public_session(session_id: Optional[str]) -> bool:
    """会话是否属于一门已发布的每日课程（所有登录用户只读可见）。"""
    if not session_id:
        return False
    with database.get_db() as conn:
        row = conn.execute(
            "SELECT 1 FROM daily_courses WHERE session_id=? AND status='published' LIMIT 1",
            (session_id,),
        ).fetchone()
    return row is not None


def reset_interrupted() -> int:
    """进程重启后，内存中的生成任务已丢失：把未完成的状态标为失败，供管理员重试。"""
    now = utcnow()
    with database.get_db() as conn:
        n = conn.execute(
            "UPDATE daily_courses SET status='failed', error=?, "
            "updated_at=? WHERE status IN ('queued','generating')",
            (f"{INTERRUPTED_ERROR}，可重试", now),
        ).rowcount
        conn.execute(
            "UPDATE daily_course_runs SET status='failed', message='服务重启导致选题中断，可重跑', "
            "finished_at=? WHERE status='running'",
            (now,),
        )
    return n


# ── 学习进度 ─────────────────────────────────────────────────────


def set_progress(user_id: str, course_id: str, status: str) -> str:
    """记录学习状态；已完成的不会被降级回学习中。返回最终状态。"""
    with database.get_db() as conn:
        row = conn.execute(
            "SELECT status FROM daily_course_progress WHERE user_id=? AND course_id=?",
            (user_id, course_id),
        ).fetchone()
        if row and row[0] == "completed":
            return "completed"
        conn.execute(
            "INSERT INTO daily_course_progress(user_id,course_id,status,updated_at) "
            "VALUES(?,?,?,?) ON CONFLICT(user_id,course_id) DO UPDATE SET "
            "status=excluded.status, updated_at=excluded.updated_at",
            (user_id, course_id, status, utcnow()),
        )
    return status


def progress_map(user_id: str, course_ids: Iterable[str]) -> dict[str, str]:
    ids = list(course_ids)
    if not ids:
        return {}
    with database.get_db() as conn:
        rows = conn.execute(
            f"SELECT course_id,status FROM daily_course_progress WHERE user_id=? "
            f"AND course_id IN ({','.join('?' * len(ids))})",
            [user_id, *ids],
        ).fetchall()
    return {r[0]: r[1] for r in rows}


# ── 运行时配置（后台可改，优先于环境变量） ─────────────────────────


def get_config() -> dict[str, str]:
    with database.get_db() as conn:
        rows = conn.execute("SELECT key, value FROM daily_course_config").fetchall()
    return {r[0]: r[1] for r in rows}


def set_config(**values) -> None:
    with database.get_db() as conn:
        for key, value in values.items():
            conn.execute(
                "INSERT INTO daily_course_config(key,value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, str(value)),
            )


# ── 运行日志 ─────────────────────────────────────────────────────


def add_event(
    date: str, message: str, *, course_id: Optional[str] = None, level: str = "info"
) -> None:
    with database.get_db() as conn:
        conn.execute(
            "INSERT INTO daily_course_events(date,course_id,level,message,created_at) "
            "VALUES(?,?,?,?,?)",
            (date, course_id, level, message[:500], utcnow()),
        )


def list_events(date: str, limit: int = 100) -> list[dict]:
    with database.get_db() as conn:
        rows = conn.execute(
            "SELECT id,course_id,level,message,created_at FROM daily_course_events "
            "WHERE date=? ORDER BY id DESC LIMIT ?",
            (date, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def prune_events(keep_days: int = 30) -> int:
    with database.get_db() as conn:
        return conn.execute(
            "DELETE FROM daily_course_events WHERE date < date('now', ?)",
            (f"-{int(keep_days)} days",),
        ).rowcount
