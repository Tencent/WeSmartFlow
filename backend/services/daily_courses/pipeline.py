"""每日课程编排：选题 → 候选（卡片计划 + 封面）→ 逐张生成知识卡片 → 输出审核 → 发布。

每门每日课程由一组 HTML 知识卡片组成（复用 ``GenerateHtmlCardTool``）。
默认全自动：每天北京时间 0 点后自动扫描热榜选题，并按评分依次为前若干个候选
逐个、逐张生成卡片；管理员审核后发布，发布后所有用户可见。

所有模型调用都以系统保留用户 ``__system__`` 身份进行：记账可观测成本，但不扣任何
用户的积分。进程重启后中断的生成会被标记为失败，自动模式下会自动续传（已生成的
卡片保留，只补齐缺失的）。

配置（前四项可在后台控制台修改，后台保存的值优先于环境变量）：
    DAILY_COURSES_AUTO_RUN         是否每天自动选题并生成（默认 true）
    DAILY_COURSES_RUN_HOUR         北京时间几点之后自动开始（默认 0，即零点）
    DAILY_COURSES_CANDIDATES       每天产出的候选数量（默认 12）
    DAILY_COURSES_AUTO_GENERATE    常规课程自动生成数（默认 8，另加 1 门 AI 数学，0 表示不自动生成）
    DAILY_COURSES_GEN_CONCURRENCY  同时生成的课程数（默认 1，即一个主题一个主题依次生成）
    DAILY_COURSES_CARD_TIMEOUT     单张卡片生成超时秒数（默认 600）
    DAILY_COURSES_CARD_CONCURRENCY 一门课程内同时生成的卡片数（默认 6，即整门课并发生成）
    DAILY_COURSES_RETRY_MAX        当天选题失败后最多自动重试次数（默认 3，0 表示不重试）
    DAILY_COURSES_RETRY_MINUTES    自动重试间隔分钟（默认 30，最少 5）
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

from config import CARDS_DIR

from . import ai_math, llm_evolution, math_problem, quant_greenbook, repo
from .cover import generate_cover, remove_cover
from .hotboard import fetch_hot_items
from .selector import (
    CATEGORIES,
    Evaluated,
    cluster_items,
    evaluate,
    pick_candidates,
    prefilter,
    shortlist,
)

logger = logging.getLogger(__name__)

SYSTEM_USER_ID = "__system__"

AUDIENCE_PROFILE = (
    "面向大众的通识学习者：具备高中左右的知识基础，对热点背后的原理感兴趣。"
    "讲解要通俗、准确、有例子，保持中性客观，不评价具体人物与机构。"
)

OUTLINE_PROMPT = """你是在线学习平台的课程设计师。请把下面这个知识点设计成一组「知识卡片」课程，
面向大众，每张卡片聚焦一个子知识点，按学习顺序排列，读完整组卡片能系统理解这个知识点。

课程方向：{title}
核心知识点：{knowledge_point}
热点背景（只作引子，不要复述新闻，不要出现具体人名与品牌）：{context}

要求：
- title：最终课程标题，中文 12~26 字，中性客观、有吸引力
- summary：课程简介，60~120 字，说明学完能收获什么
- cards：4~6 张，每张 {"title": "卡片标题", "goal": "一句话学习目标",
  "points": "这张卡片要讲的内容要点，100~250 字：核心概念、关键原理、具体例子、对比或步骤"}
  第一张从热点引出问题，最后一张做总结或给出实用建议
- est_minutes：预计学习时长，10~40 之间的整数（分钟）
- cover_scene：封面画面描述，英文，不超过 50 个词，具体描绘一个能体现课程主题的视觉场景；
  画面中不要文字、真人面孔、品牌标识、国旗、地图
只输出一个 JSON 对象，不要任何解释。"""

CARD_CONTENT_TEMPLATE = """所属课程：《{course}》（第 {index}/{total} 张）
本卡学习目标：{goal}
内容要点：{points}

受众：{audience}
要求：
- 只讲本卡的子知识点，内容完整、准确，配合例子、对比或步骤帮助理解
- 中性客观；不出现具体在世人物与商业品牌，不评价政府、机构与时事
- 插图：主动为本卡讲的机制、结构、过程、部件或场景配一张解释图，图上用简短中文标签标出关键部分；函数图像、几何、带数值的图表用程序作图；不要只烘托气氛、换到别的卡片也成立的氛围图；图中不要真人面孔、品牌标识、国旗与地图"""


class DailyCourseError(ValueError):
    """管理员操作不合法（状态不对、参数错误等），路由层转为 4xx。"""


_TASKS: set[asyncio.Task] = set()
_GEN_SEM: Optional[asyncio.Semaphore] = None

# 单张卡片自动尝试次数（卡片工具内部已有一次修正，这里再整体重来）
CARD_ATTEMPTS = 3
# 每次重试前的等待秒数（网络或模型网关抖动时，立即重试等于没重试）
CARD_RETRY_DELAYS = (10, 45)
# 整门课因连接问题失败后，后续课程暂停多久再继续（秒）
CONNECT_PAUSE_SECONDS = 120
# 补封面时每门课的尝试次数与间隔
COVER_ATTEMPTS = 3
COVER_RETRY_DELAYS = (15, 60)

# 连接类错误：网关抖动、断网、限流、网关超时。命中后需要等待而不是立刻重试
_CONNECT_MARKERS = (
    "connection error",
    "apiconnectionerror",
    "connecttimeout",
    "connect timeout",
    "connection reset",
    "connection aborted",
    "temporary failure in name resolution",
    "max retries exceeded",
    "timed out",
    "timeout",
    "错误于 step",
    "429",
    "502",
    "503",
    "504",
    "service unavailable",
    "bad gateway",
    "超时",
    "连接",
)


def is_connect_error(error: str) -> bool:
    text = (error or "").lower()
    return any(marker in text for marker in _CONNECT_MARKERS)


# 连接异常后的全局冷却截止时间（time.monotonic）
_PAUSED_UNTIL = 0.0


def _spawn(coro, name: str) -> asyncio.Task:
    """在当前事件循环里起后台任务；必须从协程（async 路由 / 任务）里调用。"""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError as exc:
        coro.close()
        raise DailyCourseError("后台任务只能在事件循环中启动（内部错误）") from exc
    task = loop.create_task(coro, name=name)
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)
    return task


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _gen_semaphore() -> asyncio.Semaphore:
    global _GEN_SEM
    if _GEN_SEM is None:
        _GEN_SEM = asyncio.Semaphore(
            max(1, _int_env("DAILY_COURSES_GEN_CONCURRENCY", 1))
        )
    return _GEN_SEM


def _system_llm(timeout: int = 240):
    from services.llm_factory import get_llm

    return get_llm(SYSTEM_USER_ID, scene="daily_course", timeout=timeout)


def _guard():
    from services.content_guard import get_content_guard

    return get_content_guard()


def _parse_json_object(text: str) -> dict:
    text = (text or "").strip()
    match = re.search(r"\{.*\}", text, re.S)
    raw = match.group(0) if match else text
    try:
        data = json.loads(raw)
    except ValueError:
        try:
            import json_repair

            data = json_repair.loads(raw)
        except Exception:  # pylint: disable=broad-except
            return {}
    return data if isinstance(data, dict) else {}


# 后台可改的配置：key → (环境变量, 默认值, 最小值, 最大值)；布尔值的范围为 None
CONFIG_SPEC = {
    "auto_run": ("DAILY_COURSES_AUTO_RUN", True, None, None),
    "auto_publish": ("DAILY_COURSES_AUTO_PUBLISH", True, None, None),
    "hour": ("DAILY_COURSES_RUN_HOUR", 0, 0, 23),
    "candidates": ("DAILY_COURSES_CANDIDATES", 12, 1, 30),
    "auto_generate": ("DAILY_COURSES_AUTO_GENERATE", 8, 0, 30),
}


def _bool(value) -> bool:
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _config() -> dict:
    """生效配置：后台保存的值优先，其次环境变量，最后默认值。"""
    try:
        saved = repo.get_config()
    except Exception:  # pylint: disable=broad-except
        saved = {}
    out = {}
    for key, (env, default, low, high) in CONFIG_SPEC.items():
        raw = saved.get(key, os.getenv(env))
        if isinstance(default, bool):
            out[key] = default if raw is None else _bool(raw)
            continue
        try:
            value = int(raw) if raw is not None else default
        except ValueError:
            value = default
        out[key] = min(max(value, low), high)
    return out


def update_config(**values) -> dict:
    data = {}
    for key, value in values.items():
        if value is None or key not in CONFIG_SPEC:
            continue
        _, default, low, high = CONFIG_SPEC[key]
        if isinstance(default, bool):
            data[key] = "true" if value else "false"
            continue
        if not low <= int(value) <= high:
            raise DailyCourseError(f"{key} 需在 {low}~{high} 之间")
        data[key] = int(value)
    if data:
        repo.set_config(**data)
        _log(
            repo.beijing_today(),
            "配置已更新：" + "，".join(f"{k}={v}" for k, v in data.items()),
        )
    return schedule_info()


def auto_run_enabled() -> bool:
    return _config()["auto_run"]


def auto_publish_enabled() -> bool:
    return _config()["auto_publish"]


def _next_run(cfg: dict) -> str:
    now = datetime.now(repo.BEIJING)
    today = now.date()
    if repo.get_run(today.isoformat()) is None:
        if now.hour >= cfg["hour"]:
            return "下一次检查时（5 分钟内）"
        day = today
    else:
        day = today + timedelta(days=1)
    return f"{day.isoformat()} {cfg['hour']:02d}:00"


def schedule_info() -> dict:
    cfg = _config()
    cfg["concurrency"] = max(1, _int_env("DAILY_COURSES_GEN_CONCURRENCY", 1))
    cfg["card_concurrency"] = _card_concurrency()
    cfg["next_run"] = _next_run(cfg) if cfg["auto_run"] else ""
    return cfg


def _log(
    date: str, message: str, *, course_id: Optional[str] = None, level: str = "info"
) -> None:
    """写运行日志（后台控制台展示）；日志失败不影响主流程。"""
    getattr(logger, "warning" if level != "info" else "info")(
        "每日课程[%s] %s", date, message
    )
    try:
        repo.add_event(date, message, course_id=course_id, level=level)
    except Exception:  # pylint: disable=broad-except
        logger.debug("写入每日课程日志失败", exc_info=True)


log_event = _log


# ── 运行态（内存，单进程有效） ─────────────────────────────────────

_SELECT_TASKS: dict[str, asyncio.Task] = {}
_MATH_TASKS: dict[str, asyncio.Task] = {}
_MATH_RETRY_AFTER: dict[str, float] = {}
_AI_MATH_TASKS: dict[str, asyncio.Task] = {}
_AI_MATH_RETRY_AFTER: dict[str, float] = {}
_LLM_EVO_TASKS: dict[str, asyncio.Task] = {}
_LLM_EVO_RETRY_AFTER: dict[str, float] = {}
_GREENBOOK_TASKS: dict[str, asyncio.Task] = {}
_GREENBOOK_RETRY_AFTER: dict[str, float] = {}
_GEN_TASKS: dict[str, asyncio.Task] = {}
_STOPPED: set[str] = set()
_LIVE: dict[str, dict] = {}


def _card_concurrency() -> int:
    """单门课程内同时生成的卡片数（默认 6，即一门课的卡片一起生成）。"""
    return max(1, _int_env("DAILY_COURSES_CARD_CONCURRENCY", 6))


def live_state() -> dict:
    """正在生成的课程：course_id → {total, started_at, reviewing, active: [...]}。

    active 为正在生成的卡片列表 [{index, title, started_at}]，按序号排序。
    """
    out = {}
    for course_id, state in _LIVE.items():
        active = sorted(state.get("active", {}).values(), key=lambda a: a["index"])
        out[course_id] = {
            "total": state.get("total", 0),
            "started_at": state.get("started_at", ""),
            "reviewing": bool(state.get("reviewing")),
            "active": [dict(a) for a in active],
        }
    return out


# ── 选题失败自动重试 ───────────────────────────────────────────────

# 管理员主动停止的不自动重试
_NO_RETRY_PREFIXES = ("管理员已停止",)


def _retry_settings() -> tuple[int, int]:
    """(最多自动重试次数, 重试间隔分钟)。"""
    return (
        max(0, _int_env("DAILY_COURSES_RETRY_MAX", 3)),
        max(5, _int_env("DAILY_COURSES_RETRY_MINUTES", 30)),
    )


def _parse_utc(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def retry_info(date: str) -> Optional[dict]:
    """当天选题失败后的自动重试计划；不适用时返回 None。"""
    run = repo.get_run(date)
    if not run or run["status"] != "failed" or date != repo.beijing_today():
        return None
    if not _config()["auto_run"]:
        return None
    if str(run.get("message") or "").startswith(_NO_RETRY_PREFIXES):
        return None
    limit, minutes = _retry_settings()
    done = int(run.get("auto_retries") or 0)
    if done >= limit:
        return {"exhausted": True, "attempt": done, "max": limit}
    finished = (
        _parse_utc(run["finished_at"])
        if run.get("finished_at")
        else datetime.now(timezone.utc)
    )
    return {
        "exhausted": False,
        "attempt": done + 1,
        "max": limit,
        "next_at": (finished + timedelta(minutes=minutes)).isoformat(
            timespec="seconds"
        ),
    }


def _announce_retry(date: str) -> None:
    info = retry_info(date)
    if not info:
        return
    if info["exhausted"]:
        _log(
            date,
            f"已自动重试 {info['attempt']} 次仍失败，请排查后在控制台手动重新选题",
            level="error",
        )
        return
    at = _parse_utc(info["next_at"]).astimezone(repo.BEIJING).strftime("%H:%M")
    _log(
        date,
        f"将于 {at} 自动重试选题（第 {info['attempt']}/{info['max']} 次）",
        level="warning",
    )


# ── 选题 ─────────────────────────────────────────────────────────


def start_selection(
    date: Optional[str] = None,
    *,
    force: bool = False,
    trigger: str = "管理员",
    auto_retry: bool = False,
) -> str:
    """占用批次后在后台跑选题（完成后自动排队生成）；批次已在运行 / 已完成时抛错。"""
    date = date or repo.beijing_today()
    if auto_retry:
        force = True
    if not repo.claim_run(date, force=force, auto_retry=auto_retry):
        run = repo.get_run(date)
        if run and run["status"] == "running":
            raise DailyCourseError("该日期的选题正在进行中")
        raise DailyCourseError("该日期已完成选题，如需重跑请选择强制重跑")
    try:
        task = _spawn(_run_selection(date, force=force), f"daily-course-select-{date}")
    except DailyCourseError:
        repo.finish_run(date, "failed", "选题任务启动失败，可重新选题")
        raise
    _log(
        date,
        trigger
        if auto_retry
        else f"{trigger}{'强制重新选题' if force else '开始选题'}",
    )
    _SELECT_TASKS[date] = task
    task.add_done_callback(lambda _t: _SELECT_TASKS.pop(date, None))
    return date


async def run_daily_selection(
    date: Optional[str] = None, *, force: bool = False
) -> bool:
    """拿到批次才执行（同步等待选题结束），返回是否执行。"""
    date = date or repo.beijing_today()
    if not repo.claim_run(date, force=force):
        return False
    await _run_selection(date, force=force)
    return True


SELECTION_STAGES = ("fetch", "filter", "evaluate", "outline", "done")


def _stage(date: str, stats: dict, stage: str, message: str, *, log: bool = True):
    stats["stage"] = stage
    repo.update_run(date, message=message, stats=stats)
    if log:
        _log(date, message)


async def _run_selection(date: str, *, force: bool) -> None:
    stats: dict = {}
    try:
        _stage(date, stats, "fetch", "正在抓取热榜")
        items = await fetch_hot_items()
        stats["items"] = len(items)
        stats["sources"] = len({i.source for i in items})
        _stage(date, stats, "filter", f"抓到 {len(items)} 条热点，正在过滤与合并")
        guard = _guard()
        kept = prefilter(items, guard)
        stats["after_filter"] = len(kept)
        clusters = cluster_items(kept)
        stats["topics"] = len(clusters)
        short = shortlist(clusters)
        stats["evaluated"] = len(short)
        _log(
            date,
            f"过滤后 {len(kept)} 条，合并为 {len(clusters)} 个话题，"
            f"取前 {len(short)} 个交给 LLM 评估",
        )
        llm = _system_llm()

        def on_batch(batch_no: int, total: int):
            stats["eval_batch"] = [batch_no, total]
            _stage(date, stats, "evaluate", f"LLM 评估话题：第 {batch_no}/{total} 批")

        evaluated = await evaluate(short, llm, on_progress=on_batch)
        stats["kept_by_llm"] = len(evaluated)
        picks = pick_candidates(
            evaluated,
            target=_config()["candidates"],
            recent_titles=repo.recent_titles(date),
            guard=guard,
        )
        stats["picked"] = len(picks)
        _log(
            date,
            f"LLM 保留 {len(evaluated)} 个话题，按类别配额选出 {len(picks)} 个："
            + "、".join(p.course_title for p in picks)[:400],
        )
        if force:
            repo.delete_unreviewed(date)

        stats["outlined"] = [0, len(picks)]
        _stage(date, stats, "outline", f"正在设计卡片计划与封面：0/{len(picks)}")

        def on_outline(done: int):
            stats["outlined"] = [done, len(picks)]
            _stage(
                date,
                stats,
                "outline",
                f"正在设计卡片计划与封面：{done}/{len(picks)}",
                log=False,
            )

        created = await _create_candidates(date, picks, llm, guard, on_done=on_outline)
        stats["candidates"] = created
        stats["queued"] = queue_top_candidates(date)
        stats["stage"] = "done"
        if created:
            repo.finish_run(date, "succeeded", "", stats)
            _log(
                date,
                f"选题完成：产出 {created} 个候选，{stats['queued']} 门已排队生成",
            )
            if missing_covers(date):
                start_cover_backfill(date)
        else:
            repo.finish_run(date, "failed", "没有产生符合条件的候选课程", stats)
            _log(date, "选题结束：没有产生符合条件的候选课程", level="warning")
            _announce_retry(date)
    except asyncio.CancelledError:
        stopped = date in _STOPPED
        _STOPPED.discard(date)
        message = (
            "管理员已停止选题，可重新选题"
            if stopped
            else "服务重启导致选题中断，可重跑"
        )
        repo.finish_run(date, "failed", message, stats)
        _log(date, message, level="warning")
        raise
    except Exception as exc:  # pylint: disable=broad-except
        logger.exception("每日课程选题失败 date=%s", date)
        repo.finish_run(date, "failed", f"{type(exc).__name__}: {exc}", stats)
        _log(date, f"选题失败：{type(exc).__name__}: {exc}", level="error")
        _announce_retry(date)


def _safe_score(raw, default: float = 8.7) -> float:
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return default
    if val <= 0:
        return default
    return round(min(max(val, 6.0), 9.8), 2)


async def _ensure_course_cover(
    course_id: str, cover_scene: str, title: str, date: str
) -> None:
    """为精品专题等独立选题课程即时生成封面；失败仅记告警，不影响课程排队。"""
    try:
        filename = await generate_cover(course_id, cover_scene or "", title)
        repo.update_course(course_id, cover_file=filename)
    except Exception as exc:  # pylint: disable=broad-except
        _log(
            date,
            f"「{title}」封面生成失败（将由后台自动补齐或显示默认底图）：{exc}",
            course_id=course_id,
            level="warning",
        )


def math_problem_running(date: str) -> bool:
    return date in _MATH_TASKS


def start_math_problem(date: str) -> bool:
    if math_problem_running(date):
        return False
    course = repo.daily_math_problem(date)
    if course:
        if course["status"] == "candidate" and _config()["auto_generate"]:
            queue_generation(course["id"])
            _log(
                date,
                f"每日一题《{course['title']}》已自动排队生成",
                course_id=course["id"],
            )
            return True
        return False
    task = _spawn(_run_math_problem(date), f"daily-math-problem-{date}")
    _MATH_TASKS[date] = task
    task.add_done_callback(lambda _task: _MATH_TASKS.pop(date, None))
    _log(date, "开始搜索每日一题")
    return True


async def _run_math_problem(date: str) -> None:
    try:
        result = await math_problem.select(
            date, _system_llm(), repo.recent_math_titles(date), parse=_parse_json_object
        )
        if not result:
            _log(date, "每日一题暂未找到可核对题面的公开来源", level="warning")
            return
        outline = _clean_cards(result.get("cards"))
        if len(outline) != 3:
            raise DailyCourseError("每日一题需要三张解题卡片")
        title = str(result["title"]).strip()[:40]
        summary = str(result.get("summary") or "").strip()[:300]
        problem = result["problem"].strip()
        solution = result["solution"].strip()
        guard = _guard()
        if guard is not None and guard.enabled:
            verdict = await guard.check_input(
                f"{title}\n{summary}\n{problem}\n{solution}"
            )
            if not verdict.is_safe:
                raise DailyCourseError("每日一题未通过课程内容审核")
        cover_scene = str(result.get("cover_scene") or "").strip()[:400]
        course_id = repo.insert_course(
            date,
            keep_daily_math_problem=True,
            category=repo.MATH_PROBLEM_CATEGORY,
            title=title,
            summary=summary,
            knowledge_point=problem,
            reason=solution,
            score=_safe_score(result.get("score"), 8.7),
            est_minutes=6,
            outline=outline,
            sources=[result["source"]],
            cover_scene=cover_scene,
        )
        if course_id:
            await _ensure_course_cover(course_id, cover_scene, title, date)
            if _config()["auto_generate"]:
                queue_generation(course_id)
                _log(date, f"每日一题《{title}》已排队生成", course_id=course_id)
            else:
                _log(date, f"每日一题《{title}》已生成候选", course_id=course_id)
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("每日一题选题失败 date=%s", date)
        _log(date, "每日一题选题失败，可在后台重试", level="error")
    finally:
        _MATH_RETRY_AFTER[date] = asyncio.get_running_loop().time() + 1800


def _ai_math_course(date: str) -> dict | None:
    return next(
        (
            course
            for course in repo.list_courses(date)
            if course["category"] == repo.AI_MATH_CATEGORY
        ),
        None,
    )


def ai_math_running(date: str) -> bool:
    return date in _AI_MATH_TASKS


def start_ai_math(date: str) -> bool:
    if ai_math_running(date):
        return False
    course = _ai_math_course(date)
    if course:
        if course["status"] == "candidate" and _config()["auto_generate"]:
            queue_generation(course["id"])
            return True
        return False
    task = _spawn(_run_ai_math(date), f"daily-ai-math-{date}")
    _AI_MATH_TASKS[date] = task
    task.add_done_callback(lambda _task: _AI_MATH_TASKS.pop(date, None))
    _log(date, "开始从 arXiv 选题：AI 里的数学")
    return True


async def _run_ai_math(date: str) -> None:
    try:
        result = await ai_math.select(
            _system_llm(), repo.recent_ai_math(date), parse=_parse_json_object
        )
        outline = _clean_cards(result.get("cards")) if result else []
        if len(outline) < 4:
            _log(date, "AI 里的数学暂未找到能核对推导的论文", level="warning")
            return
        title = result["title"].strip()[:40]
        summary = str(result.get("summary") or "").strip()[:300]
        point = result["knowledge_point"].strip()
        guard = _guard()
        if guard is not None and guard.enabled:
            verdict = await guard.check_input(f"{title}\n{summary}\n{point}")
            if not verdict.is_safe:
                raise DailyCourseError("AI 数学课程未通过内容审核")
        cover_scene = str(result.get("cover_scene") or "").strip()[:400]
        course_id = repo.insert_course(
            date,
            keep_daily_ai_math=True,
            category=repo.AI_MATH_CATEGORY,
            title=title,
            summary=summary,
            knowledge_point=point,
            reason=f"根据 arXiv 正文设计，依据：{result['evidence']}",
            score=_safe_score(result.get("score"), 8.8),
            cover_scene=cover_scene,
            est_minutes=12,
            outline=outline,
            sources=[result["source"]],
        )
        if course_id:
            await _ensure_course_cover(course_id, cover_scene, title, date)
            if _config()["auto_generate"]:
                queue_generation(course_id)
            _log(date, f"AI 里的数学选题完成《{title}》", course_id=course_id)
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("AI 数学选题失败 date=%s", date)
        _log(date, "AI 数学选题失败，可在后台重试", level="warning")
    finally:
        _AI_MATH_RETRY_AFTER[date] = asyncio.get_running_loop().time() + 1800


def _category_course(date: str, category: str) -> dict | None:
    return next(
        (
            course
            for course in repo.list_courses(date)
            if course["category"] == category
        ),
        None,
    )


def llm_evolution_running(date: str) -> bool:
    return date in _LLM_EVO_TASKS


def start_llm_evolution(date: str) -> bool:
    if llm_evolution_running(date):
        return False
    course = _category_course(date, repo.LLM_EVOLUTION_CATEGORY)
    if course:
        if course["status"] == "candidate" and _config()["auto_generate"]:
            queue_generation(course["id"])
            return True
        return False
    task = _spawn(_run_llm_evolution(date), f"daily-llm-evolution-{date}")
    _LLM_EVO_TASKS[date] = task
    task.add_done_callback(lambda _task: _LLM_EVO_TASKS.pop(date, None))
    _log(date, "开始选题：LLM 技术演进（arXiv / 技术报告）")
    return True


async def _run_llm_evolution(date: str) -> None:
    try:
        result = await llm_evolution.select(
            _system_llm(),
            repo.recent_by_category(repo.LLM_EVOLUTION_CATEGORY, date),
            parse=_parse_json_object,
        )
        outline = _clean_cards(result.get("cards")) if result else []
        if len(outline) < 4:
            _log(date, "LLM 技术演进暂未找到可核对的技术报告", level="warning")
            return
        title = result["title"].strip()[:40]
        summary = str(result.get("summary") or "").strip()[:300]
        point = result["knowledge_point"].strip()
        era = str(result.get("era") or "").strip()
        cover_scene = str(result.get("cover_scene") or "").strip()[:400]
        guard = _guard()
        if guard is not None and guard.enabled:
            verdict = await guard.check_input(f"{title}\n{summary}\n{point}")
            if not verdict.is_safe:
                raise DailyCourseError("LLM 技术演进课程未通过内容审核")
        reason = f"{era + ' · ' if era else ''}根据技术报告正文设计，依据：{result['evidence']}"
        course_id = repo.insert_course(
            date,
            keep_daily_llm_evolution=True,
            category=repo.LLM_EVOLUTION_CATEGORY,
            title=title,
            summary=summary,
            knowledge_point=point,
            reason=reason,
            score=_safe_score(result.get("score"), 8.9),
            cover_scene=cover_scene,
            est_minutes=18,
            outline=outline,
            sources=[result["source"]],
        )
        if course_id:
            await _ensure_course_cover(course_id, cover_scene, title, date)
            if _config()["auto_generate"]:
                queue_generation(course_id)
            _log(date, f"LLM 技术演进选题完成《{title}》", course_id=course_id)
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("LLM 技术演进选题失败 date=%s", date)
        _log(date, "LLM 技术演进选题失败，可在后台重试", level="warning")
    finally:
        _LLM_EVO_RETRY_AFTER[date] = asyncio.get_running_loop().time() + 1800


def quant_greenbook_running(date: str) -> bool:
    return date in _GREENBOOK_TASKS


def start_quant_greenbook(date: str) -> bool:
    if quant_greenbook_running(date):
        return False
    course = _category_course(date, repo.QUANT_GREENBOOK_CATEGORY)
    if course:
        if course["status"] == "candidate" and _config()["auto_generate"]:
            queue_generation(course["id"])
            return True
        return False
    task = _spawn(_run_quant_greenbook(date), f"daily-quant-greenbook-{date}")
    _GREENBOOK_TASKS[date] = task
    task.add_done_callback(lambda _task: _GREENBOOK_TASKS.pop(date, None))
    _log(date, "开始选题：量化绿皮书动态题解")
    return True


async def _run_quant_greenbook(date: str) -> None:
    try:
        result = await quant_greenbook.select(
            _system_llm(),
            repo.recent_by_category(repo.QUANT_GREENBOOK_CATEGORY, date, limit=90),
            parse=_parse_json_object,
        )
        outline = _clean_cards(result.get("cards")) if result else []
        if len(outline) < 3:
            _log(date, "量化绿皮书暂未生成合格动态题解", level="warning")
            return
        title = result["title"].strip()[:40]
        summary = str(result.get("summary") or "").strip()[:300]
        point = result["knowledge_point"].strip()
        solution = str(result.get("solution") or "").strip()
        cover_scene = str(result.get("cover_scene") or "").strip()[:400]
        guard = _guard()
        if guard is not None and guard.enabled:
            verdict = await guard.check_input(f"{title}\n{summary}\n{point}")
            if not verdict.is_safe:
                raise DailyCourseError("量化绿皮书课程未通过内容审核")
        course_id = repo.insert_course(
            date,
            keep_daily_quant_greenbook=True,
            category=repo.QUANT_GREENBOOK_CATEGORY,
            title=title,
            summary=summary,
            knowledge_point=point,
            reason=solution,
            score=_safe_score(result.get("score"), 8.8),
            cover_scene=cover_scene,
            est_minutes=10,
            outline=outline,
            sources=[result["source"]],
        )
        if course_id:
            await _ensure_course_cover(course_id, cover_scene, title, date)
            if _config()["auto_generate"]:
                queue_generation(course_id)
            _log(date, f"量化绿皮书选题完成《{title}》", course_id=course_id)
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("量化绿皮书选题失败 date=%s", date)
        _log(date, "量化绿皮书选题失败，可在后台重试", level="warning")
    finally:
        _GREENBOOK_RETRY_AFTER[date] = asyncio.get_running_loop().time() + 1800


def _ordinary_course_count(date: str) -> int:
    return sum(
        course["category"] not in repo.SPECIAL_CATEGORIES
        for course in repo.list_courses(
            date, ["queued", "generating", "ready", "published", "offline"]
        )
    )


def queue_top_candidates(date: str, limit: Optional[int] = None) -> int:
    """按评分把当天候选排队生成，直到「已排队 / 已生成」的课程数达到 limit。

    limit 缺省按配置为普通课程排队，AI 数学由自己的选题任务排队。显式传 0 表示全部候选。
    """
    ordinary = limit is None
    if ordinary:
        limit = _config()["auto_generate"]
        if limit <= 0:
            return 0
    taken = (
        _ordinary_course_count(date)
        if ordinary
        else len(
            repo.list_courses(
                date, ["queued", "generating", "ready", "published", "offline"]
            )
        )
    )
    queued = 0
    for course in repo.list_courses(date, ["candidate"]):
        if ordinary and course["category"] in repo.SPECIAL_CATEGORIES:
            continue
        if limit > 0 and taken + queued >= limit:
            break
        try:
            queue_generation(course["id"])
            queued += 1
        except DailyCourseError:
            continue
    return queued


def retry_failed(date: str) -> int:
    """把当天所有失败的课程重新排队（只补齐缺失的卡片）。"""
    queued = 0
    for course in repo.list_courses(date, ["failed"]):
        try:
            queue_generation(course["id"])
            queued += 1
        except DailyCourseError:
            continue
    return queued


def auto_retry_courses(date: str) -> int:
    """定时补跑当天失败的课程：只补一张都没生成的，限制次数与间隔，避免死循环。"""
    limit = max(0, _int_env("DAILY_COURSES_COURSE_RETRY_MAX", 2))
    minutes = max(5, _int_env("DAILY_COURSES_COURSE_RETRY_MINUTES", 20))
    if limit <= 0:
        return 0
    now = datetime.now(timezone.utc)
    queued = 0
    for course in repo.list_courses(date, ["failed"]):
        if course.get("cards") or int(course.get("auto_retries") or 0) >= limit:
            continue
        updated = course.get("updated_at")
        if updated and now - _parse_utc(updated) < timedelta(minutes=minutes):
            continue
        attempts = repo.bump_course_retries(course["id"])
        try:
            queue_generation(course["id"])
        except DailyCourseError:
            continue
        queued += 1
        _log(
            date,
            f"《{course['title']}》没有生成出卡片，自动重新生成"
            f"（第 {attempts}/{limit} 次）",
            course_id=course["id"],
        )
    return queued


def stop_selection(date: str) -> bool:
    task = _SELECT_TASKS.get(date)
    if not task or task.done():
        run = repo.get_run(date)
        if run and run["status"] == "running":
            # 任务不在本进程（如重启后残留）：直接标记结束
            repo.finish_run(
                date, "failed", "管理员已停止选题，可重新选题", run["stats"]
            )
            _log(date, "管理员已停止选题", level="warning")
            return True
        return False
    _STOPPED.add(date)
    task.cancel()
    return True


def stop_generation(course_id: str) -> dict:
    """停止单门课程的生成：已生成的卡片保留，状态置为失败，可重试补齐。"""
    course = _require(course_id)
    if course["status"] not in ("queued", "generating"):
        raise DailyCourseError(f"当前状态（{course['status']}）没有在生成")
    task = _GEN_TASKS.get(course_id)
    if task and not task.done():
        _STOPPED.add(course_id)
        task.cancel()
    else:
        _mark_stopped(course_id)
    return repo.get_course(course_id)


def stop_all(date: str) -> dict:
    """停止当天的选题与所有排队 / 生成中的课程。"""
    selection = stop_selection(date)
    for tasks in (_MATH_TASKS, _AI_MATH_TASKS, _LLM_EVO_TASKS, _GREENBOOK_TASKS):
        if task := tasks.get(date):
            task.cancel()
            selection = True
    stopped = 0
    for course in repo.list_courses(date, ["queued", "generating"]):
        try:
            stop_generation(course["id"])
            stopped += 1
        except DailyCourseError:
            continue
    return {"selection": selection, "courses": stopped}


def _mark_stopped(course_id: str) -> None:
    course = repo.get_course(course_id) or {}
    plan, cards = course.get("outline") or [], course.get("cards") or []
    repo.update_course(
        course_id,
        expect=("queued", "generating"),
        status="failed",
        error=f"管理员已停止，已生成 {len(cards)}/{len(plan)} 张卡片，可重试补齐",
    )
    _LIVE.pop(course_id, None)
    if course:
        _log(
            course["date"],
            f"已停止生成《{course['title']}》",
            course_id=course_id,
            level="warning",
        )


def _clean_cards(raw) -> list[dict]:
    cards = []
    for c in raw or []:
        if not isinstance(c, dict) or not c.get("title"):
            continue
        cards.append(
            {
                "title": str(c.get("title") or "").strip()[:40],
                "goal": str(c.get("goal") or "").strip()[:100],
                "points": str(c.get("points") or "").strip()[:600],
            }
        )
    return cards[:6]


async def design_outline(evaluated: Evaluated, llm) -> dict:
    cluster = evaluated.cluster
    context = cluster.title
    if cluster.description:
        context += f"。{cluster.description[:120]}"
    prompt = (
        OUTLINE_PROMPT.replace("{title}", evaluated.course_title)
        .replace("{knowledge_point}", evaluated.knowledge_point or "（由你提炼）")
        .replace("{context}", context)
    )
    response = await llm.async_think(
        [{"role": "user", "content": prompt}],
        config={"temperature": 0.4, "max_tokens": 4000, "reasoning_effort": "none"},
    )
    data = {} if response.is_error else _parse_json_object(response.content)
    try:
        minutes = int(data.get("est_minutes") or 0)
    except (TypeError, ValueError):
        minutes = 0
    return {
        "title": (str(data.get("title") or "").strip() or evaluated.course_title)[:40],
        "summary": str(data.get("summary") or "").strip()[:300],
        "cards": _clean_cards(data.get("cards") or data.get("chapters")),
        "est_minutes": min(max(minutes, 10), 40) if minutes else 15,
        "cover_scene": str(data.get("cover_scene") or "").strip()[:400],
    }


async def _create_candidates(
    date: str, picks: list[Evaluated], llm, guard, on_done=None
) -> int:
    sem = asyncio.Semaphore(3)
    finished = 0

    async def one(e: Evaluated) -> bool:
        nonlocal finished
        try:
            return await build(e)
        finally:
            finished += 1
            if on_done:
                try:
                    on_done(finished)
                except Exception:  # pylint: disable=broad-except
                    logger.debug("进度回调失败", exc_info=True)

    async def build(e: Evaluated) -> bool:
        async with sem:
            try:
                outline = await design_outline(e, llm)
            except Exception as exc:  # pylint: disable=broad-except
                logger.exception("候选大纲生成失败: %s", e.course_title)
                _log(
                    date,
                    f"「{e.course_title}」卡片计划生成失败：{exc}",
                    level="warning",
                )
                return False
            if len(outline["cards"]) < 3:
                _log(
                    date,
                    f"「{outline['title']}」卡片计划不足 3 张，已丢弃",
                    level="warning",
                )
                return False
            if guard is not None and getattr(guard, "enabled", False):
                verdict = await guard.check_input(
                    f"{outline['title']}\n{outline['summary']}"
                )
                if not verdict.is_safe:
                    _log(
                        date,
                        f"「{outline['title']}」未通过内容审核，已丢弃",
                        level="warning",
                    )
                    return False
            course_id = repo.insert_course(
                date,
                status="candidate",
                category=e.category,
                title=outline["title"],
                summary=outline["summary"],
                knowledge_point=e.knowledge_point,
                reason=e.reason,
                score=e.final_score,
                est_minutes=outline["est_minutes"],
                outline=outline["cards"],
                sources=[i.to_source() for i in e.cluster.items[:8]],
                cover_scene=outline["cover_scene"],
            )
            try:
                filename = await generate_cover(
                    course_id, outline["cover_scene"], outline["title"]
                )
                repo.update_course(course_id, cover_file=filename)
            except Exception as exc:  # pylint: disable=broad-except
                _log(
                    date,
                    f"「{outline['title']}」封面生成失败（将显示默认底图）：{exc}",
                    course_id=course_id,
                    level="warning",
                )
            return True

    results = await asyncio.gather(*(one(e) for e in picks))
    return sum(1 for ok in results if ok)


# ── 生成知识卡片 ─────────────────────────────────────────────────


def queue_generation(course_id: str) -> dict:
    course = _require(course_id)
    if not repo.update_course(
        course_id, expect=("candidate", "failed"), status="queued", error=""
    ):
        raise DailyCourseError(f"当前状态（{course['status']}）不能生成课程")
    _STOPPED.discard(course_id)
    try:
        task = _spawn(_generate(course_id), f"daily-course-gen-{course_id}")
    except DailyCourseError:
        # 回滚，避免课程卡在「排队中」又没有任务在跑
        repo.update_course(
            course_id,
            expect=("queued",),
            status=course["status"],
            error=course.get("error") or "",
        )
        raise
    if isinstance(task, asyncio.Task):
        _GEN_TASKS[course_id] = task
        task.add_done_callback(
            lambda t: (
                _GEN_TASKS.pop(course_id, None)
                if _GEN_TASKS.get(course_id) is t
                else None
            )
        )
    return repo.get_course(course_id)


def _create_session(title: str) -> str:
    from models.session import SessionCreate
    from repositories.session_repo import SessionRepository

    sessions = SessionRepository()
    session = sessions.create(SYSTEM_USER_ID, SessionCreate(topic=title, node_ids=[]))
    sessions.set_title(session.id, f"[每日课程] {title}")
    return session.id


def card_content(course: dict, index: int, spec: dict) -> str:
    content = CARD_CONTENT_TEMPLATE.format(
        course=course["title"],
        index=index + 1,
        total=len(course.get("outline") or []),
        goal=spec.get("goal") or spec.get("title"),
        points=spec.get("points") or spec.get("goal") or spec.get("title"),
        audience=AUDIENCE_PROFILE,
    )
    if course.get("category") == repo.AI_MATH_CATEGORY:
        source = (course.get("sources") or [{}])[0]
        content += (
            f"\n论文来源：{source.get('title', '')} {source.get('url', '')}"
            "\n用统一的符号保留核心公式、成立条件和推导。可作图的数值示例用程序绘制。"
        )
    if course.get("category") == repo.MATH_PROBLEM_CATEGORY:
        source = (course.get("sources") or [{}])[0]
        content += (
            f"\n完整题面：{course['knowledge_point']}"
            f"\n解题参考：{course['reason']}"
            f"\n题目出处：{source.get('title', '')} {source.get('url', '')}"
            "\n保留题目条件与符号，逐步说明理由。首张先给读者探索的机会，末张给完整证明。"
        )
    if course.get("category") == repo.LLM_EVOLUTION_CATEGORY:
        source = (course.get("sources") or [{}])[0]
        content += (
            f"\n技术报告来源：{source.get('title', '')} {source.get('url', '')}"
            "\n聚焦架构与训练方法改动：讲清前代瓶颈、核心结构图解、数值维度示例与历史定位，避免空泛榜单吹捧。"
        )
    if course.get("category") == repo.QUANT_GREENBOOK_CATEGORY:
        source = (course.get("sources") or [{}])[0]
        content += (
            f"\n经典题面：{course['knowledge_point']}"
            f"\n核心解答参考：{course['reason']}"
            f"\n绿皮书出处：{source.get('title', '')} {source.get('url', '')}"
            "\n强化直觉陷阱拆解与几何/状态转移图解，用程序画出精确坐标、面积或状态路径。"
        )
    return content


async def _generate_card(session_id: str, course: dict, index: int, spec: dict):
    """生成单张卡片，返回 (doc_id, error)。"""
    from agents.tools.generate_html_card import GenerateHtmlCardTool

    tool = GenerateHtmlCardTool(user_id=SYSTEM_USER_ID, session_id=session_id)
    result = {"doc_id": "", "error": ""}

    async def consume():
        async for event in tool.async_stream_run(
            title=spec["title"], content=card_content(course, index, spec)
        ):
            if not isinstance(event, str):
                continue
            if event.startswith("Error"):
                result["error"] = event[:300]
                continue
            try:
                parsed = json.loads(event)
            except (TypeError, ValueError):
                continue
            if isinstance(parsed, dict) and parsed.get("file_id"):
                result["doc_id"] = str(parsed["file_id"])

    try:
        await asyncio.wait_for(
            consume(), timeout=_int_env("DAILY_COURSES_CARD_TIMEOUT", 600)
        )
    except asyncio.TimeoutError:
        result["error"] = "卡片生成超时"
    return result["doc_id"], result["error"]


async def _generate(course_id: str) -> None:
    try:
        async with _gen_semaphore():
            await _generate_locked(course_id)
    except asyncio.CancelledError:
        if course_id in _STOPPED:
            _STOPPED.discard(course_id)
            _mark_stopped(course_id)
        else:
            repo.update_course(
                course_id,
                expect=("queued", "generating"),
                status="failed",
                error=f"{repo.INTERRUPTED_ERROR}，可重试",
            )
        raise
    finally:
        _LIVE.pop(course_id, None)


async def _wait_for_gateway(date: str) -> None:
    """模型网关连接异常后的冷却期：等冷却结束再开始下一门课。"""
    global _PAUSED_UNTIL  # pylint: disable=global-statement
    wait = _PAUSED_UNTIL - asyncio.get_running_loop().time()
    if wait <= 0:
        return
    _log(
        date,
        f"模型服务刚刚连接失败，暂停 {int(wait)} 秒后再继续（避免后续课程连锁失败）",
        level="warning",
    )
    await asyncio.sleep(wait)
    _PAUSED_UNTIL = 0.0


async def _generate_locked(course_id: str) -> None:
    global _PAUSED_UNTIL  # pylint: disable=global-statement
    course = repo.get_course(course_id)
    if not course or course["status"] != "queued":
        return
    await _wait_for_gateway(course["date"])
    repo.update_course(course_id, status="generating")
    date, title = course["date"], course["title"]
    plan = course.get("outline") or []
    done = {int(c["index"]): c for c in course.get("cards") or [] if "index" in c}
    errors: list[str] = []
    _log(
        date,
        f"开始生成《{title}》：共 {len(plan)} 张卡片"
        + (f"，已有 {len(done)} 张，补齐其余" if done else ""),
        course_id=course_id,
    )
    try:
        if not plan:
            raise DailyCourseError("缺少卡片计划")
        session_id = course.get("session_id") or _create_session(title)
        if not course.get("session_id"):
            repo.update_course(course_id, session_id=session_id)
        live = {"total": len(plan), "started_at": repo.utcnow(), "active": {}}
        _LIVE[course_id] = live
        card_sem = asyncio.Semaphore(_card_concurrency())
        connect_errors: list[int] = []

        async def one(index: int, spec: dict) -> None:
            async with card_sem:
                live["active"][index] = {
                    "index": index,
                    "title": spec.get("title", ""),
                    "started_at": repo.utcnow(),
                }
                try:
                    await build_card(index, spec)
                finally:
                    live["active"].pop(index, None)

        async def build_card(index: int, spec: dict) -> None:
            began = asyncio.get_running_loop().time()
            doc_id, error = "", ""
            for attempt in range(CARD_ATTEMPTS):
                doc_id, error = await _generate_card(session_id, course, index, spec)
                if doc_id or attempt == CARD_ATTEMPTS - 1:
                    break
                delay = CARD_RETRY_DELAYS[min(attempt, len(CARD_RETRY_DELAYS) - 1)]
                _log(
                    date,
                    f"《{title}》第 {index + 1}/{len(plan)} 张第 {attempt + 1} 次失败，"
                    f"{delay} 秒后重试：{error or '未知错误'}",
                    course_id=course_id,
                    level="warning",
                )
                await asyncio.sleep(delay)
            elapsed = int(asyncio.get_running_loop().time() - began)
            if not doc_id:
                if is_connect_error(error):
                    connect_errors.append(index)
                errors.append(f"第 {index + 1} 张：{error or '未知错误'}")
                _log(
                    date,
                    f"《{title}》第 {index + 1}/{len(plan)} 张「{spec.get('title')}」"
                    f"生成失败：{error or '未知错误'}",
                    course_id=course_id,
                    level="warning",
                )
                return
            # 单线程事件循环内无 await 的读改写，不会与其他卡片互相覆盖
            done[index] = {"index": index, "doc_id": doc_id, "title": spec["title"]}
            repo.update_course(course_id, cards=[done[i] for i in sorted(done)])
            _log(
                date,
                f"《{title}》第 {index + 1}/{len(plan)} 张「{spec.get('title')}」"
                f"已完成（{elapsed} 秒）",
                course_id=course_id,
            )

        todo = [(i, spec) for i, spec in enumerate(plan) if i not in done]
        tasks = [asyncio.create_task(one(i, spec)) for i, spec in todo]
        try:
            results = await asyncio.gather(*tasks, return_exceptions=True)
        except asyncio.CancelledError:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        for result in results:
            if isinstance(result, Exception):
                logger.error("每日课程卡片任务异常 course=%s: %r", course_id, result)
                errors.append(f"{type(result).__name__}: {result}")
        if not done and connect_errors:
            # 整门课都因连接问题失败：冷却一段时间，别让后面的课程接着全挂
            _PAUSED_UNTIL = asyncio.get_running_loop().time() + CONNECT_PAUSE_SECONDS
            _log(
                date,
                f"《{title}》因模型服务连接异常全部失败，暂停 "
                f"{CONNECT_PAUSE_SECONDS} 秒后继续后续课程",
                course_id=course_id,
                level="error",
            )
    except Exception as exc:  # pylint: disable=broad-except
        logger.exception("每日课程生成异常 course=%s", course_id)
        errors.append(f"{type(exc).__name__}: {exc}")
    _LIVE.pop(course_id, None)

    if plan and len(done) >= len(plan):
        _LIVE[course_id] = {
            "total": len(plan),
            "started_at": repo.utcnow(),
            "active": {},
            "reviewing": True,
        }
        moderation = await moderate_cards([done[i] for i in sorted(done)])
        repo.update_course(course_id, status="ready", error="", moderation=moderation)
        queue_course_video(course_id)
        flagged = len(moderation.get("flagged", []))
        auto_published = False
        if flagged == 0 and auto_publish_enabled():
            try:
                publish(course_id)
                auto_published = True
            except DailyCourseError:
                logger.warning("课程自动发布跳过 course=%s", course_id, exc_info=True)
        _log(
            date,
            f"《{title}》生成完成：{len(done)} 张卡片，"
            + (
                f"审核发现 {flagged} 处可疑片段，已拦截待人工确认"
                if flagged
                else ("内容审核通过并已自动发布" if auto_published else "待发布")
            ),
            course_id=course_id,
            level="warning" if flagged else "info",
        )
    else:
        error = (
            f"已生成 {len(done)}/{len(plan)} 张卡片，可重试补齐。" + "；".join(errors)
        )[:800]
        repo.update_course(course_id, status="failed", error=error)
        _log(
            date, f"《{title}》生成未完成：{error}", course_id=course_id, level="error"
        )


def queue_course_video(course_id: str) -> None:
    from . import videos

    # 11-17：暂停是管理员的明确决定，卡片完成后不该把「拒绝入队」记成一次生成失败。
    if videos.pipeline_paused():
        logger.info("每日课程视频生成已暂停，跳过自动入队 course=%s", course_id)
        return
    try:
        videos.queue(course_id)
    except Exception:  # pylint: disable=broad-except
        logger.exception("课程卡片已完成，但视频入队失败 course=%s", course_id)
        course = repo.get_course(course_id)
        if course:
            _log(
                course["date"],
                "视频入队失败，可在审核台单独生成；卡片不受影响",
                course_id=course_id,
                level="error",
            )


# ── 输出审核 ─────────────────────────────────────────────────────

_CHUNK = 3000
_STRIP_BLOCKS = re.compile(r"<(script|style)\b.*?</\1>", re.S | re.I)
_TAGS = re.compile(r"<[^>]+>")
_SPACES = re.compile(r"\s+")


def card_text(doc_id: str) -> str:
    path = CARDS_DIR / doc_id / "card.html"
    try:
        raw = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""
    text = _TAGS.sub(" ", _STRIP_BLOCKS.sub(" ", raw))
    return _SPACES.sub(" ", html.unescape(text)).strip()


async def moderate_cards(cards: list[dict]) -> dict:
    """逐张审核卡片文字；结果交给管理员参考，不自动删除内容。"""
    guard = _guard()
    if not guard.enabled:
        return {"checked": False, "flagged": [], "note": "内容审核未启用"}
    chunks = []
    for card in cards:
        text = card_text(card["doc_id"])
        for start in range(0, len(text), _CHUNK):
            chunks.append((card, text[start : start + _CHUNK]))
    sem = asyncio.Semaphore(4)

    async def check(card: dict, text: str):
        async with sem:
            result = await guard.check_output(text)
            if result.is_safe:
                return None
            return {
                "file": f"第 {card['index'] + 1} 张 · {card['title']}",
                "category": result.category,
                "detail": (result.detail or "")[:200],
                "excerpt": text[:120],
            }

    found = await asyncio.gather(*(check(c, t) for c, t in chunks))
    flagged = [f for f in found if f]
    return {
        "checked": True,
        "chunks": len(chunks),
        "flagged": flagged[:20],
        "checked_at": repo.utcnow(),
    }


# ── 管理员操作 ───────────────────────────────────────────────────


def _require(course_id: str) -> dict:
    course = repo.get_course(course_id)
    if not course:
        raise DailyCourseError("课程不存在")
    return course


def update_meta(course_id: str, **fields) -> dict:
    course = _require(course_id)
    data = {}
    if fields.get("title") is not None:
        title = str(fields["title"]).strip()
        if not 4 <= len(title) <= 40:
            raise DailyCourseError("标题长度需在 4~40 字之间")
        data["title"] = title
    if fields.get("summary") is not None:
        data["summary"] = str(fields["summary"]).strip()[:300]
    if fields.get("category") is not None:
        for special in repo.SPECIAL_CATEGORIES:
            if (fields["category"] == special) != (course.get("category") == special):
                raise DailyCourseError(
                    f"{CATEGORIES.get(special, special)}使用独立选题入口"
                )
        if fields["category"] not in CATEGORIES:
            raise DailyCourseError("未知的类别")
        data["category"] = fields["category"]
    if fields.get("cover_scene") is not None:
        data["cover_scene"] = str(fields["cover_scene"]).strip()[:400]
    if data:
        repo.update_course(course_id, **data)
    return repo.get_course(course_id)


def reject(course_id: str) -> dict:
    course = _require(course_id)
    if not repo.update_course(
        course_id, expect=("candidate", "failed", "ready"), status="rejected"
    ):
        raise DailyCourseError(f"当前状态（{course['status']}）不能驳回")
    return repo.get_course(course_id)


def restore(course_id: str) -> dict:
    course = _require(course_id)
    plan = course.get("outline") or []
    cards = course.get("cards") or []
    if not cards:
        target = "candidate"
    elif plan and len(cards) >= len(plan):
        target = "ready"
    else:
        target = "failed"
    if not repo.update_course(course_id, expect=("rejected",), status=target):
        raise DailyCourseError("只有已驳回的课程可以恢复")
    return repo.get_course(course_id)


def publish(course_id: str, *, force: bool = False) -> dict:
    course = _require(course_id)
    if course["status"] not in ("ready", "offline"):
        raise DailyCourseError("课程生成完成后才能发布")
    if course.get("moderation", {}).get("flagged") and not force:
        raise DailyCourseError("内容审核发现可疑片段，请确认后强制发布")
    repo.update_course(
        course_id,
        expect=("ready", "offline"),
        status="published",
        published_at=course.get("published_at") or repo.utcnow(),
    )
    return repo.get_course(course_id)


def take_offline(course_id: str) -> dict:
    course = _require(course_id)
    if not repo.update_course(course_id, expect=("published",), status="offline"):
        raise DailyCourseError(f"当前状态（{course['status']}）不能下架")
    return repo.get_course(course_id)


async def regenerate_cover(course_id: str) -> dict:
    course = _require(course_id)
    filename = await generate_cover(
        course_id, course.get("cover_scene") or "", course["title"]
    )
    old = course.get("cover_file")
    repo.update_course(course_id, cover_file=filename)
    if old and old != filename:
        remove_cover(old)
    return repo.get_course(course_id)


_COVER_TASKS: dict[str, asyncio.Task] = {}


def missing_covers(date: str) -> list[dict]:
    return [
        c
        for c in repo.list_courses(date)
        if not c.get("cover_file") and c["status"] != "rejected"
    ]


def cover_backfill_running(date: str) -> bool:
    task = _COVER_TASKS.get(date)
    return bool(task and not task.done())


def start_cover_backfill(date: str) -> int:
    """后台依次为当天缺封面的课程补生成封面；返回待补数量。"""
    missing = len(missing_covers(date))
    if not missing or cover_backfill_running(date):
        return missing
    task = _spawn(_backfill_covers(date), f"daily-course-covers-{date}")
    _COVER_TASKS[date] = task
    task.add_done_callback(lambda _t: _COVER_TASKS.pop(date, None))
    return missing


async def _backfill_covers(date: str) -> None:
    """逐个补（不并发），降低生图网关压力；每门课最多尝试 COVER_ATTEMPTS 次。"""
    courses = missing_covers(date)
    _log(date, f"开始补齐封面：{len(courses)} 门课程缺封面")
    fixed = 0
    for course in courses:
        for attempt in range(COVER_ATTEMPTS):
            try:
                filename = await generate_cover(
                    course["id"], course.get("cover_scene") or "", course["title"]
                )
            except Exception as exc:  # pylint: disable=broad-except
                delay = COVER_RETRY_DELAYS[min(attempt, len(COVER_RETRY_DELAYS) - 1)]
                _log(
                    date,
                    f"「{course['title']}」封面第 {attempt + 1} 次补生成失败"
                    f"（{delay} 秒后重试）：{exc}",
                    course_id=course["id"],
                    level="warning",
                )
                if attempt < COVER_ATTEMPTS - 1:
                    await asyncio.sleep(delay)
                continue
            current = repo.get_course(course["id"]) or {}
            if current.get("cover_file"):
                remove_cover(filename)
            else:
                repo.update_course(course["id"], cover_file=filename)
            fixed += 1
            break
    _log(
        date,
        f"封面补齐结束：成功 {fixed}/{len(courses)}",
        level="info" if fixed == len(courses) else "warning",
    )


async def remoderate(course_id: str) -> dict:
    course = _require(course_id)
    if not course.get("cards"):
        raise DailyCourseError("课程尚未生成卡片")
    moderation = await moderate_cards(course["cards"])
    repo.update_course(course_id, moderation=moderation)
    return repo.get_course(course_id)


# ── 定时任务 ─────────────────────────────────────────────────────


def scheduler_tick() -> Optional[str]:
    """定时检查一次；返回本次触发的动作（"start" / "retry"），没有动作返回 None。"""
    cfg = _config()
    if not cfg["auto_run"] or datetime.now(repo.BEIJING).hour < cfg["hour"]:
        return None
    today = repo.beijing_today()
    for old_date in tuple(_MATH_RETRY_AFTER):
        if old_date < today:
            _MATH_RETRY_AFTER.pop(old_date)
    if repo.get_run(today) is None:
        start_selection(today, trigger="定时任务")
        return "start"
    auto_retry_courses(today)
    info = retry_info(today)
    if (
        info
        and not info["exhausted"]
        and datetime.now(timezone.utc) >= _parse_utc(info["next_at"])
    ):
        start_selection(
            today,
            trigger=f"选题失败后自动重试（第 {info['attempt']}/{info['max']} 次）",
            auto_retry=True,
        )
        return "retry"
    return None


async def scheduler_loop(interval: int = 300) -> None:
    """每 5 分钟检查一次：到点（默认零点）且当天还没有批次就自动选题并生成；
    当天选题失败时按间隔自动重试，最多 DAILY_COURSES_RETRY_MAX 次。"""
    while True:
        try:
            try:
                scheduler_tick()
                cfg = _config()
                today = repo.beijing_today()
                if cfg["auto_run"] and datetime.now(repo.BEIJING).hour >= cfg["hour"]:
                    now = asyncio.get_running_loop().time()
                    if now >= _MATH_RETRY_AFTER.get(today, 0):
                        start_math_problem(today)
                    for old_date in tuple(_AI_MATH_RETRY_AFTER):
                        if old_date < today:
                            _AI_MATH_RETRY_AFTER.pop(old_date)
                    if cfg["auto_generate"] and now >= _AI_MATH_RETRY_AFTER.get(
                        today, 0
                    ):
                        start_ai_math(today)
                    for retry_map, starter in (
                        (_LLM_EVO_RETRY_AFTER, start_llm_evolution),
                        (_GREENBOOK_RETRY_AFTER, start_quant_greenbook),
                    ):
                        for old_date in tuple(retry_map):
                            if old_date < today:
                                retry_map.pop(old_date)
                        if cfg["auto_generate"] and now >= retry_map.get(today, 0):
                            starter(today)
            except DailyCourseError:
                pass
        except asyncio.CancelledError:
            raise
        except Exception:  # pylint: disable=broad-except
            logger.exception("每日课程定时任务异常")
        await asyncio.sleep(interval)


def _resume_interrupted(date: str) -> int:
    """自动模式下，重启后续传当天被中断的生成（已生成的卡片保留）。"""
    resumed = 0
    for course in repo.list_courses(date, ["failed"]):
        if not str(course.get("error") or "").startswith(repo.INTERRUPTED_ERROR):
            continue
        try:
            queue_generation(course["id"])
            resumed += 1
        except DailyCourseError:
            continue
    return resumed


def start_background() -> None:
    """应用启动时调用：清理中断的任务、自动续传，并启动定时循环。"""
    try:
        n = repo.reset_interrupted()
        today = repo.beijing_today()
        repo.prune_events()
        if n:
            _log(today, f"服务重启：{n} 个中断的生成任务已标记为失败", level="warning")
        if auto_run_enabled():
            resumed = _resume_interrupted(today)
            if resumed:
                _log(today, f"服务重启后已自动续传 {resumed} 门课程")
            run = repo.get_run(today)
            if (not run or run["status"] != "running") and missing_covers(today):
                start_cover_backfill(today)
    except Exception:  # pylint: disable=broad-except
        logger.exception("每日课程：清理中断任务失败")
    from . import videos

    videos.start_background()
    _spawn(scheduler_loop(), "daily-course-scheduler")


async def stop_background() -> None:
    from . import videos

    tasks = list(_TASKS)
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    await videos.stop_background()
