"""用户积分消耗分析：按时间、会话、API 维度聚合 usage_events。

只读查询，面向设置页「积分明细」图表。口径：

* 默认只统计**平台承担成本**（扣积分）的调用；用户自配 Key 的调用平台不扣积分，
  仅在 ``include_own_key=True`` 时作为“按平台价格折算的估算值”并入。
* 系统后台任务（``is_system=1``）不属于用户行为，永不展示。
* ``session_id`` 为空表示该调用没有归属会话（含本功能上线前的历史数据）。
"""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from database import get_db
from services.pricing import CREDITS_PER_YUAN, credits_to_yuan

logger = logging.getLogger(__name__)

GRANULARITIES = ("hour", "day", "week", "month")
NO_SESSION = "none"  # session_id 查询参数：只看未归属会话的调用
MAX_RANGE_DAYS = 366
MAX_BUCKETS = 400


def _parse_ts(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _auto_granularity(span: timedelta) -> str:
    if span <= timedelta(days=2):
        return "hour"
    if span <= timedelta(days=92):
        return "day"
    return "month"


def _bucket_start(local: datetime, granularity: str) -> datetime:
    if granularity == "hour":
        return local.replace(minute=0, second=0, microsecond=0)
    day = local.replace(hour=0, minute=0, second=0, microsecond=0)
    if granularity == "day":
        return day
    if granularity == "week":
        return day - timedelta(days=day.weekday())
    return day.replace(day=1)


def _next_bucket(start: datetime, granularity: str) -> datetime:
    if granularity == "hour":
        return start + timedelta(hours=1)
    if granularity == "day":
        return start + timedelta(days=1)
    if granularity == "week":
        return start + timedelta(days=7)
    year, month = (
        (start.year + 1, 1) if start.month == 12 else (start.year, start.month + 1)
    )
    return start.replace(year=year, month=month)


def _bucket_label(start: datetime, granularity: str) -> str:
    if granularity == "hour":
        return start.strftime("%Y-%m-%d %H:00")
    if granularity == "month":
        return start.strftime("%Y-%m")
    return start.strftime("%Y-%m-%d")


def _api_name(row: Dict[str, Any]) -> str:
    """API 的细分名：token 类看模型，其余优先模型、其次供应商。"""
    if row["category"] in {"llm", "embedding"}:
        return row["model"] or "未知模型"
    return row["model"] or row["provider"] or row["category"]


def _empty(start: datetime, end: datetime, granularity: str) -> Dict[str, Any]:
    return {
        "range": {
            "start": start.isoformat(),
            "end": end.isoformat(),
            "granularity": granularity,
        },
        "credits_per_yuan": CREDITS_PER_YUAN,
        "totals": {
            "credits": 0,
            "yuan": 0.0,
            "calls": 0,
            "own_key_credits": 0,
            "own_key_calls": 0,
            "tokens": {"prompt": 0, "completion": 0, "reasoning": 0, "cached": 0},
        },
        "series": [],
        "by_category": [],
        "by_scene": [],
        "by_api": [],
        "sessions": [],
        "unattributed": {"credits": 0, "calls": 0},
        "events": [],
        "events_total": 0,
    }


def get_usage_analytics(
    user_id: str,
    *,
    start: Optional[str] = None,
    end: Optional[str] = None,
    tz_offset_minutes: int = 0,
    granularity: Optional[str] = None,
    session_id: Optional[str] = None,
    category: Optional[str] = None,
    include_own_key: bool = False,
    event_limit: int = 100,
    event_offset: int = 0,
) -> Dict[str, Any]:
    """聚合用户在 ``[start, end)`` 内的积分消耗。

    Args:
        start / end:        UTC ISO 时间；缺省为最近 30 天。
        tz_offset_minutes:  用户时区相对 UTC 的分钟数（东八区 480），
                            决定“按天/按小时”的分桶边界。
        granularity:        hour / day / week / month；缺省按区间长度自动选择。
        session_id:         只看某个会话；``"none"`` 只看未归属会话。
        category:           只看某类 API（llm/embedding/search/image/audio）。
        include_own_key:    是否并入自配 Key 的调用（估算值，不扣积分）。
        event_limit:        明细每页条数（1-500）。
        event_offset:       明细分页偏移（按时间倒序）；总数见 ``events_total``。
    """
    now = datetime.now(timezone.utc)
    end_dt = _parse_ts(end) or now
    start_dt = _parse_ts(start) or end_dt - timedelta(days=30)
    if start_dt >= end_dt:
        start_dt = end_dt - timedelta(days=1)
    if end_dt - start_dt > timedelta(days=MAX_RANGE_DAYS):
        start_dt = end_dt - timedelta(days=MAX_RANGE_DAYS)

    tz_offset_minutes = max(-14 * 60, min(14 * 60, int(tz_offset_minutes or 0)))
    offset = timedelta(minutes=tz_offset_minutes)
    gran = (
        granularity
        if granularity in GRANULARITIES
        else _auto_granularity(end_dt - start_dt)
    )
    result = _empty(start_dt, end_dt, gran)

    try:
        with get_db() as conn:
            raw = conn.execute(
                """
                SELECT e.id, e.session_id, e.session_inferred, e.category, e.scene, e.model,
                       e.prompt_tokens, e.completion_tokens, e.reasoning_tokens,
                       e.cached_tokens, e.credits, e.created_at,
                       COALESCE(d.provider, '') AS provider,
                       COALESCE(d.units, 0)     AS units,
                       COALESCE(d.counts_quota, 1) AS counts_quota
                  FROM usage_events e
                  LEFT JOIN usage_details d ON d.event_id = e.id
                 WHERE e.user_id = ? AND e.is_system = 0
                   AND e.created_at >= ? AND e.created_at < ?
                 ORDER BY e.created_at DESC
                """,
                (
                    user_id,
                    (start_dt - timedelta(days=1)).strftime("%Y-%m-%d"),
                    (end_dt + timedelta(days=1)).strftime("%Y-%m-%d"),
                ),
            ).fetchall()

            rows: List[Dict[str, Any]] = []
            for r in raw:
                created = _parse_ts(r["created_at"])
                if created is None or not (start_dt <= created < end_dt):
                    continue
                row = dict(r)
                row["created"] = created
                rows.append(row)

            titles: Dict[str, str] = {}
            meta: Dict[str, Dict[str, str]] = {}
            sids = sorted({r["session_id"] for r in rows if r["session_id"]})
            for i in range(0, len(sids), 500):
                chunk = sids[i : i + 500]
                marks = ",".join("?" for _ in chunk)
                for s in conn.execute(
                    f"SELECT id, title, topic, created_at FROM sessions "
                    f"WHERE id IN ({marks})",
                    chunk,
                ).fetchall():
                    raw_title = (s["title"] or s["topic"] or "").strip()
                    kind = "course" if raw_title.startswith("[AI课程]") else "chat"
                    titles[s["id"]] = raw_title.removeprefix("[AI课程]").strip()
                    meta[s["id"]] = {"kind": kind, "created_at": s["created_at"]}
    except Exception:  # pylint: disable=broad-except
        logger.warning("读取积分消耗分析失败（user=%s）", user_id, exc_info=True)
        return result

    if category:
        rows = [r for r in rows if r["category"] == category]

    def _counts(r: Dict[str, Any]) -> bool:
        return bool(r["counts_quota"])

    # ── 会话下拉：不受会话筛选影响，但受时间/类别/自配 Key 开关影响 ──
    visible = [r for r in rows if include_own_key or _counts(r)]
    per_session: Dict[str, Dict[str, Any]] = {}
    unattributed = {"credits": 0, "calls": 0}
    for r in visible:
        sid = r["session_id"]
        if not sid:
            unattributed["credits"] += r["credits"]
            unattributed["calls"] += 1
            continue
        s = per_session.setdefault(
            sid,
            {
                "session_id": sid,
                "title": titles.get(sid, ""),
                "kind": meta.get(sid, {}).get("kind", "deleted"),
                "created_at": meta.get(sid, {}).get("created_at", ""),
                "credits": 0,
                "calls": 0,
                "inferred_credits": 0,
                "last_at": r["created"].isoformat(),
            },
        )
        s["credits"] += r["credits"]
        s["calls"] += 1
        if r["session_inferred"]:
            s["inferred_credits"] += r["credits"]
    sessions = sorted(per_session.values(), key=lambda s: s["credits"], reverse=True)

    # ── 会话筛选 ──
    if session_id == NO_SESSION:
        rows = [r for r in rows if not r["session_id"]]
    elif session_id:
        rows = [r for r in rows if r["session_id"] == session_id]

    billed = [r for r in rows if _counts(r)]
    own = [r for r in rows if not _counts(r)]
    shown = rows if include_own_key else billed

    # ── 时间序列（用户本地时区分桶，补齐空桶）──
    def _local(dt: datetime) -> datetime:
        return (dt + offset).replace(tzinfo=None)

    def _bounds(g: str) -> tuple[datetime, datetime]:
        return (
            _bucket_start(_local(start_dt), g),
            _bucket_start(_local(end_dt - timedelta(microseconds=1)), g),
        )

    def _bucket_count(g: str) -> int:
        lo, hi = _bounds(g)
        n = 0
        while lo <= hi:
            n += 1
            lo = _next_bucket(lo, g)
        return n

    # 桶太多图表无法阅读：逐级放大粒度，并在响应里如实报告生效的粒度
    while _bucket_count(gran) > MAX_BUCKETS and gran != "month":
        gran = GRANULARITIES[GRANULARITIES.index(gran) + 1]
    result["range"]["granularity"] = gran
    first, last = _bounds(gran)

    buckets: Dict[datetime, Dict[str, Any]] = {}
    cur = first
    while cur <= last:
        buckets[cur] = {
            "bucket": _bucket_label(cur, gran),
            "credits": 0,
            "calls": 0,
            "by_category": defaultdict(int),
        }
        cur = _next_bucket(cur, gran)

    by_category: Dict[str, Dict[str, int]] = {}
    by_scene: Dict[str, Dict[str, int]] = {}
    by_api: Dict[tuple, Dict[str, Any]] = {}
    tokens = {"prompt": 0, "completion": 0, "reasoning": 0, "cached": 0}

    for r in shown:
        b = buckets.get(_bucket_start(_local(r["created"]), gran))
        if b is not None:
            b["credits"] += r["credits"]
            b["calls"] += 1
            b["by_category"][r["category"]] += r["credits"]

        c = by_category.setdefault(r["category"], {"credits": 0, "calls": 0})
        c["credits"] += r["credits"]
        c["calls"] += 1
        s = by_scene.setdefault(r["scene"], {"credits": 0, "calls": 0})
        s["credits"] += r["credits"]
        s["calls"] += 1

        name = _api_name(r)
        a = by_api.setdefault(
            (r["category"], name),
            {
                "category": r["category"],
                "name": name,
                "credits": 0,
                "calls": 0,
                "units": 0.0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
            },
        )
        a["credits"] += r["credits"]
        a["calls"] += 1
        a["units"] += float(r["units"] or 0)
        a["prompt_tokens"] += r["prompt_tokens"]
        a["completion_tokens"] += r["completion_tokens"]

        tokens["prompt"] += r["prompt_tokens"]
        tokens["completion"] += r["completion_tokens"]
        tokens["reasoning"] += r["reasoning_tokens"]
        tokens["cached"] += r["cached_tokens"]

    def _ranked(d: Dict[str, Dict[str, int]], key: str) -> List[Dict[str, Any]]:
        return [
            {
                key: k,
                "credits": v["credits"],
                "yuan": credits_to_yuan(v["credits"]),
                "calls": v["calls"],
            }
            for k, v in sorted(d.items(), key=lambda kv: kv[1]["credits"], reverse=True)
        ]

    total_credits = sum(r["credits"] for r in shown)
    limit = max(1, min(int(event_limit), 500))
    offset = max(0, int(event_offset or 0))
    result.update(
        {
            "totals": {
                "credits": total_credits,
                "yuan": credits_to_yuan(total_credits),
                "calls": len(shown),
                "own_key_credits": sum(r["credits"] for r in own),
                "own_key_calls": len(own),
                "tokens": tokens,
            },
            "series": [
                {
                    "bucket": b["bucket"],
                    "credits": b["credits"],
                    "yuan": credits_to_yuan(b["credits"]),
                    "calls": b["calls"],
                    "by_category": dict(b["by_category"]),
                }
                for b in buckets.values()
            ],
            "by_category": _ranked(by_category, "category"),
            "by_scene": _ranked(by_scene, "scene"),
            "by_api": [
                {**a, "yuan": credits_to_yuan(a["credits"])}
                for a in sorted(
                    by_api.values(), key=lambda a: a["credits"], reverse=True
                )
            ],
            "sessions": [
                {**s, "yuan": credits_to_yuan(s["credits"])} for s in sessions[:200]
            ],
            "unattributed": {
                **unattributed,
                "yuan": credits_to_yuan(unattributed["credits"]),
            },
            "events": [
                {
                    "created_at": r["created"].isoformat(),
                    "category": r["category"],
                    "scene": r["scene"],
                    "api": _api_name(r),
                    "credits": r["credits"],
                    "yuan": credits_to_yuan(r["credits"]),
                    "prompt_tokens": r["prompt_tokens"],
                    "completion_tokens": r["completion_tokens"],
                    "units": float(r["units"] or 0),
                    "billed": _counts(r),
                    "session_id": r["session_id"],
                    "session_title": titles.get(r["session_id"] or "", ""),
                    "session_inferred": bool(r["session_inferred"]),
                }
                for r in shown[offset : offset + limit]
            ],
            "events_total": len(shown),
        }
    )
    return result
