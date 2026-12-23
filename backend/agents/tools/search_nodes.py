"""
search_nodes：让 Agent 在知识图谱中搜索相关节点
"""

from __future__ import annotations

from agent_core.tool.base import BaseTool
from database import get_db


class SearchNodesTool(BaseTool):
    """
    在用户的知识图谱中搜索与关键词相关的节点。
    Agent 可以用此工具了解用户已有哪些知识、掌握情况如何。
    """

    name = "search_nodes"
    description = "在用户知识图谱中搜索相关知识节点，返回节点标题、描述、掌握程度。"
    parameters = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "搜索关键词，如概念名称或技术术语",
            },
            "limit": {
                "type": "integer",
                "description": "返回最多几条，默认5",
                "default": 5,
            },
        },
        "required": ["query"],
    }

    def __init__(self, user_id: str):
        super().__init__()
        self._user_id = user_id

    def run(self, query: str = "", limit: int = 5, **kwargs) -> str:
        from services.mastery_state import (
            classify_node_mastery,
            fetch_assessed_node_ids,
            format_node_mastery_label,
        )

        with get_db() as conn:
            cursor = conn.execute(
                """
                SELECT id, title, description, mastery_level, repetitions, last_review_at, due_date
                FROM nodes
                WHERE user_id=? AND (title LIKE ? OR description LIKE ?)
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (self._user_id, f"%{query}%", f"%{query}%", max(limit * 2, limit)),
            )
            rows = [dict(r) for r in cursor.fetchall()]
        if not rows:
            return f"未找到与「{query}」相关的知识节点。"

        assessed_ids = fetch_assessed_node_ids(self._user_id)
        order = {"verified_weak": 0, "learning": 1, "unassessed": 2, "mastered": 3}
        rows.sort(
            key=lambda r: (
                order.get(classify_node_mastery(r, assessed_node_ids=assessed_ids), 2),
                float(r.get("mastery_level") or 0.0),
            )
        )
        result = []
        for r in rows[:limit]:
            status_label = format_node_mastery_label(
                r, assessed_node_ids=assessed_ids, for_agent=True
            )
            due = f"（下次复习：{r['due_date']}）" if r.get("due_date") else ""
            result.append(
                f"- [{r['id']}] **{r['title']}**：{(r.get('description') or '')[:80]}  "
                f"状态：{status_label}{due}"
            )
        return "\n".join(result)
