"""抓来源正文：对"正文公开、但拒绝通用 HTTP 客户端"的站点走它的机器接口。

两处失败是实测出来的（P&NP 研究段，7 次抓取失败 4 次）：
- Wikipedia 的 HTML 页面通过 Varnish 按客户端指纹拦，httpx 拿 403（curl 同样的 UA 却是 200），
  但 MediaWiki API 正常；
- StackExchange 的网页对这两种客户端都 403，它的公开 API 正常。

这类来源在正文层面完全公开，抓不到纯粹是客户端问题，而它恰好是最常用的定义类参考。
研究段的产物是"可逐字定位的引文"，缺了这类来源，证据就只能落在二手讲义上。
"""

from __future__ import annotations

import re
from urllib.parse import quote, unquote

import httpx

# 机器接口要求的 UA：写清用途，不伪装浏览器。
AGENT = "SmartSearch/1.0 (educational explainer video; +https://example.invalid/bot)"

_WIKI = re.compile(r"^https?://([a-z]{2,3}(?:-[a-z]+)?)\.wikipedia\.org/wiki/(.+)$")
# 只认 StackExchange 网络内的站点：别的网站也有 /questions/123 这种路径，不能一律当它。
_SE_HOSTS = (
    "stackexchange.com",
    "stackoverflow.com",
    "superuser.com",
    "serverfault.com",
    "askubuntu.com",
    "mathoverflow.net",
)
_SE = re.compile(r"^https?://([a-z.]+)/(?:questions|q)/(\d+)")


def wikipedia_api(url):
    """Wikipedia 条目页 → MediaWiki 纯文本接口。"""
    match = _WIKI.match(url)
    if not match:
        return None
    lang, title = match.group(1), match.group(2)
    # 搜索给的是百分号编码的地址，先解开再编码，否则 % 会被二次编码成 %25
    title = quote(unquote(title.split("#", 1)[0]), safe="()_,-")
    return (
        f"https://{lang}.wikipedia.org/w/api.php"
        "?action=query&prop=extracts&explaintext=1&redirects=1&format=json"
        f"&titles={title}"
    )


def stackexchange_api(url):
    """StackExchange 问题页 → 公开 API（带正文）。"""
    match = _SE.match(url)
    if not match:
        return None
    host, question = match.group(1), match.group(2)
    if not any(host == name or host.endswith("." + name) for name in _SE_HOSTS):
        return None
    site = {
        "math.stackexchange.com": "math",
        "stackoverflow.com": "stackoverflow",
        "physics.stackexchange.com": "physics",
        "cs.stackexchange.com": "cs",
        "stats.stackexchange.com": "stats",
    }.get(host, host.split(".")[0])
    return (
        f"https://api.stackexchange.com/2.3/questions/{question}"
        f"?site={site}&filter=withbody"
    )


def _strip_html(html):
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html or "")
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = (
        text.replace("&nbsp;", " ")
        .replace("&amp;", "&")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", '"')
        .replace("&#39;", "'")
    )
    return re.sub(r"[ \t]+", " ", re.sub(r"\n{3,}", "\n\n", text)).strip()


async def _get(client, url):
    response = await client.get(url, headers={"User-Agent": AGENT})
    response.raise_for_status()
    return response


async def _wikipedia_text(client, url):
    response = await _get(client, wikipedia_api(url))
    pages = (response.json().get("query") or {}).get("pages") or {}
    for page in pages.values():
        extract = page.get("extract") or ""
        if len(extract) > 200:
            return extract
    return ""


async def _stackexchange_text(client, url):
    response = await _get(client, stackexchange_api(url))
    items = response.json().get("items") or []
    if not items:
        return ""
    item = items[0]
    return (
        _strip_html(str(item.get("title") or ""))
        + "\n\n"
        + _strip_html(str(item.get("body") or ""))
    )


async def fetch_text(url):
    """抓一页正文；认得的站点走机器接口，其余仍用通用抓取。"""
    route = None
    if wikipedia_api(url):
        route = _wikipedia_text
    elif stackexchange_api(url):
        route = _stackexchange_text
    if route is not None:
        try:
            async with httpx.AsyncClient(follow_redirects=True, timeout=40) as client:
                text = await route(client, url)
            if len(text) > 200:
                return text
        except (httpx.HTTPError, ValueError, KeyError) as error:
            print(
                f"[fetch] {url} 机器接口失败（{type(error).__name__}），改用通用抓取",
                flush=True,
            )
    from services.smart_search.sources.web_fetch_source import WebFetchSource

    return await WebFetchSource()._fetch_one(url)
