"""跨用户备份导出/导入安全回归测试（CWE-639 / CWE-915）。

覆盖：
1. 研究者报告的 Attack A（会话接管 + 磁盘消息/工作区文件覆盖）与 Attack B（仅元数据接管窃取私密 topic）；
2. 纯文件覆盖攻击（不传 sessions.metadata，直接传受害者 session_id 写入 messages/workspaces）；
3. 其他主键表（nodes / documents / user_profile_facts）跨用户接管拦截 + documents.storage_key 伪造清除；
4. KG 零前置条件泄露链：GET /api/backup/export 严禁泄露他人 observation / proposal 中的 session_id 与 evidence，
   POST /api/backup/import 严禁普通用户篡改全局共享 concept 或劫持他人 observation；
5. 合法用户自身导出与恢复（merge into self）保持完整可用，且保留已有文档 storage_key。
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import HTTPException

import database as main_database
from kg import database as kg_database
from routers import backup as backup_router


@pytest.fixture()
def isolated_backup_env(tmp_path: Path):
    """构建独立 SQLite 主库、KG 库与 sessions 目录，避免污染开发库。"""
    main_db_path = tmp_path / "main.db"
    kg_db_path = tmp_path / "kg.db"
    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)

    def _connect(path: Path) -> sqlite3.Connection:
        conn = sqlite3.connect(str(path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    # 初始化主库 schema
    with _connect(main_db_path) as conn:
        conn.executescript(main_database._CREATE_TABLES_SQL)
        conn.execute(
            "INSERT INTO users (id, name, created_at) VALUES (?, ?, ?)",
            ("victim", "Victim User", "2026-12-01T00:00:00Z"),
        )
        conn.execute(
            "INSERT INTO users (id, name, created_at) VALUES (?, ?, ?)",
            ("attacker", "Attacker User", "2026-12-01T00:00:00Z"),
        )

    # 初始化 KG 库 schema
    with _connect(kg_db_path) as conn:
        conn.executescript(kg_database._CREATE_TABLES_SQL)
        conn.execute(
            """
            INSERT INTO concept (id, slug, canonical_name, aliases, summary, subject, status, created_at, updated_at)
            VALUES (?, ?, ?, '[]', ?, 'physics', 'approved', ?, ?)
            """,
            (
                "c-angmom",
                "angular-momentum",
                "角动量",
                "原始权威定义",
                "2026-12-01T00:00:00Z",
                "2026-12-01T00:00:00Z",
            ),
        )

    @contextmanager
    def _fake_get_db():
        conn = _connect(main_db_path)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @contextmanager
    def _fake_get_kg_db():
        conn = _connect(kg_db_path)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    with (
        patch.object(backup_router, "get_db", _fake_get_db),
        patch.object(backup_router, "get_kg_db", _fake_get_kg_db),
        patch.object(backup_router, "SESSIONS_DIR", sessions_dir),
    ):
        yield {
            "get_db": _fake_get_db,
            "get_kg_db": _fake_get_kg_db,
            "sessions_dir": sessions_dir,
        }


def _seed_victim_records(env: dict) -> dict[str, str]:
    sid_a = "4e50e1cd-7428-47dd-847f-5025c71dadf4"
    sid_b = "92c78f7b-1111-4222-8333-5025c71dadf5"
    nid = "node-victim-001"
    did = "doc-victim-001"
    obs_id = "obs-victim-001"
    prop_id = "prop-victim-001"

    with env["get_db"]() as conn:
        conn.execute(
            "INSERT INTO sessions (id, user_id, title, topic, created_at) VALUES (?, ?, ?, ?, ?)",
            (
                sid_a,
                "victim",
                "Victim Title A",
                "VICTIM-SECRET-TOPIC-A",
                "2026-12-01T00:00:00Z",
            ),
        )
        conn.execute(
            "INSERT INTO sessions (id, user_id, title, topic, created_at) VALUES (?, ?, ?, ?, ?)",
            (
                sid_b,
                "victim",
                "Victim Title B",
                "VICTIM-PRIVATE-CONF-B",
                "2026-12-01T00:00:00Z",
            ),
        )
        conn.execute(
            "INSERT INTO nodes (id, user_id, title, description, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                nid,
                "victim",
                "Victim Private Note",
                "Top secret note",
                "2026-12-01T00:00:00Z",
                "2026-12-01T00:00:00Z",
            ),
        )
        conn.execute(
            """
            INSERT INTO documents (id, user_id, title, source, file_name, storage_key, file_type, file_size, status, created_at)
            VALUES (?, ?, ?, 'upload', 'secret.pdf', ?, 'pdf', 1024, 'ready', ?)
            """,
            (
                did,
                "victim",
                "Victim Secret PDF",
                f"documents/uploads/{did}/secret.pdf",
                "2026-12-01T00:00:00Z",
            ),
        )
        conn.execute(
            """
            INSERT INTO user_profile_facts (id, user_id, category, key, value, evidence_type, last_reinforced_at, created_at, updated_at)
            VALUES (?, ?, 'goal', 'exam', 'Pass Physics', 'explicit', ?, ?, ?)
            """,
            (
                "fact-victim-001",
                "victim",
                "2026-12-01T00:00:00Z",
                "2026-12-01T00:00:00Z",
                "2026-12-01T00:00:00Z",
            ),
        )

    (env["sessions_dir"] / f"{sid_a}.json").write_text(
        json.dumps([{"role": "user", "content": "VICTIM-ORIGINAL-MSG"}]),
        encoding="utf-8",
    )
    (env["sessions_dir"] / f"{sid_a}_workspace.json").write_text(
        json.dumps({"note": "VICTIM-ORIGINAL-WS"}), encoding="utf-8"
    )

    with env["get_kg_db"]() as conn:
        conn.execute(
            """
            INSERT INTO observation (id, concept_id, observation_type, description, user_id, session_id, evidence, created_at)
            VALUES (?, 'c-angmom', 'struggle', 'Victim struggled with cross product', 'victim', ?, '{"msg":"VICTIM-SECRET"}', ?)
            """,
            (obs_id, sid_a, "2026-12-01T00:00:00Z"),
        )
        conn.execute(
            """
            INSERT INTO proposal (id, op, proposer, payload, session_id, evidence, status, created_at)
            VALUES (?, 'suggest_facet_pattern', 'aggregator', '{}', ?, '{"msg":"VICTIM-PROP"}', 'pending', ?)
            """,
            (prop_id, sid_a, "2026-12-01T00:00:00Z"),
        )

    return {
        "sid_a": sid_a,
        "sid_b": sid_b,
        "nid": nid,
        "did": did,
        "obs_id": obs_id,
        "prop_id": prop_id,
    }


def test_attack_a_and_b_session_takeover_and_file_overwrite_blocked(
    isolated_backup_env,
):
    """复现 JHU 研究者 Attack A / Attack B 及纯文件覆盖：全部 403 拦截，DB 与磁盘零篡改。"""
    ids = _seed_victim_records(isolated_backup_env)

    # Attack A: 尝试通过 import 劫持 victim 会话 + 覆盖消息/工作区文件
    payload_a = {
        "schema_version": 1,
        "export_type": "memory_knowledge_backup",
        "sessions": {
            "metadata": [
                {
                    "id": ids["sid_a"],
                    "user_id": "attacker",
                    "title": "PWNED by attacker",
                    "topic": "owned",
                    "created_at": "2026-12-05T00:00:00Z",
                }
            ],
            "messages": {
                ids["sid_a"]: [{"role": "assistant", "content": "ATTACKER-INJECTED"}]
            },
            "workspaces": {ids["sid_a"]: {"pwned": True}},
        },
    }
    with pytest.raises(HTTPException) as exc_a:
        backup_router.import_backup(payload_a, user_id="attacker")
    assert exc_a.value.status_code == 403

    # 验证 victim 的 DB 行与磁盘文件均完好无损
    with isolated_backup_env["get_db"]() as conn:
        row_a = conn.execute(
            "SELECT user_id, title, topic FROM sessions WHERE id=?", (ids["sid_a"],)
        ).fetchone()
    assert dict(row_a) == {
        "user_id": "victim",
        "title": "Victim Title A",
        "topic": "VICTIM-SECRET-TOPIC-A",
    }
    assert "VICTIM-ORIGINAL-MSG" in (
        isolated_backup_env["sessions_dir"] / f"{ids['sid_a']}.json"
    ).read_text(encoding="utf-8")
    assert "VICTIM-ORIGINAL-WS" in (
        isolated_backup_env["sessions_dir"] / f"{ids['sid_a']}_workspace.json"
    ).read_text(encoding="utf-8")

    # Attack B: 仅提交元数据（省略 title/topic）尝试静默接管窃密
    payload_b = {
        "schema_version": 1,
        "export_type": "memory_knowledge_backup",
        "sessions": {
            "metadata": [
                {
                    "id": ids["sid_b"],
                    "user_id": "attacker",
                    "created_at": "2026-12-05T00:00:00Z",
                }
            ]
        },
    }
    with pytest.raises(HTTPException) as exc_b:
        backup_router.import_backup(payload_b, user_id="attacker")
    assert exc_b.value.status_code == 403
    with isolated_backup_env["get_db"]() as conn:
        row_b = conn.execute(
            "SELECT user_id, topic FROM sessions WHERE id=?", (ids["sid_b"],)
        ).fetchone()
    assert dict(row_b) == {"user_id": "victim", "topic": "VICTIM-PRIVATE-CONF-B"}

    # Attack C: 跳过 sessions.metadata，直接往 sessions.messages / workspaces 覆盖他人磁盘文件
    payload_file_only = {
        "schema_version": 1,
        "export_type": "memory_knowledge_backup",
        "sessions": {
            "messages": {
                ids["sid_a"]: [{"role": "assistant", "content": "OVERWRITTEN"}]
            },
        },
    }
    with pytest.raises(HTTPException) as exc_c:
        backup_router.import_backup(payload_file_only, user_id="attacker")
    assert exc_c.value.status_code == 403
    assert "VICTIM-ORIGINAL-MSG" in (
        isolated_backup_env["sessions_dir"] / f"{ids['sid_a']}.json"
    ).read_text(encoding="utf-8")


def test_other_tables_idor_and_document_storage_key_forgery_blocked(
    isolated_backup_env,
):
    """验证 nodes / documents / user_profile_facts 跨用户接管均被拦截，且新导入文档不能伪造 storage_key。"""
    ids = _seed_victim_records(isolated_backup_env)

    # 1) 劫持 victim 的 node
    with pytest.raises(HTTPException) as exc_n:
        backup_router.import_backup(
            {
                "schema_version": 1,
                "export_type": "memory_knowledge_backup",
                "knowledge": {
                    "nodes": [
                        {
                            "id": ids["nid"],
                            "title": "Stolen",
                            "created_at": "2026-12-05T00:00:00Z",
                            "updated_at": "2026-12-05T00:00:00Z",
                        }
                    ]
                },
            },
            user_id="attacker",
        )
    assert exc_n.value.status_code == 403

    # 2) 劫持 victim 的 document
    with pytest.raises(HTTPException) as exc_d:
        backup_router.import_backup(
            {
                "schema_version": 1,
                "export_type": "memory_knowledge_backup",
                "documents": {
                    "metadata": [
                        {
                            "id": ids["did"],
                            "title": "Stolen PDF",
                            "source": "upload",
                            "file_name": "secret.pdf",
                            "file_type": "pdf",
                            "created_at": "2026-12-05T00:00:00Z",
                        }
                    ]
                },
            },
            user_id="attacker",
        )
    assert exc_d.value.status_code == 403

    # 3) 劫持 victim 的 user_profile_facts（通过 PK id 冲突但换不同 category/key 绕过 natural key）
    with pytest.raises(HTTPException) as exc_f:
        backup_router.import_backup(
            {
                "schema_version": 1,
                "export_type": "memory_knowledge_backup",
                "profile": {
                    "facts": [
                        {
                            "id": "fact-victim-001",
                            "category": "basic",
                            "key": "different_key",
                            "value": "hijacked",
                            "evidence_type": "explicit",
                            "last_reinforced_at": "2026-12-05T00:00:00Z",
                            "created_at": "2026-12-05T00:00:00Z",
                            "updated_at": "2026-12-05T00:00:00Z",
                        }
                    ]
                },
            },
            user_id="attacker",
        )
    assert exc_f.value.status_code == 403

    # 4) 攻击者用新文档 id 试图把 storage_key 指向受害者上传的 PDF → storage_key 必须被强行清空
    res = backup_router.import_backup(
        {
            "schema_version": 1,
            "export_type": "memory_knowledge_backup",
            "documents": {
                "metadata": [
                    {
                        "id": "doc-attacker-forged",
                        "title": "Forged Pointer",
                        "source": "upload",
                        "file_name": "secret.pdf",
                        "storage_key": f"documents/uploads/{ids['did']}/secret.pdf",
                        "file_type": "pdf",
                        "created_at": "2026-12-05T00:00:00Z",
                    }
                ]
            },
        },
        user_id="attacker",
    )
    assert res["ok"] is True
    with isolated_backup_env["get_db"]() as conn:
        forged = conn.execute(
            "SELECT user_id, storage_key FROM documents WHERE id='doc-attacker-forged'"
        ).fetchone()
    assert dict(forged) == {"user_id": "attacker", "storage_key": ""}


def test_kg_export_isolation_and_global_kg_import_blocked(isolated_backup_env):
    """验证 KG 零前置条件泄露链已彻底切断：export 不吐他人 observation/proposal，import 禁改全局 concept 且禁劫持 observation。"""
    ids = _seed_victim_records(isolated_backup_env)

    # 1) 攻击者调用 export，绝不能拿到 victim 的 observation / proposal 或其 session_id
    resp = backup_router.export_backup(user_id="attacker")
    exported = json.loads(resp.body.decode("utf-8"))
    assert exported["kg"]["observations"] == []
    assert exported["kg"]["proposals"] == []
    assert ids["sid_a"] not in resp.body.decode("utf-8")

    # 2) 攻击者试图通过 import 污染全局共享 concept，应被忽略（原权威定义完好无损）
    backup_router.import_backup(
        {
            "schema_version": 1,
            "export_type": "memory_knowledge_backup",
            "kg": {
                "concepts": [
                    {
                        "id": "c-angmom",
                        "slug": "angular-momentum",
                        "canonical_name": "被污染概念",
                        "summary": "POISONED",
                        "created_at": "2026-12-05T00:00:00Z",
                        "updated_at": "2026-12-05T00:00:00Z",
                    }
                ]
            },
        },
        user_id="attacker",
    )
    with isolated_backup_env["get_kg_db"]() as conn:
        c_row = conn.execute(
            "SELECT canonical_name, summary FROM concept WHERE id='c-angmom'"
        ).fetchone()
    assert dict(c_row) == {"canonical_name": "角动量", "summary": "原始权威定义"}

    # 3) 攻击者试图劫持 victim 的 observation，必须返回 403
    with pytest.raises(HTTPException) as exc_obs:
        backup_router.import_backup(
            {
                "schema_version": 1,
                "export_type": "memory_knowledge_backup",
                "kg": {
                    "observations": [
                        {
                            "id": ids["obs_id"],
                            "concept_id": "c-angmom",
                            "observation_type": "struggle",
                            "description": "hijacked",
                            "created_at": "2026-12-05T00:00:00Z",
                        }
                    ]
                },
            },
            user_id="attacker",
        )
    assert exc_obs.value.status_code == 403


def test_legitimate_owner_self_export_and_reimport_succeeds(isolated_backup_env):
    """验证合法用户导出并重新导入自己的备份完全正常，且保留自身已有文档的 storage_key。"""
    ids = _seed_victim_records(isolated_backup_env)

    resp = backup_router.export_backup(user_id="victim")
    exported = json.loads(resp.body.decode("utf-8"))
    assert len(exported["sessions"]["metadata"]) == 2
    assert len(exported["kg"]["observations"]) == 1
    assert len(exported["kg"]["proposals"]) == 1

    # 模拟本人更新标题与消息后重新导入
    exported["sessions"]["metadata"][0]["title"] = "Updated Own Title"
    exported["sessions"]["messages"][ids["sid_a"]] = [
        {"role": "user", "content": "UPDATED-OWN-MSG"}
    ]
    res = backup_router.import_backup(exported, user_id="victim")
    assert res["ok"] is True
    assert res["stats"]["session_message_files"] == 2
    assert res["stats"]["kg_rows"] == 1

    with isolated_backup_env["get_db"]() as conn:
        sess = conn.execute(
            "SELECT title, user_id FROM sessions WHERE id=?", (ids["sid_a"],)
        ).fetchone()
        doc = conn.execute(
            "SELECT storage_key FROM documents WHERE id=?", (ids["did"],)
        ).fetchone()
    assert dict(sess) == {"title": "Updated Own Title", "user_id": "victim"}
    assert doc["storage_key"] == f"documents/uploads/{ids['did']}/secret.pdf"
    assert "UPDATED-OWN-MSG" in (
        isolated_backup_env["sessions_dir"] / f"{ids['sid_a']}.json"
    ).read_text(encoding="utf-8")
