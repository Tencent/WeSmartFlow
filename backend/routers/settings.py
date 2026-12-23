"""
系统设置路由
GET  /api/settings               → 返回所有配置项（敏感字段脱敏）
POST /api/settings               → 批量保存配置项（按接口约定校验成套配置）
POST /api/settings/test          → 测试 LLM 配置；带请求体时测试候选值，通过才保存
POST /api/settings/test-tavily   → 测试搜索配置（同上）
POST /api/settings/test-image    → 测试图像生成配置（同上）
POST /api/settings/test-tts      → 测试语音合成配置（同上）

“测试并保存”：请求体是表单里的候选值。测试在 ``override_settings`` 下进行，
走与真实调用完全相同的工厂链路；只有测试通过才写库，失败不改动已保存的配置。
密钥字段留空表示沿用已保存的值；其余字段以请求体为准（空串即清除）。
"""

from __future__ import annotations

import logging
from typing import Callable, Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel

from database import (
    get_all_settings,
    get_setting,
    override_settings,
    set_settings_batch,
)
from dependencies import get_current_user
from utils.log_safe import safe_log

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/settings", tags=["settings"])

# 敏感字段：返回给前端时脱敏
_SENSITIVE_KEYS = {"llm_api_key", "tavily_api_key", "img_api_key", "tts_api_key"}


def _mask(key: str, value: str) -> str:
    """敏感字段只返回前4位 + *** 或空字符串。"""
    if key not in _SENSITIVE_KEYS or not value:
        return value
    return value[:4] + "***" if len(value) > 4 else "***"


class SettingsSaveRequest(BaseModel):
    llm_api_key: str | None = None
    llm_base_url: str | None = None
    llm_model: str | None = None
    tavily_api_key: str | None = None
    img_api_key: str | None = None
    img_base_url: str | None = None
    img_model: str | None = None
    tts_api_key: str | None = None
    tts_base_url: str | None = None
    tts_model: str | None = None
    tts_voice: str | None = None


# 每组配置成套生效（与各工厂的取值口径一致）；第一个字段是该组的 Key
_GROUPS: dict[str, tuple[str, ...]] = {
    "llm": ("llm_api_key", "llm_base_url", "llm_model"),
    "search": ("tavily_api_key",),
    "image": ("img_api_key", "img_base_url", "img_model"),
    "tts": ("tts_api_key", "tts_base_url", "tts_model", "tts_voice"),
}
_BASE_URL_FIELD = {
    "llm": "llm_base_url",
    "image": "img_base_url",
    "tts": "tts_base_url",
}


def _is_http_url(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def validate_group(group: str, cfg: dict[str, str]) -> Optional[str]:
    """按我们的接口约定校验一组用户配置，返回错误信息（None 表示合法）。

    * AI 模型：OpenAI 兼容 Chat Completions（需支持 Function Calling），
      Key / Base URL / 模型三项必须同时填写。
    * 联网搜索：Tavily 官方接口，只需 Key。
    * 图像生成：Key 与 Base URL 必填，模型可选。
    * 语音合成：只填 Key 走 DashScope qwen3-tts；使用 OpenAI 兼容
      ``/audio/speech`` 时 Base URL 与模型必须同时填写。
    * 不填 Key 即使用平台配置，此时其余字段必须为空，避免与平台配置混用。
    """
    key_field = _GROUPS[group][0]
    if not cfg.get(key_field):
        if any(cfg.get(k) for k in _GROUPS[group][1:]):
            return "未填写 API Key 时其余字段需留空（将使用平台默认配置）"
        return None
    base_url = cfg.get(_BASE_URL_FIELD.get(group, ""), "")
    if base_url and not _is_http_url(base_url):
        return "Base URL 需为 http(s) 地址，例如 https://api.openai.com/v1"
    if group == "llm" and not (base_url and cfg.get("llm_model")):
        return "使用自己的模型需同时填写 API Key、Base URL 和模型名称"
    if group == "image" and not base_url:
        return "使用自己的图像生成服务需同时填写 API Key 和 Base URL"
    if group == "tts":
        if bool(base_url) != bool(cfg.get("tts_model")):
            return "使用 OpenAI 兼容语音服务需同时填写 Base URL 和模型名称"
        if cfg.get("tts_voice") and not base_url:
            return "默认音色仅用于 OpenAI 兼容语音服务，请同时填写 Base URL 和模型名称"
    return None


def _saved_group(user_id: str, group: str) -> dict[str, str]:
    return {k: (get_setting(user_id, k) or "").strip() for k in _GROUPS[group]}


def _candidate(
    user_id: str, group: str, body: Optional[SettingsSaveRequest]
) -> tuple[dict[str, str], bool]:
    """合并已保存值与表单候选值，返回 (候选配置, 是否有改动)。"""
    saved = _saved_group(user_id, group)
    if body is None:
        return saved, False
    data = body.model_dump()
    cand = dict(saved)
    for k in _GROUPS[group]:
        value = data.get(k)
        if value is None:
            continue
        value = value.strip()
        if k in _SENSITIVE_KEYS and not value:
            continue  # 密钥留空 = 沿用已保存的值
        cand[k] = value
    return cand, cand != saved


def _test_and_save(
    user_id: str,
    group: str,
    body: Optional[SettingsSaveRequest],
    run: Callable[[str], dict],
) -> dict:
    """在候选配置下运行测试；通过且有改动时才保存。"""
    cand, changed = _candidate(user_id, group, body)
    error = validate_group(group, cand)
    if error:
        return {"ok": False, "error": error, "saved": False}
    with override_settings(user_id, cand):
        result = run(user_id)
    saved = bool(result.get("ok")) and changed
    if saved:
        set_settings_batch(user_id, cand)
    return {**result, "saved": saved}


@router.get("/features")
def get_features(user_id: str = Depends(get_current_user)):
    """查询各功能当前是否可用（issue #62/#103）。

    返回示例:
    {"llm": true, "search": false, "image": true, "tts": true}

    判定规则：用户自配 key 或环境变量配置了平台 key 即视为可用；
    未配置的功能前端应禁用入口并标注原因，而不是点击后报错。
    """
    import os

    from services.image_factory import is_image_configured
    from services.search_factory import is_search_configured
    from services.tts_factory import is_tts_configured

    def _llm_ready() -> bool:
        # 与 get_llm 同口径：用户填了自己的 Key，就必须同时有 Base URL 与模型，
        # 否则调用会直接报错（不会回退到平台 Key，避免把用户 Key 发往平台网关）
        if get_setting(user_id, "llm_api_key"):
            return bool(
                get_setting(user_id, "llm_base_url")
                and get_setting(user_id, "llm_model")
            )
        return bool(os.getenv("LLM_API_KEY", ""))

    return {
        "llm": _llm_ready(),
        "search": is_search_configured(user_id),
        # 图像生成需 Key 与 Base URL 同时配置，与 get_image_gen 的守卫同口径
        "image": is_image_configured(user_id),
        # 语音合成：用户自配 Key、平台 TTS_* 或平台 DashScope Key（本机 say 仅兜底）
        "tts": is_tts_configured(user_id),
    }


@router.get("")
def get_settings(user_id: str = Depends(get_current_user)):
    """返回当前用户的所有配置项，敏感字段脱敏。"""
    raw = get_all_settings(user_id)
    return {k: _mask(k, v) for k, v in raw.items()}


@router.post("")
def save_settings(body: SettingsSaveRequest, user_id: str = Depends(get_current_user)):
    """批量保存当前用户的配置项，None 字段跳过（不覆盖）。

    不做连通性测试（Web 设置页走“测试并保存”）；但涉及的每组配置都要
    符合接口约定，不完整的组整体拒绝，避免存下注定报错的配置。
    """
    updates: dict[str, str] = {}
    for key, value in body.model_dump().items():
        if value is not None:
            updates[key] = value.strip()
    for group, keys in _GROUPS.items():
        if not set(keys) & set(updates):
            continue
        merged = {
            **_saved_group(user_id, group),
            **{k: updates[k] for k in keys if k in updates},
        }
        error = validate_group(group, merged)
        if error:
            raise HTTPException(status_code=400, detail=error)
    if updates:
        set_settings_batch(user_id, updates)
    return {"ok": True, "updated": list(updates.keys())}


@router.post("/test")
def test_llm(
    body: Optional[SettingsSaveRequest] = Body(None),
    user_id: str = Depends(get_current_user),
):
    """测试 LLM 配置（发送一条最小请求）；带候选值时通过才保存。"""
    return _test_and_save(user_id, "llm", body, _run_llm_test)


def _run_llm_test(user_id: str) -> dict:
    try:
        from services.llm_factory import get_llm

        llm = get_llm(user_id, scene="system")
        resp = llm.think(
            [{"role": "user", "content": "reply with the single word: ok"}],
            config={"max_tokens": 10},
        )
        # 检查 finish_reason / is_error，避免把错误内容当成成功回复
        if resp.finish_reason == "error" or getattr(resp, "is_error", False):
            error_msg = (
                resp.metadata.get("error_message", resp.content)
                if resp.metadata
                else resp.content
            )
            return {"ok": False, "error": error_msg}
        return {"ok": True, "reply": resp.content.strip()}
    except Exception as e:  # pylint: disable=broad-except
        logger.exception("LLM 测试异常 (user=%s), error: %s", safe_log(user_id), str(e))
        return {"ok": False, "error": "LLM 测试失败"}


@router.post("/test-image")
def test_image_gen(
    body: Optional[SettingsSaveRequest] = Body(None),
    user_id: str = Depends(get_current_user),
):
    """测试图像生成（真正生成一张图片并返回 base64）；带候选值时通过才保存。

    走 services/image_factory 工厂，确保测试链路与实际生成链路完全一致
    （额度拦截 + 记账同步生效）。
    """
    return _test_and_save(user_id, "image", body, _run_image_test)


def _run_image_test(user_id: str) -> dict:
    try:
        import base64
        import tempfile
        from pathlib import Path

        from agent_core.tool.imagegen.base import ImageGenError
        from services.image_factory import get_image_gen, missing_image_config

        # 前置校验：与工厂同口径（成套取值），在调工厂前给出更友好的错误
        missing = missing_image_config(user_id)
        if missing:
            return {"ok": False, "error": f"未配置图像生成 {' / '.join(missing)}"}

        # 工厂产出已带额度检查 hook 的客户端
        client = get_image_gen(user_id, scene="media")
        with tempfile.TemporaryDirectory() as tmp_dir:
            try:
                image_path = client.generate(
                    prompt="A beautiful sunset over a calm ocean",
                    output_dir=tmp_dir,
                    size="512*512",
                    timeout=120,
                )
            except ImageGenError as e:
                return {"ok": False, "error": str(e)}

            path = Path(image_path)
            if not path.exists():
                return {"ok": False, "error": f"图片文件不存在: {path}"}

            image_b64 = base64.b64encode(path.read_bytes()).decode("utf-8")

        return {
            "ok": True,
            "reply": "图像生成成功，API 配置正确",
            "image": f"data:image/png;base64,{image_b64}",
        }

    except Exception as e:  # pylint: disable=broad-except
        logger.exception(
            "图像生成测试异常 (user=%s), error: %s", safe_log(user_id), str(e)
        )
        return {"ok": False, "error": "图像生成测试失败"}


@router.post("/test-tts")
def test_tts(
    body: Optional[SettingsSaveRequest] = Body(None),
    user_id: str = Depends(get_current_user),
):
    """测试语音合成（真正合成一小段语音）；带候选值时通过才保存。

    走 services/tts_factory 工厂，测试链路与实际合成链路一致
    （额度拦截 + 记账同步生效）。云端失败后回退到本机语音不算成功。
    """
    return _test_and_save(user_id, "tts", body, _run_tts_test)


def _run_tts_test(user_id: str) -> dict:
    try:
        import tempfile

        from services.tts_factory import get_tts, is_tts_configured

        if not is_tts_configured(user_id):
            return {
                "ok": False,
                "error": "未配置语音合成服务（填写 Key；使用 OpenAI 兼容服务时需同时填 Base URL 与模型）",
            }
        client = get_tts(user_id, scene="media")
        if client is None:
            return {"ok": False, "error": "语音合成配置不完整"}
        with tempfile.TemporaryDirectory() as tmp_dir:
            result = client.synthesize("你好，语音合成测试。", f"{tmp_dir}/test.wav")
        if not result.success:
            return {"ok": False, "error": result.error or "语音合成失败"}
        if result.backend == "macos-say":
            return {"ok": False, "error": "云端语音服务调用失败，已回退到本机语音"}
        return {
            "ok": True,
            "reply": f"语音合成成功（{result.backend}，{result.duration:.1f} 秒）",
        }
    except Exception as e:  # pylint: disable=broad-except
        logger.exception(
            "语音合成测试异常 (user=%s), error: %s", safe_log(user_id), str(e)
        )
        return {"ok": False, "error": "语音合成测试失败"}


@router.post("/test-tavily")
def test_tavily(
    body: Optional[SettingsSaveRequest] = Body(None),
    user_id: str = Depends(get_current_user),
):
    """测试搜索服务（发送一条最小搜索请求）；带候选值时通过才保存。

    走 services/search_factory 工厂，测试链路与实际搜索链路一致
    （额度拦截 + 记账同步生效）。
    """
    return _test_and_save(user_id, "search", body, _run_search_test)


def _run_search_test(user_id: str) -> dict:
    try:
        from agent_core.tool.search.base import SearchError
        from services.search_factory import get_search_client

        # 工厂产出已带额度检查 hook 的客户端
        client = get_search_client(user_id, scene="search")
        try:
            result = client.search("test", max_results=1)
        except SearchError as e:
            return {"ok": False, "error": str(e)}
        return {
            "ok": True,
            "reply": f"连接成功，返回 {len(result.results)} 条结果",
        }
    except Exception as e:  # pylint: disable=broad-except
        logger.exception(
            "搜索服务测试异常 (user=%s), error: %s", safe_log(user_id), str(e)
        )
        return {"ok": False, "error": "搜索服务测试失败"}
