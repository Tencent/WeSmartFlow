"""因材施教学习者画像构建器（零 LLM 调用）。

从三个维度拼装给 Code2Video 编剧与审片的个性化上下文：
1. L2 统一用户画像（overview / explanation_style 技能 / 高置信度 facts）；
2. 个人知识大脑（nodes：区分已掌握的脚手架概念 vs 薄弱待突破概念）；
3. 公共 KG（kg_facade.retrieve：跨用户常见误区与教法类比线索，容错降级）。
"""

from __future__ import annotations

import logging
import re
from typing import Any

from repositories import (
    NodeRepository,
    ProfileFactRepository,
    ProfileOverviewRepository,
    ProfileSkillRepository,
)

from .access import STYLE_SPECS

logger = logging.getLogger(__name__)


def _keywords(text: str) -> set[str]:
    clean = re.sub(r"[^\w\u4e00-\u9fff]+", " ", (text or "").lower())
    tokens = {t for t in clean.split() if len(t) >= 2}
    # 对中文连续词也抽取 2-gram，提高与已有节点标题的匹配召回
    for chunk in re.findall(r"[\u4e00-\u9fff]{2,}", text or ""):
        tokens.add(chunk)
        for i in range(len(chunk) - 1):
            tokens.add(chunk[i : i + 2])
    return tokens


def _node_relevance(node, topic_tokens: set[str]) -> int:
    text = f"{node.title} {node.description} {' '.join(node.tags or [])}"
    node_tokens = _keywords(text)
    return len(topic_tokens & node_tokens)


def _brief_headline(text: str, limit: int = 46) -> str:
    """将长段画像概述提炼为前端标签可读的简短一行。"""
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if not clean:
        return ""
    first = re.split(r"[。！？；\n]", clean)[0].strip()
    candidate = first or clean
    if len(candidate) <= limit:
        return candidate
    return candidate[: limit - 1].rstrip("，、, ") + "…"


def build_learner_profile(
    user_id: str,
    topic: str,
    *,
    mode: str = "quick",
    style: str = "auto",
    use_profile: bool = True,
    custom_background: str = "",
) -> dict[str, Any]:
    """构建结构化的学习者个性化画像，既喂给编剧也展示给前端。"""
    clean_bg = (custom_background or "").strip()[:240]
    overview = (ProfileOverviewRepository().get(user_id) or {}) if use_profile else {}
    facts = (ProfileFactRepository().list_active(user_id) or []) if use_profile else []
    skills = (
        (ProfileSkillRepository().list_active(user_id) or []) if use_profile else []
    )
    nodes = (NodeRepository().get_all(user_id) or []) if use_profile else []

    # 1. 优先读取用户在「个人画像 → 关于我」中明确自填的背景/目标/偏好（最高权威，覆写旧 AI 推断）
    user_about_map: dict[str, str] = {}
    for fact in facts:
        if fact.get("source_ref") == "user_about":
            key = str(fact.get("key") or "")
            val = (fact.get("value") or "").strip()
            if key and val:
                user_about_map[key] = val

    self_bg = user_about_map.get("self_reported_background", "")
    self_goals = user_about_map.get("self_reported_goals", "")
    self_style = user_about_map.get("self_reported_learning_style", "")
    self_other = user_about_map.get("self_reported_other", "")

    # 若用户已在「关于我」自填了学习背景，直接以其为准，不再把陈旧的 overview.learning_level（如历史误判学段）注入
    raw_overview_level = (overview.get("learning_level") or "").strip()
    learning_level = self_bg or raw_overview_level
    knowledge_scope = (overview.get("knowledge_scope") or "").strip()
    dialogue_pref = self_style or (overview.get("dialogue_preference") or "").strip()
    weakness_summary = (overview.get("weakness_summary") or "").strip()
    strategy_summary = (overview.get("strategy_summary") or "").strip()

    explanation_skills = [
        (s.get("content") or "").strip()
        for s in skills
        if s.get("skill_name")
        in ("explanation_style", "learning_path", "interaction_style")
        and (s.get("content") or "").strip()
    ][:3]

    inferred_grade_keys = {
        "grade",
        "education",
        "education_level",
        "school_stage",
        "academic_level",
        "background",
        "degree",
        "identity",
        "occupation",
        "major",
    }
    background_facts: list[str] = []
    explicit_prefs: list[str] = []
    mistake_patterns: list[str] = []
    for fact in sorted(
        facts,
        key=lambda f: (
            1 if f.get("source_ref") == "user_about" else 0,
            float(f.get("importance") or 0),
            float(f.get("confidence") or 0),
        ),
        reverse=True,
    ):
        cat = fact.get("category") or ""
        key = str(fact.get("key") or "")
        src = str(fact.get("source_ref") or "")
        val = (fact.get("value") or "").strip()
        if not val:
            continue
        # 已有「关于我」自填背景时，过滤掉旧 AI 推断的学段/学历事实，避免新旧冲突
        if (
            self_bg
            and cat == "basic"
            and src != "user_about"
            and key in inferred_grade_keys
        ):
            continue
        if src == "user_about" and key in (
            "self_reported_background",
            "self_reported_learning_style",
        ):
            continue
        if cat in ("basic", "goal", "ability") and len(background_facts) < 5:
            background_facts.append(val)
        elif cat in ("preference", "interaction", "habit") and len(explicit_prefs) < 8:
            explicit_prefs.append(val)
        elif cat == "mistake_pattern" and len(mistake_patterns) < 5:
            mistake_patterns.append(val)

    def _norm_clause(text: str) -> str:
        return re.sub(r"[\s，,。；;：:（）()、\-—/“”\"'‘’《》]+", "", text).lower()

    def _bigrams(norm: str) -> set[str]:
        if len(norm) < 2:
            return {norm} if norm else set()
        return {norm[i : i + 2] for i in range(len(norm) - 1)}

    def _is_near_dup(norm: str, seen_list: list[tuple[str, set[str]]]) -> bool:
        bg = _bigrams(norm)
        for s_norm, s_bg in seen_list:
            if norm == s_norm or norm in s_norm or s_norm in norm:
                return True
            if bg and s_bg:
                overlap = len(bg & s_bg) / min(len(bg), len(s_bg))
                if overlap >= 0.45:
                    return True
        return False

    def _dedupe_clauses(items: list[str], existing: str = "") -> list[str]:
        seen: list[tuple[str, set[str]]] = []
        for part in re.split(r"[；;]+", str(existing or "")):
            n = _norm_clause(part)
            if n:
                seen.append((n, _bigrams(n)))
        out: list[str] = []
        for raw_item in items:
            # 拆开可能内部已拼接的分号段，避免局部重复或同义改写重复
            for part in re.split(r"[；;]+", str(raw_item or "")):
                cleaned = re.sub(r"^个人偏好[:：]\s*", "", part.strip()).strip()
                norm = _norm_clause(cleaned)
                if not norm or _is_near_dup(norm, seen):
                    continue
                seen.append((norm, _bigrams(norm)))
                out.append(cleaned)
        return out

    background_facts = _dedupe_clauses(background_facts)[:5]
    mistake_patterns = _dedupe_clauses(mistake_patterns)[:5]

    # 2. 个人知识大脑：按「掌握度 × 证据状态」拆成三档（已掌握 / 实测薄弱 / 曾接触未测验）
    from services.mastery_state import (
        classify_node_mastery,
        fetch_assessed_node_ids,
        looks_like_stale_unassessed_warning,
    )

    assessed_ids = fetch_assessed_node_ids(user_id) if use_profile else set()
    topic_tokens = _keywords(topic)
    scored_nodes = [
        (_node_relevance(n, topic_tokens), float(n.mastery_level or 0.0), n)
        for n in nodes
    ]
    # 优先相关度高；同相关度下高掌握度靠前
    scored_nodes.sort(key=lambda item: (item[0], item[1]), reverse=True)

    mastered: list[dict[str, Any]] = []
    weak: list[dict[str, Any]] = []
    explored: list[dict[str, Any]] = []
    total_assessed = 0
    total_verified_weak = 0
    for rel, mastery, node in scored_nodes:
        state = classify_node_mastery(node, assessed_node_ids=assessed_ids)
        if state != "unassessed":
            total_assessed += 1
        if state == "verified_weak":
            total_verified_weak += 1
        if state == "mastered" and len(mastered) < 6 and (rel > 0 or len(mastered) < 2):
            mastered.append(
                {
                    "title": node.title,
                    "mastery": round(mastery, 2),
                    "status": "mastered",
                    "related": rel > 0,
                }
            )
        elif state == "verified_weak" and len(weak) < 6 and rel > 0:
            weak.append(
                {
                    "title": node.title,
                    "mastery": round(mastery, 2),
                    "status": "verified_weak",
                    "related": True,
                }
            )
        elif state == "unassessed" and len(explored) < 6 and rel > 0:
            explored.append(
                {
                    "title": node.title,
                    "mastery": None,
                    "status": "unassessed",
                    "related": True,
                }
            )

    # 压制旧版 overview 把「大量未测验节点」误判成「全薄弱 / 导数为0」的陈旧文案
    src_k = (overview.get("source_snapshot") or {}).get("knowledge") or {}
    if total_verified_weak == 0 and looks_like_stale_unassessed_warning(
        knowledge_scope
    ):
        top_tags = src_k.get("top_tags") or []
        knowledge_scope = "近期探索领域：" + "、".join(top_tags[:6]) if top_tags else ""
    if total_verified_weak == 0 and looks_like_stale_unassessed_warning(
        weakness_summary
    ):
        weakness_summary = ""

    # 3. 公共 KG 误区与类比线索（轻量容错，绝不阻塞主流程）
    kg_pitfalls: list[str] = []
    kg_analogies: list[str] = []
    try:
        from kg import RetrieveRequest
        from services import kg_facade

        resp = kg_facade.retrieve(RetrieveRequest(query=topic, top_k=3))
        for facet in getattr(resp, "facets", None) or []:
            layer = getattr(facet, "layer", "")
            kind = getattr(facet, "kind", "")
            content = (getattr(facet, "content", "") or "").strip()
            if not content:
                continue
            if layer == "feedback" or kind in (
                "pitfall",
                "confusion",
                "prerequisite_gap",
            ):
                if len(kg_pitfalls) < 3:
                    kg_pitfalls.append(content[:180])
            elif kind in ("analogy", "intuition", "visualization"):
                if len(kg_analogies) < 2:
                    kg_analogies.append(content[:180])
    except Exception:  # pylint: disable=broad-except
        logger.debug("视频学习构建画像时跳过公共 KG 检索", exc_info=True)

    # 4. 合并风格偏好与自然语言 audience_prior
    style_meta = STYLE_SPECS.get(style) or STYLE_SPECS["auto"]
    prior_parts: list[str] = []
    if clean_bg:
        prior_parts.append(f"学习者本次自述背景（最高优先级）：{clean_bg}")
    if self_bg:
        prior_parts.append(f"学习者自填背景（最高可信，以此为准）：{self_bg}")
    elif learning_level:
        prior_parts.append(f"历史学习水平：{learning_level}")
    if self_goals:
        prior_parts.append(f"学习者自填目标：{self_goals}")
    if self_other:
        prior_parts.append(f"学习者补充说明：{self_other}")
    if knowledge_scope:
        prior_parts.append(f"知识背景：{knowledge_scope}")
    if background_facts:
        prior_parts.append("背景事实：" + "；".join(background_facts[:3]))
    if mastered:
        prior_parts.append(
            "已验证掌握概念（可直接引用，避免重复从零铺垫）："
            + "、".join(m["title"] for m in mastered)
        )
    if weak:
        prior_parts.append(
            "与本主题相关的实测薄弱概念（有测验/复习低分记录，涉及时请放慢并可视化拆解）："
            + "、".join(w["title"] for w in weak)
        )
    if explored:
        prior_parts.append(
            "与本主题相关的历史接触概念（仅浏览/聊过、尚未在平台测验，熟练度未知；"
            "严禁把未测验当零基础，请严格按学习者背景定深度）："
            + "、".join(e["title"] for e in explored)
        )
    if mistake_patterns:
        prior_parts.append("历史易错模式：" + "；".join(mistake_patterns[:2]))
    if not prior_parts:
        prior_parts.append(
            "具备高中至大学通识基础的新学习者，尚未积累该主题的个人知识节点，需从直观问题切入再展开核心机制。"
        )

    style_guidance = (
        f"{style_meta['label']}（{style_meta['hint']}）"
        if style != "auto"
        else (dialogue_pref or strategy_summary or "兼顾直观类比与关键公式，节奏清晰")
    )
    unique_prefs = _dedupe_clauses(explicit_prefs, existing=style_guidance)[:3]
    if unique_prefs:
        style_guidance += "；个人偏好：" + "；".join(unique_prefs)

    # 给前端展示的精炼个性化说明条（每条短小可读，完整段落放到详情面板）
    summary_lines: list[str] = []
    if clean_bg:
        summary_lines.append("本次背景：" + _brief_headline(clean_bg, 40))
    elif self_bg:
        summary_lines.append("学习背景：" + _brief_headline(self_bg, 42))
    elif use_profile and (learning_level or background_facts):
        summary_lines.append(
            "水平适配："
            + _brief_headline(learning_level or "；".join(background_facts[:2]), 42)
        )
    elif not use_profile:
        summary_lines.append("画像模式：未启用历史画像（按通用起点讲解）")

    related_mastered = [m for m in mastered if m.get("related")]
    if related_mastered:
        summary_lines.append(
            "跳过已掌握：" + "、".join(m["title"] for m in related_mastered[:3])
        )
    if weak:
        summary_lines.append("实测薄弱：" + "、".join(w["title"] for w in weak[:4]))
    if explored:
        summary_lines.append(
            "曾接触（未测验）：" + "、".join(e["title"] for e in explored[:4])
        )
    summary_lines.append("讲解风格：" + style_meta["label"])
    if kg_pitfalls:
        summary_lines.append(f"公共图谱易错点 {len(kg_pitfalls)} 条")

    return {
        "mode": mode,
        "style": style,
        "use_profile": use_profile,
        "custom_background": clean_bg,
        "audience_prior": "。".join(prior_parts),
        "learning_level": learning_level,
        "knowledge_scope": knowledge_scope,
        "preferred_style": style_guidance,
        "explanation_skills": explanation_skills,
        "weakness_summary": weakness_summary,
        "mastered_concepts": mastered,
        "weak_concepts": weak,
        "explored_concepts": explored,
        "assessed_node_count": total_assessed,
        "mistake_patterns": mistake_patterns,
        "kg_pitfalls": kg_pitfalls,
        "kg_analogies": kg_analogies,
        "summary_lines": summary_lines,
    }
