"""设置页“测试并保存”与接口约定校验（离线，内存设置表）。"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import HTTPException  # noqa: E402

import database  # noqa: E402
from routers import settings as r  # noqa: E402


class _Store:
    """替代 settings 表：get_setting 仍经过 database.get_setting（含候选值覆盖）。"""

    def __init__(self, **values):
        self.values = {("alice", k): v for k, v in values.items()}
        self.writes = []

    def read(self, user_id, key):
        return self.values.get((user_id, key))

    def write(self, user_id, data):
        self.writes.append(dict(data))
        for k, v in data.items():
            self.values[(user_id, k)] = v


class Base(unittest.TestCase):
    def use(self, **values):
        store = _Store(**values)
        real_get = database.get_setting

        def get_setting(user_id, key):
            overrides = database._setting_overrides.get()
            if overrides and (user_id, key) in overrides:
                return real_get(user_id, key)
            return store.read(user_id, key)

        for target in (
            patch.object(database, "get_setting", get_setting),
            patch.object(r, "get_setting", get_setting),
            patch.object(r, "set_settings_batch", store.write),
        ):
            target.start()
            self.addCleanup(target.stop)
        return store


class ValidateGroupTests(unittest.TestCase):
    def test_llm_needs_all_three(self):
        v = r.validate_group
        self.assertIsNone(v("llm", {}))
        self.assertIn("同时填写", v("llm", {"llm_api_key": "k"}))
        self.assertIn(
            "同时填写",
            v("llm", {"llm_api_key": "k", "llm_base_url": "https://u/v1"}),
        )
        self.assertIsNone(
            v(
                "llm",
                {"llm_api_key": "k", "llm_base_url": "https://u/v1", "llm_model": "m"},
            )
        )

    def test_base_url_must_be_http(self):
        msg = r.validate_group(
            "llm", {"llm_api_key": "k", "llm_base_url": "u/v1", "llm_model": "m"}
        )
        self.assertIn("http", msg)

    def test_no_key_means_platform_so_other_fields_must_be_empty(self):
        self.assertIn("留空", r.validate_group("llm", {"llm_model": "gpt"}))
        self.assertIn("留空", r.validate_group("image", {"img_base_url": "https://x"}))

    def test_image_and_tts_rules(self):
        v = r.validate_group
        self.assertIn("Base URL", v("image", {"img_api_key": "k"}))
        self.assertIsNone(v("image", {"img_api_key": "k", "img_base_url": "https://x"}))
        self.assertIsNone(v("tts", {"tts_api_key": "k"}))  # DashScope
        self.assertIn(
            "同时填写", v("tts", {"tts_api_key": "k", "tts_base_url": "https://x"})
        )
        self.assertIn("音色", v("tts", {"tts_api_key": "k", "tts_voice": "alloy"}))
        self.assertIsNone(
            v(
                "tts",
                {"tts_api_key": "k", "tts_base_url": "https://x", "tts_model": "tts-1"},
            )
        )
        self.assertIsNone(v("search", {"tavily_api_key": "tvly-x"}))


class TestAndSaveTests(Base):
    def test_failed_test_keeps_saved_config(self):
        store = self.use(tavily_api_key="tvly-old")
        body = r.SettingsSaveRequest(tavily_api_key="tvly-new")
        with patch.object(
            r, "_run_search_test", return_value={"ok": False, "error": "401"}
        ):
            res = r.test_tavily(body, user_id="alice")
        self.assertFalse(res["ok"])
        self.assertFalse(res["saved"])
        self.assertEqual(store.writes, [])
        self.assertEqual(store.read("alice", "tavily_api_key"), "tvly-old")

    def test_passed_test_saves_and_runs_with_candidate_values(self):
        store = self.use()
        seen = {}

        def run(user_id):
            # 测试执行期间，工厂读到的是候选值而不是已保存的值
            seen["key"] = database.get_setting(user_id, "tavily_api_key")
            return {"ok": True, "reply": "连接成功"}

        body = r.SettingsSaveRequest(tavily_api_key=" tvly-new ")
        with patch.object(r, "_run_search_test", run):
            res = r.test_tavily(body, user_id="alice")
        self.assertEqual(seen["key"], "tvly-new")
        self.assertTrue(res["saved"])
        self.assertEqual(store.read("alice", "tavily_api_key"), "tvly-new")
        # 测试结束后覆盖失效
        self.assertIsNone(database._setting_overrides.get())

    def test_blank_secret_reuses_saved_key(self):
        store = self.use(
            llm_api_key="sk-saved", llm_base_url="https://old/v1", llm_model="m1"
        )
        seen = {}

        def run(user_id):
            seen.update(
                key=database.get_setting(user_id, "llm_api_key"),
                model=database.get_setting(user_id, "llm_model"),
            )
            return {"ok": True}

        body = r.SettingsSaveRequest(
            llm_api_key="", llm_base_url="https://old/v1", llm_model="m2"
        )
        with patch.object(r, "_run_llm_test", run):
            res = r.test_llm(body, user_id="alice")
        self.assertEqual(seen, {"key": "sk-saved", "model": "m2"})
        self.assertTrue(res["saved"])
        self.assertEqual(store.read("alice", "llm_model"), "m2")

    def test_contract_violation_is_rejected_before_calling_provider(self):
        store = self.use()
        body = r.SettingsSaveRequest(llm_api_key="sk-x")  # 缺 Base URL / 模型
        with patch.object(r, "_run_llm_test") as run:
            res = r.test_llm(body, user_id="alice")
        run.assert_not_called()
        self.assertFalse(res["ok"])
        self.assertEqual(store.writes, [])

    def test_no_body_tests_saved_config_without_writing(self):
        store = self.use(tavily_api_key="tvly-old")
        with patch.object(r, "_run_search_test", return_value={"ok": True}):
            res = r.test_tavily(None, user_id="alice")
        self.assertTrue(res["ok"])
        self.assertFalse(res["saved"])
        self.assertEqual(store.writes, [])


class SaveEndpointTests(Base):
    def test_incomplete_group_rejected(self):
        store = self.use()
        with self.assertRaises(HTTPException) as ctx:
            r.save_settings(
                r.SettingsSaveRequest(llm_api_key="wes_xxx"), user_id="alice"
            )
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(store.writes, [])

    def test_clearing_whole_group_allowed(self):
        store = self.use(llm_api_key="wes_xxx")
        res = r.save_settings(
            r.SettingsSaveRequest(llm_api_key="", llm_base_url="", llm_model=""),
            user_id="alice",
        )
        self.assertTrue(res["ok"])
        self.assertEqual(store.read("alice", "llm_api_key"), "")


class ImagePairingTests(unittest.TestCase):
    """用户 Key 与平台 Base URL 不得混用（成套取值）。"""

    def test_user_key_never_paired_with_platform_base_url(self):
        from services import image_factory

        env = {
            "IMG_API_KEY": "p6n-plat",
            "IMG_BASE_URL": "https://plat/v1",
            "IMG_MODEL": "",
        }
        user = {"img_api_key": "sk-user"}
        with (
            patch.dict(os.environ, env),
            patch("database.get_setting", lambda _u, k: user.get(k)),
        ):
            self.assertEqual(image_factory.missing_image_config("alice"), ["Base URL"])

    def test_platform_set_used_when_user_key_empty(self):
        from services import image_factory

        env = {
            "IMG_API_KEY": "p6n-plat",
            "IMG_BASE_URL": "https://plat/v1",
            "IMG_MODEL": "",
        }
        user = {"img_base_url": "https://ignored/v1"}
        with (
            patch.dict(os.environ, env),
            patch("database.get_setting", lambda _u, k: user.get(k)),
        ):
            cfg = image_factory._read_config("alice")
        self.assertEqual(cfg["api_key"], "p6n-plat")
        self.assertEqual(cfg["base_url"], "https://plat/v1")


class OverrideTests(unittest.TestCase):
    def test_override_is_scoped_to_user_and_block(self):
        with patch.object(database, "_make_connection") as conn:
            conn.return_value.__enter__.return_value.execute.return_value.fetchone.return_value = None
            with database.override_settings("alice", {"tavily_api_key": "tvly-x"}):
                self.assertEqual(
                    database.get_setting("alice", "tavily_api_key"), "tvly-x"
                )
                self.assertIsNone(database.get_setting("bob", "tavily_api_key"))
            self.assertIsNone(database.get_setting("alice", "tavily_api_key"))


if __name__ == "__main__":
    unittest.main()
