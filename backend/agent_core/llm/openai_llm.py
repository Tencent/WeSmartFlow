# -*- coding: utf-8 -*-
"""标准 OpenAI API 实现。

使用 openai.OpenAI / openai.AsyncOpenAI 客户端调用标准 OpenAI 兼容接口，
通过 LLM_API_KEY 鉴权，支持任何 OpenAI 兼容的 API 端点（如 OpenAI 官方、
Azure OpenAI、vLLM、Ollama 等）。
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
import os
import random
import threading
import time
import math
import weakref
from email.utils import parsedate_to_datetime
from typing import Any, AsyncGenerator, Dict, List, Optional
from urllib.parse import urlparse

from openai import AsyncOpenAI, OpenAI

from .base import (
    BaseLLM,
    LLMResponse,
    StreamChunkEvent,
    StreamEvent,
    StreamFinishEvent,
    ToolCallDeltaEvent,
    ToolCallRequest,
)

_REAL_OPENAI_CLS = OpenAI
_REAL_ASYNC_OPENAI_CLS = AsyncOpenAI

_CLIENT_POOL_MAX = 32
_SYNC_CLIENT_LOCK = threading.Lock()
_SYNC_CLIENT_POOL: OrderedDict[tuple[str, str, float], OpenAI] = OrderedDict()

# Per-event-loop cache for AsyncOpenAI so clients reuse HTTP/2 & TLS keep-alive
# pools within a running loop without ever leaking across closed test loops.
_ASYNC_CLIENT_POOLS: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, OrderedDict[tuple[str, str, float], AsyncOpenAI]]" = weakref.WeakKeyDictionary()


def close_cached_clients() -> None:
    """Close all cached synchronous OpenAI clients (for clean shutdown)."""
    with _SYNC_CLIENT_LOCK:
        clients = list(_SYNC_CLIENT_POOL.values())
        _SYNC_CLIENT_POOL.clear()
    for client in clients:
        try:
            client.close()
        except Exception:  # pylint: disable=broad-except
            pass


async def aclose_cached_clients() -> None:
    """Close cached AsyncOpenAI clients bound to the current event loop (and sync pool)."""
    close_cached_clients()
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    pool = _ASYNC_CLIENT_POOLS.pop(loop, None)
    if not pool:
        return
    for client in list(pool.values()):
        try:
            await client.close()
        except Exception:  # pylint: disable=broad-except
            pass


# ---------------------------------------------------------------------------
# 内部工具函数
# ---------------------------------------------------------------------------


def _retry_after_seconds(value) -> Optional[float]:
    if value is None:
        return None
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        try:
            when = parsedate_to_datetime(value)
            if when.tzinfo is None:
                return None
            seconds = max(0.0, when.timestamp() - time.time())
        except (TypeError, ValueError, OverflowError, OSError):
            return None
    return seconds if math.isfinite(seconds) and seconds >= 0 else None


def _error_diagnostics(exc: Exception) -> Dict[str, Any]:
    """Retain safe transport evidence without credentials or request bodies."""
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", {}) or {}
    result: Dict[str, Any] = {"exception_type": type(exc).__name__}
    status = getattr(exc, "status_code", None) or getattr(response, "status_code", None)
    if status is not None:
        result["http_status"] = status
    if status == 429:
        retry_after = _retry_after_seconds(headers.get("retry-after"))
        if retry_after is not None:
            result["retry_after_seconds"] = retry_after
    content_type = headers.get("content-type")
    if content_type:
        result["content_type"] = content_type
    request_id = getattr(exc, "request_id", None)
    if not request_id:
        request_id = next(
            (
                headers.get(key)
                for key in ("x-request-id", "x-tc-requestid", "x-trace-id", "trace-id")
                if headers.get(key)
            ),
            None,
        )
    if request_id:
        result["provider_request_id"] = request_id
    # The SDK often reduces DNS/TLS/socket/protocol failures to "Connection
    # error.". Keep typed causes, never exception messages that may contain
    # proxy credentials, request URLs or headers.
    causes = []
    seen = {id(exc)}
    cause = exc.__cause__ or exc.__context__
    while cause is not None and id(cause) not in seen and len(causes) < 8:
        seen.add(id(cause))
        row = {"exception_type": type(cause).__name__}
        for key in ("errno", "winerror", "verify_code"):
            value = getattr(cause, key, None)
            if isinstance(value, int):
                row[key] = value
        causes.append(row)
        cause = cause.__cause__ or cause.__context__
    if causes:
        result["cause_chain"] = causes
    return result


def _is_official_openai_endpoint(base_url: Optional[str]) -> bool:
    """判断 base_url 是否指向官方 OpenAI API 端点。

    - base_url 为空（未配置）时，openai SDK 默认走官方端点，视为 True。
    - 否则解析 URL，仅当 hostname 严格等于 `api.openai.com` 或其子域时才认为是官方。
    使用 hostname 精确匹配是为了避免 `"openai.com" in url` 这种子串校验被绕过
    （例如 https://evil.com/openai.com/x、https://api.openai.com.evil.io）。
    """
    if not base_url:
        return True
    try:
        host = (urlparse(base_url).hostname or "").lower()
    except Exception:
        return False
    return host == "api.openai.com" or host.endswith(".api.openai.com")


def _supports_reasoning_effort(model_name: str, value: Any) -> bool:
    """判断模型是否接受给定的 reasoning_effort 取值。

    各家对该参数的支持差异很大，传错会直接 400：
      - OpenAI o1/o3 系列：只接受 "low" / "medium" / "high"，不接受 "none"
      - DeepSeek V4 / R 系列：接受 "none"，用于完全关闭推理过程
      - 其他模型（gpt-4o、qwen 等）：不认识该参数

    Args:
        model_name: 模型名
        value: 期望传入的 reasoning_effort 值

    Returns:
        True 表示可以安全传递，False 表示应剔除。
    """
    m = (model_name or "").lower()
    if m.startswith(("o1", "o3")):
        return value in ("low", "medium", "high")
    if "deepseek-v4" in m or "deepseek-r" in m or "deepseek-reasoner" in m:
        return True
    return False


def _normalize_params(model_name: str, config: Dict[str, Any]) -> Dict[str, Any]:
    """过滤并规范化传给 OpenAI API 的额外参数。

    - 移除值为 None 的键
    - 部分模型（o1/o3 系列）不支持 temperature / top_p，自动剔除
    - reasoning_effort 仅在模型确实支持该取值时保留，避免 400
    """
    # o1/o3 系列不支持 temperature、top_p、presence_penalty、frequency_penalty
    _o_series = model_name.startswith(("o1", "o3"))
    _unsupported = (
        {"temperature", "top_p", "presence_penalty", "frequency_penalty"}
        if _o_series
        else set()
    )

    if "reasoning_effort" in config and not _supports_reasoning_effort(
        model_name, config["reasoning_effort"]
    ):
        _unsupported.add("reasoning_effort")

    return {k: v for k, v in config.items() if v is not None and k not in _unsupported}


def _parse_tool_calls(raw_tool_calls: Any) -> List["ToolCallRequest"]:
    """将 OpenAI SDK 返回的 tool_calls 列表解析为 ToolCallRequest 列表。"""
    import json as _json

    if not raw_tool_calls:
        return []
    result = []
    for tc in raw_tool_calls:
        try:
            args_str = tc.function.arguments or "{}"
            try:
                arguments = _json.loads(args_str)
            except _json.JSONDecodeError:
                arguments = {"_raw": args_str}
            result.append(
                ToolCallRequest(
                    id=tc.id,
                    name=tc.function.name,
                    arguments=arguments,
                )
            )
        except Exception:  # pylint: disable=broad-except
            continue
    return result


def _extract_usage(raw: Any) -> Dict[str, Any]:
    """从 SDK 的 usage 对象提取计费所需字段。

    除基础三项外，还保留：
      - reasoning_tokens：推理模型的思考开销，常占 completion 的九成以上，
        单列以便评估 reasoning_effort 的优化收益
      - prompt_cache_hit/miss_tokens、cached_tokens：命中提示缓存的输入 token
        单价通常低一个数量级，不区分会显著高估成本

    各家字段命名不一（DeepSeek 平铺、OpenAI 嵌在 *_details 里），
    这里一并抽出，交由 services.pricing.normalize_usage 归一化。
    """
    if not raw:
        return {}

    usage: Dict[str, Any] = {
        "prompt_tokens": getattr(raw, "prompt_tokens", 0),
        "completion_tokens": getattr(raw, "completion_tokens", 0),
        "total_tokens": getattr(raw, "total_tokens", 0),
    }

    # DeepSeek 风格：平铺在 usage 上
    for key in ("prompt_cache_hit_tokens", "prompt_cache_miss_tokens"):
        val = getattr(raw, key, None)
        if val is not None:
            usage[key] = val

    # OpenAI 风格：嵌在 details 子对象里
    pd = getattr(raw, "prompt_tokens_details", None)
    if pd is not None:
        cached = getattr(pd, "cached_tokens", None)
        if cached is not None:
            usage["cached_tokens"] = cached

    cd = getattr(raw, "completion_tokens_details", None)
    if cd is not None:
        reasoning = getattr(cd, "reasoning_tokens", None)
        if reasoning is not None:
            usage["reasoning_tokens"] = reasoning

    # 少数实现直接平铺 reasoning_tokens
    if "reasoning_tokens" not in usage:
        val = getattr(raw, "reasoning_tokens", None)
        if val is not None:
            usage["reasoning_tokens"] = val

    # 网关会在 usage 里直接给出本次真实成本（美元）；保留下来，
    # 计费时优先使用，缺失才按 token 单价估算。
    cost_usd = getattr(raw, "cost_usd", None)
    if isinstance(cost_usd, (int, float)) and not isinstance(cost_usd, bool):
        if cost_usd > 0:
            usage["cost_usd"] = float(cost_usd)

    return usage


class OpenAILLM(BaseLLM):
    """标准 OpenAI API 的 LLM 实现，支持 Function Calling。

    通过 LLM_API_KEY + LLM_BASE_URL 鉴权，兼容所有 OpenAI 格式的 API。

    环境变量：
        LLM_API_KEY:   API 密钥（必需）
        LLM_BASE_URL:  API 端点（可选，默认 https://api.openai.com/v1）
        LLM_MODEL:     默认模型名（可选，默认 gpt-4o）
        LLM_TIMEOUT:   请求超时秒数（可选，默认 300）
        LLM_MAX_RETRIES:      最大重试次数（可选，默认 3）
        LLM_RETRY_BASE_DELAY: 重试基础延迟秒数（可选，默认 1.0）
        LLM_RETRY_MAX_DELAY:  重试最大延迟秒数（可选，默认 8.0）

    Example::

        llm = OpenAILLM("gpt-4o")
        resp = llm.think([{"role": "user", "content": "你好"}])
        print(resp.content)
    """

    RETRYABLE_STATUS_CODES = {408, 409, 425, 429, 500, 502, 503, 504}

    def __init__(
        self,
        model_name: Optional[str] = None,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: Optional[int] = None,
        max_retries: Optional[int] = None,
        retry_base_delay: Optional[float] = None,
        retry_max_delay: Optional[float] = None,
        before_call=None,
        **kwargs: Any,
    ):
        model_name = model_name or os.getenv("LLM_MODEL", "gpt-4o")
        api_key = api_key or os.getenv("LLM_API_KEY")
        base_url = base_url or os.getenv("LLM_BASE_URL")  # None 则使用 SDK 默认值
        timeout = (
            timeout if timeout is not None else int(os.getenv("LLM_TIMEOUT", "300"))
        )

        max_retries = (
            max_retries
            if max_retries is not None
            else int(os.getenv("LLM_MAX_RETRIES", "3"))
        )

        retry_base_delay = (
            retry_base_delay
            if retry_base_delay is not None
            else float(os.getenv("LLM_RETRY_BASE_DELAY", "1.0"))
        )

        retry_max_delay = (
            retry_max_delay
            if retry_max_delay is not None
            else float(os.getenv("LLM_RETRY_MAX_DELAY", "8.0"))
        )

        if not api_key:
            raise ValueError("api_key 必须被提供或通过环境变量 LLM_API_KEY 定义。")

        super().__init__(model_name, before_call=before_call, **kwargs)

        self.api_key = api_key
        self.base_url = base_url
        self.timeout = timeout
        self.max_retries = max(0, int(max_retries))
        self.retry_base_delay = max(0.0, float(retry_base_delay))
        self.retry_max_delay = max(self.retry_base_delay, float(retry_max_delay))

    # ------------------------------------------------------------------
    # 内部工具
    # ------------------------------------------------------------------

    def _client_kwargs(self) -> Dict[str, Any]:
        """客户端参数：超时显式下传；SDK 自带重试关闭，由本类重试循环统一负责，
        避免 SDK 2 次 × 外层 N 次的重试叠加导致一次调用卡住数分钟。"""
        kw: Dict[str, Any] = {
            "api_key": self.api_key,
            "timeout": self.timeout,
            "max_retries": 0,
        }
        if self.base_url:
            kw["base_url"] = self.base_url
        return kw

    def _make_client(self) -> OpenAI:
        """获取或复用同步 OpenAI 客户端（保持 TCP/TLS keep-alive 连接池）。"""
        if OpenAI is not _REAL_OPENAI_CLS:
            return OpenAI(**self._client_kwargs())
        key = (self.base_url or "", self.api_key or "", float(self.timeout))
        with _SYNC_CLIENT_LOCK:
            client = _SYNC_CLIENT_POOL.get(key)
            if client is not None:
                _SYNC_CLIENT_POOL.move_to_end(key)
                return client
            client = OpenAI(**self._client_kwargs())
            _SYNC_CLIENT_POOL[key] = client
            while len(_SYNC_CLIENT_POOL) > _CLIENT_POOL_MAX:
                _, evicted = _SYNC_CLIENT_POOL.popitem(last=False)
                try:
                    evicted.close()
                except Exception:  # pylint: disable=broad-except
                    pass
            return client

    def _make_async_client(self) -> AsyncOpenAI:
        """获取或复用绑定到当前事件循环的异步 OpenAI 客户端。"""
        if AsyncOpenAI is not _REAL_ASYNC_OPENAI_CLS:
            return AsyncOpenAI(**self._client_kwargs())
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return AsyncOpenAI(**self._client_kwargs())
        key = (self.base_url or "", self.api_key or "", float(self.timeout))
        pool = _ASYNC_CLIENT_POOLS.get(loop)
        if pool is None:
            pool = OrderedDict()
            _ASYNC_CLIENT_POOLS[loop] = pool
        client = pool.get(key)
        if client is not None:
            pool.move_to_end(key)
            return client
        client = AsyncOpenAI(**self._client_kwargs())
        pool[key] = client
        while len(pool) > _CLIENT_POOL_MAX:
            _, evicted = pool.popitem(last=False)
            try:
                loop.create_task(evicted.close())
            except Exception:  # pylint: disable=broad-except
                pass
        return client

    def _compute_retry_delay(
        self, attempt: int, exc: Optional[Exception] = None
    ) -> float:
        """指数退避 + 随机抖动；遇到 429 Retry-After 时尊重服务端建议（封顶 60s）。"""
        if exc is not None:
            diag = _error_diagnostics(exc)
            ra = diag.get("retry_after_seconds")
            if isinstance(ra, (int, float)) and ra > 0:
                return min(60.0, float(ra))
        delay = min(
            self.retry_max_delay, self.retry_base_delay * (2 ** max(attempt - 1, 0))
        )
        return delay * random.uniform(0.8, 1.2)

    def _is_retryable(self, exc: Exception) -> bool:
        """判断异常是否可重试。"""
        from openai import APIConnectionError, APIStatusError, APITimeoutError

        if isinstance(exc, (APITimeoutError, APIConnectionError)):
            return True
        if isinstance(exc, APIStatusError):
            return exc.status_code in self.RETRYABLE_STATUS_CODES
        msg = str(exc).lower()
        return any(
            kw in msg for kw in ("timeout", "rate limit", "temporarily unavailable")
        )

    def _build_kwargs(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]],
        tool_choice: Optional[Any],
        config: Dict[str, Any],
    ) -> Dict[str, Any]:
        """组装传给 OpenAI SDK 的参数字典。"""
        kw: Dict[str, Any] = {
            "model": self.model_name,
            "messages": messages,
            "timeout": self.timeout,
            **_normalize_params(self.model_name, dict(config)),
        }
        if tools:
            kw["tools"] = tools
        if tool_choice is not None:
            kw["tool_choice"] = tool_choice
        return kw

    @staticmethod
    def _to_llm_response(completion: Any, model_name: str, attempt: int) -> LLMResponse:
        """将 OpenAI CompletionResponse 转为 LLMResponse（纯函数，无副作用）。"""
        choice = completion.choices[0]
        message = choice.message
        tool_calls = _parse_tool_calls(getattr(message, "tool_calls", None))
        return LLMResponse(
            content=message.content or "",
            tool_calls=tool_calls,
            finish_reason=choice.finish_reason or "stop",
            usage=_extract_usage(completion.usage),
            metadata={"model": model_name, "attempts": attempt},
        )

    # ------------------------------------------------------------------
    # BaseLLM 接口实现
    # ------------------------------------------------------------------

    def think(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_choice: Optional[Any] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> LLMResponse:
        """同步调用标准 OpenAI API。"""
        self._fire_before_call()
        merged_config = {**self.default_config, **(config or {})}
        kw = self._build_kwargs(messages, tools, tool_choice, merged_config)
        total_attempts = self.max_retries + 1

        for attempt in range(1, total_attempts + 1):
            try:
                client = self._make_client()
                completion = client.chat.completions.create(**kw)
                return self._to_llm_response(completion, self.model_name, attempt)

            except Exception as exc:  # pylint: disable=broad-except
                retryable = self._is_retryable(exc)
                if attempt >= total_attempts or not retryable:
                    return LLMResponse(
                        content=f"Error: {exc}",
                        finish_reason="error",
                        metadata={
                            "error": True,
                            "error_message": str(exc),
                            "model": self.model_name,
                            "attempts": attempt,
                            "retryable": retryable,
                            **_error_diagnostics(exc),
                        },
                    )
                time.sleep(self._compute_retry_delay(attempt, exc))

        # 不应到达此处
        return LLMResponse(
            content="Error: unknown", finish_reason="error", metadata={"error": True}
        )

    async def async_think(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_choice: Optional[Any] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> LLMResponse:
        """异步调用标准 OpenAI API。"""
        import asyncio

        await self._async_fire_before_call()
        merged_config = {**self.default_config, **(config or {})}
        kw = self._build_kwargs(messages, tools, tool_choice, merged_config)
        total_attempts = self.max_retries + 1

        for attempt in range(1, total_attempts + 1):
            try:
                client = self._make_async_client()
                completion = await client.chat.completions.create(**kw)
                return self._to_llm_response(completion, self.model_name, attempt)

            except Exception as exc:  # pylint: disable=broad-except
                retryable = self._is_retryable(exc)
                if attempt >= total_attempts or not retryable:
                    return LLMResponse(
                        content=f"Error: {exc}",
                        finish_reason="error",
                        metadata={
                            "error": True,
                            "error_message": str(exc),
                            "model": self.model_name,
                            "attempts": attempt,
                            "retryable": retryable,
                            **_error_diagnostics(exc),
                        },
                    )
                await asyncio.sleep(self._compute_retry_delay(attempt, exc))

        return LLMResponse(
            content="Error: unknown", finish_reason="error", metadata={"error": True}
        )

    async def stream_think(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_choice: Optional[Any] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> AsyncGenerator[StreamEvent, None]:
        """流式调用 OpenAI API，逐 chunk yield StreamChunkEvent，结束后 yield StreamFinishEvent。"""
        import json_repair

        await self._async_fire_before_call()
        merged_config = {**self.default_config, **(config or {})}
        kw = self._build_kwargs(messages, tools, tool_choice, merged_config)
        kw["stream"] = True
        # stream_options 仅标准 OpenAI API 支持，兼容端点可能不支持，按需开启。
        # 注意：必须解析 URL 后比较 hostname，不能用 `"openai.com" in url` 这种子串匹配，
        # 否则 https://evil.com/openai.com/x 或 https://api.openai.com.evil.io 都会被误判。
        if _is_official_openai_endpoint(self.base_url):
            kw["stream_options"] = {"include_usage": True}

        accumulated = ""
        finish_reason = "stop"
        usage: Dict[str, int] = {}
        # tool_calls 按 index 累积：{index: {"id": ..., "name": ..., "arguments": ...}}
        tool_calls_buf: Dict[int, Dict[str, Any]] = {}

        async def _accum_tc(tc_delta: Any, idx_hint: int) -> None:
            """将单个 tool_call delta 累积进 tool_calls_buf，并 yield ToolCallDeltaEvent。"""
            # index 优先从对象本身取，fallback 到枚举 idx
            idx: int = getattr(tc_delta, "index", None)
            if idx is None:
                idx = idx_hint

            # 兼容部分 LLM（如 aihubmix 代理）index 全部返回 0 的 bug：
            # 当新 chunk 携带了非空 id，且与当前 buf 里已有的 id 不同时，
            # 说明这是一个新的 tool_call，自动分配下一个可用 index。
            if (
                tc_delta.id
                and idx in tool_calls_buf
                and tool_calls_buf[idx]["id"]
                and tool_calls_buf[idx]["id"] != tc_delta.id
            ):
                idx = max(tool_calls_buf.keys()) + 1

            buf = tool_calls_buf.setdefault(
                idx, {"id": "", "name": "", "arguments": ""}
            )
            if tc_delta.id:
                buf["id"] = tc_delta.id
            fn = tc_delta.function
            arguments_delta = ""
            if fn:
                # name 不会分片，直接覆盖
                if fn.name:
                    buf["name"] = fn.name
                # arguments 是分片下发的，需要拼接
                if fn.arguments:
                    arguments_delta = fn.arguments
                    buf["arguments"] += fn.arguments
            yield ToolCallDeltaEvent(
                index=idx,
                id=buf["id"],
                name=buf["name"],
                arguments_delta=arguments_delta,
                arguments_so_far=buf["arguments"],
            )

        total_attempts = self.max_retries + 1
        emitted_any = False
        attempt_used = 1

        for attempt in range(1, total_attempts + 1):
            attempt_used = attempt
            stream = None
            try:
                client = self._make_async_client()
                stream = await client.chat.completions.create(**kw)
                async for chunk in stream:
                    # usage 只在最后一个 chunk 里
                    if hasattr(chunk, "usage") and chunk.usage:
                        usage = _extract_usage(chunk.usage)
                    if not chunk.choices:
                        continue
                    choice = chunk.choices[0]
                    if choice.finish_reason:
                        finish_reason = choice.finish_reason

                    delta = choice.delta
                    if not delta:
                        continue

                    # 累积文本内容
                    if delta.content:
                        emitted_any = True
                        accumulated += delta.content
                        yield StreamChunkEvent(delta=delta.content, content=accumulated)

                    # 累积 tool_calls，同时 yield 分片事件
                    for enum_idx, tc_delta in enumerate(delta.tool_calls or []):
                        emitted_any = True
                        async for tc_event in _accum_tc(tc_delta, enum_idx):
                            yield tc_event
                break

            except Exception as exc:  # pylint: disable=broad-except
                retryable = (not emitted_any) and self._is_retryable(exc)
                if retryable and attempt < total_attempts:
                    await asyncio.sleep(self._compute_retry_delay(attempt, exc))
                    continue
                yield StreamFinishEvent(
                    response=LLMResponse(
                        content=accumulated,
                        finish_reason="error",
                        metadata={
                            "error": True,
                            "error_message": str(exc),
                            "model": self.model_name,
                            "attempts": attempt,
                            "retryable": retryable,
                            **_error_diagnostics(exc),
                        },
                    )
                )
                return
            finally:
                if stream is not None and hasattr(stream, "close"):
                    try:
                        await stream.close()
                    except Exception:  # pylint: disable=broad-except
                        pass

        # 将累积的 tool_calls_buf 解析为 ToolCallRequest 列表
        tool_calls: List[ToolCallRequest] = []
        for i in sorted(tool_calls_buf):
            buf = tool_calls_buf[i]
            parsed_args = (
                json_repair.loads(buf["arguments"]) if buf["arguments"] else {}
            )
            tool_calls.append(
                ToolCallRequest(
                    id=buf["id"],
                    name=buf["name"],
                    arguments=parsed_args,
                    index=i,
                )
            )

        yield StreamFinishEvent(
            response=LLMResponse(
                content=accumulated,
                tool_calls=tool_calls,
                finish_reason=finish_reason,
                usage=usage,
                metadata={"model": self.model_name, "attempts": attempt_used},
            )
        )


# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import asyncio

    from dotenv import load_dotenv

    load_dotenv()

    # ── 测试1：同步调用（无工具）──────────────────────────────────
    def test_sync():
        print("=" * 60)
        print("测试1：同步调用 think()")
        print("=" * 60)
        llm = OpenAILLM()
        messages = [
            {"role": "system", "content": "你是一个有帮助的助手，请简洁回答。"},
            {"role": "user", "content": "请用一句话解释什么是智能体。"},
        ]
        resp = llm.think(messages, config={"temperature": 0.7, "max_tokens": 256})
        print(f"  模型回复: {resp.content}")
        print(f"  finish_reason: {resp.finish_reason}")
        print(f"  usage: {resp.usage}")
        print(f"  is_error: {resp.is_error}")

    # ── 测试2：异步调用（无工具）──────────────────────────────────
    async def test_async():
        print("\n" + "=" * 60)
        print("测试2：异步调用 async_think()")
        print("=" * 60)
        llm = OpenAILLM()
        messages = [
            {"role": "system", "content": "你是一个有帮助的助手，请简洁回答。"},
            {"role": "user", "content": "什么是大语言模型？"},
        ]
        resp = await llm.async_think(
            messages, config={"temperature": 0.7, "max_tokens": 256}
        )
        print(f"  模型回复: {resp.content}")
        print(f"  finish_reason: {resp.finish_reason}")
        print(f"  is_error: {resp.is_error}")

    # ── 测试3：同步 Function Calling ──────────────────────────────
    def test_function_calling():
        print("\n" + "=" * 60)
        print("测试3：同步 Function Calling")
        print("=" * 60)
        llm = OpenAILLM()
        tools = [
            {
                "type": "function",
                "function": {
                    "name": "get_weather",
                    "description": "获取指定城市的天气信息",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "city": {
                                "type": "string",
                                "description": "城市名称，如：北京、上海",
                            },
                            "unit": {
                                "type": "string",
                                "enum": ["celsius", "fahrenheit"],
                                "description": "温度单位",
                            },
                        },
                        "required": ["city"],
                    },
                },
            }
        ]
        messages = [
            {
                "role": "system",
                "content": "你是一个有帮助的助手。当用户询问天气时，请调用 get_weather 函数。",
            },
            {"role": "user", "content": "北京今天天气怎么样？"},
        ]
        resp = llm.think(messages, tools=tools, tool_choice="auto")
        print(f"  finish_reason: {resp.finish_reason}")
        if resp.has_tool_calls:
            print("  ✅ 模型返回了 tool_calls!")
            for tc in resp.tool_calls:
                print(f"     id: {tc.id}")
                print(f"     函数名: {tc.name}")
                print(f"     参数:   {tc.arguments}")
        elif resp.content:
            print(f"  ⚠️  模型直接回复文本: {resp.content[:200]}")
        else:
            print("  ❌ 既无 tool_calls 也无 content")

    # ── 测试4：stream_think 纯文本流式 ───────────────────────────
    async def test_stream_text():
        print("\n" + "=" * 60)
        print("测试4：stream_think() 纯文本流式")
        print("=" * 60)
        llm = OpenAILLM()
        messages = [
            {"role": "system", "content": "你是一个有帮助的助手，请简洁回答。"},
            {"role": "user", "content": "用三句话介绍一下 Python。"},
        ]
        chunk_count = 0
        finish_event = None
        async for event in llm.stream_think(messages):
            if isinstance(event, StreamChunkEvent):
                chunk_count += 1
                print(f"  [chunk {chunk_count}] delta={event.delta!r}")
            elif isinstance(event, StreamFinishEvent):
                finish_event = event
        print(f"\n  ✅ 共收到 {chunk_count} 个 chunk")
        print(f"  finish_reason : {finish_event.response.finish_reason}")
        print(f"  usage         : {finish_event.response.usage}")
        print(f"  完整内容      : {finish_event.response.content}")
        print(f"  is_error      : {finish_event.is_error}")
        if finish_event.is_error:
            print(
                f"  ❌ 错误信息   : {finish_event.response.metadata.get('error_message')}"
            )

    # ── 测试5：stream_think tool_calls 流式累积 ──────────────────
    async def test_stream_tool_calls():
        print("\n" + "=" * 60)
        print("测试5：stream_think() tool_calls 流式累积")
        print("=" * 60)
        llm = OpenAILLM()
        tools = [
            {
                "type": "function",
                "function": {
                    "name": "get_weather",
                    "description": "获取指定城市的天气信息",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "city": {"type": "string", "description": "城市名称"},
                            "unit": {
                                "type": "string",
                                "enum": ["celsius", "fahrenheit"],
                            },
                        },
                        "required": ["city"],
                    },
                },
            }
        ]
        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个有帮助的助手。当用户询问多个城市的天气时，"
                    "必须同时并行调用多次 get_weather 函数，每个城市调用一次，不要分批。"
                ),
            },
            {"role": "user", "content": "北京、上海、深圳，今天的天气分别怎么样？"},
        ]
        finish_event = None
        async for event in llm.stream_think(
            messages,
            tools=tools,
            tool_choice="auto",
            config={"parallel_tool_calls": True},
        ):
            if isinstance(event, StreamChunkEvent):
                print(f"  [text] delta={event.delta!r}")
            elif isinstance(event, ToolCallDeltaEvent):
                # 首个分片：有 name 但 arguments_delta 为空
                if event.name and not event.arguments_delta:
                    print(
                        f"  [tc:{event.index}] 开始调用 {event.name!r}  id={event.id!r}"
                    )
                elif event.arguments_delta:
                    print(f"  [tc:{event.index}] args_delta={event.arguments_delta!r}")
            elif isinstance(event, StreamFinishEvent):
                finish_event = event
        resp = finish_event.response
        print(f"  finish_reason : {resp.finish_reason}")
        if resp.is_error:
            print(f"  ❌ 错误信息   : {resp.metadata.get('error_message')}")
        elif resp.has_tool_calls:
            print(f"  ✅ 流式累积到 {len(resp.tool_calls)} 个 tool_call:")
            for tc in resp.tool_calls:
                print(f"     id       : {tc.id}")
                print(f"     函数名   : {tc.name}")
                print(f"     参数     : {tc.arguments}")
        else:
            print(f"  ⚠️  无 tool_calls，模型直接回复: {resp.content[:200]}")

    async def run_async_tests():
        # await test_async()
        # await test_stream_text()
        await test_stream_tool_calls()

    try:
        # test_sync()
        # test_function_calling()
        asyncio.run(run_async_tests())
    except Exception as e:  # pylint: disable=broad-except
        import traceback

        print(f"\n测试运行失败: {e}")
        traceback.print_exc()
        print("\n请先设置 LLM_API_KEY 环境变量后再运行。")
