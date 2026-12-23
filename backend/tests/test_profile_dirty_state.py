"""L2 老用户脏数据夹具验收测试（Dirty-State Legacy Account Fixture）。

目的：防止只在干净空库里通过测试、一到真实老账号就翻车。
夹具刻意复现真实生产老账号的典型脏状态：
- 200+ 个仅浏览/聊天沉淀但从未测验的节点（repetitions=0, last_review_at=NULL, mastery=0.0/0.1）
- 陈旧未重编的 user_profile_overview（含「当前学段为初中」「200个知识点无一标记掌握」「导数均为0」）
- 历史高置信度冲突事实 basic/grade =「初中阶段（学习初中平面几何）」
- 用户刚在「关于我」自填的 basic/self_reported_background =「AI方向博士生」

同时验收全站 4 条学习/规划路径：
1. 源头快照（ProfileOverviewRepository.build_source_snapshot）
2. 自由对话 / 知识卡片工具（SearchNodesTool / GetNodeTool / ProfileMemoryService）
3. 沉浸式学习画像注入（ProfileMemoryService.build_profile_text）
4. 个性化视频学习（learner_context.build_learner_profile）与「关于我」落库同步（UserService）
"""

from __future__ import annotations

import json
import pytest

import config
import database
from agents.tools.get_node import GetNodeTool
from agents.tools.search_nodes import SearchNodesTool
from models.node import NodeCreate
from models.user import UserAbout
from repositories import (
    NodeRepository,
    ProfileFactRepository,
    ProfileOverviewRepository,
)
from services.profile_service import ProfileMemoryService
from services.user_service import UserService
from services.video_learning import learner_context


@pytest.fixture
def dirty_legacy_user(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    sessions_dir = data_dir / "sessions"
    data_dir.mkdir(parents=True)
    sessions_dir.mkdir(parents=True)
    db_path = data_dir / "legacy.db"

    monkeypatch.setattr(config, "DATA_DIR", data_dir)
    monkeypatch.setattr(config, "DB_PATH", db_path)
    monkeypatch.setattr(config, "SESSIONS_DIR", sessions_dir)
    monkeypatch.setattr(database, "DB_PATH", db_path)

    database.init_db()
    uid = "u_legacy_phd"
    with database.get_db() as conn:
        conn.execute(
            "INSERT INTO users (id, name, email, password_hash, preferences, created_at) "
            "VALUES (?, '老用户博士', 'legacy@example.com', '', '{}', datetime('now'))",
            (uid,),
        )

    nodes = NodeRepository()
    facts = ProfileFactRepository()
    overviews = ProfileOverviewRepository()

    # 1. 灌入 120 个未测验默认 0.1/0.0 节点（含傅立叶/黎曼相关 + 大量无关噪音节点）
    created_ids = {}
    for title, tags, mastery in [
        ("黎曼猜想", ["数论", "黎曼猜想"], 0.0),
        ("非平凡零点与临界线", ["黎曼猜想"], 0.1),
        ("傅立叶正变换", ["傅立叶变换"], 0.1),
        ("导数", ["微积分"], 0.0),
        ("插件可随时挂载与卸载", ["架构"], 0.1),
    ]:
        n = nodes.create(
            uid, NodeCreate(title=title, description=f"{title} 笔记", tags=tags)
        )
        created_ids[title] = n.id
        with database.get_db() as conn:
            conn.execute(
                "UPDATE nodes SET mastery_level=?, repetitions=0, last_review_at=NULL WHERE id=?",
                (mastery, n.id),
            )
    for i in range(115):
        n = nodes.create(
            uid,
            NodeCreate(
                title=f"历史探索节点_{i}", description="未测验探索笔记", tags=["杂项"]
            ),
        )
        with database.get_db() as conn:
            conn.execute(
                "UPDATE nodes SET mastery_level=0.1, repetitions=0, last_review_at=NULL WHERE id=?",
                (n.id,),
            )

    # 1 个真正已测验通过的高掌握节点
    n_mastered = nodes.create(
        uid,
        NodeCreate(
            title="神经网络反向传播",
            description="链式法则梯度回传",
            tags=["AI", "微积分"],
        ),
    )
    created_ids["神经网络反向传播"] = n_mastered.id
    with database.get_db() as conn:
        conn.execute(
            "UPDATE nodes SET mastery_level=0.88, repetitions=3, last_review_at='2026-12-01' WHERE id=?",
            (n_mastered.id,),
        )

    # 2. 历史冲突事实 + 陈旧 overview + 新写入的「关于我」
    facts.upsert_candidate(
        uid,
        category="basic",
        key="grade",
        value="初中阶段（学习初中平面几何）",
        evidence_type="explicit",
        confidence=0.9,
        importance=0.9,
        source_ref="consolidate",
    )
    facts.upsert_candidate(
        uid,
        category="basic",
        key="self_reported_background",
        value="AI方向博士生",
        evidence_type="explicit",
        confidence=1.0,
        importance=0.95,
        source_ref="user_about",
    )
    overviews.upsert(
        uid,
        overall_judgement="初中阶段但求知欲极强的自学者",
        learning_level="当前学段为初中，但学习内容明显超前。系统统计显示整体掌握度极低（平均0.09，200个知识点全部处于薄弱态）。",
        knowledge_scope="知识图谱200个知识点无一标记掌握，复变函数、导数均为0，基础尚不牢固。",
        weakness_summary="基础知识掌握普遍薄弱（平均掌握度0.09，无已掌握节点）。",
        dialogue_preference="偏好可视化讲解",
        source_snapshot=overviews.build_source_snapshot(uid),
    )

    return {"user_id": uid, "node_ids": created_ids}


def test_dirty_legacy_account_snapshot_never_marks_unassessed_as_weak(
    dirty_legacy_user,
):
    uid = dirty_legacy_user["user_id"]
    snap = ProfileOverviewRepository().build_source_snapshot(uid)
    k = snap["knowledge"]
    assert k["total_nodes"] == 121
    assert k["assessed_nodes"] == 1
    assert k["mastered_nodes"] == 1
    assert k["verified_weak_nodes"] == 0
    assert k["weak_nodes"] == 0
    assert k["unassessed_nodes"] == 120
    # 平均掌握度仅按已校验节点计算（0.88），绝不再被 120 个 0.1 拉成 0.10
    assert k["average_mastery"] == 0.88


def test_dirty_legacy_account_across_chat_immersive_and_video_modes(dirty_legacy_user):
    uid = dirty_legacy_user["user_id"]
    node_ids = dirty_legacy_user["node_ids"]

    # 1. 自由对话 / 沉浸式学习共用画像文本：不出现「初中」「导数均为0」「普遍薄弱」
    profile_text = ProfileMemoryService().build_profile_text(uid)
    assert "AI方向博士生" in profile_text
    assert "初中" not in profile_text
    assert "导数均为0" not in profile_text
    assert "普遍薄弱" not in profile_text
    assert "未测验" in profile_text

    # 2. 自由对话 / 知识卡片工具：搜「导数」不会显示「掌握度 0%」误导降维，而是明确标「已探索·未测验」
    search_res = SearchNodesTool(uid).run(query="导数", limit=5)
    assert "已探索·未测验" in search_res
    assert "勿当零基础" in search_res

    get_res = json.loads(GetNodeTool(uid).run(node_id=node_ids["导数"]))
    assert get_res["mastery_status"] == "unassessed"
    assert "未测验" in get_res["mastery_label"]

    # 3. 视频学习画像：精准命中相关探索节点，归入 explored_concepts 而非 weak_concepts，且不带陈旧噪音
    vprof = learner_context.build_learner_profile(
        uid, "黎曼猜想", mode="quick", style="auto"
    )
    assert "AI方向博士生" in vprof["audience_prior"]
    assert "初中" not in vprof["audience_prior"]
    assert "导数均为0" not in vprof["audience_prior"]
    assert "普遍薄弱" not in vprof["audience_prior"]
    assert vprof["weak_concepts"] == []
    assert any(e["title"] == "黎曼猜想" for e in vprof["explored_concepts"])
    assert not any(
        e["title"] == "插件可随时挂载与卸载" for e in vprof["explored_concepts"]
    )
    # 前端摘要条保持简短，每条 <= 80 字符
    assert all(len(line) <= 80 for line in vprof["summary_lines"])
    assert any(
        line.startswith("学习背景：AI方向博士生") for line in vprof["summary_lines"]
    )
    assert any(line.startswith("曾接触（未测验）：") for line in vprof["summary_lines"])


def test_dirty_legacy_account_saving_about_cleans_conflicts_and_stale_overview(
    dirty_legacy_user,
):
    uid = dirty_legacy_user["user_id"]
    UserService()._sync_user_info_to_profile(  # noqa: SLF001
        uid,
        about=UserAbout(background="AI方向博士生", style="直入核心机制与可视化"),
    )
    active_basic = [
        f
        for f in ProfileFactRepository().list_active(uid)
        if f.get("category") == "basic"
    ]
    assert {f["key"] for f in active_basic} == {"self_reported_background"}

    ov = ProfileOverviewRepository().get(uid)
    assert ov["learning_level"] == "AI方向博士生"
    assert "初中" not in (ov.get("overall_judgement") or "")
    assert "导数均为0" not in (ov.get("knowledge_scope") or "")
    assert "普遍薄弱" not in (ov.get("weakness_summary") or "")
