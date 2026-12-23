"""每日课程选题数据源客户端。

数据源是独立部署的 HTTP 服务（本仓库不包含实现），本模块只通过它的
``GET /api/items`` 读取当前榜单，不在主站内抓取任何平台。返回格式见 parse_items。

配置：
    HOTBOARD_BASE_URL   服务地址，默认 http://127.0.0.1:8878
    HOTBOARD_TIMEOUT    请求超时秒数，默认 20
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

import httpx

DEFAULT_BASE_URL = "http://127.0.0.1:8878"

# 来源权重：第三方转载榜排序无法核实，权重最低；非排序的资讯 / 精选列表次之。
WEIGHT_THIRD_PARTY = 0.6
WEIGHT_UNRANKED = 0.7
WEIGHT_DEFAULT = 1.0

_THIRD_PARTY_MARKERS = ("非官方", "转载", "第三方")


class HotboardUnavailable(RuntimeError):
    """热榜服务不可达或返回异常。"""


@dataclass
class HotItem:
    id: str
    source: str
    source_name: str
    category: str
    title: str
    url: str = ""
    description: str = ""
    rank: int = 0
    heat: str = ""
    first_seen: str = ""
    last_seen: str = ""
    ranked: bool = True
    third_party: bool = False
    extra: dict = field(default_factory=dict)

    @property
    def weight(self) -> float:
        if self.third_party:
            return WEIGHT_THIRD_PARTY
        if not self.ranked:
            return WEIGHT_UNRANKED
        return WEIGHT_DEFAULT

    def to_source(self) -> dict:
        """入库用的来源记录（仅后台可见，前台不展示来源）。"""
        return {
            "source": self.source,
            "source_name": self.source_name,
            "title": self.title,
            "url": self.url,
            "rank": self.rank,
            "third_party": self.third_party,
        }


def base_url() -> str:
    return (os.getenv("HOTBOARD_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")


def _is_third_party(source: dict) -> bool:
    text = f"{source.get('transport') or ''}{source.get('name') or ''}"
    return str(source.get("id", "")).endswith("thirdparty") or any(
        m in text for m in _THIRD_PARTY_MARKERS
    )


def parse_items(payload: dict) -> list[HotItem]:
    """把 ``/api/items`` 的响应转成 HotItem；未知来源与空标题跳过。"""
    sources = {s.get("id"): s for s in payload.get("sources") or [] if s.get("id")}
    items: list[HotItem] = []
    for row in payload.get("items") or []:
        src = sources.get(row.get("source"))
        title = str(row.get("title") or "").strip()
        if not src or not title:
            continue
        try:
            rank = int(row.get("rank") or 0)
        except (TypeError, ValueError):
            rank = 0
        items.append(
            HotItem(
                id=str(row.get("id") or ""),
                source=str(src["id"]),
                source_name=str(src.get("name") or src["id"]),
                category=str(src.get("category") or ""),
                title=title,
                url=str(row.get("url") or ""),
                description=str(row.get("description") or "")[:500],
                rank=rank,
                heat=str(row.get("heat") or ""),
                first_seen=str(row.get("first_seen") or ""),
                last_seen=str(row.get("last_seen") or ""),
                ranked=bool(src.get("ranked", True)),
                third_party=_is_third_party(src),
            )
        )
    return items


async def fetch_hot_items(*, timeout: float | None = None) -> list[HotItem]:
    """读取各来源当前榜单。"""
    timeout = timeout or float(os.getenv("HOTBOARD_TIMEOUT", "20"))
    url = f"{base_url()}/api/items"
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(url)
    except httpx.HTTPError as exc:
        raise HotboardUnavailable(f"热榜服务不可达：{type(exc).__name__}") from exc
    if resp.status_code != 200:
        raise HotboardUnavailable(f"热榜服务返回 HTTP {resp.status_code}")
    try:
        payload = resp.json()
    except ValueError as exc:
        raise HotboardUnavailable("热榜服务返回的不是 JSON") from exc
    return parse_items(payload)
