"""RUN_DAILY_MEDIA_BROWSER_TESTS=1 pytest tests/test_daily_course_media_browser.py -q

需先构建 frontend；HTTP 使用测试数据，不触发模型请求、真实审核或出片。
"""

import json
import os
import shutil
import socket
import subprocess
import time
import unittest
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(
    os.getenv("RUN_DAILY_MEDIA_BROWSER_TESTS") == "1", "需 frontend 构建和 Chromium"
)
class CourseMediaBrowserTests(unittest.TestCase):
    def test_admin_preview_review_and_public_video(self):
        from playwright.sync_api import sync_playwright

        node = shutil.which("node")
        self.assertIsNotNone(node, "请将 Node 加入 PATH")
        sample = ROOT / "backend/data/sky_sample_soft_1080"
        if (sample / "final.mp4").is_file():
            video_bytes = (sample / "final.mp4").read_bytes()
        else:
            ffmpeg = shutil.which("ffmpeg")
            if not ffmpeg:
                self.skipTest("需已有 MP4 样片或 ffmpeg 生成播放测试数据")
            video_bytes = subprocess.check_output(
                [
                    ffmpeg,
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=blue:s=320x180:r=24",
                    "-t",
                    "3",
                    "-an",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-movflags",
                    "frag_keyframe+empty_moov",
                    "-f",
                    "mp4",
                    "pipe:1",
                ],
                timeout=30,
            )
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        server = subprocess.Popen(
            [
                node,
                "node_modules/vite/bin/vite.js",
                "preview",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--strictPort",
            ],
            cwd=ROOT / "frontend",
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        base = f"http://127.0.0.1:{port}"
        try:
            for _ in range(100):
                try:
                    with urlopen(base, timeout=1) as response:
                        if response.status == 200:
                            break
                except OSError:
                    time.sleep(0.1)
            else:
                self.fail("前端预览服务未启动")
            course = {
                "id": "test-course",
                "date": "2026-10-24",
                "status": "published",
                "category": "tech",
                "category_label": "科技",
                "title": "天空为什么是蓝的",
                "summary": "从波长到散射光路",
                "score": 9.0,
                "est_minutes": 3,
                "has_cover": False,
                "cover_file": "",
                "cover_url": "",
                "cards": [{"doc_id": "test-card", "title": "波长与颜色", "index": 0}],
                "outline": [{"title": "波长与颜色"}],
                "sources": [],
                "progress": {"completed": 1, "total": 1},
                "moderation": {"checked": True, "flagged": [], "chunks": 1},
                "video": {
                    "id": "a" * 32,
                    "status": "pending_review",
                    "has_video": True,
                    "has_draft": True,
                    "quality": {
                        "status": "passed",
                        "gates": {"visual": "passed", "motion": "passed"},
                        "blocking_issues": [],
                    },
                    "result": {"title": "光走的路", "duration": 123, "height": 1080},
                },
            }
            approvals = []
            media_requests = []
            card_html = '<html><head><meta charset="utf-8"></head><body><h1>波长与颜色</h1><p>这是一张测试知识卡片。</p></body></html>'
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    headless=True, args=["--no-sandbox", "--disable-gpu"]
                )
                page = browser.new_page(viewport={"width": 1365, "height": 950})
                page.add_init_script(
                    "if (window === window.top) { localStorage.setItem('wesmartflow-admin-token','admin-test');localStorage.setItem('wesmartflow-token','user-test'); }"
                )

                def respond(route):
                    request = route.request
                    path = urlparse(request.url).path
                    result = {}
                    if path == "/api/admin/daily-courses":
                        result = {
                            "today": course["date"],
                            "date": course["date"],
                            "courses": [course],
                            "run": None,
                            "categories": [{"key": "tech", "label": "科技"}],
                            "live": {},
                            "events": [],
                            "schedule": {
                                "auto_run": False,
                                "hour": 0,
                                "candidates": 10,
                                "auto_generate": 2,
                            },
                        }
                    elif path.endswith("/video/review"):
                        payload = request.post_data_json
                        approvals.append(payload)
                        course["video"]["status"] = "approved"
                        result = course
                    elif path.endswith("/video/draft"):
                        result = {
                            "scenes": [
                                {
                                    "type": "wavelength_compare",
                                    "lines": ["两种波长，同一把尺子。"],
                                    "params": {},
                                }
                            ],
                            "review_issues": ["核对图中的尺度标记"],
                        }
                    elif path.endswith("/video/quality"):
                        result = {
                            "quality": course["video"]["quality"],
                            "facts": {
                                "facts": [
                                    {
                                        "fact_id": "f1",
                                        "claim": "弯曲的外层被拉伸",
                                        "limitations": "纯弯曲近似",
                                        "supporting_quote": "测试证据原文",
                                        "source_url": "https://example.org/source",
                                        "verification": "evidence_supported",
                                    }
                                ]
                            },
                            "visual_review": {
                                "reports": {
                                    "act0-shot1": {
                                        "pass": True,
                                        "observed": ["实际看见外拉内压"],
                                        "problems": [],
                                    }
                                }
                            },
                            "frames": {
                                "act0-shot1": {
                                    "files": ["act0-shot1-0.jpg"],
                                    "times": [1.2],
                                }
                            },
                        }
                    elif "/video/frames/" in path:
                        import io
                        from PIL import Image

                        media_requests.append(
                            (path, request.headers.get("authorization"))
                        )
                        data = io.BytesIO()
                        Image.new("RGB", (320, 180), "blue").save(data, format="JPEG")
                        route.fulfill(
                            status=200, content_type="image/jpeg", body=data.getvalue()
                        )
                        return
                    elif path.endswith("/cards/test-card") or path.endswith(
                        "/test-card/raw"
                    ):
                        route.fulfill(
                            status=200, content_type="text/html", body=card_html
                        )
                        return
                    elif (
                        "/video/media/" in path
                        or "/video/video" in path
                        or "/video/cover" in path
                    ):
                        media_requests.append(
                            (path, request.headers.get("authorization"))
                        )
                        if path.endswith("cover"):
                            cover = sample / "cover.jpg"
                            if cover.is_file():
                                route.fulfill(
                                    status=200,
                                    content_type="image/jpeg",
                                    body=cover.read_bytes(),
                                )
                            else:
                                route.fulfill(status=404, body="No cover")
                        else:
                            route.fulfill(
                                status=200, content_type="video/mp4", body=video_bytes
                            )
                        return
                    elif path == "/api/daily-courses/test-course":
                        result = {**course, "progress": "learning", "video": None}
                        if course["video"]["status"] == "approved":
                            result["video"] = {
                                "id": course["video"]["id"],
                                **course["video"]["result"],
                            }
                    elif path.endswith("/comments"):
                        result = {"items": [], "total": 0}
                    elif "sessions" in path:
                        result = []
                    route.fulfill(
                        status=200,
                        content_type="application/json",
                        body=json.dumps(result, ensure_ascii=False),
                    )

                page.route("**/api/**", respond)
                page.goto(base + "/#/admin/daily-courses")
                page.get_by_role("button", name="预览知识卡片").click()
                self.assertTrue(page.locator("dialog[open]").is_visible())
                self.assertEqual(len(page.context.pages), 1)
                page.frame_locator("dialog iframe").get_by_role(
                    "heading", name="波长与颜色"
                ).wait_for()
                page.get_by_role("button", name="关闭预览").click()
                page.get_by_role("button", name="查看剧本").click()
                page.get_by_text("两种波长，同一把尺子。", exact=True).wait_for()
                page.get_by_role("button", name="关闭预览").click()
                page.get_by_role("button", name="制作检查 / 关键帧").click()
                page.get_by_text("弯曲的外层被拉伸", exact=True).wait_for()
                page.get_by_role("button", name="查看此镜关键帧").click()
                page.wait_for_function(
                    "document.querySelector('.cmr-keyframes img')?.naturalWidth > 0"
                )
                page.get_by_role("button", name="关闭预览").click()
                self.assertTrue(
                    any(
                        auth == "Bearer admin-test"
                        for path, auth in media_requests
                        if "/frames/" in path
                    )
                )
                page.get_by_role("button", name="预览 / 审核视频").click()
                page.locator("dialog video").wait_for()
                page.wait_for_function(
                    "document.querySelector('dialog video')?.readyState >= 2"
                )
                page.get_by_role("button", name="审核通过，发布视频").wait_for()
                page.on("dialog", lambda dialog: dialog.accept())
                page.get_by_role("button", name="审核通过，发布视频").click()
                page.get_by_text("已审核发布", exact=True).wait_for()
                self.assertEqual(approvals[0]["video_id"], "a" * 32)
                page.goto(base + "/#/daily/test-course")
                page.get_by_role("button", name="播放课程讲解").click()
                page.locator(".cvp-video").wait_for()
                page.wait_for_function(
                    "(() => { const video = document.querySelector('.cvp-video'); return video && video.readyState >= 2 && !video.paused && video.currentTime > 0; })()"
                )
                self.assertTrue(
                    any(
                        auth == "Bearer admin-test"
                        for path, auth in media_requests
                        if "/media/" in path
                    )
                )
                self.assertTrue(
                    any(
                        auth == "Bearer user-test"
                        for path, auth in media_requests
                        if "/media/" not in path
                    )
                )
                browser.close()
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()
