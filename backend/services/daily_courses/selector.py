"""每日选题：热榜条目 → 过滤 → 合并同一事件 → 热度打分 → LLM 评估 → 类别配额。

设计要点：
- 硬过滤优先：时政 / 司法案件 / 伤亡事故 / 娱乐八卦等在本地规则阶段就丢弃，
  不依赖 LLM 的主观判断；LLM 评估再做第二道把关。
- 热度只看信号：多平台同时上榜、排名靠前、在榜时间长；第三方转载榜权重较低。
- 选的是"热点背后的知识点"，课程标题中性、可长期学习，不复述新闻本身。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable, Optional

from .hotboard import HotItem
from .repo import (
    AI_MATH_CATEGORY,
    LLM_EVOLUTION_CATEGORY,
    MATH_PROBLEM_CATEGORY,
    QUANT_GREENBOOK_CATEGORY,
)

logger = logging.getLogger(__name__)

CATEGORIES: dict[str, str] = {
    "tech": "科技",
    "science": "科学",
    "finance": "财经",
    "health": "健康",
    "culture": "文化历史",
    "life": "生活技能",
    "career": "职业教育",
    MATH_PROBLEM_CATEGORY: "每日一题",
    AI_MATH_CATEGORY: "AI 里的数学",
    LLM_EVOLUTION_CATEGORY: "LLM 技术演进",
    QUANT_GREENBOOK_CATEGORY: "量化绿皮书",
}
# 每日 8 门的类别配额：多样性靠配额保证，而不是靠模型自觉
QUOTAS: dict[str, int] = {
    "tech": 2,
    "science": 1,
    "finance": 1,
    "health": 1,
    "culture": 1,
    "life": 1,
    "career": 1,
}
HOT_CATEGORIES: tuple[str, ...] = tuple(QUOTAS.keys())
SERIES_CATEGORIES: tuple[str, ...] = (
    AI_MATH_CATEGORY,
    MATH_PROBLEM_CATEGORY,
    LLM_EVOLUTION_CATEGORY,
    QUANT_GREENBOOK_CATEGORY,
)
MIN_VALUE = 6
# 选题是结构化分类任务，不需要长推理：DeepSeek V4 等推理模型会先输出推理过程，
# 推理 token 可能把 max_tokens 吃光导致正文为空；不支持该参数的模型会自动剔除。
LLM_CONFIG = {"temperature": 0.2, "max_tokens": 8000, "reasoning_effort": "none"}

_BLOCK_PATTERNS = [
    # 时政 / 外交 / 军事
    r"主席|总理|总书记|书记|省长|市长|县长|局长|厅长|部长|官员|干部|政府|政协|人大代表|"
    r"党委|党员|党组|共产党|国民党|民进党|纪委|监委|巡视组|反腐|落马|被查|双开|外交部|"
    r"大使|领导人|元首|总统|首相|议会|议员|选举|大选|制裁|台湾|台独|香港|澳门|新疆|西藏|"
    r"军演|军队|解放军|战争|冲突|导弹|空袭|袭击|恐袭|武装|示威|抗议|游行|"
    r"两国|双边|访华|出访|会谈|会晤|国务卿|致贺信|贺电|中[美日韩朝俄印欧澳菲越]|"
    r"[美日韩朝俄印乌以]方|朝鲜|乌克兰|以色列|巴勒斯坦|伊朗|白宫",
    # 司法 / 犯罪
    r"逮捕|被捕|拘留|行拘|刑拘|判刑|判决|宣判|死刑|起诉|立案|受贿|贪污|诈骗|杀害|命案|"
    r"凶手|嫌疑人|警方通报|通报|性侵|猥亵|家暴|虐待|霸凌|涉嫌",
    # 伤亡 / 灾难
    r"去世|逝世|离世|身亡|死亡|遇难|丧生|坠亡|溺亡|自杀|事故|伤亡|罹难|遗体",
    # 娱乐八卦
    r"恋情|出轨|离婚|塌房|绯闻|官宣|撞脸|分手|热恋|结婚|怀孕|整容|吃瓜|爆料|粉丝|明星|"
    r"网红|演唱会|综艺|饭圈",
]
_BLOCK_RE = re.compile("|".join(f"(?:{p})" for p in _BLOCK_PATTERNS))
_NORM_RE = re.compile(r"[\s\W_]+", re.UNICODE)


# ── 文本工具 ─────────────────────────────────────────────────────


def normalize(text: str) -> str:
    return _NORM_RE.sub("", text or "").lower()


def bigrams(text: str) -> set[str]:
    s = normalize(text)
    if len(s) < 2:
        return {s} if s else set()
    return {s[i : i + 2] for i in range(len(s) - 1)}


def similarity(a: str, b: str) -> float:
    """字符二元组 Jaccard 相似度，0~1。"""
    x, y = bigrams(a), bigrams(b)
    if not x or not y:
        return 0.0
    return len(x & y) / len(x | y)


def is_blocked(title: str) -> bool:
    return bool(_BLOCK_RE.search(title or ""))


# ── 过滤与合并 ───────────────────────────────────────────────────


def prefilter(items: Iterable[HotItem], guard=None) -> list[HotItem]:
    """本地硬过滤：敏感类别关键词 + 内容审核的敏感词 / 规则层（不调用 LLM）。"""
    kept = []
    check = None
    if guard is not None and getattr(guard, "enabled", False):
        check = guard.check_input_sync
    for item in items:
        if len(normalize(item.title)) < 4 or is_blocked(item.title):
            continue
        if check is not None and not check(item.title).is_safe:
            continue
        kept.append(item)
    return kept


def rank_score(item: HotItem) -> float:
    if not item.ranked or item.rank <= 0:
        return 0.4
    return 1.0 / (1.0 + (item.rank - 1) / 10.0)


def _hours_on_board(item: HotItem) -> float:
    try:
        start = datetime.fromisoformat(item.first_seen.replace("Z", "+00:00"))
        end = datetime.fromisoformat(item.last_seen.replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    return max(0.0, (end - start).total_seconds() / 3600)


@dataclass
class Cluster:
    items: list[HotItem] = field(default_factory=list)
    _grams: set[str] = field(default_factory=set)

    @property
    def title(self) -> str:
        return max(self.items, key=lambda i: i.weight * rank_score(i)).title

    @property
    def sources(self) -> set[str]:
        return {i.source for i in self.items}

    @property
    def categories(self) -> set[str]:
        return {i.category for i in self.items}

    @property
    def description(self) -> str:
        return next((i.description for i in self.items if i.description), "")

    @property
    def score(self) -> float:
        best: dict[str, float] = {}
        for item in self.items:
            value = item.weight * rank_score(item)
            best[item.source] = max(best.get(item.source, 0.0), value)
        base = sum(best.values())
        cross = 1.0 + 0.35 * (len(best) - 1)
        hours = max((_hours_on_board(i) for i in self.items), default=0.0)
        return base * cross * (1.0 + min(hours, 24.0) / 48.0)


def cluster_items(items: Iterable[HotItem], threshold: float = 0.5) -> list[Cluster]:
    """贪心合并同一事件：标题二元组相似或互相包含即视为同一话题。"""
    ordered = sorted(items, key=lambda i: i.weight * rank_score(i), reverse=True)
    clusters: list[Cluster] = []
    for item in ordered:
        grams = bigrams(item.title)
        norm = normalize(item.title)
        target = None
        for c in clusters:
            inter = len(grams & c._grams)
            if not inter:
                continue
            if inter / len(grams | c._grams) >= threshold:
                target = c
                break
            rep = normalize(c.items[0].title)
            if len(norm) >= 6 and len(rep) >= 6 and (norm in rep or rep in norm):
                target = c
                break
        if target is None:
            clusters.append(Cluster(items=[item], _grams=set(grams)))
        else:
            target.items.append(item)
    return clusters


def shortlist(
    clusters: list[Cluster], top: int = 100, per_category: int = 8
) -> list[Cluster]:
    """按热度取前 ``top``，再给科学 / 文化等知识型来源各保底 ``per_category`` 个名额。"""
    ranked = sorted(clusters, key=lambda c: c.score, reverse=True)
    chosen = ranked[:top]
    seen = {id(c) for c in chosen}
    by_cat: dict[str, int] = {}
    for c in ranked[top:]:
        cat = next(iter(sorted(c.categories)), "")
        if by_cat.get(cat, 0) >= per_category:
            continue
        by_cat[cat] = by_cat.get(cat, 0) + 1
        if id(c) not in seen:
            chosen.append(c)
            seen.add(id(c))
    return chosen


# ── LLM 评估 ─────────────────────────────────────────────────────

EVAL_PROMPT = """你是一家面向大众的在线学习平台的课程策划编辑。下面是今天各平台的热门话题。
请判断每个话题能否转化为一门"有长期学习价值"的知识课程，并给出课程方向。

## 必须淘汰（keep=false）
- 时政、政府与官员、外交、军事、国际冲突、领土与地缘政治、民族宗教
- 司法案件、犯罪、事故灾难与伤亡、社会负面事件、争议性社会议题
- 明星八卦、娱乐圈动态、综艺影视剧情讨论、体育比分与赛果
- 广告营销、单一商品促销、个股涨跌与投资推荐、彩票
- 只是新闻本身、背后没有可学习的知识点的话题

## 可以保留
从热点提炼背后可长期学习的知识点，例如：
- "某大模型服务宕机" → "大模型服务为什么会'崩'：算力、限流与高可用"
- "全球股市大跌" → "股市暴跌是怎么发生的：恐慌、杠杆与熔断机制"
- "风电装机规模世界第一" → "风力发电的原理与挑战"

## 要求
- category 只能取：tech(科技) science(科学) finance(财经常识) health(健康) culture(文化历史) life(生活技能) career(职业教育)；淘汰时填 none
- course_title：中文，12~26 字，中性客观，不出现具体人名与品牌（历史人物除外），不复述新闻
- knowledge_point：一句话说明核心知识点
- value：0~10，综合"学完能解释一个原理或掌握一个方法""知识不随新闻过期""有可靠资料支撑"打分
- 只输出 JSON 数组，不要任何解释，格式：
[{"i": 序号, "keep": true, "category": "tech", "course_title": "...", "knowledge_point": "...", "value": 8, "reason": "不超过30字"}]

## 今日话题
{topics}
"""


@dataclass
class Evaluated:
    cluster: Cluster
    category: str
    course_title: str
    knowledge_point: str
    value: float
    reason: str
    final_score: float = 0.0


def _parse_json_array(text: str) -> list:
    text = (text or "").strip()
    match = re.search(r"\[.*\]", text, re.S)
    raw = match.group(0) if match else text
    try:
        data = json.loads(raw)
    except ValueError:
        try:
            import json_repair

            data = json_repair.loads(raw)
        except Exception:  # pylint: disable=broad-except
            return []
    return data if isinstance(data, list) else []


def format_topics(batch: list[Cluster]) -> str:
    lines = []
    for idx, c in enumerate(batch):
        desc = c.description.replace("\n", " ")[:80]
        line = f"{idx}. {c.title}（{len(c.sources)} 个平台）"
        if desc:
            line += f" —— {desc}"
        lines.append(line)
    return "\n".join(lines)


class EvaluationUnavailable(RuntimeError):
    """所有评估批次都没拿到模型结果：是模型服务问题，不是“没有合适话题”。"""


# 单批评估失败后的等待秒数（网关抖动时立即重试等于没重试）
EVAL_RETRY_DELAYS = (30, 90)


async def evaluate(
    clusters: list[Cluster], llm, batch_size: int = 35, on_progress=None
) -> list[Evaluated]:
    results: list[Evaluated] = []
    total = (len(clusters) + batch_size - 1) // batch_size
    failed, last_error = 0, ""
    for start in range(0, len(clusters), batch_size):
        if on_progress is not None:
            on_progress(start // batch_size + 1, total)
        batch = clusters[start : start + batch_size]
        prompt = EVAL_PROMPT.replace("{topics}", format_topics(batch))
        for attempt in range(len(EVAL_RETRY_DELAYS) + 1):
            response = await llm.async_think(
                [{"role": "user", "content": prompt}],
                config=LLM_CONFIG,
            )
            if not response.is_error:
                break
            last_error = str(response.content)[:200]
            logger.warning("每日选题评估失败（第 %d 次）: %s", attempt + 1, last_error)
            if attempt < len(EVAL_RETRY_DELAYS):
                await asyncio.sleep(EVAL_RETRY_DELAYS[attempt])
        if response.is_error:
            failed += 1
            continue
        rows = _parse_json_array(response.content)
        if not rows:
            logger.warning(
                "每日选题评估无有效结果 finish_reason=%s 内容长度=%d",
                getattr(response, "finish_reason", ""),
                len(response.content or ""),
            )
        for row in rows:
            if not isinstance(row, dict):
                continue
            try:
                idx = int(row.get("i"))
                value = float(row.get("value") or 0)
            except (TypeError, ValueError):
                continue
            if not 0 <= idx < len(batch) or not row.get("keep"):
                continue
            category = str(row.get("category") or "")
            title = str(row.get("course_title") or "").strip()
            if category not in QUOTAS or not title:
                continue
            results.append(
                Evaluated(
                    cluster=batch[idx],
                    category=category,
                    course_title=title[:40],
                    knowledge_point=str(row.get("knowledge_point") or "").strip()[:200],
                    value=value,
                    reason=str(row.get("reason") or "").strip()[:100],
                )
            )
    if total and failed == total:
        raise EvaluationUnavailable(
            f"模型服务不可用，{total} 批话题评估全部失败：{last_error}"
        )
    return results


# ── 类别配额挑选 ─────────────────────────────────────────────────


def pick_candidates(
    evaluated: list[Evaluated],
    *,
    target: int = 12,
    recent_titles: Optional[list[str]] = None,
    guard=None,
) -> list[Evaluated]:
    """按价值与热度综合排序，先满足类别配额，再按分数补足到 ``target``。"""
    recent_titles = recent_titles or []
    pool = [
        e for e in evaluated if e.value >= MIN_VALUE and not is_blocked(e.course_title)
    ]
    if guard is not None and getattr(guard, "enabled", False):
        pool = [e for e in pool if guard.check_input_sync(e.course_title).is_safe]
    if not pool:
        return []
    top_heat = max(e.cluster.score for e in pool) or 1.0
    for e in pool:
        e.final_score = round(
            0.65 * e.value / 10 + 0.35 * e.cluster.score / top_heat, 4
        )
    pool.sort(key=lambda e: e.final_score, reverse=True)

    unique: list[Evaluated] = []
    for e in pool:
        if any(similarity(e.course_title, t) >= 0.6 for t in recent_titles):
            continue
        if any(
            similarity(e.course_title, u.course_title) >= 0.55
            or (
                e.knowledge_point
                and similarity(e.knowledge_point, u.knowledge_point) >= 0.6
            )
            for u in unique
        ):
            continue
        unique.append(e)

    caps = {cat: n + 1 for cat, n in QUOTAS.items()}
    picked: list[Evaluated] = []
    counts: dict[str, int] = {}
    for cat, quota in QUOTAS.items():
        for e in [u for u in unique if u.category == cat][:quota]:
            picked.append(e)
            counts[cat] = counts.get(cat, 0) + 1
    for e in unique:
        if len(picked) >= target:
            break
        if e in picked or counts.get(e.category, 0) >= caps.get(e.category, 2):
            continue
        picked.append(e)
        counts[e.category] = counts.get(e.category, 0) + 1
    picked.sort(key=lambda e: e.final_score, reverse=True)
    return picked[:target]
