"""图像生成“未配置即明确不可用”的回归测试（issue #62）。

未配置（Key 或 Base URL 缺失/空白）时：
- ``get_image_gen`` 在构造期抛 ImageNotConfiguredError（ValueError 子类），
  不再返回注定失败的客户端；
- ``/api/settings/features`` 的 ``image`` 与上述判定同口径；
- 卡片 Agent 捕获后降级为无图模式（不注册图片工具、prompt 明示无图）。
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

_EMPTY_ENV = {"IMG_API_KEY": "", "IMG_BASE_URL": "", "IMG_MODEL": ""}
_OK_ENV = {
    "IMG_API_KEY": "sk-test",
    "IMG_BASE_URL": "https://example.com/v1",
    "IMG_MODEL": "",
    "IMG_PROVIDER": "openai",
}


def _settings(**values):
    """模拟 database.get_setting：只返回指定的用户设置。"""
    return lambda _uid, key: values.get(key)


def _env(env):
    return patch.dict(os.environ, env)


class UnconfiguredImageFactoryTests(unittest.TestCase):
    def test_empty_env_raises(self):
        from services.image_factory import ImageNotConfiguredError, get_image_gen

        with _env(_EMPTY_ENV), patch("database.get_setting", _settings()):
            with self.assertRaises(ImageNotConfiguredError):
                get_image_gen("u_test", scene="media", with_quota=False)

    def test_missing_env_raises_without_legacy_defaults(self):
        """env 完全缺失时不再落到 any / localhost:8080 这类遗留默认值。"""
        from services.image_factory import get_image_gen

        with patch.dict(os.environ, {}):
            for name in _EMPTY_ENV:
                os.environ.pop(name, None)
            with patch("database.get_setting", _settings()):
                with self.assertRaises(ValueError):
                    get_image_gen("u_test", scene="media", with_quota=False)

    def test_blank_values_count_as_unconfigured(self):
        from services.image_factory import is_image_configured

        env = {"IMG_API_KEY": "   ", "IMG_BASE_URL": "https://example.com/v1"}
        with _env(env), patch("database.get_setting", _settings()):
            self.assertFalse(is_image_configured("u_test"))

    def test_message_names_the_missing_item(self):
        from services.image_factory import get_image_gen

        env = {"IMG_API_KEY": "sk-test", "IMG_BASE_URL": ""}
        with _env(env), patch("database.get_setting", _settings()):
            with self.assertRaises(ValueError) as cm:
                get_image_gen("u_test", scene="media", with_quota=False)
        self.assertIn("Base URL", str(cm.exception))
        self.assertNotIn("API Key", str(cm.exception))

    def test_user_setting_beats_env(self):
        from services.image_factory import get_image_gen

        user = _settings(img_api_key="sk-user", img_base_url="https://user.example/v1")
        with (
            _env({**_EMPTY_ENV, "IMG_PROVIDER": "openai"}),
            patch("database.get_setting", user),
        ):
            client = get_image_gen("u_test", scene="media", with_quota=False)
        self.assertEqual(client.api_key, "sk-user")
        self.assertEqual(client.base_url, "https://user.example/v1")

    def test_configured_env_returns_client(self):
        from agent_core.tool.imagegen.openai import OpenAIImageGen
        from services.image_factory import get_image_gen, is_image_configured

        with _env(_OK_ENV), patch("database.get_setting", _settings()):
            self.assertTrue(is_image_configured("u_test"))
            client = get_image_gen("u_test", scene="media", with_quota=False)
        self.assertIsInstance(client, OpenAIImageGen)

    def test_build_image_gen_tool_raises_when_unconfigured(self):
        from agents.tools.image_gen_factory import build_image_gen_tool

        with _env(_EMPTY_ENV), patch("database.get_setting", _settings()):
            with self.assertRaises(ValueError):
                build_image_gen_tool("u_test")


class FeaturesEndpointTests(unittest.TestCase):
    """设置页“功能状态”与工厂守卫同口径。"""

    def _features(self, env, **user):
        from routers import settings as settings_router

        getter = _settings(**user)
        with (
            _env(env),
            patch("database.get_setting", getter),
            patch.object(settings_router, "get_setting", getter),
        ):
            return settings_router.get_features("u_test")

    def test_image_off_when_unconfigured(self):
        self.assertFalse(self._features(_EMPTY_ENV)["image"])

    def test_image_off_when_only_key_present(self):
        """只有 Key 没有 Base URL：工具无法构造，设置页不应显示可用。"""
        env = {"IMG_API_KEY": "sk-test", "IMG_BASE_URL": ""}
        self.assertFalse(self._features(env)["image"])

    def test_image_on_when_key_and_base_url_present(self):
        self.assertTrue(self._features(_OK_ENV)["image"])

    def test_image_on_with_user_settings(self):
        features = self._features(
            _EMPTY_ENV, img_api_key="sk-u", img_base_url="https://u.example/v1"
        )
        self.assertTrue(features["image"])


class CardWriterDegradationTests(unittest.TestCase):
    def _build(self):
        from agents.tools import generate_card

        with (
            _env(_EMPTY_ENV),
            patch("database.get_setting", _settings()),
            patch.object(generate_card, "get_llm", return_value=object()),
        ):
            with tempfile.TemporaryDirectory() as tmp:
                return generate_card, generate_card._build_card_writer_agent(
                    Path(tmp), "u_test"
                )

    def test_degrades_without_image_tool(self):
        generate_card, agent = self._build()
        names = agent.tool_registry.tool_names
        self.assertFalse([n for n in names if "image" in n], names)
        prompt = agent.prompt_builder.build_system_prompt()
        self.assertIn("当前没有可用的图片工具", prompt)
        self.assertTrue(
            prompt.startswith(generate_card._CARD_WRITER_SYSTEM_PROMPT),
            "降级提示应追加在原 prompt 之后",
        )

    def test_registers_image_tool_when_configured(self):
        from agents.tools import generate_card

        with (
            _env(_OK_ENV),
            patch("database.get_setting", _settings()),
            patch.object(generate_card, "get_llm", return_value=object()),
        ):
            with tempfile.TemporaryDirectory() as tmp:
                agent = generate_card._build_card_writer_agent(Path(tmp), "u_test")
        self.assertTrue([n for n in agent.tool_registry.tool_names if "image" in n])
        self.assertNotIn(
            "当前没有可用的图片工具", agent.prompt_builder.build_system_prompt()
        )


if __name__ == "__main__":
    unittest.main()
