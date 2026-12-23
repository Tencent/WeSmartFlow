"""知识点「掌握度 × 证据状态」统一判定器（全站共用）。

核心原则（Bayesian Prior vs Posterior）：
- 无证据 ≠ 不会（Absence of evidence is not evidence of absence）。
- 新建节点默认的 mastery_level（0.0 / 0.1）且 repetitions=0、last_review_at=NULL、
  无测验打分记录时，语义是「已探索·未测验（unassessed）」，绝不能判定为「薄弱」。
- 只有真正有复习/测验记录（或学习证据评分）的节点，才区分为 mastered / learning / verified_weak；
  未测验节点应由用户的「关于我」教育/专业背景决定先验深度。
"""

from __future__ import annotations

from typing import Any, Iterable, Optional

from database import get_db

MASTERED_THRESHOLD = 0.7
VERIFIED_WEAK_THRESHOLD = 0.5


def _field(item: Any, name: str, default: Any = None) -> Any:
    if isinstance(item, dict):
        return item.get(name, default)
    if hasattr(item, name):
        return getattr(item, name)
    memory = getattr(item, "memory", None)
    if memory is not None and hasattr(memory, name):
        return getattr(memory, name)
    return default


def fetch_assessed_node_ids(user_id: str) -> set[str]:
    """查询该用户在 learning_evidence 中真正有打分/测验记录的节点 ID 集合。"""
    if not user_id:
        return set()
    try:
        with get_db() as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT legacy_node_id
                FROM learning_evidence
                WHERE user_id=?
                  AND legacy_node_id IS NOT NULL
                  AND legacy_node_id != ''
                  AND score IS NOT NULL
                """,
                (user_id,),
            ).fetchall()
        return {str(r[0]) for r in rows if r and r[0]}
    except Exception:  # pylint: disable=broad-except
        return set()


def is_node_assessed(
    node_or_row: Any,
    *,
    assessed_node_ids: Optional[Iterable[str]] = None,
) -> bool:
    """判断节点是否有真实的测验/复习/显式掌握证据（而非新建默认 0.0/0.1）。"""
    mastery = float(_field(node_or_row, "mastery_level", 0.0) or 0.0)
    if mastery >= MASTERED_THRESHOLD:
        return True
    reps = int(_field(node_or_row, "repetitions", 0) or 0)
    if reps > 0:
        return True
    last_review = _field(node_or_row, "last_review_at", None)
    if last_review:
        return True
    node_id = str(_field(node_or_row, "id", "") or "")
    if node_id and assessed_node_ids and node_id in assessed_node_ids:
        return True
    return False


def classify_node_mastery(
    node_or_row: Any,
    *,
    assessed_node_ids: Optional[Iterable[str]] = None,
) -> str:
    """返回四态之一：mastered / verified_weak / learning / unassessed。"""
    mastery = float(_field(node_or_row, "mastery_level", 0.0) or 0.0)
    if mastery >= MASTERED_THRESHOLD:
        return "mastered"
    if not is_node_assessed(node_or_row, assessed_node_ids=assessed_node_ids):
        return "unassessed"
    if mastery < VERIFIED_WEAK_THRESHOLD:
        return "verified_weak"
    return "learning"


def format_node_mastery_label(
    node_or_row: Any,
    *,
    assessed_node_ids: Optional[Iterable[str]] = None,
    for_agent: bool = False,
) -> str:
    """返回面向 AI 或前端的清晰掌握度状态文案。"""
    state = classify_node_mastery(node_or_row, assessed_node_ids=assessed_node_ids)
    pct = int(round(float(_field(node_or_row, "mastery_level", 0.0) or 0.0) * 100))
    if state == "mastered":
        return f"已掌握（{pct}%）"
    if state == "verified_weak":
        return f"实测薄弱（{pct}%）"
    if state == "learning":
        return f"巩固中（{pct}%）"
    if for_agent:
        return "已探索·未测验（熟练度未知，请按用户背景定深度，勿当零基础）"
    return "已探索·未测验"


def looks_like_stale_unassessed_warning(text: str) -> bool:
    """识别旧版 overview 把「大量未测验节点」误判成「全部薄弱/掌握度为0」的陈旧文案。"""
    t = (text or "").strip()
    if not t:
        return False
    markers = (
        "全部处于薄弱",
        "无一标记掌握",
        "无已掌握节点",
        "平均掌握度0.0",
        "平均0.0",
        "均为0",
        "基础尚不牢固",
        "普遍薄弱",
    )
    return any(m in t for m in markers)
