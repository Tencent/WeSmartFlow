"""积分消耗分析：会话归属、时间分桶、API 拆分与口径（真实 SQLite，离线）。"""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from migrate_credits import _DDL, ensure_detail_columns  # noqa: E402
from services import usage_analytics, usage_meter  # noqa: E402
from services.credit_wallet import SCHEMA  # noqa: E402

START = "2026-10-01T00:00:00+00:00"
END = "2026-11-01T00:00:00+00:00"


class AnalyticsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = sqlite3.connect(
            Path(self.tmp.name) / "u.db", check_same_thread=False
        )
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(_DDL + SCHEMA)
        self.conn.executescript(
            "CREATE TABLE users(id TEXT PRIMARY KEY, github_id TEXT);"
            "INSERT INTO users VALUES ('alice',NULL),('bob',NULL);"
            "CREATE TABLE sessions(id TEXT PRIMARY KEY, user_id TEXT, title TEXT, topic TEXT, created_at TEXT);"
            "INSERT INTO sessions VALUES ('s1','alice','量子力学入门','','2026-10-01T00:00:00+00:00'),"
            "('s2','alice','[AI课程]光合作用','','2026-10-02T00:00:00+00:00');"
        )

        @contextmanager
        def db():
            with self.conn:
                yield self.conn

        for target in (usage_meter, usage_analytics):
            p = patch.object(target, "get_db", db)
            p.start()
            self.addCleanup(p.stop)
        p = patch("database.get_db", db)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.conn.close)
        self.addCleanup(self.tmp.cleanup)
        self._n = 0

    def add(
        self,
        at,
        *,
        credits,
        user="alice",
        category="llm",
        model="qwen-plus",
        provider="",
        session=None,
        scene="chat",
        system=False,
        billed=True,
        units=1,
    ):
        self._n += 1
        eid = f"e{self._n}"
        self.conn.execute(
            "INSERT INTO usage_events (id,user_id,period,category,scene,model,"
            "prompt_tokens,completion_tokens,credits,is_system,created_at,session_id)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                eid,
                user,
                at[:7],
                category,
                scene,
                model,
                10,
                5,
                credits,
                int(system),
                at,
                session,
            ),
        )
        self.conn.execute(
            "INSERT INTO usage_details (event_id,provider,units,counts_quota)"
            " VALUES (?,?,?,?)",
            (eid, provider, units, int(billed)),
        )
        self.conn.commit()

    def query(self, **kw):
        kw.setdefault("start", START)
        kw.setdefault("end", END)
        return usage_analytics.get_usage_analytics("alice", **kw)

    def test_totals_exclude_system_other_users_and_own_key(self):
        self.add("2026-10-05T01:00:00+00:00", credits=100)
        self.add("2026-10-05T02:00:00+00:00", credits=50, system=True)
        self.add("2026-10-05T03:00:00+00:00", credits=70, user="bob")
        self.add("2026-10-05T04:00:00+00:00", credits=30, billed=False)

        r = self.query()
        self.assertEqual(r["totals"]["credits"], 100)
        self.assertEqual(r["totals"]["calls"], 1)
        self.assertEqual(r["totals"]["own_key_credits"], 30)
        self.assertEqual(r["totals"]["yuan"], 0.0001)
        self.assertEqual(r["credits_per_yuan"], 1_000_000)

        r = self.query(include_own_key=True)
        self.assertEqual(r["totals"]["credits"], 130)
        self.assertEqual(r["totals"]["calls"], 2)

    def test_daily_buckets_follow_user_timezone_and_fill_gaps(self):
        # UTC 10-13 17:30 在东八区已是 10-14 01:30
        self.add("2026-10-13T17:30:00+00:00", credits=10)
        self.add("2026-10-15T01:00:00+00:00", credits=20)
        r = self.query(
            start="2026-10-13T16:00:00+00:00",
            end="2026-10-16T16:00:00+00:00",
            tz_offset_minutes=480,
            granularity="day",
        )
        series = {s["bucket"]: s["credits"] for s in r["series"]}
        self.assertEqual(
            series,
            {"2026-10-14": 10, "2026-10-15": 20, "2026-10-16": 0},
        )

    def test_session_filter_and_selector(self):
        self.add("2026-10-05T01:00:00+00:00", credits=100, session="s1")
        self.add("2026-10-06T01:00:00+00:00", credits=40, session="s2")
        self.add("2026-10-06T02:00:00+00:00", credits=7, session="s2")
        self.add("2026-10-07T01:00:00+00:00", credits=5)  # 未归属
        self.add("2026-10-07T02:00:00+00:00", credits=9, session="gone")

        r = self.query(session_id="s2")
        self.assertEqual(r["totals"]["credits"], 47)
        self.assertEqual({e["session_id"] for e in r["events"]}, {"s2"})
        # 下拉不受会话筛选影响，按消耗降序，带标题
        self.assertEqual([s["session_id"] for s in r["sessions"]], ["s1", "s2", "gone"])
        self.assertEqual(r["sessions"][0]["title"], "量子力学入门")
        self.assertEqual(r["sessions"][2]["kind"], "deleted")
        self.assertEqual(r["sessions"][1]["kind"], "course")
        self.assertEqual(r["sessions"][1]["title"], "光合作用")  # 去掉课程前缀
        self.assertEqual(r["sessions"][0]["kind"], "chat")
        self.assertEqual(r["unattributed"]["credits"], 5)

        r = self.query(session_id="none")
        self.assertEqual(r["totals"]["credits"], 5)

    def test_breakdown_by_api(self):
        self.add("2026-10-05T01:00:00+00:00", credits=100, model="qwen-plus")
        self.add("2026-10-05T02:00:00+00:00", credits=60, model="qwen-plus")
        self.add(
            "2026-10-05T03:00:00+00:00",
            credits=300,
            category="image",
            model="qwen-image",
        )
        self.add(
            "2026-10-05T04:00:00+00:00",
            credits=8,
            category="search",
            model="",
            provider="tavily",
            scene="search",
        )

        r = self.query()
        apis = {(a["category"], a["name"]): a for a in r["by_api"]}
        self.assertEqual(apis[("llm", "qwen-plus")]["credits"], 160)
        self.assertEqual(apis[("llm", "qwen-plus")]["calls"], 2)
        self.assertEqual(apis[("search", "tavily")]["credits"], 8)
        self.assertEqual(r["by_api"][0]["name"], "qwen-image")  # 按消耗降序
        self.assertEqual(
            {c["category"]: c["credits"] for c in r["by_category"]},
            {"llm": 160, "image": 300, "search": 8},
        )

        r = self.query(category="image")
        self.assertEqual(r["totals"]["credits"], 300)

    def test_series_stacks_categories(self):
        self.add("2026-10-05T01:00:00+00:00", credits=100)
        self.add(
            "2026-10-05T02:00:00+00:00", credits=50, category="audio", model="qwen3-tts"
        )
        r = self.query(granularity="day")
        day = next(s for s in r["series"] if s["bucket"] == "2026-10-05")
        self.assertEqual(day["by_category"], {"llm": 100, "audio": 50})
        self.assertEqual(day["credits"], 150)

    def test_granularity_is_coarsened_when_too_many_buckets(self):
        r = self.query(
            start="2026-01-01T00:00:00+00:00",
            end="2026-12-31T00:00:00+00:00",
            granularity="hour",
        )
        self.assertEqual(r["range"]["granularity"], "day")
        self.assertLessEqual(len(r["series"]), usage_analytics.MAX_BUCKETS)

    def test_events_limited_and_newest_first(self):
        for i in range(5):
            self.add(f"2026-10-0{i + 1}T01:00:00+00:00", credits=i + 1)
        r = self.query(event_limit=2)
        self.assertEqual([e["credits"] for e in r["events"]], [5, 4])

    def test_events_paginate_with_total(self):
        for i in range(5):
            self.add(f"2026-10-0{i + 1}T01:00:00+00:00", credits=i + 1)
        pages = [
            [e["credits"] for e in self.query(event_limit=2, event_offset=o)["events"]]
            for o in (0, 2, 4, 6)
        ]
        self.assertEqual(pages, [[5, 4], [3, 2], [1], []])
        r = self.query(event_limit=2, event_offset=2)
        self.assertEqual(r["events_total"], 5)
        # 翻页不影响汇总
        self.assertEqual(r["totals"]["credits"], 15)
        self.assertEqual(r["totals"]["calls"], 5)
        # 总数跟随筛选
        self.add("2026-10-07T01:00:00+00:00", credits=9, billed=False)
        self.assertEqual(self.query()["events_total"], 5)
        self.assertEqual(self.query(include_own_key=True)["events_total"], 6)

    def test_record_usage_attaches_bound_session(self):
        with patch("services.credit_quota.get_setting", return_value=""):
            usage_meter.bind_usage_session("s1")
            self.addCleanup(usage_meter.bind_usage_session, None)
            usage_meter.record_usage(
                "alice",
                category="search",
                scene="chat",
                provider="tavily",
                units=1,
                counts_quota=False,
            )
            usage_meter.record_usage(
                "alice",
                category="search",
                scene="chat",
                provider="tavily",
                units=1,
                counts_quota=False,
                session_id="explicit",
            )
        rows = self.conn.execute(
            "SELECT session_id FROM usage_events ORDER BY created_at"
        ).fetchall()
        self.assertEqual([r["session_id"] for r in rows], ["s1", "explicit"])

    def test_bound_session_propagates_to_to_thread(self):
        import asyncio

        async def run():
            usage_meter.bind_usage_session("s9")
            return await asyncio.to_thread(usage_meter.current_usage_session)

        self.addCleanup(usage_meter.bind_usage_session, None)
        self.assertEqual(asyncio.run(run()), "s9")


class BackfillTests(unittest.TestCase):
    """历史用量按线索推断会话归属，且结果带“推断”标记。"""

    def setUp(self):
        import json

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.sessions_dir = root / "sessions"
        self.images_dir = root / "images"
        self.sessions_dir.mkdir()
        self.images_dir.mkdir()
        self.conn = sqlite3.connect(root / "u.db")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(
            _DDL
            + "CREATE TABLE sessions(id TEXT PRIMARY KEY, user_id TEXT, title TEXT,"
            " topic TEXT, created_at TEXT);"
        )
        self.addCleanup(self.conn.close)
        # 聊天会话：消息 10:00-10:10
        self.conn.execute(
            "INSERT INTO sessions VALUES ('chat1','alice','','','2026-10-01T10:00:00+00:00')"
        )
        (self.sessions_dir / "chat1.json").write_text(
            json.dumps(
                [
                    {"created_at": "2026-10-01T10:00:00+00:00"},
                    {"created_at": "2026-10-01T10:10:00+00:00"},
                ]
            )
        )
        # 课程 A 12:00 开始（点了两次，1 分钟内）；课程 B 15:00 开始
        for sid, title, at in [
            ("aaaa0001-x", "[AI课程]光合作用", "2026-10-01T12:00:00+00:00"),
            ("aaaa0002-x", "[AI课程]光合作用", "2026-10-01T12:01:00+00:00"),
            ("bbbb0001-x", "[AI课程]量子力学", "2026-10-01T15:00:00+00:00"),
        ]:
            self.conn.execute(
                "INSERT INTO sessions VALUES (?,?,?,?,?)", (sid, "alice", title, "", at)
            )
        self.n = 0

    def ev(self, at, scene, category="llm", credits=10, user="alice"):
        self.n += 1
        self.conn.execute(
            "INSERT INTO usage_events (id,user_id,period,category,scene,model,credits,"
            "is_system,created_at) VALUES (?,?,?,?,?,'m',?,0,?)",
            (f"e{self.n}", user, at[:7], category, scene, credits, at),
        )
        return f"e{self.n}"

    def sid(self, eid):
        return self.conn.execute(
            "SELECT session_id, session_inferred FROM usage_events WHERE id=?", (eid,)
        ).fetchone()

    def run_backfill(self, **kw):
        from services.usage_session_backfill import backfill_usage_sessions

        return backfill_usage_sessions(
            self.conn,
            sessions_dir=self.sessions_dir,
            images_dir=self.images_dir,
            **kw,
        )

    def test_chat_course_and_unmatched(self):
        chat = self.ev("2026-10-01T10:05:00+00:00", "chat")
        chat_late = self.ev("2026-10-01T10:14:00+00:00", "chat")  # 窗口 +5 分钟内
        chat_out = self.ev("2026-10-01T11:00:00+00:00", "chat")  # 窗口外
        a1 = self.ev("2026-10-01T12:03:00+00:00", "immersive")
        a2 = self.ev("2026-10-01T12:10:00+00:00", "immersive", "audio")
        b1 = self.ev("2026-10-01T15:02:00+00:00", "immersive")
        srch = self.ev("2026-10-01T15:03:00+00:00", "search", "search")  # 不归课程
        lone = self.ev("2026-10-01T20:00:00+00:00", "immersive")  # 前面没有课程
        self.conn.commit()

        stats = self.run_backfill()

        self.assertEqual(self.sid(chat)["session_id"], "chat1")
        self.assertEqual(self.sid(chat_late)["session_id"], "chat1")
        self.assertIsNone(self.sid(chat_out)["session_id"])
        # 重复点击的课程归到最早的会话
        self.assertEqual(self.sid(a1)["session_id"], "aaaa0001-x")
        self.assertEqual(self.sid(a2)["session_id"], "aaaa0001-x")
        self.assertEqual(self.sid(b1)["session_id"], "bbbb0001-x")
        self.assertIsNone(self.sid(srch)["session_id"])
        self.assertIsNone(self.sid(lone)["session_id"])
        self.assertEqual(self.sid(a1)["session_inferred"], 1)
        self.assertEqual(stats["events"], 5)
        self.assertEqual(stats["unmatched_credits"], 30)

    def test_dry_run_idempotent_and_exact_values_survive(self):
        exact = self.ev("2026-10-01T12:05:00+00:00", "immersive")
        guess = self.ev("2026-10-01T12:03:00+00:00", "immersive")
        self.conn.execute(
            "UPDATE usage_events SET session_id='bbbb0001-x' WHERE id=?", (exact,)
        )
        self.conn.commit()

        self.run_backfill(dry_run=True)
        self.assertIsNone(self.sid(guess)["session_id"])

        self.run_backfill()
        self.run_backfill()  # 再跑一次不应改变结果
        self.assertEqual(self.sid(exact)["session_id"], "bbbb0001-x")
        self.assertEqual(self.sid(exact)["session_inferred"], 0)
        self.assertEqual(self.sid(guess)["session_id"], "aaaa0001-x")

    def test_image_metadata_beats_time_window(self):
        import json

        # 课程 A 的图片，生成时间落在课程 B 开始之后；元数据指向 A
        meta_time = (
            __import__("datetime")
            .datetime(2026, 10, 1, 15, 30, tzinfo=__import__("datetime").timezone.utc)
            .astimezone()
            .strftime("%Y-%m-%d %H:%M:%S")
        )
        (self.images_dir / "immersive_aaaa0001_chapter_01_x.meta.json").write_text(
            json.dumps({"created_at": meta_time})
        )
        img = self.ev("2026-10-01T15:30:30+00:00", "media", "image")
        self.conn.commit()
        self.run_backfill()
        self.assertEqual(self.sid(img)["session_id"], "aaaa0001-x")


class MigrationTests(unittest.TestCase):
    def test_old_database_gets_session_column_without_losing_rows(self):
        conn = sqlite3.connect(":memory:")
        conn.executescript(
            "CREATE TABLE usage_events(id TEXT PRIMARY KEY, user_id TEXT, created_at TEXT);"
            "CREATE TABLE usage_details(event_id TEXT PRIMARY KEY, estimated INTEGER);"
            "INSERT INTO usage_events VALUES ('x','alice','2026-01-01T00:00:00+00:00');"
        )
        ensure_detail_columns(conn)
        ensure_detail_columns(conn)  # 幂等
        cols = {r[1] for r in conn.execute("PRAGMA table_info(usage_events)")}
        self.assertIn("session_id", cols)
        self.assertIn("session_inferred", cols)
        self.assertEqual(
            conn.execute("SELECT session_id FROM usage_events").fetchone()[0], None
        )


if __name__ == "__main__":
    unittest.main()
