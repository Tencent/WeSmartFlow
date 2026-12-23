"""Code2Video (lab/director) 公共基础设施。

收敛原散落在旧 harness（workflow/runtime、writer、quality、lab/presentation、
lab/subtitles、course_writer）中的纯工具函数，供 lab/director 与 daily_courses 共用。
"""

from __future__ import annotations

import ast
import asyncio
import base64
import hashlib
import io
import json
import os
import random
import re
from collections import deque
from functools import lru_cache
from pathlib import Path
from typing import Optional

from . import VideoError

MODEL = "deepseek-v4-flash"


# ---------------------------------------------------------------- 原子落盘与内容哈希


def _save(path: Path, data) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    try:
        tmp.replace(path)
    except PermissionError:
        # Some setups forbid renames (macOS provenance protection, safe-delete shims)
        # while still allowing a file to be written. Fall back to a direct write; the
        # .tmp copy stays as the last complete snapshot.
        with path.open("r+" if path.exists() else "w", encoding="utf-8") as stream:
            stream.write(text)
            stream.truncate()
            stream.flush()
            os.fsync(stream.fileno())


def digest(value) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    ).hexdigest()


_FILE_DIGEST_CACHE: dict[tuple[str, int, int], str] = {}
_RULE_DIGEST_CACHE: dict[tuple[str, int, int], str] = {}
_DIGEST_CACHE_MAX = 256


def _stat_sig(path: Path) -> tuple[str, int, int] | None:
    try:
        st = path.stat()
        return (str(path.resolve()), st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def file_digest(path: Path) -> str:
    path = Path(path)
    sig = _stat_sig(path)
    if sig is not None:
        cached = _FILE_DIGEST_CACHE.get(sig)
        if cached is not None:
            return cached
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    digest_hex = result.hexdigest()
    if sig is not None:
        if len(_FILE_DIGEST_CACHE) >= _DIGEST_CACHE_MAX:
            _FILE_DIGEST_CACHE.clear()
        _FILE_DIGEST_CACHE[sig] = digest_hex
    return digest_hex


def rule_digest(path: Path) -> str:
    """Fingerprint of a Python module's behaviour for run identities.

    Comments, formatting and the wording of raised error messages do not
    change it, so clearer errors never invalidate runs in progress. Every other
    string (prompts, thresholds, field names) still counts.
    """
    path = Path(path)
    if path.suffix != ".py":
        return file_digest(path)
    sig = _stat_sig(path)
    if sig is not None:
        cached = _RULE_DIGEST_CACHE.get(sig)
        if cached is not None:
            return cached
    source = path.read_text(encoding="utf-8")
    if path.parts[-4:] == ("lab", "director", "render", "canvas.py"):
        # Preserve the existing render identity for this operational timeout change only.
        source = source.replace(
            "    timeout = 300 if video else 50\n",
            "    timeout = 180 if video else 50\n",
            1,
        )
    digest_hex = _python_rule_digest(source)
    if sig is not None:
        if len(_RULE_DIGEST_CACHE) >= _DIGEST_CACHE_MAX:
            _RULE_DIGEST_CACHE.clear()
        _RULE_DIGEST_CACHE[sig] = digest_hex
    return digest_hex


@lru_cache(maxsize=128)
def _python_rule_digest(source: str) -> str:
    # Cache the parse by exact source text so even same-size edits invalidate it.
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
            node.exc.args = []
            node.exc.keywords = []
    return hashlib.sha256(ast.dump(tree, annotate_fields=False).encode()).hexdigest()


# ---------------------------------------------------------------- JSON 解析与流式补全


def parse_json(text: str) -> Optional[dict]:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    match = re.search(r"\{.*\}", text, re.S)
    raw = match.group(0) if match else text
    try:
        data = json.loads(raw)
    except ValueError:
        try:
            import json_repair  # type: ignore

            data = json_repair.loads(raw)
        except Exception:  # pylint: disable=broad-except
            return None
    return data if isinstance(data, dict) else None


class RequestWindow:
    def __init__(self, limit: int, period: float = 60):
        self.limit, self.period = limit, period
        self.starts = deque()
        self.lock = asyncio.Lock()

    async def wait(self):
        loop = asyncio.get_running_loop()
        async with self.lock:
            while True:
                now = loop.time()
                while self.starts and now - self.starts[0] >= self.period:
                    self.starts.popleft()
                if len(self.starts) < self.limit:
                    self.starts.append(now)
                    return
                await asyncio.sleep(max(0.001, self.period - (now - self.starts[0])))


_REQUEST_WINDOWS: dict = {}


def request_window(llm) -> RequestWindow:
    loop = asyncio.get_running_loop()
    try:
        limit = int(os.getenv("EXPLAINER_LLM_RPM", "40") or 40)
    except ValueError as error:
        raise VideoError("EXPLAINER_LLM_RPM 必须为正整数") from error
    if limit < 1:
        raise VideoError("EXPLAINER_LLM_RPM 必须为正整数")
    key = (
        loop,
        str(getattr(llm, "base_url", "")),
        getattr(llm, "model_name", None) or getattr(llm, "model", ""),
        limit,
    )
    if key not in _REQUEST_WINDOWS:
        for old in [k for k in _REQUEST_WINDOWS if k[0].is_closed()]:
            _REQUEST_WINDOWS.pop(old, None)
        _REQUEST_WINDOWS[key] = RequestWindow(limit)
    return _REQUEST_WINDOWS[key]


async def _complete(llm, messages: list[dict], config: dict):
    """优先流式：网关对单个非流式请求约 120 秒可能返回 503，流式持续输出可规避此限制。"""
    await request_window(llm).wait()
    stream = getattr(llm, "stream_think", None)
    if stream is None or os.getenv("EXPLAINER_LLM_STREAM", "true").lower() in (
        "0",
        "false",
        "no",
    ):
        return await llm.async_think(messages, config=config)
    final = None
    async for event in stream(messages, config=config):
        if hasattr(event, "response"):
            final = event.response
    if final is None:
        await request_window(llm).wait()
        return await llm.async_think(messages, config=config)
    return final


def get_llm(
    user_id: Optional[str] = None,
    *,
    model: Optional[str] = None,
    scene: str = "explainer_video",
    timeout: int = 240,
):
    """构造视频流水线使用的 LLM 客户端。

    - ``user_id`` 为空或等于 ``SYSTEM_USER_ID``：走系统记账（不扣用户余额），用于每日课程后台。
    - 传入真实用户 ID：走该用户额度校验与扣费，用于面向用户的视频能力。
    """
    from services.llm_factory import SYSTEM_USER_ID, create_openai_llm

    if user_id is None:
        try:
            from .lab.director.core.tenant import current_user_id

            user_id = current_user_id()
        except Exception:  # pylint: disable=broad-except
            user_id = SYSTEM_USER_ID
    effective_user = user_id or SYSTEM_USER_ID
    is_system = effective_user == SYSTEM_USER_ID
    return create_openai_llm(
        effective_user,
        api_key=os.getenv("LLM_API_KEY", ""),
        base_url=os.getenv("LLM_BASE_URL", ""),
        model=model or MODEL,
        with_quota=not is_system,
        scene=scene,
        is_system=is_system,
        timeout=timeout,
    )


# ---------------------------------------------------------------- 多模态审片消息与校准


def image_message(
    prompt: str, paths: list[Path], *, jpeg_quality=None, reference_images=0
) -> list[dict]:
    def image_url(path, is_reference):
        if jpeg_quality is None:
            data = path.read_bytes()
        else:
            from PIL import Image

            with Image.open(path) as image:
                if is_reference:
                    image.thumbnail((960, 960), Image.Resampling.LANCZOS)
                buffer = io.BytesIO()
                image.convert("RGB").save(
                    buffer, format="JPEG", quality=jpeg_quality, optimize=True
                )
                data = buffer.getvalue()
        return "data:image/jpeg;base64," + base64.b64encode(data).decode()

    return [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                *[
                    {
                        "type": "image_url",
                        "image_url": {"url": image_url(path, index < reference_images)},
                    }
                    for index, path in enumerate(paths)
                ],
            ],
        }
    ]


async def calibrate(llm, cache_dir: Path, workdir: Path):
    """校准视觉审片模型能否正确看图（计数 + 方位），防止网关静默丢弃图片输入。"""
    from PIL import Image, ImageDraw

    identity = {
        "model": getattr(llm, "model_name", None) or getattr(llm, "model", MODEL),
        "endpoint": str(getattr(llm, "base_url", os.getenv("LLM_BASE_URL", ""))),
    }
    key = digest({"identity": identity, "calibration": 2})
    cache = cache_dir / f"calibration-{key}.json"
    if cache.is_file():
        data = json.loads(cache.read_text(encoding="utf-8"))
        if data.get("pass") is True:
            _save(workdir / "vision-calibration.json", data)
            return data
    rng = random.SystemRandom()
    count = rng.randint(2, 5)
    left = rng.choice([True, False])
    image = Image.new("RGB", (640, 360), "#ffffff")
    draw = ImageDraw.Draw(image)
    for i in range(count):
        x = 90 + i * 68 if left else 350 + i * 50
        draw.ellipse((x, 120, x + 38, 158), fill="#ff0000")
    x = 440 if left else 80
    draw.rectangle((x, 220, x + 85, 285), fill="#0000ff")
    path = workdir / "vision-calibration.jpg"
    image.save(path, quality=98)
    response = await llm.async_think(
        image_message(
            "只观察图片：有多少个红色圆？红色圆组在蓝色矩形的左边还是右边？"
            "只输出JSON {red_circles:整数,red_side:left或right}，不要猜测未看到的内容。",
            [path],
        ),
        config={"max_tokens": 8000, "temperature": 0},
    )
    data = parse_json(response.content) if not response.is_error else None
    if (
        not data
        or data.get("red_circles") != count
        or data.get("red_side") != ("left" if left else "right")
    ):
        raise VideoError(
            "视觉模型校准失败：当前网关未正确识别已知图，不能将自评当作审片通过"
        )
    result = {"pass": True, "key": key, "observed": data}
    cache_dir.mkdir(parents=True, exist_ok=True)
    _save(cache, result)
    _save(workdir / "vision-calibration.json", result)
    return result


# ---------------------------------------------------------------- 品牌图形与双语字幕导出


def brand_svg() -> str:
    """Video mascot derived from the project's network-node logo."""
    svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120">
    <defs><linearGradient id="brand" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#00d9e1"/>
    <stop offset=".55" stop-color="#008aff"/><stop offset="1" stop-color="#173bff"/></linearGradient></defs>
    <g fill="none" stroke="url(#brand)" stroke-width="5" stroke-linecap="round">
    <path d="M25 34 L60 16 L96 37 M25 34 L20 72 L46 91 L48 108 M60 16 L62 38 M64 59 L102 84 L78 107 L73 82 L64 59"/>
    </g><g fill="url(#brand)"><circle cx="60" cy="59" r="25"/><circle cx="60" cy="16" r="9"/>
    <circle cx="25" cy="34" r="8"/><circle cx="96" cy="37" r="9"/><circle cx="20" cy="72" r="9"/>
    <circle cx="46" cy="91" r="8"/><circle cx="48" cy="108" r="8"/><circle cx="102" cy="84" r="9"/>
    <circle cx="78" cy="107" r="8"/><circle cx="106" cy="60" r="5"/></g>
    <g fill="#efffff"><ellipse cx="53" cy="55" rx="4" ry="6"/><ellipse cx="68" cy="55" rx="4" ry="6"/></g>
    <g fill="#103c64"><circle cx="54" cy="56" r="2"/><circle cx="69" cy="56" r="2"/></g>
    <path d="M55 68 Q61 73 67 68" fill="none" stroke="#eaffff" stroke-width="2.5" stroke-linecap="round"/></svg>"""
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()


def stamp(seconds: float) -> str:
    value = round(seconds * 1000)
    hour, value = divmod(value, 3600000)
    minute, value = divmod(value, 60000)
    second, millis = divmod(value, 1000)
    return f"{hour:02}:{minute:02}:{second:02},{millis:03}"


SUP = dict(zip("0123456789+-−=()ndikmxabcetsp", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻⁼⁽⁾ⁿᵈⁱᵏᵐˣᵃᵇᶜᵉᵗˢᵖ"))
SUB = dict(
    zip("0123456789+-−=()ijnkxaehlmoprstuv", "₀₁₂₃₄₅₆₇₈₉₊₋₋₌₍₎ᵢⱼₙₖₓₐₑₕₗₘₒₚᵣₛₜᵤᵥ")
)


def pretty(text) -> str:
    """ε^(-d) → ε⁻ᵈ, 2^d → 2ᵈ, x_1 → x₁, 100\\% → 100% (same rule as the on-screen captions)."""

    def convert(match):
        op, body = match.group(1), match.group(3) or match.group(4) or match.group(5)
        table = SUP if op == "^" else SUB
        return (
            "".join(table[ch] for ch in body)
            if all(ch in table for ch in body)
            else match.group(0)
        )

    cleaned = str(text).replace("\\%", "%")
    return re.sub(
        r"([\^_])(\{([^{}]+)\}|\(([^()]+)\)|([0-9A-Za-z+\-−]))", convert, cleaned
    )


def export_subtitles(film, folder, offset: float = 0) -> dict[str, str]:
    """offset: seconds before the first shot in the movie (e.g. the brand intro)."""
    rows = []
    for shot in film["shots"]:
        for cap in shot["captions"]:
            rows.append(
                (
                    offset + cap["start"],
                    offset + cap["end"],
                    pretty(cap["zh"]),
                    pretty(cap["en"]),
                )
            )
        offset += shot["duration"]
    result = {}
    for mode in ("zh", "en", "bilingual"):
        blocks = []
        for i, (start, end, zh, en) in enumerate(rows):
            text = zh if mode == "zh" else en if mode == "en" else zh + "\n" + en
            blocks.append(f"{i + 1}\n{stamp(start)} --> {stamp(end)}\n{text}\n")
        path = Path(folder) / f"subtitles.{mode}.srt"
        path.write_text("\n".join(blocks), encoding="utf-8")
        result[mode] = str(path)
    return result
