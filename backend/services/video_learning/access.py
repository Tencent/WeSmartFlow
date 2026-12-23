"""视频学习灰度控制与规格定义。

环境变量：
- ``VIDEO_LEARNING_ENABLED``：总开关（默认 ``true``；设为 ``false`` / ``0`` 关闭入口与接口）
- ``VIDEO_LEARNING_ALLOWLIST``：逗号分隔的 ``user_id`` 或邮箱白名单；留空表示对所有登录用户开放
"""

from __future__ import annotations

import os
from typing import Any

from database import get_db
from services.explainer_video.lab.director.core.tenant import default_user_credit_cap
from services.explainer_video.lab.director.render.sandbox import sandbox_status

VIDEO_SESSION_PREFIX = "[AI视频]"

MODE_SPECS: dict[str, dict[str, Any]] = {
    "micro": {
        "id": "micro",
        "label": "15秒极速微动画",
        "description": "单镜 15 秒聚焦 1 个核心机制，带 AI 视觉自检与中英字幕，速度快、质量更稳、可一句话反复微调",
        "production": {"film_seconds": [14, 20], "shots": [1, 1]},
        "est_minutes": "30–90 秒",
        "est_yuan": "0.05–0.15 元",
        "default_max_credits": 800_000,
    },
    "quick": {
        "id": "quick",
        "label": "精讲快片",
        "description": "约 45–65 秒、3–4 个镜头，两阶段并发生成与 AI 看图自修，系统讲透机制且出片快、成功率高",
        "production": {
            "film_seconds": [45, 65],
            "shots": [3, 4],
            "shot_seconds": [12, 18],
        },
        "est_minutes": "2–5 分钟",
        "est_yuan": "0.15–0.4 元",
        "default_max_credits": 1_500_000,
    },
    "long": {
        "id": "long",
        "label": "长镜头精讲片（推荐）",
        "description": "约 100–120 秒、5 个 20–24 秒长镜头，支持 3D 跨学科动画与完整因果展开，速度快且成功率高",
        "production": {
            "film_seconds": [100, 120],
            "shots": [5, 5],
            "shot_seconds": [20, 24],
        },
        "est_minutes": "4–7 分钟",
        "est_yuan": "0.2–0.5 元",
        "default_max_credits": 2_200_000,
    },
    "deep": {
        "id": "deep",
        "label": "超长深度研片",
        "description": "约 120–150 秒、5–7 个镜头，多轮导演智能体精雕细琢（耗时较长、积分较高，日常推荐「长镜头精讲片」）",
        "production": {"film_seconds": [120, 150], "shots": [5, 7]},
        "est_minutes": "25–60 分钟",
        "est_yuan": "3–5 元",
        "default_max_credits": 5_000_000,
        "advanced": True,
    },
}

STYLE_SPECS: dict[str, dict[str, str]] = {
    "auto": {
        "id": "auto",
        "label": "跟随我的学习画像",
        "hint": "自动按你的画像与知识大脑定制",
    },
    "intuitive": {
        "id": "intuitive",
        "label": "直观类比优先",
        "hint": "多用生活/几何直觉，减少繁复符号",
    },
    "rigorous": {
        "id": "rigorous",
        "label": "硬核推导优先",
        "hint": "强调精确定义、公式推导与边界条件",
    },
}

GENRE_SPECS: dict[str, dict[str, str]] = {
    "concept": {
        "id": "concept",
        "label": "知识原理解讲",
        "hint": "现象 → 核心机制 → 规律 → 结论，适合概念与跨学科原理",
    },
    "problem": {
        "id": "problem",
        "label": "经典题目拆解",
        "hint": "悬念读题 → 直觉陷阱 → 破局视角 → Python 验算 → 答案揭晓（适合智力题/概率题/面试题）",
    },
}


def is_enabled() -> bool:
    raw = os.getenv("VIDEO_LEARNING_ENABLED", "true").strip().lower()
    return raw not in ("0", "false", "no", "off")


def _allowlist() -> set[str]:
    raw = os.getenv("VIDEO_LEARNING_ALLOWLIST", "").strip()
    if not raw:
        return set()
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


def _user_email(user_id: str) -> str:
    try:
        with get_db() as conn:
            row = conn.execute(
                "SELECT email FROM users WHERE id=?", (user_id,)
            ).fetchone()
        return (row["email"] or "").strip().lower() if row else ""
    except Exception:  # pylint: disable=broad-except
        return ""


def can_access(user_id: str) -> tuple[bool, str]:
    if not is_enabled():
        return False, "个性化视频学习功能当前未开放"
    allow = _allowlist()
    if not allow:
        return True, ""
    uid = (user_id or "").strip().lower()
    if uid in allow:
        return True, ""
    email = _user_email(user_id)
    if email and email in allow:
        return True, ""
    return False, "个性化视频学习当前处于灰度内测阶段，暂未对当前账号开放"


def access_status(user_id: str) -> dict[str, Any]:
    allowed, reason = can_access(user_id)
    return {
        "enabled": is_enabled(),
        "allowed": allowed,
        "reason": reason,
        "default_mode": "micro",
        "modes": [
            MODE_SPECS["micro"],
            MODE_SPECS["quick"],
            MODE_SPECS["long"],
            MODE_SPECS["deep"],
        ],
        "micro_mode": MODE_SPECS["micro"],
        "styles": list(STYLE_SPECS.values()),
        "genres": list(GENRE_SPECS.values()),
        "max_credits_per_video": default_user_credit_cap(),
        "sandbox": sandbox_status(),
    }
