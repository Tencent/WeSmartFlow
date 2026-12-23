"""个性化视频学习的产物沉淀与用户数据反哺。

负责把一次视频学习完整融入主站的数据闭环：
1. 产物登记 → ``documents`` 表（``file_type='explainer_video'``）+ ``sessions.files``
2. 知识沉淀 → ``nodes`` 表 + ``sessions.node_ids_covered`` + ``learner_concept_states / learning_evidence``
3. 画像反哺 → ``user_profile_facts``（兴趣主题 + 显式教学/修改偏好）+ ``user_profile_overview``
4. 学习记录 → ``study_logs``（热力图时长）
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from models.node import NodeContent, NodeCreate, NodeOrigin
from models.session import SessionFile
from repositories import (
    DocumentRepository,
    NodeRepository,
    ProfileFactRepository,
    ProfileOverviewRepository,
    SessionRepository,
    StudyLogRepository,
)
from services.learning_map_service import LearningMapService
from utils.log_safe import safe_log

from . import repo
from .access import VIDEO_SESSION_PREFIX

logger = logging.getLogger(__name__)


def _clean_text(text: Any, limit: int = 200) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()[:limit]


def register_video_document(
    *,
    lesson: dict[str, Any],
    video_path: Path,
    title: Optional[str] = None,
    node_ids: Optional[list[str]] = None,
) -> Optional[str]:
    """将导出的 final.mp4 登记/更新至 documents 表，并关联到学习会话。"""
    if not video_path.is_file():
        return lesson.get("document_id")

    doc_repo = DocumentRepository()
    session_repo = SessionRepository()
    doc_id = lesson.get("document_id") or f"vid_{lesson['id'][:16]}"
    doc_title = _clean_text(title or f"{VIDEO_SESSION_PREFIX} {lesson['topic']}", 120)

    existing = doc_repo.get_by_id(doc_id)
    if existing:
        try:
            from database import get_db

            size = video_path.stat().st_size
            with get_db() as conn:
                conn.execute(
                    "UPDATE documents SET title=?, file_size=?, status='ready', processed_at=datetime('now') WHERE id=?",
                    (doc_title, size, doc_id),
                )
            if node_ids:
                doc_repo.set_node_ids(doc_id, node_ids)
        except Exception:  # pylint: disable=broad-except
            logger.warning(
                "更新视频文档元信息失败 doc=%s", safe_log(doc_id), exc_info=True
            )
    else:
        doc = doc_repo.register_produced(
            user_id=lesson["user_id"],
            title=doc_title,
            file_path=video_path,
            file_type="explainer_video",
            doc_id=doc_id,
            session_id=lesson["session_id"],
            generation_prompt=lesson["topic"],
            node_ids=node_ids or [],
        )
        doc_id = doc.id
        if lesson.get("mode") != "micro":
            try:
                session_repo.append_session_file(
                    lesson["session_id"],
                    SessionFile(
                        file_id=doc.id,
                        file_type="explainer_video",
                        title=doc_title,
                    ),
                )
            except Exception:  # pylint: disable=broad-except
                logger.warning("挂载视频产物到会话失败", exc_info=True)

    repo.update(lesson["id"], document_id=doc_id)
    return doc_id


def extract_and_link_nodes(
    *,
    lesson: dict[str, Any],
    story: dict[str, Any],
    doc_id: Optional[str] = None,
) -> list[str]:
    """从视频剧本（learning_goals + teaching_model + 核心镜头）抽取/复用知识大脑节点。"""
    if not isinstance(story, dict):
        return []

    user_id = lesson["user_id"]
    session_id = lesson["session_id"]
    topic = _clean_text(lesson["topic"], 60)

    node_repo = NodeRepository()
    existing_nodes = node_repo.get_all(user_id)
    by_title = {n.title.strip().lower(): n for n in existing_nodes}

    candidates: list[dict[str, Any]] = []
    # 主主题本身作为核心概念节点
    logline = _clean_text(
        story.get("logline") or f"关于「{topic}」的个性化动画讲解视频。", 240
    )
    key_points = [
        _clean_text(g.get("takeaway") or g.get("question"), 120)
        for g in (story.get("learning_goals") or [])
        if isinstance(g, dict) and (g.get("takeaway") or g.get("question"))
    ][:6]
    candidates.append(
        {
            "title": topic,
            "description": logline,
            "tags": [topic, "视频学习"],
            "key_points": key_points or [topic],
        }
    )

    # 从共享教学模型的 quantities 或学习目标补充 2–4 个子概念
    tm = story.get("teaching_model") or {}
    for q in (tm.get("quantities") or [])[:4]:
        if not isinstance(q, dict):
            continue
        meaning = _clean_text(q.get("meaning"), 80)
        qid = _clean_text(q.get("id"), 40)
        unit = _clean_text(q.get("unit"), 24)
        if not meaning:
            continue
        # 挑简洁概念名作为子概念
        title = meaning.split("（")[0].split("(")[0].split("：")[0].strip()[:36]
        if len(title) < 2 or title.lower() == topic.lower():
            continue
        desc = (
            f"{meaning}（符号 {qid}"
            + (f"，单位 {unit}" if unit else "")
            + f"），来自视频学习「{topic}」。"
        )
        candidates.append(
            {
                "title": title,
                "description": desc[:240],
                "tags": [topic, "视频学习"],
                "key_points": [desc[:140]],
            }
        )

    linked_ids: list[str] = []
    seen_titles: set[str] = set()
    for item in candidates[:5]:
        key = item["title"].strip().lower()
        if not key or key in seen_titles:
            continue
        seen_titles.add(key)
        found = by_title.get(key)
        if found:
            linked_ids.append(found.id)
            continue
        try:
            created = node_repo.create(
                user_id,
                NodeCreate(
                    title=item["title"],
                    description=item["description"],
                    tags=item["tags"],
                    content=NodeContent(
                        summary=item["description"],
                        key_points=item["key_points"],
                    ),
                    origins=[
                        NodeOrigin(
                            source_type="document" if doc_id else "session",
                            source_id=doc_id or session_id,
                            source_title=f"{VIDEO_SESSION_PREFIX} {topic}",
                            location="讲解视频",
                            excerpt=item["description"][:180],
                        )
                    ],
                ),
            )
            by_title[key] = created
            linked_ids.append(created.id)
        except Exception:  # pylint: disable=broad-except
            logger.warning(
                "创建视频知识节点失败 title=%s", safe_log(item["title"]), exc_info=True
            )

    if linked_ids:
        try:
            sess_repo = SessionRepository()
            existing_sess = sess_repo.get_by_id(session_id)
            prev_nodes = (
                list(existing_sess.node_ids_covered or []) if existing_sess else []
            )
            merged_nodes = list(dict.fromkeys([*prev_nodes, *linked_ids]))
            sess_repo.update_nodes_covered(session_id, merged_nodes)
        except Exception:  # pylint: disable=broad-except
            logger.warning("回填视频会话覆盖节点失败", exc_info=True)
        if doc_id:
            try:
                DocumentRepository().set_node_ids(doc_id, linked_ids)
            except Exception:  # pylint: disable=broad-except
                logger.warning("回填视频文档节点失败", exc_info=True)
        try:
            LearningMapService().record_evidence_for_nodes(
                user_id,
                node_ids=linked_ids,
                source_type="video",
                source_id=f"video:{lesson['id']}",
                activity_type="recall",
                score=0.5,
                payload={"topic": topic, "mode": lesson.get("mode", "quick")},
                assessment_method="video_generated",
                verified_by="system",
            )
        except Exception:  # pylint: disable=broad-except
            logger.warning("写入视频学习 learning_evidence 失败", exc_info=True)

    return linked_ids


def record_topic_interest(user_id: str, topic: str, style: str) -> None:
    """用户发起视频学习时，把主题与主动选择的讲解风格沉淀进 L2 画像。"""
    fact_repo = ProfileFactRepository()
    clean_topic = _clean_text(topic, 80)
    try:
        fact_repo.upsert_candidate(
            user_id,
            category="interest",
            key=f"video_topic:{clean_topic[:40]}",
            value=f"主动通过讲解视频学习：{clean_topic}",
            evidence_type="behavior",
            confidence=0.75,
            importance=0.65,
            source_ref="video_learning",
        )
        if style in ("intuitive", "rigorous"):
            label = "直观类比优先" if style == "intuitive" else "硬核推导优先"
            fact_repo.upsert_candidate(
                user_id,
                category="preference",
                key="video_explanation_style",
                value=f"视频学习偏好「{label}」的讲解风格",
                evidence_type="explicit",
                confidence=0.85,
                importance=0.75,
                source_ref="video_learning",
            )
        ProfileOverviewRepository().refresh_source_snapshot(user_id)
    except Exception:  # pylint: disable=broad-except
        logger.warning("写入视频学习兴趣画像失败", exc_info=True)


def record_user_feedback_preference(
    user_id: str,
    topic: str,
    feedback_text: str,
    *,
    scope: str = "shot",
) -> None:
    """用户对剧本或单个镜头提修改意见时，将显式教学偏好回写进 L2 画像。"""
    clean = _clean_text(feedback_text, 160)
    if not clean:
        return
    try:
        fact_repo = ProfileFactRepository()
        fact_repo.upsert_candidate(
            user_id,
            category="preference",
            key=f"video_feedback:{scope}:{_clean_text(topic, 24)}",
            value=f"在学习「{_clean_text(topic, 36)}」视频时明确提出：{clean}",
            evidence_type="explicit",
            confidence=0.88,
            importance=0.8,
            source_ref="video_learning_feedback",
        )
        ProfileOverviewRepository().refresh_source_snapshot(user_id)
    except Exception:  # pylint: disable=broad-except
        logger.warning("写入视频修改意见画像失败", exc_info=True)


def record_watch_study_log(
    lesson: dict[str, Any],
    *,
    minutes: Optional[int] = None,
) -> dict[str, Any]:
    """记录观看学习时长至 study_logs（点亮热力图）并追加观看证据。"""
    user_id = lesson["user_id"]
    session_id = lesson["session_id"]
    result = lesson.get("result") or {}
    duration_sec = float(result.get("duration") or 60)
    learned_minutes = max(
        1,
        min(
            60,
            int(minutes if minutes is not None else max(2, round(duration_sec / 30))),
        ),
    )
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    session_repo = SessionRepository()
    session = session_repo.get_by_id(session_id)
    node_ids = list(session.node_ids_covered or []) if session else []

    try:
        StudyLogRepository().log(
            user_id,
            date=today,
            minutes=learned_minutes,
            session_id=session_id,
            node_ids=node_ids,
        )
    except Exception:  # pylint: disable=broad-except
        # 兼容不同方法名：回退直接写入 study_logs
        try:
            from database import get_db
            import json
            import uuid

            with get_db() as conn:
                conn.execute(
                    """
                    INSERT INTO study_logs (id, user_id, date, minutes, session_id, node_ids, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, datetime('now'))
                    """,
                    (
                        uuid.uuid4().hex,
                        user_id,
                        today,
                        learned_minutes,
                        session_id,
                        json.dumps(node_ids, ensure_ascii=False),
                    ),
                )
        except Exception:  # pylint: disable=broad-except
            logger.warning("写入视频学习 study_logs 失败", exc_info=True)

    try:
        session_repo.add_duration(session_id, learned_minutes)
    except Exception:  # pylint: disable=broad-except
        pass

    if node_ids:
        try:
            LearningMapService().record_evidence_for_nodes(
                user_id,
                node_ids=node_ids,
                source_type="video",
                source_id=f"video:{lesson['id']}:watch:{today}",
                activity_type="recall",
                score=0.72,
                payload={"topic": lesson["topic"], "minutes": learned_minutes},
                assessment_method="video_watch_completed",
                verified_by="user",
            )
        except Exception:  # pylint: disable=broad-except
            logger.warning("写入观看完成 learning_evidence 失败", exc_info=True)

    return {"ok": True, "minutes": learned_minutes, "node_ids": node_ids}
