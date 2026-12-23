"""课程封面：用平台的生图模型（系统身份，不扣用户积分）生成贴合内容的封面。

封面图中不放文字（标题由前端叠加），并禁止真人肖像、品牌标识、国旗与地图。
生成后压缩为 webp 存放在 ``DATA_DIR/daily_courses/covers``。
"""

from __future__ import annotations

import asyncio
import logging
import os
import tempfile
import time
from pathlib import Path

from config import DATA_DIR

logger = logging.getLogger(__name__)

COVERS_DIR = DATA_DIR / "daily_courses" / "covers"
COVER_WIDTH = 960

_SAFETY = (
    "No text, no letters, no words, no numbers, no captions, no watermark. "
    "No real people's faces, no celebrities, no brand logos, no national flags, "
    "no maps, no political or religious symbols, no violence."
)


def build_cover_prompt(scene: str, title: str) -> str:
    scene = (scene or "").strip() or f"An illustration that visually explains: {title}"
    return (
        f"Cover image for an online course. Visual concept: {scene} "
        "Composition: one clear focal subject, clean background, leave some calm space "
        "near the bottom for an overlaid title. Rich but harmonious colors, high detail, "
        f"landscape 3:2. {_SAFETY}"
    )


def _size_for(client) -> str:
    override = os.getenv("DAILY_COURSES_COVER_SIZE", "").strip()
    if override:
        return override
    return "1536x1024" if getattr(client, "backend", "") == "openai" else "1664*928"


def cover_path(filename: str) -> Path | None:
    """把库里存的文件名解析为绝对路径；防止路径穿越。"""
    if not filename or "/" in filename or "\\" in filename or filename.startswith("."):
        return None
    path = (COVERS_DIR / filename).resolve()
    if path.parent != COVERS_DIR.resolve() or not path.is_file():
        return None
    return path


def _compress(src: Path, course_id: str) -> str:
    from PIL import Image

    COVERS_DIR.mkdir(parents=True, exist_ok=True)
    name = f"{course_id}-{int(time.time())}.webp"
    with Image.open(src) as img:
        img = img.convert("RGB")
        if img.width > COVER_WIDTH:
            height = round(img.height * COVER_WIDTH / img.width)
            img = img.resize((COVER_WIDTH, height), Image.LANCZOS)
        img.save(COVERS_DIR / name, "WEBP", quality=82, method=4)
    return name


def _generate_sync(course_id: str, prompt: str) -> str:
    from services.image_factory import get_image_gen
    from services.llm_factory import SYSTEM_USER_ID

    client = get_image_gen(SYSTEM_USER_ID, with_quota=False, scene="daily_course")
    with tempfile.TemporaryDirectory() as tmp:
        raw = client.generate(
            prompt, output_dir=tmp, size=_size_for(client), timeout=240
        )
        return _compress(Path(raw), course_id)


async def generate_cover(course_id: str, scene: str, title: str) -> str:
    """生成封面并返回文件名；失败抛异常，由调用方降级（前端显示类别渐变底图）。"""
    prompt = build_cover_prompt(scene, title)
    return await asyncio.to_thread(_generate_sync, course_id, prompt)


def remove_cover(filename: str) -> None:
    path = cover_path(filename)
    if path:
        try:
            path.unlink()
        except OSError:
            logger.warning("删除旧封面失败: %s", filename)
