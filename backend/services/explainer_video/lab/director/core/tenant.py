"""Code2Video 多租户归属、积分预算上限与内容安全审核门禁。

- 每日课程后台调用（未传 ``user_id`` 或 ``user_id == SYSTEM_USER_ID``）：
  保持系统归属记账（``is_system=True, with_quota=False``），不改变既有每日课程行为。
- 面向普通用户调用（传入真实 ``user_id``）：
  1. 通过 ``ContextVar`` 将 ``user_id`` 透传至所有编剧/绘图/审片/看图模型调用；
  2. LLM 工厂自动走该用户 ``credit_wallet`` 余额校验与扣费；
  3. 叠加单片硬预算封顶（默认 ``EXPLAINER_USER_MAX_CREDITS=5000000``，即 5 元）；
  4. 在主题输入、返修意见与剧本字幕产出节点接入三层 ``ContentGuard`` 内容安全审核。
"""

from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Optional

from .... import VideoError
from ..render.sandbox import require_os_sandbox_for_user

logger = logging.getLogger(__name__)

SYSTEM_USER_ID = "__system__"
DEFAULT_USER_MAX_CREDITS = 5_000_000  # 5 元人民币（1,000,000 credits = 1 元）

_CURRENT_USER: ContextVar[Optional[str]] = ContextVar("explainer_user_id", default=None)


def current_user_id() -> str:
    """返回当前协程绑定的用户 ID；未绑定时回落系统保留账号。"""
    return _CURRENT_USER.get() or SYSTEM_USER_ID


def is_end_user(user_id: Optional[str] = None) -> bool:
    uid = user_id if user_id is not None else current_user_id()
    return bool(uid) and uid != SYSTEM_USER_ID


@contextmanager
def bind_user(user_id: Optional[str]):
    """在当前异步/同步上下文内绑定视频任务的计费与安全归属用户。"""
    effective = (user_id or "").strip() or SYSTEM_USER_ID
    token = _CURRENT_USER.set(effective)
    try:
        yield effective
    finally:
        _CURRENT_USER.reset(token)


def llm_billing_kwargs(user_id: Optional[str] = None) -> dict:
    """返回传给 ``services.llm_factory.create_openai_llm`` 的租户与计费参数。"""
    uid = (user_id or "").strip() or current_user_id()
    system = uid == SYSTEM_USER_ID
    return {
        "user_id": uid,
        "with_quota": not system,
        "is_system": system,
    }


def default_user_credit_cap() -> int:
    """单部用户视频的硬预算上限（credits）。"""
    raw = os.getenv("EXPLAINER_USER_MAX_CREDITS", str(DEFAULT_USER_MAX_CREDITS)).strip()
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_USER_MAX_CREDITS
    return max(0, value)


def enforce_user_preflight(user_id: Optional[str], total_caps: dict) -> dict:
    """普通用户启动视频任务前的安全沙箱、余额与单片预算收紧检查。"""
    if not is_end_user(user_id):
        return dict(total_caps)
    require_os_sandbox_for_user()
    from services.credit_quota import CreditsExceeded, assert_available, budget_credits

    try:
        assert_available(user_id, "llm")
    except CreditsExceeded as exc:
        raise VideoError(f"可用积分不足，无法启动视频生成：{exc}") from exc

    caps = dict(total_caps)
    candidates = []
    if caps.get("max_credits"):
        candidates.append(int(caps["max_credits"]))
    configured_cap = default_user_credit_cap()
    if configured_cap > 0:
        candidates.append(configured_cap)
    remaining = budget_credits(user_id)
    if remaining > 0:
        candidates.append(int(remaining))
    if candidates:
        caps["max_credits"] = min(candidates)
    return caps


def moderation_enabled(
    *, user_id: Optional[str] = None, explicit: Optional[bool] = None
) -> bool:
    if explicit is not None:
        return bool(explicit)
    if os.getenv("EXPLAINER_CONTENT_GUARD", "").strip().lower() in ("1", "true", "yes"):
        return True
    return is_end_user(user_id)


async def guard_input_text(
    text: str,
    *,
    user_id: Optional[str] = None,
    label: str = "输入内容",
    explicit: Optional[bool] = None,
) -> None:
    """使用平台三层 ContentGuard 审核用户主题或返修意见。"""
    if not moderation_enabled(user_id=user_id, explicit=explicit):
        return
    clean = (text or "").strip()
    if not clean:
        return
    from services.content_guard import get_content_guard

    guard = get_content_guard()
    result = await guard.check_input(clean)
    if not result.is_safe:
        uid = (user_id or "").strip() or current_user_id()
        try:
            guard.log_violation(uid, clean, result)
        except Exception:  # pylint: disable=broad-except
            logger.warning("记录视频内容安全审计日志失败", exc_info=True)
        reason = result.reason or "包含不符合安全规范的内容"
        raise VideoError(f"{label}未通过内容安全审核：{reason}")


async def guard_story_output(
    story: dict,
    *,
    user_id: Optional[str] = None,
    explicit: Optional[bool] = None,
) -> None:
    """审核生成剧本的标题、简介及所有镜头字幕。"""
    if not isinstance(story, dict) or not moderation_enabled(
        user_id=user_id, explicit=explicit
    ):
        return
    chunks: list[str] = []
    for key in ("title", "logline"):
        val = story.get(key)
        if isinstance(val, str) and val.strip():
            chunks.append(val.strip())
    for shot in story.get("shots") or []:
        if not isinstance(shot, dict):
            continue
        for cap in shot.get("captions") or []:
            if not isinstance(cap, dict):
                continue
            for lang in ("zh", "en"):
                val = cap.get(lang)
                if isinstance(val, str) and val.strip():
                    chunks.append(val.strip())
    combined = "\n".join(chunks)
    if not combined:
        return
    await guard_input_text(
        combined,
        user_id=user_id,
        label="生成的视频剧本与字幕",
        explicit=True,
    )
