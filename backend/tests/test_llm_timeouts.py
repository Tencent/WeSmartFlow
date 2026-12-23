"""LLM 调用超时/重试治理：避免上游 503 时一次调用卡住数分钟。"""

import asyncio
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent_core.llm.openai_llm import OpenAILLM, _error_diagnostics  # noqa: E402
from services import content_guard as cg  # noqa: E402


class OpenAIClientKwargsTests(unittest.TestCase):
    def test_error_diagnostics_keeps_safe_http_evidence_only(self):
        from types import SimpleNamespace

        error = RuntimeError("upstream refused")
        error.response = SimpleNamespace(
            status_code=403,
            headers={
                "content-type": "text/html",
                "x-request-id": "request-123",
                "set-cookie": "secret",
                "authorization": "secret",
            },
        )
        result = _error_diagnostics(error)
        self.assertEqual(
            result,
            {
                "exception_type": "RuntimeError",
                "http_status": 403,
                "content_type": "text/html",
                "provider_request_id": "request-123",
            },
        )

    def test_client_gets_timeout_and_no_sdk_retries(self):
        llm = OpenAILLM(model_name="m", api_key="k", base_url="https://x/v1", timeout=7)
        kw = llm._client_kwargs()
        self.assertEqual(kw["timeout"], 7)
        self.assertEqual(kw["max_retries"], 0)
        self.assertEqual(kw["base_url"], "https://x/v1")
        client = llm._make_async_client()
        self.assertEqual(client.max_retries, 0)

    def test_connection_diagnostics_keeps_typed_causes_without_secret_messages(self):
        from openai import APIConnectionError
        import httpx
        import errno

        # ECONNREFUSED is 61 on macOS and 111 on Linux; OSError maps it to ConnectionRefusedError on both.
        low = OSError(
            errno.ECONNREFUSED, "secret proxy credentials and request content"
        )
        transport = httpx.ConnectError("secret gateway URL")
        transport.__cause__ = low
        error = APIConnectionError(
            request=httpx.Request("POST", "https://example.test/v1")
        )
        error.__cause__ = transport
        result = _error_diagnostics(error)
        self.assertEqual(
            result["cause_chain"],
            [
                {"exception_type": "ConnectError"},
                {
                    "exception_type": "ConnectionRefusedError",
                    "errno": errno.ECONNREFUSED,
                },
            ],
        )
        self.assertNotIn("secret", str(result))
        self.assertNotIn("example.test", str(result))
        low.__cause__ = transport
        self.assertEqual(len(_error_diagnostics(error)["cause_chain"]), 2)


class _SlowLLM:
    def __init__(self):
        self.calls = 0

    async def async_think(self, messages, config=None):
        self.calls += 1
        await asyncio.sleep(5)


class ModerationTimeoutTests(unittest.TestCase):
    def _guard(self):
        guard = cg.ContentGuard()
        guard._llm_enabled = True
        return guard

    def test_input_moderation_times_out_and_passes(self):
        guard = self._guard()
        slow = _SlowLLM()
        with (
            patch.dict("os.environ", {"CONTENT_GUARD_LLM_TIMEOUT": "0.05"}),
            patch.object(guard, "_get_moderation_llm", return_value=slow),
        ):
            result = asyncio.run(guard._check_llm_input("如何拍出飞机的炫酷照片"))
        self.assertTrue(result.is_safe)
        self.assertEqual(slow.calls, 1)

    def test_output_moderation_times_out_and_passes(self):
        guard = self._guard()
        with (
            patch.dict("os.environ", {"CONTENT_GUARD_LLM_TIMEOUT": "0.05"}),
            patch.object(guard, "_get_moderation_llm", return_value=_SlowLLM()),
        ):
            result = asyncio.run(guard._check_llm_output("text"))
        self.assertTrue(result.is_safe)

    def test_moderation_llm_uses_short_timeout_without_retries(self):
        guard = self._guard()
        captured = {}

        def fake_create(user_id, **kw):
            captured.update(kw)
            return object()

        with (
            patch.dict(
                "os.environ",
                {"LLM_API_KEY": "k", "CONTENT_GUARD_LLM_TIMEOUT": "9"},
            ),
            patch("services.llm_factory.create_openai_llm", side_effect=fake_create),
        ):
            guard._get_moderation_llm()
        self.assertEqual(captured["timeout"], 9)
        self.assertEqual(captured["max_retries"], 0)

    def test_timeout_env_fallback(self):
        with patch.dict("os.environ", {"CONTENT_GUARD_LLM_TIMEOUT": "abc"}):
            self.assertEqual(cg._moderation_timeout(), 12.0)
        with patch.dict("os.environ", {"CONTENT_GUARD_LLM_TIMEOUT": "-1"}):
            self.assertEqual(cg._moderation_timeout(), 12.0)


if __name__ == "__main__":
    unittest.main()
