"""每日课程：热榜解析、选题规则、数据层状态机、公开访问边界与接口。"""

import asyncio
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import database  # noqa: E402
from dependencies import get_current_user  # noqa: E402
from routers import admin_daily_courses, daily_courses  # noqa: E402
from services import credit_quota  # noqa: E402
from services.daily_courses import (  # noqa: E402
    access,
    community,
    cover,
    pipeline,
    repo,
    selector,
)
from services.daily_courses.hotboard import (  # noqa: E402
    WEIGHT_THIRD_PARTY,
    HotItem,
    parse_items,
)
from utils import admin_auth  # noqa: E402


def item(title, source="zhihu", rank=1, category="social", **kw):
    return HotItem(
        id=f"{source}-{rank}",
        source=source,
        source_name=source,
        category=category,
        title=title,
        rank=rank,
        **kw,
    )


class HotboardParseTests(unittest.TestCase):
    def test_parse_marks_third_party_and_skips_unknown(self):
        payload = {
            "sources": [
                {
                    "id": "zhihu",
                    "name": "知乎热榜",
                    "category": "social",
                    "ranked": True,
                },
                {
                    "id": "xhs-thirdparty",
                    "name": "小红书热榜",
                    "category": "social",
                    "ranked": True,
                    "transport": "非官方第三方转载",
                },
                {"id": "36kr", "name": "36氪", "category": "tech", "ranked": False},
            ],
            "items": [
                {
                    "id": "1",
                    "source": "zhihu",
                    "title": "风电装机世界第一",
                    "rank": "2",
                },
                {
                    "id": "2",
                    "source": "xhs-thirdparty",
                    "title": "牙膏怎么选",
                    "rank": 1,
                },
                {"id": "3", "source": "36kr", "title": "芯片制程是什么"},
                {"id": "4", "source": "unknown", "title": "x"},
                {"id": "5", "source": "zhihu", "title": "  "},
            ],
        }
        items = parse_items(payload)
        self.assertEqual([i.id for i in items], ["1", "2", "3"])
        self.assertEqual(items[0].rank, 2)
        self.assertTrue(items[1].third_party)
        self.assertEqual(items[1].weight, WEIGHT_THIRD_PARTY)
        self.assertFalse(items[2].ranked)
        self.assertFalse(items[0].to_source()["third_party"])
        self.assertTrue(items[1].to_source()["third_party"])


class SelectorTests(unittest.TestCase):
    def test_blocklist_filters_sensitive_topics(self):
        for title in [
            "某院士被逮捕",
            "某市长落马",
            "高速连环事故致3人死亡",
            "某明星官宣恋情",
            "外交部回应",
        ]:
            self.assertTrue(selector.is_blocked(title), title)
        for title in ["DeepSeek崩了", "风电装机世界第一", "买牙膏避坑指南"]:
            self.assertFalse(selector.is_blocked(title), title)

    def test_prefilter_uses_guard_rules(self):
        guard = SimpleNamespace(
            enabled=True,
            check_input_sync=lambda t: SimpleNamespace(is_safe="违规" not in t),
        )
        kept = selector.prefilter(
            [item("风电装机世界第一"), item("一个违规的话题标题"), item("短")], guard
        )
        self.assertEqual([i.title for i in kept], ["风电装机世界第一"])

    def test_cluster_merges_same_event_across_platforms(self):
        clusters = selector.cluster_items(
            [
                item("DeepSeek崩了", "zhihu", 1),
                item("DeepSeek 崩了！", "weibo", 3),
                item("DeepSeek崩了 官方回应", "toutiao", 2),
                item("风电装机世界第一", "baidu", 5),
            ]
        )
        sizes = sorted(len(c.items) for c in clusters)
        self.assertEqual(sizes, [1, 3])
        big = max(clusters, key=lambda c: len(c.items))
        small = min(clusters, key=lambda c: len(c.items))
        self.assertEqual(big.sources, {"zhihu", "weibo", "toutiao"})
        self.assertGreater(big.score, small.score)

    def test_third_party_weighs_less(self):
        official = selector.Cluster(items=[item("话题甲乙丙丁", "zhihu", 1)])
        third = selector.Cluster(
            items=[item("话题甲乙丙丁", "xhs", 1, third_party=True)]
        )
        self.assertLess(third.score, official.score)

    def _ev(self, title, category, value=8, kp=None, heat=1):
        cluster = selector.Cluster(items=[item(title, rank=heat)])
        return selector.Evaluated(
            cluster=cluster,
            category=category,
            course_title=title,
            knowledge_point=kp or title,
            value=value,
            reason="",
        )

    def test_pick_candidates_quota_dedupe_and_recent(self):
        evs = [
            self._ev("大模型服务为什么会崩：算力与限流", "tech", 9),
            self._ev("大模型服务为什么会崩：算力与限流机制", "tech", 8),
            self._ev("芯片制程是什么意思", "tech", 8),
            self._ev("量子计算入门原理", "tech", 7),
            self._ev("风力发电的原理与挑战", "science", 8),
            self._ev("股市暴跌是怎么发生的", "finance", 8),
            self._ev("牙膏里的氟是怎么防蛀的", "health", 7),
            self._ev("活字印刷术的前世今生", "culture", 7),
            self._ev("租房合同避坑指南", "life", 7),
            self._ev("简历写作的核心方法", "career", 7),
            self._ev("低价值话题", "life", 3),
            self._ev("考研报名与备考入门全攻略", "career", 9),
        ]
        picked = selector.pick_candidates(
            evs, target=8, recent_titles=["考研报名与备考入门全攻略"]
        )
        titles = [p.course_title for p in picked]
        self.assertEqual(len(picked), 8)
        self.assertNotIn("低价值话题", titles)
        self.assertNotIn("考研报名与备考入门全攻略", titles)
        self.assertEqual(
            sum("大模型服务为什么会崩" in t for t in titles), 1, "近似重复只保留一个"
        )
        self.assertEqual(
            {p.category for p in picked},
            {"tech", "science", "finance", "health", "culture", "life", "career"},
        )

    def test_evaluate_parses_llm_json(self):
        clusters = [
            selector.Cluster(items=[item("DeepSeek崩了")]),
            selector.Cluster(items=[item("某某综艺")]),
        ]

        class FakeLLM:
            async def async_think(self, messages, config=None):
                self.prompt = messages[0]["content"]
                return SimpleNamespace(
                    is_error=False,
                    content='```json\n[{"i":0,"keep":true,"category":"tech",'
                    '"course_title":"大模型服务为什么会崩","knowledge_point":"高可用",'
                    '"value":8,"reason":"ok"},{"i":1,"keep":false,"category":"none"},'
                    '{"i":9,"keep":true,"category":"tech","course_title":"越界"}]\n```',
                )

        llm = FakeLLM()
        out = asyncio.run(selector.evaluate(clusters, llm))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].course_title, "大模型服务为什么会崩")
        self.assertIn("DeepSeek崩了", llm.prompt)

    def test_evaluate_retries_and_reports_gateway_outage(self):
        clusters = [selector.Cluster(items=[item("DeepSeek崩了")])]
        ok = SimpleNamespace(
            is_error=False,
            content='[{"i":0,"keep":true,"category":"tech","course_title":"大模型服务为什么会崩","value":8}]',
        )
        down = SimpleNamespace(is_error=True, content="Error: Connection error.")

        class FakeLLM:
            def __init__(self, answers):
                self.answers = list(answers)

            async def async_think(self, messages, config=None):
                return self.answers.pop(0)

        with patch.object(selector, "EVAL_RETRY_DELAYS", (0, 0)):
            out = asyncio.run(selector.evaluate(clusters, FakeLLM([down, ok])))
            self.assertEqual(len(out), 1)
            with self.assertRaisesRegex(
                selector.EvaluationUnavailable, "模型服务不可用"
            ):
                asyncio.run(selector.evaluate(clusters, FakeLLM([down, down, down])))


class _TempDB(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        path = Path(self.tmp.name) / "t.db"

        @contextmanager
        def db():
            conn = sqlite3.connect(path)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

        self.db = db
        self.patches = [
            patch.object(database, "get_db", db),
            patch.object(daily_courses, "get_db", db),
        ]
        for p in self.patches:
            p.start()
        self.video_queue_patch = patch.object(pipeline, "queue_course_video")
        self.video_queue_mock = self.video_queue_patch.start()
        self.addCleanup(self.video_queue_patch.stop)
        with db() as conn:
            repo.ensure_schema(conn)
            conn.execute(
                "CREATE TABLE users(id TEXT PRIMARY KEY, preferences TEXT, "
                "name TEXT, avatar_url TEXT)"
            )
            conn.execute(
                "INSERT INTO users VALUES('u1', ?, '小明', NULL)",
                ('{"interests": ["芯片"]}',),
            )
            conn.execute("INSERT INTO users VALUES('u2', '{}', '小红', NULL)")
            conn.execute("INSERT INTO users VALUES('u3', '{}', '小刚', NULL)")
            conn.execute("INSERT INTO users VALUES('u4', '{}', '小丽', NULL)")

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def add(self, date="2026-10-15", status="candidate", **kw):
        kw.setdefault("title", "芯片制程是什么意思")
        kw.setdefault("category", "tech")
        return repo.insert_course(date, status=status, **kw)


class RepoTests(_TempDB):
    def test_math_problem_is_unique_and_survives_hotboard_refresh(self):
        date = "2026-11-25"
        fields = dict(title="一道数学题", category=repo.MATH_PROBLEM_CATEGORY)
        first = repo.insert_course(date, keep_daily_math_problem=True, **fields)
        assert first
        assert repo.insert_course(date, keep_daily_math_problem=True, **fields) is None
        repo.delete_unreviewed(date)
        assert repo.daily_math_problem(date)["id"] == first
        assert repo.daily_math_problem(date, published=True) is None

    def test_claim_run_is_exclusive(self):
        self.assertTrue(repo.claim_run("2026-10-15"))
        self.assertFalse(repo.claim_run("2026-10-15"))
        self.assertFalse(repo.claim_run("2026-10-15", force=True), "运行中不能重跑")
        repo.finish_run("2026-10-15", "succeeded", stats={"items": 3})
        self.assertFalse(repo.claim_run("2026-10-15"))
        self.assertTrue(repo.claim_run("2026-10-15", force=True))
        self.assertEqual(repo.get_run("2026-10-15")["status"], "running")

    def test_update_with_expected_status(self):
        cid = self.add(sources=[{"source": "zhihu"}], outline=[{"title": "a"}])
        self.assertFalse(repo.update_course(cid, expect=("ready",), status="published"))
        self.assertTrue(repo.update_course(cid, expect=("candidate",), status="queued"))
        course = repo.get_course(cid)
        self.assertEqual(course["status"], "queued")
        self.assertEqual(course["sources"], [{"source": "zhihu"}])

    def test_public_listing_and_progress(self):
        pub = self.add(status="published", session_id="s1")
        self.add(status="ready", session_id="s2", title="另一门课")
        self.add(
            date="2026-10-14", status="published", session_id="s3", title="昨天的课"
        )
        self.assertTrue(repo.is_public_session("s1"))
        self.assertFalse(repo.is_public_session("s2"))
        self.assertEqual(repo.published_dates("2026-10"), ["2026-10-15", "2026-10-14"])
        self.assertEqual(repo.latest_published_date("2026-10-14"), "2026-10-14")
        rows, total = repo.library(q="芯片")
        self.assertEqual((total, rows[0]["id"]), (1, pub))
        rows, total = repo.library(q="100%")
        self.assertEqual(total, 0)

        self.assertEqual(repo.set_progress("u1", pub, "completed"), "completed")
        self.assertEqual(repo.set_progress("u1", pub, "learning"), "completed")
        self.assertEqual(repo.progress_map("u1", [pub]), {pub: "completed"})

    def test_reset_interrupted(self):
        cid = self.add(status="generating")
        repo.claim_run("2026-10-15")
        self.assertEqual(repo.reset_interrupted(), 1)
        self.assertEqual(repo.get_course(cid)["status"], "failed")
        self.assertEqual(repo.get_run("2026-10-15")["status"], "failed")


class CommunityTests(_TempDB):
    """喜欢、评论、回复、举报与后台受众统计。"""

    def setUp(self):
        super().setUp()
        self.patches.append(patch.object(community, "COMMENT_INTERVAL", 0))
        self.patches[-1].start()
        self.guard = SimpleNamespace(enabled=False)
        self.patches.append(patch.object(community, "_guard", lambda: self.guard))
        self.patches[-1].start()
        self.cid = self.add(
            status="published",
            cards=[{"index": 0, "doc_id": "d0", "title": "第一张"}],
            outline=[{"title": "第一张"}],
        )
        self.course = repo.get_course(self.cid)
        app = FastAPI()
        app.include_router(daily_courses.router)
        app.include_router(admin_daily_courses.router)
        self.user = {"id": "u1"}
        app.dependency_overrides[get_current_user] = lambda: self.user["id"]
        self.client = TestClient(app)
        for p in (
            patch.object(
                admin_auth, "JWT_SECRET", "test-only-admin-secret-32-characters"
            ),
            patch.object(admin_auth, "ADMIN_USERNAME", "admin"),
            patch.object(admin_auth, "ADMIN_PASSWORD", "test-admin-password"),
            patch.object(repo, "beijing_today", lambda: "2026-10-15"),
        ):
            self.patches.append(p)
            p.start()
        self.admin = {"Authorization": "Bearer " + admin_auth.create_admin_token()}

    def tearDown(self):
        self.client.close()
        super().tearDown()

    def post(self, content, user="u1", **kw):
        self.user["id"] = user
        return self.client.post(
            f"/api/daily-courses/{self.cid}/comments",
            json={"content": content, **kw},
        )

    def test_like_is_idempotent_and_counted(self):
        for _ in range(2):
            res = self.client.post(
                f"/api/daily-courses/{self.cid}/like", json={"liked": True}
            )
        self.assertEqual(res.json(), {"liked": True, "likes": 1})
        self.user["id"] = "u2"
        self.client.post(f"/api/daily-courses/{self.cid}/like", json={"liked": True})
        detail = self.client.get(f"/api/daily-courses/{self.cid}").json()
        self.assertEqual((detail["likes"], detail["liked"]), (2, True))
        res = self.client.post(
            f"/api/daily-courses/{self.cid}/like", json={"liked": False}
        )
        self.assertEqual(res.json()["likes"], 1)
        today = self.client.get("/api/daily-courses/by-date/2026-10-15").json()
        self.assertEqual(today["courses"][0]["likes"], 1)

    def test_unpublished_course_has_no_community(self):
        hidden = self.add(status="ready", title="未发布")
        body = {"content": "你好呀", "liked": True}
        base = f"/api/daily-courses/{hidden}"
        self.assertEqual(self.client.post(f"{base}/like", json=body).status_code, 404)
        self.assertEqual(self.client.get(f"{base}/comments").status_code, 404)
        self.assertEqual(
            self.client.post(f"{base}/comments", json=body).status_code, 404
        )

    def test_comment_validation_and_threading(self):
        self.assertEqual(self.post("a").status_code, 400)
        self.assertEqual(self.post("x" * 501).status_code, 400)
        self.assertEqual(self.post("好", kind="spam").status_code, 400)
        self.assertEqual(self.post("好的", card_index=5).status_code, 400)

        top = self.post("第一张讲得很清楚", kind="praise", card_index=0).json()
        self.assertEqual(
            (top["kind_label"], top["card_index"], top["mine"], top["author"]["name"]),
            ("讲得好", 0, True, "小明"),
        )
        reply = self.post("我也觉得", user="u2", parent_id=top["id"]).json()
        nested = self.post("同意", user="u3", parent_id=reply["id"]).json()
        self.assertEqual(nested["parent_id"], top["id"], "回复的回复挂到顶层评论下")
        self.assertEqual(self.post("x", parent_id="nope").status_code, 400)

        self.user["id"] = "u3"
        data = self.client.get(f"/api/daily-courses/{self.cid}/comments").json()
        self.assertEqual((data["total"], data["all"]), (1, 3))
        self.assertEqual(len(data["comments"][0]["replies"]), 2)
        self.assertFalse(data["comments"][0]["mine"])
        self.assertEqual(data["counts"]["praise"], 1)
        listing = self.client.get(f"/api/daily-courses/{self.cid}").json()
        self.assertEqual(listing["comment_count"], 3)

    def test_filter_and_sort(self):
        a = self.post("提个问题吧", kind="question").json()
        self.post("这里有错误", kind="issue", card_index=0)
        self.user["id"] = "u2"
        self.client.post(f"/api/daily-courses/comments/{a['id']}/like", json={})
        base = f"/api/daily-courses/{self.cid}/comments"
        hot = self.client.get(base).json()["comments"]
        self.assertEqual(hot[0]["id"], a["id"])
        self.assertTrue(hot[0]["liked"])
        issues = self.client.get(f"{base}?kind=issue").json()
        self.assertEqual([c["kind"] for c in issues["comments"]], ["issue"])
        by_card = self.client.get(f"{base}?card=0&sort=new").json()
        self.assertEqual(by_card["total"], 1)

    def test_comment_like_toggle_does_not_double_count(self):
        c = self.post("一条评论").json()
        url = f"/api/daily-courses/comments/{c['id']}/like"
        self.user["id"] = "u2"
        self.client.post(url, json={"liked": True})
        res = self.client.post(url, json={"liked": True})
        self.assertEqual(res.json()["like_count"], 1)
        res = self.client.post(url, json={"liked": False})
        self.assertEqual(res.json()["like_count"], 0)
        res = self.client.post(url, json={"liked": False})
        self.assertEqual(res.json()["like_count"], 0)

    def test_only_author_can_delete_and_deleted_is_masked(self):
        c = self.post("要删除的评论").json()
        reply = self.post("一条回复", user="u2", parent_id=c["id"]).json()
        self.user["id"] = "u2"
        res = self.client.delete(f"/api/daily-courses/comments/{c['id']}")
        self.assertEqual(res.status_code, 400)
        self.user["id"] = "u1"
        res = self.client.delete(f"/api/daily-courses/comments/{c['id']}")
        self.assertEqual(res.status_code, 200)
        data = self.client.get(f"/api/daily-courses/{self.cid}/comments").json()
        top = data["comments"][0]
        self.assertTrue(top["removed"])
        self.assertEqual(top["content"], "该评论已删除")
        self.assertEqual(top["author"]["name"], "")
        self.assertEqual(top["replies"][0]["id"], reply["id"], "回复仍可见")
        self.assertEqual(self.post("回复已删评论", parent_id=c["id"]).status_code, 400)

    def test_reports_hide_after_threshold(self):
        c = self.post("可疑评论").json()
        url = f"/api/daily-courses/comments/{c['id']}/report"
        self.user["id"] = "u1"
        self.assertEqual(self.client.post(url).status_code, 400, "不能举报自己")
        for user in ("u2", "u2", "u3"):
            self.user["id"] = user
            self.client.post(url)
        self.assertEqual(
            self.client.get(f"/api/daily-courses/{self.cid}/comments").json()["total"],
            1,
        )
        self.user["id"] = "u4"
        self.client.post(url)
        data = self.client.get(f"/api/daily-courses/{self.cid}/comments").json()
        self.assertEqual((data["total"], data["all"]), (0, 0), "3 个不同用户举报后隐藏")
        admin = self.client.get(
            "/api/admin/daily-courses/feedback/comments?filter=hidden",
            headers=self.admin,
        ).json()
        self.assertEqual(admin["comments"][0]["report_count"], 3)

    def test_content_guard_rejects_unsafe_comment(self):
        async def check(text):
            return SimpleNamespace(is_safe="违规" not in text, reason="内容未通过审核")

        self.guard = SimpleNamespace(enabled=True, check_input=check)
        res = self.post("这是违规内容")
        self.assertEqual(
            (res.status_code, res.json()["detail"]), (400, "内容未通过审核")
        )
        self.assertEqual(self.post("正常的讨论").status_code, 200)

    def test_rate_limits(self):
        with patch.object(community, "COMMENT_INTERVAL", 60):
            self.assertEqual(self.post("第一条").status_code, 200)
            res = self.post("第二条")
            self.assertEqual(res.status_code, 400)
            self.assertIn("太快", res.json()["detail"])
        with patch.object(community, "COMMENT_DAILY_MAX", 1):
            res = self.post("第三条")
            self.assertEqual(res.status_code, 400)
            self.assertIn("上限", res.json()["detail"])

    def test_admin_feedback_overview_and_moderation(self):
        repo.set_progress("u1", self.cid, "completed")
        repo.set_progress("u2", self.cid, "learning")
        self.user["id"] = "u1"
        self.client.post(f"/api/daily-courses/{self.cid}/like", json={"liked": True})
        issue = self.post("第一张的数据有误", kind="issue", card_index=0).json()
        self.post("讲得很好", user="u2", kind="praise")

        base = "/api/admin/daily-courses/feedback"
        overview = self.client.get(f"{base}/overview", headers=self.admin).json()
        row = overview["courses"][0]
        self.assertEqual(
            (row["learners"], row["completed"], row["completion_rate"]), (2, 1, 0.5)
        )
        self.assertEqual((row["likes"], row["comments"], row["open_issues"]), (1, 2, 1))
        self.assertEqual(row["kinds"]["praise"], 1)
        self.assertEqual(overview["totals"]["open_issues"], 1)

        listing = self.client.get(
            f"{base}/comments?filter=open_issues", headers=self.admin
        ).json()
        self.assertEqual(listing["comments"][0]["card_title"], "第一张")
        self.assertEqual(listing["comments"][0]["author"]["name"], "小明")

        def act(action, note=""):
            return self.client.post(
                f"{base}/comments/{issue['id']}",
                json={"action": action, "note": note},
                headers=self.admin,
            )

        self.assertEqual(act("resolve").status_code, 200)
        self.assertEqual(act("note", "已修正，感谢反馈").status_code, 200)
        overview = self.client.get(f"{base}/overview", headers=self.admin).json()
        self.assertEqual(overview["courses"][0]["open_issues"], 0)
        self.user["id"] = "u2"
        shown = self.client.get(
            f"/api/daily-courses/{self.cid}/comments?kind=issue"
        ).json()
        self.assertEqual(shown["comments"][0]["admin_note"], "已修正，感谢反馈")
        self.assertTrue(shown["comments"][0]["resolved"])

        self.assertEqual(act("hide").status_code, 200)
        self.assertEqual(
            self.client.get(
                f"/api/daily-courses/{self.cid}/comments?kind=issue"
            ).json()["total"],
            0,
        )
        self.assertEqual(act("restore").status_code, 200)
        self.assertEqual(
            self.client.get(
                f"/api/daily-courses/{self.cid}/comments?kind=issue"
            ).json()["total"],
            1,
        )
        self.assertEqual(act("explode").status_code, 400)

    def test_admin_feedback_requires_admin(self):
        res = self.client.get("/api/admin/daily-courses/feedback/overview")
        self.assertIn(res.status_code, (401, 403))


class SelectionRetryTests(_TempDB):
    DATE = "2026-10-15"

    def setUp(self):
        super().setUp()
        self.spawned = []

        def fake_spawn(coro, name):
            coro.close()
            self.spawned.append(name)
            return SimpleNamespace(add_done_callback=lambda cb: None, done=lambda: True)

        self.addCleanup(pipeline._SELECT_TASKS.clear)
        self.patches += [
            patch.object(repo, "beijing_today", lambda: self.DATE),
            patch.object(pipeline, "_spawn", fake_spawn),
        ]
        for p in self.patches[-2:]:
            p.start()

    def _backdate(self, course_id, minutes=60):
        with self.db() as conn:
            conn.execute(
                "UPDATE daily_courses SET updated_at=? WHERE id=?",
                (
                    (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat(
                        timespec="seconds"
                    ),
                    course_id,
                ),
            )

    def _fail(self, message="HotboardUnavailable: 热榜服务不可达", minutes_ago=60):
        repo.claim_run(self.DATE)
        repo.finish_run(self.DATE, "failed", message, {"stage": "fetch"})
        old = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat(
            timespec="seconds"
        )
        with self.db() as conn:
            conn.execute(
                "UPDATE daily_course_runs SET finished_at=? WHERE date=?",
                (old, self.DATE),
            )

    def test_failed_selection_is_retried_after_interval(self):
        self._fail()
        self.assertEqual(pipeline.retry_info(self.DATE)["attempt"], 1)
        self.assertEqual(pipeline.scheduler_tick(), "retry")
        run = repo.get_run(self.DATE)
        self.assertEqual((run["status"], run["auto_retries"]), ("running", 1))
        self.assertEqual(len(self.spawned), 1)
        self.assertIsNone(pipeline.scheduler_tick(), "运行中不会重复触发")

    def test_waits_for_interval_and_stops_after_max(self):
        self._fail(minutes_ago=1)
        self.assertIsNone(pipeline.scheduler_tick())
        with self.db() as conn:
            conn.execute("UPDATE daily_course_runs SET auto_retries=3")
        self._fail()
        info = pipeline.retry_info(self.DATE)
        self.assertTrue(info["exhausted"])
        self.assertIsNone(pipeline.scheduler_tick())
        self.assertEqual(self.spawned, [])

    def test_admin_stop_and_manual_mode_do_not_retry(self):
        self._fail(message="管理员已停止选题，可重新选题")
        self.assertIsNone(pipeline.retry_info(self.DATE))
        self._fail()
        pipeline.update_config(auto_run=False)
        self.assertIsNone(pipeline.retry_info(self.DATE))
        self.assertIsNone(pipeline.scheduler_tick())

    def test_failed_course_with_no_cards_is_regenerated_later(self):
        """回归：网关抖动导致一门课 0 张卡片，稍后自动补跑，且不会无限重试。"""
        cid = self.add(status="failed", outline=[{"title": "a"}], error="连接失败")
        self._backdate(cid, minutes=5)
        self.assertEqual(pipeline.auto_retry_courses(self.DATE), 0, "间隔未到不重试")
        self._backdate(cid, minutes=60)
        self.assertEqual(pipeline.auto_retry_courses(self.DATE), 1)
        self.assertEqual(repo.get_course(cid)["status"], "queued")
        self.assertEqual(repo.get_course(cid)["auto_retries"], 1)

        repo.update_course(cid, status="failed")
        self._backdate(cid, minutes=60)
        with self.db() as conn:
            conn.execute("UPDATE daily_courses SET auto_retries=2 WHERE id=?", (cid,))
        self.assertEqual(pipeline.auto_retry_courses(self.DATE), 0, "已达上限不再重试")

        half = self.add(
            status="failed",
            outline=[{"title": "a"}],
            cards=[{"index": 0, "doc_id": "d", "title": "a"}],
        )
        self._backdate(half, minutes=60)
        self.assertEqual(
            pipeline.auto_retry_courses(self.DATE), 0, "有卡片的走人工重试"
        )
        self.assertEqual(repo.get_course(half)["status"], "failed")

    def test_first_run_of_the_day_starts_selection(self):
        self.assertEqual(pipeline.scheduler_tick(), "start")
        self.assertEqual(repo.get_run(self.DATE)["auto_retries"], 0)


class SchemaMigrationTests(unittest.TestCase):
    def test_old_table_gets_cards_column(self):
        conn = sqlite3.connect(":memory:")
        conn.execute(
            "CREATE TABLE daily_courses(id TEXT PRIMARY KEY, date TEXT NOT NULL, "
            "status TEXT, title TEXT NOT NULL, session_id TEXT, created_at TEXT, "
            "updated_at TEXT)"
        )
        conn.execute(
            "CREATE TABLE daily_course_runs(date TEXT PRIMARY KEY, status TEXT NOT NULL, "
            "message TEXT NOT NULL DEFAULT '', stats TEXT NOT NULL DEFAULT '{}', "
            "started_at TEXT NOT NULL, finished_at TEXT)"
        )
        repo.ensure_schema(conn)
        repo.ensure_schema(conn)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(daily_courses)")}
        self.assertIn("cards", cols)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(daily_course_runs)")}
        self.assertIn("auto_retries", cols)
        conn.close()


class PipelineStateTests(_TempDB):
    def test_publish_requires_ready_and_force_when_flagged(self):
        cid = self.add()
        with self.assertRaises(pipeline.DailyCourseError):
            pipeline.publish(cid)
        repo.update_course(
            cid,
            status="ready",
            moderation={"checked": True, "flagged": [{"file": "x"}]},
        )
        with self.assertRaises(pipeline.DailyCourseError):
            pipeline.publish(cid)
        self.assertEqual(pipeline.publish(cid, force=True)["status"], "published")
        self.assertEqual(pipeline.take_offline(cid)["status"], "offline")
        self.assertEqual(pipeline.publish(cid, force=True)["status"], "published")

    def test_reject_restore_and_meta_validation(self):
        cid = self.add()
        self.assertEqual(pipeline.reject(cid)["status"], "rejected")
        self.assertEqual(pipeline.restore(cid)["status"], "candidate")
        with self.assertRaises(pipeline.DailyCourseError):
            pipeline.update_meta(cid, title="短")
        with self.assertRaises(pipeline.DailyCourseError):
            pipeline.update_meta(cid, category="politics")
        self.assertEqual(
            pipeline.update_meta(cid, title="新的课程标题示例")["title"],
            "新的课程标题示例",
        )


class AccessTests(_TempDB):
    def test_only_published_system_sessions_are_readable(self):
        self.add(status="published", session_id="pub")
        self.add(status="offline", session_id="off", title="下架课")
        self.assertTrue(access.can_read_session("u1", "x", "u1"))
        self.assertTrue(access.can_read_session("__system__", "pub", "u1"))
        self.assertFalse(access.can_read_session("__system__", "off", "u1"))
        self.assertFalse(access.can_read_session("other", "pub", "u1"))

    def test_document_resolver_allows_published_course_documents(self):
        from services import document_resolver
        from services.document_resolver import DocumentNotFound

        self.add(status="published", session_id="pub")
        doc = SimpleNamespace(
            id="d", user_id="__system__", generated_from_session_id="pub"
        )
        document_resolver._check_owner(doc, "u1")
        doc.generated_from_session_id = "draft"
        with self.assertRaises(DocumentNotFound):
            document_resolver._check_owner(doc, "u1")

    def test_session_detail_is_readonly_without_messages(self):
        from services.tutor_service import TutorService

        self.add(status="published", session_id="pub")
        service = TutorService.__new__(TutorService)
        detail = SimpleNamespace(
            model_copy=lambda update: SimpleNamespace(**update, id="pub")
        )
        service.session_repo = SimpleNamespace(
            get_by_id=lambda sid: SimpleNamespace(user_id="__system__"),
            get_detail=lambda sid: detail,
        )
        service._assert_owner = lambda uid, sid: False
        result = service.get_session_detail("u1", "pub")
        self.assertTrue(result.readonly)
        self.assertEqual(result.messages, [])
        self.assertIsNone(service.get_session_detail("u1", "draft"))

    def test_system_user_never_counts_quota(self):
        self.assertFalse(credit_quota.is_using_platform_key("__system__", "llm"))


class RouterTests(_TempDB):
    def setUp(self):
        super().setUp()
        self.patches += [
            patch.object(
                admin_auth, "JWT_SECRET", "test-only-admin-secret-32-characters"
            ),
            patch.object(admin_auth, "ADMIN_USERNAME", "admin"),
            patch.object(admin_auth, "ADMIN_PASSWORD", "test-admin-password"),
            patch.object(repo, "beijing_today", lambda: "2026-10-15"),
        ]
        for p in self.patches[2:]:
            p.start()
        app = FastAPI()
        app.include_router(daily_courses.router)
        app.include_router(admin_daily_courses.router)
        app.dependency_overrides[get_current_user] = lambda: "u1"
        self.client = TestClient(app)
        self.admin = {"Authorization": "Bearer " + admin_auth.create_admin_token()}

    def tearDown(self):
        self.client.close()
        super().tearDown()

    def test_user_endpoints_only_show_published_without_sources(self):
        self.add(
            date="2026-10-14",
            status="published",
            session_id="s1",
            sources=[{"source": "xhs-thirdparty", "title": "原始热搜"}],
            reason="内部理由",
            outline=[{"title": "第一章"}, {"title": "第二章"}],
        )
        self.add(status="candidate", title="未发布的候选课")
        res = self.client.get("/api/daily-courses/today").json()
        self.assertEqual(res["date"], "2026-10-14")
        self.assertFalse(res["is_today"])
        course = res["courses"][0]
        for hidden in ("sources", "reason", "moderation", "cover_scene"):
            self.assertNotIn(hidden, course)
        self.assertNotIn("xhs", str(res))
        self.assertEqual(course["chapter_count"], 2)
        self.assertTrue(course["recommended"], "命中用户兴趣『芯片』")
        self.assertEqual(
            self.client.get("/api/daily-courses/by-date/2026-10-15").json()["courses"],
            [],
        )
        self.assertEqual(
            self.client.get("/api/daily-courses/by-date/bad").status_code, 400
        )
        lib = self.client.get("/api/daily-courses/library?category=tech").json()
        self.assertEqual(lib["total"], 1)

    def test_progress_and_cover_only_for_published(self):
        draft = self.add()
        self.assertEqual(
            self.client.post(
                f"/api/daily-courses/{draft}/progress", json={"status": "learning"}
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(f"/api/daily-courses/{draft}/cover").status_code, 404
        )
        pub = self.add(status="published", session_id="s1")
        res = self.client.post(
            f"/api/daily-courses/{pub}/progress", json={"status": "learning"}
        )
        self.assertEqual(res.json(), {"status": "learning"})

    def test_cover_path_rejects_traversal(self):
        self.assertIsNone(cover.cover_path("../t.db"))
        self.assertIsNone(cover.cover_path(".hidden"))

    def test_admin_requires_token_and_shows_sources(self):
        self.assertIn(
            self.client.get("/api/admin/daily-courses").status_code, (401, 403)
        )
        cid = self.add(sources=[{"source": "zhihu", "title": "原始热搜"}])
        res = self.client.get(
            "/api/admin/daily-courses?date=2026-10-15", headers=self.admin
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["courses"][0]["sources"][0]["title"], "原始热搜")
        res = self.client.post(
            f"/api/admin/daily-courses/{cid}/publish", json={}, headers=self.admin
        )
        self.assertEqual(res.status_code, 409)
        res = self.client.post(
            f"/api/admin/daily-courses/{cid}/reject", headers=self.admin
        )
        self.assertEqual(res.json()["status"], "rejected")
        res = self.client.get(
            f"/api/admin/daily-courses/{cid}/cards/not-a-card", headers=self.admin
        )
        self.assertEqual(res.status_code, 404)
        res = self.client.get("/api/admin/daily-courses", headers=self.admin)
        self.assertIn("auto_run", res.json()["schedule"])

    def test_admin_console_endpoints(self):
        res = self.client.put(
            "/api/admin/daily-courses/config",
            json={"auto_run": False, "candidates": 6},
            headers=self.admin,
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual((res.json()["auto_run"], res.json()["candidates"]), (False, 6))
        res = self.client.put(
            "/api/admin/daily-courses/config", json={"hour": 30}, headers=self.admin
        )
        self.assertEqual(res.status_code, 422)

        cid = self.add(status="generating", outline=[{"title": "a"}, {"title": "b"}])
        res = self.client.post(
            "/api/admin/daily-courses/stop", json={}, headers=self.admin
        )
        self.assertEqual(res.json()["courses"], 1)
        self.assertEqual(repo.get_course(cid)["status"], "failed")

        overview = self.client.get(
            "/api/admin/daily-courses", headers=self.admin
        ).json()
        self.assertIn("live", overview)
        self.assertTrue(any("已停止生成" in e["message"] for e in overview["events"]))
        res = self.client.get(
            "/api/admin/daily-courses/events?date=2026-10-15", headers=self.admin
        )
        self.assertEqual(res.status_code, 200)

        spawned = []

        def fake_spawn(coro, name):
            asyncio.get_running_loop()  # 路由必须在事件循环里调用
            coro.close()
            spawned.append(name)

        with patch.object(pipeline, "_spawn", fake_spawn):
            res = self.client.post(
                f"/api/admin/daily-courses/{cid}/generate", headers=self.admin
            )
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["status"], "queued")
        self.assertEqual(len(spawned), 1)

    def test_detail_returns_cards_only_when_published(self):
        cards = [{"index": 0, "doc_id": "d0", "title": "卡一"}]
        draft = self.add(cards=cards)
        self.assertEqual(
            self.client.get(f"/api/daily-courses/{draft}").status_code, 404
        )
        pub = self.add(status="published", session_id="s1", cards=cards)
        res = self.client.get(f"/api/daily-courses/{pub}").json()
        self.assertEqual(res["cards"], [{"doc_id": "d0", "title": "卡一"}])
        self.assertEqual(res["chapter_count"], 1)
        self.assertNotIn("sources", res)

    def test_admin_card_preview_inlines_images(self):
        doc_id = "0f0f0f0f-0000-4000-8000-000000000001"
        with tempfile.TemporaryDirectory() as tmp:
            card_dir = Path(tmp) / doc_id
            (card_dir / "images").mkdir(parents=True)
            (card_dir / "images" / "a.png").write_bytes(b"PNG")
            (card_dir / "card.html").write_text(
                f'<img src="/api/documents/{doc_id}/asset/images/a.png">',
                encoding="utf-8",
            )
            cid = self.add(cards=[{"index": 0, "doc_id": doc_id, "title": "卡"}])
            with patch.object(admin_daily_courses, "CARDS_DIR", Path(tmp)):
                res = self.client.get(
                    f"/api/admin/daily-courses/{cid}/cards/{doc_id}",
                    headers=self.admin,
                )
        self.assertEqual(res.status_code, 200)
        self.assertIn("data:image/png;base64,UE5H", res.text)


class CardGenerationTests(_TempDB):
    def setUp(self):
        super().setUp()
        pipeline._GEN_SEM = None
        pipeline._PAUSED_UNTIL = 0.0
        # 退避等待在测试里没有意义，置零；纯卡片生成状态机单测默认关闭自动发布，另有专门测试覆盖自动发布
        self.patches += [
            patch.object(pipeline, "CARD_RETRY_DELAYS", (0, 0)),
            patch.object(pipeline, "CONNECT_PAUSE_SECONDS", 0),
            patch.dict("os.environ", {"DAILY_COURSES_AUTO_PUBLISH": "false"}),
        ]
        for p in self.patches[-3:]:
            p.start()
        plan = [{"title": f"卡{i}", "goal": "g", "points": "p"} for i in range(3)]
        self.cid = self.add(status="queued", outline=plan)
        self.calls = []
        self.fail_index = {1}

        async def fake_card(session_id, course, index, spec):
            self.calls.append(index)
            if index in self.fail_index:
                return "", "Error: boom"
            return f"doc{index}", ""

        async def fake_moderate(cards):
            return {"checked": True, "flagged": [], "chunks": len(cards)}

        self.patches += [
            patch.object(pipeline, "_generate_card", fake_card),
            patch.object(pipeline, "_create_session", lambda title: "sess1"),
            patch.object(pipeline, "moderate_cards", fake_moderate),
        ]
        for p in self.patches[-3:]:
            p.start()

    def test_generates_cards_sequentially_and_resumes_missing(self):
        asyncio.run(pipeline._generate(self.cid))
        course = repo.get_course(self.cid)
        self.assertEqual(course["status"], "failed")
        self.assertIn("已生成 2/3", course["error"])
        self.assertEqual([c["doc_id"] for c in course["cards"]], ["doc0", "doc2"])
        self.assertEqual(course["session_id"], "sess1")

        self.fail_index = set()
        self.calls.clear()
        repo.update_course(self.cid, status="queued")
        asyncio.run(pipeline._generate(self.cid))
        course = repo.get_course(self.cid)
        self.assertEqual(self.calls, [1], "重试只补齐缺失的卡片")
        self.assertEqual(course["status"], "ready")
        self.assertEqual([c["index"] for c in course["cards"]], [0, 1, 2])

    def test_queue_top_candidates_respects_limit(self):
        spawned = []

        def fake_spawn(coro, name):
            coro.close()
            spawned.append(name)

        for i in range(4):
            self.add(status="candidate", title=f"候选课程{i}", score=i)
        with (
            patch.object(pipeline, "_spawn", fake_spawn),
            patch.dict("os.environ", {"DAILY_COURSES_AUTO_GENERATE": "3"}),
        ):
            queued = pipeline.queue_top_candidates("2026-10-15")
        self.assertEqual(queued, 2, "已有 1 门在队列中，只再排 2 门")
        statuses = {c["title"]: c["status"] for c in repo.list_courses("2026-10-15")}
        self.assertEqual(statuses["候选课程3"], "queued")
        self.assertEqual(statuses["候选课程0"], "candidate")

    def test_ai_math_does_not_consume_a_regular_course_slot(self):
        date = "2026-10-15"
        ai = self.add(
            date=date, status="ready", category=repo.AI_MATH_CATEGORY, title="AI 数学"
        )
        for index in range(8):
            self.add(date=date, status="candidate", title=f"普通候选{index}")
        with (
            patch.object(
                pipeline, "_spawn", side_effect=lambda coro, _name: coro.close()
            ),
            patch.dict("os.environ", {"DAILY_COURSES_AUTO_GENERATE": "8"}),
        ):
            self.assertEqual(pipeline.queue_top_candidates(date), 7)
        courses = repo.list_courses(date, ["queued", "ready"])
        self.assertEqual(len(courses), 9)
        self.assertFalse(pipeline.start_ai_math(date))
        self.assertIsNone(
            repo.insert_course(
                date,
                keep_daily_ai_math=True,
                category=repo.AI_MATH_CATEGORY,
                title="重复课",
            )
        )
        self.assertEqual(repo.get_course(ai)["status"], "ready")

    def test_generation_writes_events_and_clears_live_state(self):
        asyncio.run(pipeline._generate(self.cid))
        messages = [e["message"] for e in repo.list_events("2026-10-15")]
        self.assertTrue(any("开始生成" in m for m in messages))
        self.assertTrue(any("第 1/3 张" in m and "已完成" in m for m in messages))
        self.assertTrue(any("第 2/3 张" in m and "失败" in m for m in messages))
        self.assertEqual(pipeline.live_state(), {})

    def test_stop_generation_keeps_cards(self):
        started = asyncio.Event()

        async def slow_card(session_id, course, index, spec):
            if index == 0:
                return "doc0", ""
            started.set()
            await asyncio.sleep(30)
            return "never", ""

        async def scenario():
            with patch.object(pipeline, "_generate_card", slow_card):
                task = asyncio.create_task(pipeline._generate(self.cid))
                pipeline._GEN_TASKS[self.cid] = task
                await started.wait()
                await asyncio.sleep(0)
                active = pipeline.live_state()[self.cid]["active"]
                self.assertEqual([a["index"] for a in active], [1, 2])
                pipeline.stop_generation(self.cid)
                with self.assertRaises(asyncio.CancelledError):
                    await task

        asyncio.run(scenario())
        course = repo.get_course(self.cid)
        self.assertEqual(course["status"], "failed")
        self.assertIn("管理员已停止，已生成 1/3", course["error"])
        self.assertFalse(course["error"].startswith(repo.INTERRUPTED_ERROR))

    def test_cards_of_a_course_are_generated_concurrently(self):
        running, peak = 0, 0

        async def card(session_id, course, index, spec):
            nonlocal running, peak
            running += 1
            peak = max(peak, running)
            await asyncio.sleep(0.05 * (3 - index))  # 后面的卡片先完成
            running -= 1
            return f"doc{index}", ""

        with patch.object(pipeline, "_generate_card", card):
            asyncio.run(pipeline._generate(self.cid))
        course = repo.get_course(self.cid)
        self.assertEqual(course["status"], "ready")
        self.assertEqual(peak, 3)
        self.assertEqual([c["index"] for c in course["cards"]], [0, 1, 2])
        self.assertEqual(
            [c["doc_id"] for c in course["cards"]], ["doc0", "doc1", "doc2"]
        )

        repo.update_course(self.cid, status="queued", cards=[])
        running, peak = 0, 0
        with (
            patch.object(pipeline, "_generate_card", card),
            patch.dict("os.environ", {"DAILY_COURSES_CARD_CONCURRENCY": "1"}),
        ):
            asyncio.run(pipeline._generate(self.cid))
        self.assertEqual(peak, 1)

    def test_connect_failure_pauses_the_queue(self):
        """回归：模型网关抖动时，整门课瞬间全挂，后续课程必须暂停而不是连锁失败。"""
        sleeps = []

        async def broken(session_id, course, index, spec):
            return (
                "",
                "Error: 卡片生成已停止（error）\n[Loop] LLM 错误于 step 1: Connection error.",
            )

        async def fake_sleep(seconds):
            sleeps.append(seconds)

        with (
            patch.object(pipeline, "_generate_card", broken),
            patch.object(pipeline.asyncio, "sleep", fake_sleep),
            patch.object(pipeline, "CONNECT_PAUSE_SECONDS", 120),
        ):
            asyncio.run(pipeline._generate(self.cid))
        course = repo.get_course(self.cid)
        self.assertEqual(course["status"], "failed")
        self.assertTrue(pipeline.is_connect_error("Connection error."))
        self.assertGreater(pipeline._PAUSED_UNTIL, 0)
        # 3 张卡各 2 次退避等待，且没有任何张成功
        self.assertEqual(len([s for s in sleeps if s == 0]), 6)
        self.assertTrue(
            any("暂停 120 秒" in e["message"] for e in repo.list_events("2026-10-15"))
        )

    def test_connect_error_detection(self):
        for text in (
            "Connection error.",
            "APIConnectionError: connect timeout",
            "Error code: 503",
            "卡片生成超时",
        ):
            self.assertTrue(pipeline.is_connect_error(text), text)
        for text in ("卡片计划不足 3 张", "Error: 卡片质量检查未通过"):
            self.assertFalse(pipeline.is_connect_error(text), text)

    def test_failed_card_is_retried_automatically(self):
        attempts = {}

        async def flaky(session_id, course, index, spec):
            attempts[index] = attempts.get(index, 0) + 1
            if index == 1 and attempts[index] == 1:
                return "", "Error: 卡片质量检查未通过"
            return f"doc{index}", ""

        with patch.object(pipeline, "_generate_card", flaky):
            asyncio.run(pipeline._generate(self.cid))
        self.assertEqual(repo.get_course(self.cid)["status"], "ready")
        self.assertEqual(attempts[1], 2)
        self.video_queue_mock.assert_called_once_with(self.cid)

    def test_queue_outside_event_loop_rolls_back(self):
        """回归：同步线程里重试曾导致 no running event loop 且课程卡在排队中。"""
        repo.update_course(self.cid, status="failed", error="已生成 2/3")
        with self.assertRaises(pipeline.DailyCourseError):
            pipeline.queue_generation(self.cid)
        course = repo.get_course(self.cid)
        self.assertEqual((course["status"], course["error"]), ("failed", "已生成 2/3"))

    def test_backfill_covers_retries_and_saves(self):
        calls = []

        async def flaky_cover(course_id, scene, title):
            calls.append(course_id)
            if len(calls) == 1:
                raise RuntimeError("Read timed out")
            return f"{course_id}.webp"

        async def no_sleep(_):
            return None

        repo.update_course(self.cid, status="ready")
        with (
            patch.object(pipeline, "generate_cover", flaky_cover),
            patch.object(pipeline.asyncio, "sleep", no_sleep),
        ):
            asyncio.run(pipeline._backfill_covers("2026-10-15"))
        self.assertEqual(len(calls), 2)
        self.assertEqual(repo.get_course(self.cid)["cover_file"], f"{self.cid}.webp")
        self.assertEqual(pipeline.missing_covers("2026-10-15"), [])

    def test_auto_publish_publishes_clean_course_and_holds_flagged(self):
        self.fail_index = set()
        with patch.dict("os.environ", {"DAILY_COURSES_AUTO_PUBLISH": "true"}):
            asyncio.run(pipeline._generate(self.cid))
        self.assertEqual(repo.get_course(self.cid)["status"], "published")

        flagged_cid = self.add(
            status="queued",
            title="含可疑片段课程",
            outline=[{"title": f"卡{i}", "goal": "g", "points": "p"} for i in range(3)],
        )

        async def flagged_moderate(cards):
            return {
                "checked": True,
                "flagged": [{"file": "第 1 张", "category": "test", "detail": "hit"}],
                "chunks": len(cards),
            }

        with (
            patch.dict("os.environ", {"DAILY_COURSES_AUTO_PUBLISH": "true"}),
            patch.object(pipeline, "moderate_cards", flagged_moderate),
        ):
            asyncio.run(pipeline._generate(flagged_cid))
        self.assertEqual(repo.get_course(flagged_cid)["status"], "ready")

    def test_config_overrides_env_and_validates(self):
        with patch.dict("os.environ", {"DAILY_COURSES_AUTO_GENERATE": "3"}):
            self.assertEqual(pipeline.schedule_info()["auto_generate"], 3)
            pipeline.update_config(auto_generate=5, auto_run=False, hour=None)
            info = pipeline.schedule_info()
        self.assertEqual((info["auto_generate"], info["auto_run"]), (5, False))
        self.assertEqual(info["next_run"], "")
        with self.assertRaises(pipeline.DailyCourseError):
            pipeline.update_config(hour=24)

    def test_queue_top_candidates_without_limit_queues_all(self):
        def fake_spawn(coro, name):
            coro.close()

        for i in range(3):
            self.add(status="candidate", title=f"候选课程{i}", score=i)
        with patch.object(pipeline, "_spawn", fake_spawn):
            self.assertEqual(pipeline.queue_top_candidates("2026-10-15", limit=0), 3)

    def test_design_outline_parses_cards(self):
        class FakeLLM:
            async def async_think(self, messages, config=None):
                return SimpleNamespace(
                    is_error=False,
                    content='{"title":"大模型服务为什么会崩","summary":"s",'
                    '"cards":[{"title":"a","goal":"g","points":"p"},{"goal":"无标题"}],'
                    '"est_minutes":99,"cover_scene":"servers"}',
                )

        ev = selector.Evaluated(
            cluster=selector.Cluster(items=[item("DeepSeek崩了")]),
            category="tech",
            course_title="t",
            knowledge_point="k",
            value=8,
            reason="",
        )
        out = asyncio.run(pipeline.design_outline(ev, FakeLLM()))
        self.assertEqual(out["cards"], [{"title": "a", "goal": "g", "points": "p"}])
        self.assertEqual(out["est_minutes"], 40)

    def test_card_text_strips_markup(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "doc"
            d.mkdir()
            (d / "card.html").write_text(
                "<style>.x{}</style><h1>标题 &amp; 正文</h1><script>bad()</script>",
                encoding="utf-8",
            )
            with patch.object(pipeline, "CARDS_DIR", Path(tmp)):
                self.assertEqual(pipeline.card_text("doc"), "标题 & 正文")


class CourseVideoTests(_TempDB):
    def setUp(self):
        super().setUp()
        from services.daily_courses import agent_videos, videos

        self.videos = videos
        self.agent_videos = agent_videos
        self.root = Path(self.tmp.name) / "videos"
        self.root_patch = patch.object(videos, "root", return_value=self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        videos._SEM = None
        videos._TASKS.clear()
        self.cid = self.add(
            status="ready",
            cards=[{"doc_id": "d1", "title": "卡片"}],
            outline=[{"title": "卡片"}],
        )

    def seed(self, status="pending_review"):
        vid = "a" * 32
        now = repo.utcnow()
        with self.db() as conn:
            conn.execute(
                "INSERT INTO daily_course_videos(course_id,id,status,result,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                (
                    self.cid,
                    vid,
                    status,
                    '{"generator":"agent","duration":120,"height":1080}',
                    now,
                    now,
                ),
            )
        folder = self.root / vid
        folder.mkdir(parents=True, exist_ok=True)
        for name in ["final.mp4", "cover.jpg", "final.srt"]:
            (folder / name).write_bytes(b"media")
        (folder / "draft.json").write_text('{"scenes":[]}', encoding="utf-8")
        self.pass_quality(folder)
        return vid

    def pass_quality(self, folder):
        self.videos._write_quality(
            folder,
            generator="agent",
            status="passed",
            gates={key: "passed" for key in self.agent_videos.GATES},
            blocking_issues=[],
        )

    def test_legacy_generator_env_is_rejected(self):
        from services.explainer_video import VideoError

        with patch.dict(os.environ, {"DAILY_COURSES_VIDEO_GENERATOR": "legacy"}):
            with self.assertRaisesRegex(VideoError, "退役"):
                self.videos.generator()

    def test_queue_is_idempotent_and_completion_requires_review(self):
        import json

        captured = []

        async def fake_produce(root_dir, video_id, topic, report):
            workdir = root_dir / video_id
            captured.append(json.loads((workdir / "materials.json").read_text()))
            report("agent_story", 0, "研究与编剧")
            for fraction in (0, 0.25, 0.5, 0.75, 1):
                report("agent_film", fraction, "逐镜制作")
            report("done", 1, "完成")
            (workdir / "draft.json").write_text('{"scenes":[]}', encoding="utf-8")
            (workdir / "final.mp4").write_bytes(b"mp4")
            self.pass_quality(workdir)
            return {"generator": "agent", "title": topic, "duration": 120}

        async def run():
            first = self.videos.queue(self.cid)
            second = self.videos.queue(self.cid)
            self.assertEqual(first["id"], second["id"])
            await asyncio.gather(*list(self.videos._TASKS.values()))

        with (
            patch.object(self.agent_videos, "produce", fake_produce),
            patch.object(self.agent_videos, "reports", lambda *a, **kw: {}),
        ):
            with self.assertLogs(self.videos.logger, level="INFO") as logs:
                asyncio.run(run())
        messages = [record.getMessage() for record in logs.records]
        self.assertEqual(sum("视频排队" in message for message in messages), 1)
        for stage in ("agent_story", "agent_film", "done"):
            self.assertTrue(any(f"stage={stage} " in message for message in messages))
        self.assertTrue(any("待人工审核" in message for message in messages))
        self.assertTrue(
            all(
                f"course={self.cid}" in message and "video=" in message
                for message in messages
            )
        )
        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0]["title"], repo.get_course(self.cid)["title"])
        self.assertEqual(self.videos.get(self.cid)["status"], "pending_review")
        self.assertEqual(repo.get_course(self.cid)["status"], "ready")
        self.assertIsNone(self.videos.present(self.cid, public=True))

    def test_invalid_concurrency_fails_without_sticking_in_queue(self):
        async def run():
            self.videos.queue(self.cid)
            await asyncio.gather(*list(self.videos._TASKS.values()))

        with patch.dict(os.environ, {"DAILY_COURSES_VIDEO_CONCURRENT": "invalid"}):
            asyncio.run(run())
        self.assertEqual(self.videos.get(self.cid)["status"], "failed")
        self.assertIn("必须为整数", self.videos.get(self.cid)["error"])
        self.assertFalse(self.videos._TASKS)
        self.assertEqual(repo.get_course(self.cid)["status"], "ready")

    def test_resume_keeps_failed_job_and_retains_blocked_film_without_publishing(self):
        from services.explainer_video import VideoError

        vid = self.seed(status="failed")
        folder = self.root / vid
        (folder / "materials.json").write_text("{}")
        ed_dir = folder / "agent" / "editorial"
        ed_dir.mkdir(parents=True, exist_ok=True)
        (ed_dir / "editorial-session.json").write_text("{}", encoding="utf-8")

        async def fake_produce(root_dir, video_id, topic, report):
            self.assertEqual(root_dir / video_id, folder)
            self.videos._write_quality(
                folder,
                generator="agent",
                status="blocked",
                film_ready=True,
                gates={
                    k: "blocked" if k == "shots" else "passed"
                    for k in self.agent_videos.GATES
                },
                blocking_issues=["标签遮挡"],
            )
            return {"generator": "agent", "title": "问题稿", "duration": 120}

        async def run():
            restored = self.videos.resume(self.cid)
            self.assertEqual(restored["id"], vid)
            self.assertEqual(restored["status"], "queued")
            await asyncio.gather(*list(self.videos._TASKS.values()))

        with (
            patch.object(self.agent_videos, "produce", fake_produce),
            patch.object(self.agent_videos, "reports", lambda *a, **kw: {}),
        ):
            asyncio.run(run())
        self.assertEqual(self.videos.get(self.cid)["status"], "pending_review")
        self.assertTrue(self.videos.present(self.cid)["has_video"])
        self.assertEqual(self.videos.quality_status(vid)["status"], "blocked")
        with self.assertRaisesRegex(VideoError, "质量检查"):
            self.videos.review(self.cid, vid, "approve")
        self.assertIsNone(self.videos.present(self.cid, public=True))

    def test_legacy_quality_report_is_blocked_from_publication(self):
        import json
        from services.explainer_video import VideoError

        vid = self.seed()
        (self.root / vid / "quality.json").write_text(
            json.dumps({"status": "passed", "version": "old-harness"}),
            encoding="utf-8",
        )
        self.assertEqual(self.videos.quality_status(vid)["status"], "blocked")
        with self.assertRaises(VideoError):
            self.videos.review(self.cid, vid, "approve")

    def test_failure_does_not_fail_or_unpublish_course(self):
        from services.explainer_video import VideoError

        async def fail(*args):
            raise VideoError("编剧失败")

        async def run():
            self.videos.queue(self.cid)
            await asyncio.gather(*list(self.videos._TASKS.values()))

        repo.update_course(self.cid, status="published")
        with (
            patch.object(self.agent_videos, "produce", fail),
            patch.object(self.agent_videos, "reports", lambda *a, **kw: {}),
        ):
            asyncio.run(run())
        self.assertEqual(self.videos.get(self.cid)["status"], "failed")
        self.assertEqual(repo.get_course(self.cid)["status"], "published")

    def test_review_and_course_publish_both_required_for_media(self):
        from services.explainer_video import VideoError

        vid = self.seed()
        repo.update_course(self.cid, status="published")
        with self.assertRaises(VideoError):
            self.videos.file(self.cid, "video", public=True)
        self.videos.review(self.cid, vid, "approve")
        self.assertIsNotNone(self.videos.present(self.cid, public=True))
        self.assertEqual(
            self.videos.file(self.cid, "video", public=True)[0].read_bytes(), b"media"
        )
        with self.assertRaises(VideoError):
            self.videos.file(self.cid, "draft", public=True)
        repo.update_course(self.cid, status="offline")
        for kind in ["video", "cover", "subtitles"]:
            with self.assertRaises(VideoError):
                self.videos.file(self.cid, kind, public=True)

    def test_quality_gate_blocks_old_and_incomplete_video_publication(self):
        from services.explainer_video import VideoError

        vid = self.seed()
        folder = self.root / vid
        (folder / "quality.json").unlink()
        with self.assertRaisesRegex(VideoError, "质量检查"):
            self.videos.review(self.cid, vid, "approve")
        repo.update_course(self.cid, status="published")
        self.videos.update(self.cid, vid, status="approved")
        self.assertIsNone(self.videos.present(self.cid, public=True))
        self.videos._write_quality(
            folder, generator="agent", status="passed", gates={"story": "passed"}
        )
        self.assertEqual(self.videos.quality_status(vid)["status"], "blocked")
        with self.assertRaises(VideoError):
            self.videos.file(self.cid, "video", public=True, video_id=vid)

    def test_stale_review_and_rejection_note_are_enforced(self):
        from services.explainer_video import VideoError

        vid = self.seed()
        with self.assertRaises(VideoError):
            self.videos.review(self.cid, "b" * 32, "approve")
        with self.assertRaises(VideoError):
            self.videos.review(self.cid, vid, "reject")
        self.videos.review(self.cid, vid, "reject", "配音唱起来了")
        self.assertEqual(self.videos.get(self.cid)["status"], "rejected")
        with self.assertRaises(VideoError):
            self.videos.review(self.cid, vid, "approve")

    def test_regeneration_changes_revision_and_hides_old_approval(self):
        old = self.seed("approved")
        repo.update_course(self.cid, status="published")

        async def waiting(*args):
            await asyncio.sleep(60)

        async def run():
            with patch.object(self.videos, "_run", waiting):
                new = self.videos.queue(self.cid, regenerate=True)
                self.assertNotEqual(old, new["id"])
                self.assertIsNone(self.videos.present(self.cid, public=True))
                await self.videos.stop_background()

        asyncio.run(run())

    def test_recovery_resumes_queued_and_marks_running_failed(self):
        self.seed("running")

        async def run():
            self.videos.start_background()
            self.assertEqual(self.videos.get(self.cid)["status"], "failed")
            self.assertFalse(self.videos._TASKS)

        asyncio.run(run())

    def test_queue_without_loop_does_not_persist_claim(self):
        with self.assertRaises(RuntimeError):
            self.videos.queue(self.cid)
        self.assertIsNone(self.videos.get(self.cid))

    def test_media_routes_enforce_admin_and_public_gates(self):
        vid = self.seed()
        app = FastAPI()
        app.include_router(daily_courses.router)
        app.include_router(admin_daily_courses.router)
        app.dependency_overrides[get_current_user] = lambda: "u1"
        with (
            patch.object(
                admin_auth, "JWT_SECRET", "test-only-admin-secret-32-characters"
            ),
            TestClient(app) as client,
        ):
            headers = {"Authorization": "Bearer " + admin_auth.create_admin_token()}
            prefix = f"/api/admin/daily-courses/{self.cid}/video"
            self.assertIn(
                client.get(f"{prefix}/draft?version={vid}").status_code, [401, 403]
            )
            self.assertEqual(
                client.get(
                    f"{prefix}/draft?version={vid}", headers=headers
                ).status_code,
                200,
            )
            self.assertEqual(
                client.get(f"{prefix}/draft", headers=headers).status_code, 422
            )
            self.assertEqual(
                client.get(
                    f"{prefix}/draft?version={'b' * 32}", headers=headers
                ).status_code,
                404,
            )
            self.assertIn(
                client.get(f"{prefix}/quality?version={vid}").status_code, [401, 403]
            )
            self.assertEqual(
                client.get(f"{prefix}/quality?version={vid}", headers=headers).json()[
                    "quality"
                ]["status"],
                "passed",
            )
            self.assertEqual(
                client.get(
                    f"{prefix}/quality?version={'b' * 32}", headers=headers
                ).status_code,
                404,
            )
            frames = self.root / vid / "keyframes"
            frames.mkdir()
            (frames / "act0-shot1-0.jpg").write_bytes(b"jpeg")
            frame_url = f"{prefix}/frames/act0-shot1-0.jpg?version={vid}"
            self.assertIn(client.get(frame_url).status_code, [401, 403])
            self.assertEqual(client.get(frame_url, headers=headers).content, b"jpeg")
            self.assertEqual(
                client.get(
                    frame_url.replace(vid, "b" * 32), headers=headers
                ).status_code,
                404,
            )
            self.assertEqual(
                client.get(
                    f"{prefix}/frames/not-allowed.txt?version={vid}", headers=headers
                ).status_code,
                404,
            )
            media = f"/api/daily-courses/{self.cid}/video/video?version={vid}"
            self.assertEqual(client.get(media).status_code, 404)
            repo.update_course(self.cid, status="published")
            self.assertIsNone(
                client.get(f"/api/daily-courses/{self.cid}").json()["video"]
            )
            self.assertEqual(client.get(media).status_code, 404)
            response = client.post(
                f"{prefix}/review",
                headers=headers,
                json={"video_id": vid, "action": "approve"},
            )
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(client.get(media).content, b"media")
            self.assertEqual(
                client.get(
                    f"{prefix}/media/video?version={vid}", headers=headers
                ).content,
                b"media",
            )
            self.assertEqual(client.get(media.replace(vid, "b" * 32)).status_code, 404)
            client.post(
                f"{prefix}/review",
                headers=headers,
                json={"video_id": vid, "action": "unpublish"},
            )
            self.assertEqual(client.get(media).status_code, 404)

    def test_finished_cards_call_video_hook(self):
        self.video_queue_patch.stop()
        with patch.object(self.videos, "queue") as queue:
            pipeline.queue_course_video(self.cid)
            queue.assert_called_once_with(self.cid)
            queue.side_effect = RuntimeError("视频服务异常")
            pipeline.queue_course_video(self.cid)
        self.assertEqual(repo.get_course(self.cid)["status"], "ready")


if __name__ == "__main__":
    unittest.main()
