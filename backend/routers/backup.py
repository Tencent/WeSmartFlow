"""数据备份与恢复路由。

第一版目标：导出/导入“当前用户的记忆与知识库”JSON，不导出密码、token、API key、日志。
覆盖范围：
- 主库：用户非敏感资料、结构化画像、知识节点、测验、学习日志、会话元数据、文档元数据、日报/计划缓存
- 文件：data/sessions/{session_id}.json 与 {session_id}_workspace.json
- KG 库：concept / concept_edge / facet / observation / proposal

导入策略：merge into current user（仅允许写入/更新归属当前登录用户自身的记录，严禁跨用户接管）。
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from config import SESSIONS_DIR
from database import get_db
from dependencies import get_current_user
from kg.database import get_kg_db

router = APIRouter(prefix="/api/backup", tags=["backup"])

SCHEMA_VERSION = 1
_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")

# 普通用户备份/恢复允许写入的 KG 用户私有表；其余共享知识图谱表（concept/concept_edge/facet/proposal）
# 禁止普通用户通过 /api/backup/import 覆盖篡改。
KG_USER_OWNED_TABLES = {"observation"}

MAIN_EXPORT_TABLES = {
    "profile": {
        "facts": "user_profile_facts",
        "fact_history": "user_profile_fact_history",
        "overview": "user_profile_overview",
        "skills": "user_profile_skills",
    },
    "knowledge": {
        "nodes": "nodes",
        "question_bank": "question_bank",
        "quizzes": "quizzes",
        "study_logs": "study_logs",
        "daily_plans": "daily_plans",
        "daily_briefs": "daily_briefs",
    },
    "documents": {
        "metadata": "documents",
    },
    "graph_views": {
        "profiles": "graph_view_profiles",
    },
}

KG_EXPORT_TABLES = {
    "concepts": "concept",
    "concept_edges": "concept_edge",
    "facets": "facet",
    "observations": "observation",
    "proposals": "proposal",
}

MAIN_IMPORT_ORDER = [
    "user_profile_facts",
    "user_profile_fact_history",
    "user_profile_overview",
    "user_profile_skills",
    "nodes",
    "sessions",
    # question_bank 必须先于 quizzes：后者以 question_id 外键引用前者
    "question_bank",
    "quizzes",
    "study_logs",
    "daily_plans",
    "daily_briefs",
    "documents",
    "graph_view_profiles",
]

KG_IMPORT_ORDER = ["concept", "concept_edge", "facet", "observation", "proposal"]

MAIN_USER_TABLES = {
    "user_profile_facts",
    "user_profile_fact_history",
    "user_profile_overview",
    "user_profile_skills",
    "nodes",
    "sessions",
    "question_bank",
    "quizzes",
    "study_logs",
    "daily_plans",
    "daily_briefs",
    "documents",
    "graph_view_profiles",
}

SENSITIVE_MAIN_COLUMNS = {
    "users": {
        "password_hash",
        "wechat_openid",
        "github_id",
        "github_username",
        "email",
    },
    "settings": {"value"},
}


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _rows(conn, table: str, user_id: str | None = None) -> list[dict[str, Any]]:
    if user_id and table in MAIN_USER_TABLES:
        data = conn.execute(
            f"SELECT * FROM {table} WHERE user_id=?", (user_id,)
        ).fetchall()
    else:
        data = conn.execute(f"SELECT * FROM {table}").fetchall()
    return [dict(r) for r in data]


def _table_info(conn, table: str) -> list[Any]:
    return conn.execute(f"PRAGMA table_info({table})").fetchall()


def _table_columns(conn, table: str) -> list[str]:
    return [r[1] for r in _table_info(conn, table)]


def _table_pk_columns(conn, table: str) -> list[str]:
    info = _table_info(conn, table)
    pk = sorted([(r[5], r[1]) for r in info if r[5]])
    return [name for _idx, name in pk]


_UNIQUE_CONFLICTS: dict[str, list[str]] = {
    "user_profile_facts": ["user_id", "category", "key"],
    "user_profile_skills": ["user_id", "skill_name"],
    "user_profile_overview": ["user_id"],
    "daily_plans": ["user_id", "date"],
    "daily_briefs": ["user_id", "date"],
    "graph_view_profiles": ["user_id", "view_type"],
    "concept": ["slug"],
    "concept_edge": ["src_id", "dst_id", "relation_type"],
}


def _existing_owner_for_key(
    conn, table: str, key_cols: list[str], cleaned: dict[str, Any]
) -> tuple[bool, str | None]:
    """查询指定冲突键组合是否已存在记录，返回 (exists, owner_user_id)。"""
    if not key_cols or not all(c in cleaned for c in key_cols):
        return False, None
    where = " AND ".join(f"{c}=?" for c in key_cols)
    row = conn.execute(
        f"SELECT user_id FROM {table} WHERE {where} LIMIT 1",
        tuple(cleaned[c] for c in key_cols),
    ).fetchone()
    if row is None:
        return False, None
    return True, row[0]


def _upsert_row(
    conn, table: str, row: dict[str, Any], *, user_id: str | None = None
) -> None:
    cols = _table_columns(conn, table)
    if not cols:
        return
    cleaned = {k: v for k, v in row.items() if k in cols}
    has_user_col = "user_id" in cols
    if has_user_col:
        if not user_id:
            raise HTTPException(403, f"表 {table} 必须绑定当前用户身份")
        cleaned["user_id"] = user_id
    if not cleaned:
        return

    preferred = _UNIQUE_CONFLICTS.get(table, [])
    pk_cols = _table_pk_columns(conn, table)

    # 1) 写前归属校验：无论按主键还是业务唯一键命中，只要已存在行归属其他用户，立即拒绝（禁止跨用户过户/覆盖）
    existing_own_pk = False
    if has_user_col:
        candidate_keys: list[list[str]] = []
        if pk_cols:
            candidate_keys.append(pk_cols)
        elif "id" in cols:
            candidate_keys.append(["id"])
        if preferred and preferred not in candidate_keys:
            candidate_keys.append(preferred)

        for idx, kcols in enumerate(candidate_keys):
            exists, owner = _existing_owner_for_key(conn, table, kcols, cleaned)
            if exists:
                if owner != user_id:
                    raise HTTPException(
                        403,
                        f"备份中的 {table} 记录与已有其他用户数据冲突，已拒绝覆盖",
                    )
                if idx == 0:
                    existing_own_pk = True

        # documents.storage_key 安全防护：备份不含文件体，禁止导入时篡改或伪造任意存储路径指向他人文件
        if table == "documents":
            if existing_own_pk:
                cleaned.pop("storage_key", None)
            else:
                cleaned["storage_key"] = ""

    keys = list(cleaned.keys())
    placeholders = ",".join("?" for _ in keys)
    columns = ",".join(keys)

    if existing_own_pk and pk_cols and all(c in cleaned for c in pk_cols):
        conflict_cols = pk_cols
    elif preferred and all(c in cleaned for c in preferred):
        conflict_cols = preferred
    else:
        conflict_cols = pk_cols or (["id"] if "id" in cols else [])

    # 绝不允许把 user_id 放入 DO UPDATE SET，防止任何冲突路径改写记录归属
    update_keys = [
        k
        for k in keys
        if k not in conflict_cols and (not has_user_col or k != "user_id")
    ]
    if has_user_col:
        if not conflict_cols or not update_keys:
            sql = f"INSERT OR IGNORE INTO {table} ({columns}) VALUES ({placeholders})"
        else:
            updates = ",".join(f"{k}=excluded.{k}" for k in update_keys)
            conflict = ",".join(conflict_cols)
            # SQL 层二次归属兜底：即使并发竞争也绝不更新其他用户的行
            sql = (
                f"INSERT INTO {table} ({columns}) VALUES ({placeholders}) "
                f"ON CONFLICT({conflict}) DO UPDATE SET {updates} "
                f"WHERE {table}.user_id = excluded.user_id"
            )
    else:
        if not conflict_cols or not update_keys:
            sql = f"INSERT OR IGNORE INTO {table} ({columns}) VALUES ({placeholders})"
        else:
            updates = ",".join(f"{k}=excluded.{k}" for k in update_keys)
            conflict = ",".join(conflict_cols)
            sql = (
                f"INSERT INTO {table} ({columns}) VALUES ({placeholders}) "
                f"ON CONFLICT({conflict}) DO UPDATE SET {updates}"
            )
    conn.execute(sql, tuple(cleaned[k] for k in keys))


def _safe_session_path(session_id: str, suffix: str) -> Path:
    if not _SESSION_ID_RE.match(session_id):
        raise HTTPException(400, f"非法 session_id: {session_id}")
    root = SESSIONS_DIR.resolve()
    path = (root / f"{session_id}{suffix}").resolve()
    if path.parent != root:
        raise HTTPException(400, f"非法 session_id 路径: {session_id}")
    return path


def _read_json_file(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write_json_file(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


@router.get("/export")
def export_backup(user_id: str = Depends(get_current_user)):
    """导出当前用户的记忆与知识库为 JSON。"""
    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "app": "WeSmartFlow",
        "export_type": "memory_knowledge_backup",
        "exported_at": _utcnow(),
        "source_user_id": user_id,
        "notes": {
            "excluded": [
                "password_hash",
                "api keys and settings values",
                "tokens/cookies",
                "logs",
                "document file bodies in data/documents",
            ]
        },
        "user": {},
        "profile": {},
        "knowledge": {},
        "sessions": {"metadata": [], "messages": {}, "workspaces": {}},
        "kg": {},
        "documents": {},
        "graph_views": {},
    }

    with get_db() as conn:
        user_row = conn.execute(
            "SELECT id, name, avatar_url, preferences, about, created_at FROM users WHERE id=?",
            (user_id,),
        ).fetchone()
        payload["user"] = dict(user_row) if user_row else {"id": user_id}

        for section, mapping in MAIN_EXPORT_TABLES.items():
            bucket = payload.setdefault(section, {})
            for key, table in mapping.items():
                bucket[key] = _rows(conn, table, user_id)

        session_rows = _rows(conn, "sessions", user_id)
        payload["sessions"]["metadata"] = session_rows
        for session in session_rows:
            sid = session["id"]
            payload["sessions"]["messages"][sid] = _read_json_file(
                _safe_session_path(sid, ".json"), []
            )
            payload["sessions"]["workspaces"][sid] = _read_json_file(
                _safe_session_path(sid, "_workspace.json"), {}
            )

    user_session_ids = {s["id"] for s in payload["sessions"]["metadata"] if s.get("id")}
    with get_kg_db() as conn:
        for key, table in KG_EXPORT_TABLES.items():
            if table == "observation":
                # 严格按当前用户过滤，杜绝泄露其他用户的 session_id 与对话证据
                rows = conn.execute(
                    "SELECT * FROM observation WHERE user_id=?", (user_id,)
                ).fetchall()
                payload["kg"][key] = [dict(r) for r in rows]
            elif table == "proposal":
                # 仅导出与当前用户本人会话关联的 proposal，不泄露他人 session_id / evidence
                if user_session_ids:
                    ph = ",".join("?" for _ in user_session_ids)
                    rows = conn.execute(
                        f"SELECT * FROM proposal WHERE session_id IN ({ph})",
                        tuple(user_session_ids),
                    ).fetchall()
                    payload["kg"][key] = [dict(r) for r in rows]
                else:
                    payload["kg"][key] = []
            else:
                payload["kg"][key] = _rows(conn, table, None)

    content = json.dumps(payload, ensure_ascii=False, indent=2)
    filename = f"wesmartflow-backup-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    return Response(
        content=content,
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/import")
def import_backup(payload: dict[str, Any], user_id: str = Depends(get_current_user)):
    """导入备份 JSON。第一版仅支持 merge into current user。"""
    if not isinstance(payload, dict):
        raise HTTPException(400, "备份文件必须是 JSON 对象")
    if payload.get("schema_version") != SCHEMA_VERSION:
        raise HTTPException(400, "不支持的备份 schema_version")
    if payload.get("export_type") != "memory_knowledge_backup":
        raise HTTPException(400, "不是 WeSmartFlow 记忆/知识库备份")

    stats: dict[str, int] = {
        "main_rows": 0,
        "kg_rows": 0,
        "session_message_files": 0,
        "session_workspace_files": 0,
    }

    sessions_payload = payload.get("sessions") or {}
    messages_map = sessions_payload.get("messages") or {}
    workspaces_map = sessions_payload.get("workspaces") or {}
    if not isinstance(messages_map, dict) or not isinstance(workspaces_map, dict):
        raise HTTPException(400, "sessions.messages 与 sessions.workspaces 必须是对象")

    # 预先校验全部待写会话文件路径合法性（防止路径穿越）
    validated_msg_writes: list[tuple[str, Path, list[Any]]] = []
    for sid, messages in messages_map.items():
        if not isinstance(sid, str):
            raise HTTPException(400, "非法的 session_id 类型")
        validated_msg_writes.append(
            (
                sid,
                _safe_session_path(sid, ".json"),
                messages if isinstance(messages, list) else [],
            )
        )
    validated_ws_writes: list[tuple[str, Path, dict[str, Any]]] = []
    for sid, workspace in workspaces_map.items():
        if not isinstance(sid, str):
            raise HTTPException(400, "非法的 session_id 类型")
        validated_ws_writes.append(
            (
                sid,
                _safe_session_path(sid, "_workspace.json"),
                workspace if isinstance(workspace, dict) else {},
            )
        )

    kg_payload = payload.get("kg") or {}
    obs_rows = kg_payload.get("observations") or []

    with get_db() as conn:
        user_payload = payload.get("user") or {}
        if user_payload:
            # 只恢复非认证资料，不碰 password_hash / oauth / email / settings。
            conn.execute(
                """
                UPDATE users
                   SET name=COALESCE(?, name),
                       avatar_url=COALESCE(?, avatar_url),
                       preferences=COALESCE(?, preferences),
                       about=COALESCE(?, about)
                 WHERE id=?
                """,
                (
                    user_payload.get("name"),
                    user_payload.get("avatar_url"),
                    user_payload.get("preferences"),
                    user_payload.get("about"),
                    user_id,
                ),
            )

        for section, mapping in MAIN_EXPORT_TABLES.items():
            section_data = payload.get(section) or {}
            for key, table in mapping.items():
                for row in section_data.get(key) or []:
                    if not isinstance(row, dict):
                        continue
                    _upsert_row(conn, table, dict(row), user_id=user_id)
                    stats["main_rows"] += 1

        for row in sessions_payload.get("metadata") or []:
            if not isinstance(row, dict):
                continue
            _upsert_row(conn, "sessions", dict(row), user_id=user_id)
            stats["main_rows"] += 1

        # 事务提交前，校验所有待写会话文件与 observation 引用的 session_id 必须严格归属当前用户
        all_file_sids = {sid for sid, _, _ in validated_msg_writes} | {
            sid for sid, _, _ in validated_ws_writes
        }
        for sid in all_file_sids:
            owner_row = conn.execute(
                "SELECT user_id FROM sessions WHERE id=? LIMIT 1", (sid,)
            ).fetchone()
            if owner_row is None or owner_row[0] != user_id:
                raise HTTPException(
                    403,
                    f"无权写入不属于当前用户的会话文件: {sid}",
                )

        # 校验待导入 observation 中携带的 session_id 不能指向其他用户的会话
        for row in obs_rows:
            if not isinstance(row, dict):
                continue
            obs_sid = str(row.get("session_id") or "").strip()
            if obs_sid:
                owner_row = conn.execute(
                    "SELECT user_id FROM sessions WHERE id=? LIMIT 1", (obs_sid,)
                ).fetchone()
                if owner_row is not None and owner_row[0] != user_id:
                    raise HTTPException(
                        403,
                        f"无权关联属于其他用户的会话记录: {obs_sid}",
                    )

    # 先写 KG 私有表（仅允许当前用户写入 observation；共享图谱表 concept/edge/facet/proposal 禁止普通用户覆盖）
    with get_kg_db() as conn:
        for row in obs_rows:
            if not isinstance(row, dict):
                continue
            _upsert_row(conn, "observation", dict(row), user_id=user_id)
            stats["kg_rows"] += 1

    # DB 事务全部安全通过后，再落盘已验证归属的会话文件
    for _sid, path, messages in validated_msg_writes:
        _write_json_file(path, messages)
        stats["session_message_files"] += 1
    for _sid, path, workspace in validated_ws_writes:
        _write_json_file(path, workspace)
        stats["session_workspace_files"] += 1

    return {"ok": True, "mode": "merge", "stats": stats}
