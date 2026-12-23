#!/usr/bin/env python3
"""L3 前端真实浏览器布局与交互硬验收（Video Learning & Chat Entry）。

基于已构建的 frontend/dist 启动临时本地静态服（不干扰生产/开发端口），
使用 Playwright 无头 Chromium 逐页逐状态检查：
1. 零 console.error / pageerror；
2. 关键容器与按钮零横向溢出（scrollWidth <= clientWidth），零裁切（child.right <= card.right）；
3. 覆盖 5 个核心画面状态并落盘截图到 .runtime/verify_screenshots/ 供视觉复核。
"""

from __future__ import annotations

import functools
import http.server
import json
import os
import socketserver
import sys
import threading
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "frontend" / "dist"
SHOTS_DIR = ROOT / ".runtime" / "verify_screenshots"


class _SPAHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        path = self.path.split("?", 1)[0]
        full = Path(self.directory) / path.lstrip("/")
        if path != "/" and not full.exists():
            self.path = "/index.html"
        return super().do_GET()

    def log_message(self, format, *args):  # noqa: A002
        return


def _start_spa_server(directory: Path) -> tuple[socketserver.TCPServer, int]:
    handler = functools.partial(_SPAHandler, directory=str(directory))
    server = socketserver.TCPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def _mock_lessons() -> dict[str, dict]:
    base_shots = [
        {
            "id": f"s{i}",
            "index": i,
            "title": title,
            "new_understanding": goal,
            "start": (i - 1) * 15,
            "end": i * 15,
            "duration": 15,
            "captions": [{"start": 0.5, "end": 5.0, "zh": cap, "en": "Caption preview"}],
            "status": "ready",
            "issues": [],
            "frames": [],
        }
        for i, (title, goal, cap) in enumerate(
            [
                ("裸模型与四块外壳", "理解 Harness = 模型之外的全部工程外壳", "没有外壳时，裸模型只会单次补全文本"),
                ("思考-工具-观察闭环", "掌握循环与停止条件由外壳控制", "模型只占思考一站，工具执行与回填在外壳完成"),
                ("上下文预算与卸载", "大段工具输出卸入外部文件减轻上下文退化", "超过安全水位后把原始日志卸进文件柜"),
                ("跨会话记忆重注入", "记忆本质是持久文件在下次会话重新注入", "权重不变，但新会话重新读取笔记后记住上下文"),
            ],
            start=1,
        )
    ]

    rich_profile = {
        "mode": "quick",
        "style": "auto",
        "use_profile": True,
        "custom_background": "",
        "learning_level": "AI方向博士生（长期测试超长文案截断验证：熟悉深度学习、Transformer、分布式训练与微积分线性代数，不需要从零铺垫基础定义，直接从核心机制切入）",
        "preferred_style": "偏好可视化、动手交互式实验的讲解，先给核心框架再展开细节",
        "mastered_concepts": [{"title": "反向传播", "mastery": 0.88, "related": True}],
        "weak_concepts": [{"title": "注意力熵崩塌", "mastery": 0.32, "related": True}],
        "explored_concepts": [
            {"title": "AI Agent Harness", "mastery": None, "related": True},
            {"title": "上下文退化", "mastery": None, "related": True},
        ],
        "summary_lines": [
            "学习背景：AI方向博士生（长期测试超长文案截断验证：熟悉深度学习、Transformer、分布式训练与微积分线性代数）",
            "跳过已掌握：反向传播",
            "实测薄弱：注意力熵崩塌",
            "曾接触（未测验）：AI Agent Harness、上下文退化",
            "讲解风格：跟随我的学习画像",
        ],
    }

    return {
        "lesson_failed": {
            "id": "lesson_failed",
            "user_id": "u_test",
            "session_id": "sess_failed",
            "document_id": None,
            "topic": "harness",
            "title": "AI Agent Harness 核心机制",
            "logline": "用上下文预算与外部文件闭环拆解 Agent 外壳。",
            "mode": "quick",
            "mode_label": "精讲快片",
            "style": "auto",
            "style_label": "跟随我的学习画像",
            "confirm_script": False,
            "status": "failed",
            "stage": "agent_film",
            "stage_label": "逐镜渲染、程序校验与审片",
            "progress": 0.55,
            "note": "制作中止，可检查提示后重试",
            "error": "以下镜头渲染超时（2/4）：s2、s3。可点击「立即导出草稿片」直接查看已有画面，或点击「从断点继续制作」续跑",
            "credits_spent": 971880,
            "cost_yuan": 0.9719,
            "learner_profile": rich_profile,
            "narrative_design": {},
            "learning_goals": [],
            "shots": base_shots,
            "node_ids": [],
            "has_video": False,
            "has_cover": False,
            "has_subtitles": False,
            "has_checkpoint": True,
            "has_shot_sources": True,
            "duration": 60.0,
            "is_draft": False,
            "created_at": "2026-12-04T03:00:00+00:00",
            "updated_at": "2026-12-04T03:10:00+00:00",
        },
        "lesson_script": {
            "id": "lesson_script",
            "user_id": "u_test",
            "session_id": "sess_script",
            "document_id": None,
            "topic": "harness",
            "title": "AI Agent Harness 核心机制",
            "logline": "用上下文预算与外部文件闭环拆解 Agent 外壳。",
            "mode": "quick",
            "mode_label": "精讲快片",
            "style": "auto",
            "style_label": "跟随我的学习画像",
            "confirm_script": True,
            "status": "awaiting_script",
            "stage": "awaiting_script",
            "stage_label": "剧本已就绪，等待确认",
            "progress": 0.32,
            "note": "个性化剧本已生成，审阅满意后点击开始制作画面",
            "error": "",
            "credits_spent": 254704,
            "cost_yuan": 0.2547,
            "learner_profile": rich_profile,
            "narrative_design": {"audience_prior": "AI方向博士生，跳过 LLM/token 基础定义"},
            "learning_goals": [],
            "shots": base_shots,
            "node_ids": [],
            "has_video": False,
            "has_cover": False,
            "has_subtitles": False,
            "has_checkpoint": True,
            "has_shot_sources": False,
            "duration": 60.0,
            "is_draft": False,
            "created_at": "2026-12-04T03:00:00+00:00",
            "updated_at": "2026-12-04T03:05:00+00:00",
        },
        "lesson_draft": {
            "id": "lesson_draft",
            "user_id": "u_test",
            "session_id": "sess_draft",
            "document_id": "doc_1",
            "topic": "harness",
            "title": "AI Agent Harness 核心机制",
            "logline": "用上下文预算与外部文件闭环拆解 Agent 外壳。",
            "mode": "quick",
            "mode_label": "精讲快片",
            "style": "auto",
            "style_label": "跟随我的学习画像",
            "confirm_script": False,
            "status": "draft_ready",
            "stage": "done",
            "stage_label": "制作完成",
            "progress": 1.0,
            "note": "已生成可观看草稿片；你可以直接确认完成，或针对不满意的镜头提修改意见",
            "error": "",
            "credits_spent": 741796,
            "cost_yuan": 0.7418,
            "learner_profile": rich_profile,
            "narrative_design": {},
            "learning_goals": [],
            "shots": base_shots,
            "node_ids": ["n1", "n2"],
            "has_video": True,
            "has_cover": False,
            "has_subtitles": True,
            "video_url": "/api/video-learning/lesson_draft/media/video?media_token=fake",
            "subtitles_url": "/api/video-learning/lesson_draft/media/subtitles?media_token=fake",
            "has_checkpoint": True,
            "has_shot_sources": True,
            "duration": 60.0,
            "is_draft": True,
            "created_at": "2026-12-04T03:00:00+00:00",
            "updated_at": "2026-12-04T03:12:00+00:00",
        },
        "micro_ready": {
            "id": "micro_ready",
            "user_id": "u_test",
            "session_id": "sess_micro_ready",
            "document_id": "doc_micro_1",
            "topic": "梯度下降为什么沿负梯度最快",
            "title": "梯度下降直观机制",
            "logline": "用等高线与切向量展示负梯度为何是局部最陡下降方向。",
            "mode": "micro",
            "mode_label": "15秒微动画",
            "style": "auto",
            "style_label": "跟随我的学习画像",
            "confirm_script": False,
            "status": "ready",
            "stage": "done",
            "stage_label": "制作完成",
            "progress": 1.0,
            "note": "15 秒微动画已就绪，支持随时追问或点「改一下这镜」微调",
            "error": "",
            "credits_spent": 82000,
            "cost_yuan": 0.082,
            "learner_profile": rich_profile,
            "narrative_design": {},
            "learning_goals": [],
            "shots": [
                {
                    "id": "micro-s1",
                    "index": 1,
                    "title": "梯度下降直观机制",
                    "new_understanding": "方向导数在内积取 -1 时最小",
                    "start": 0.0,
                    "end": 16.0,
                    "duration": 16.0,
                    "captions": [
                        {"start": 0.4, "end": 5.2, "zh": "等高线垂直方向就是函数上升最快的梯度", "en": "Gradient points perpendicular to contours"},
                        {"start": 5.6, "end": 10.8, "zh": "取反方向后，单位步长带来的下降幅度最大", "en": "Opposite direction gives steepest descent"},
                        {"start": 11.2, "end": 15.4, "zh": "反复沿负梯度小步更新即可逼近极小值", "en": "Iterative steps converge to the valley"},
                    ],
                    "status": "ready",
                    "issues": [],
                    "frames": [],
                }
            ],
            "node_ids": [],
            "has_video": True,
            "has_cover": False,
            "has_subtitles": True,
            "video_url": "/api/video-learning/micro_ready/media/video?media_token=fake",
            "subtitles_url": "/api/video-learning/micro_ready/media/subtitles?media_token=fake",
            "has_checkpoint": True,
            "has_shot_sources": False,
            "duration": 16.0,
            "is_draft": False,
            "created_at": "2026-12-04T04:00:00+00:00",
            "updated_at": "2026-12-04T04:01:00+00:00",
        },
        "micro_gen": {
            "id": "micro_gen",
            "user_id": "u_test",
            "session_id": "sess_micro_gen",
            "document_id": None,
            "topic": "复数乘法即旋转缩放",
            "title": "复数乘法即旋转缩放",
            "logline": "",
            "mode": "micro",
            "mode_label": "15秒微动画",
            "style": "auto",
            "style_label": "跟随我的学习画像",
            "confirm_script": False,
            "status": "producing",
            "stage": "agent_film",
            "stage_label": "逐镜渲染、程序校验与审片",
            "progress": 0.46,
            "note": "正在隔离沙箱渲染预演与防穿字检测（第 1/3 轮）",
            "error": "",
            "credits_spent": 41000,
            "cost_yuan": 0.041,
            "learner_profile": rich_profile,
            "narrative_design": {},
            "learning_goals": [],
            "shots": [],
            "node_ids": [],
            "has_video": False,
            "has_cover": False,
            "has_subtitles": False,
            "has_checkpoint": True,
            "has_shot_sources": False,
            "duration": 16.0,
            "is_draft": False,
            "created_at": "2026-12-04T04:05:00+00:00",
            "updated_at": "2026-12-04T04:05:20+00:00",
        },
    }


def _install_api_mocks(page, lessons: dict[str, dict]) -> list[str]:
    bad_responses: list[str] = []

    def handle_api(route):
        url = route.request.url
        path = url.split("://", 1)[1].split("/", 1)[1]
        path = "/" + path.split("?", 1)[0]

        def ok(data):
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(data, ensure_ascii=False),
            )

        if path == "/api/user":
            return ok({"id": "u_test", "name": "验收博士", "email": "phd@test.local", "about": {"background": "AI方向博士生"}})
        if path == "/api/user/dashboard":
            return ok({"total_nodes": 120, "mastered_nodes": 5, "due_today": 0, "streak_days": 3, "study_logs": [], "recent_sessions": [], "tasks": [], "ai_recommendation": {}})
        if path == "/api/nodes":
            return ok([])
        if path == "/api/sessions":
            return ok([])
        if path == "/api/sessions/sess_micro_ready":
            return ok(
                {
                    "id": "sess_micro_ready",
                    "topic": "梯度下降为什么沿负梯度最快",
                    "title": "梯度下降为什么沿负梯度最快",
                    "messages": [
                        {"role": "user", "content": "为什么负梯度方向下降最快？", "created_at": "2026-12-04T04:00:00+00:00"},
                        {"role": "assistant", "content": "我为你生成了一段 15 秒微动画，直观展示等高线与负梯度方向。", "created_at": "2026-12-04T04:00:05+00:00"},
                    ],
                    "files": [
                        {"file_id": "micro_ready", "title": "梯度下降直观机制", "file_type": "micro_video"},
                    ],
                }
            )
        if path == "/api/sessions/sess_micro_gen":
            return ok(
                {
                    "id": "sess_micro_gen",
                    "topic": "复数乘法即旋转缩放",
                    "title": "复数乘法即旋转缩放",
                    "messages": [
                        {"role": "user", "content": "复数乘法怎么看成旋转？", "created_at": "2026-12-04T04:05:00+00:00"},
                    ],
                    "files": [
                        {"file_id": "micro_gen", "title": "复数乘法即旋转缩放", "file_type": "micro_video"},
                    ],
                }
            )
        if path == "/api/sessions/sess_im_micro":
            return ok(
                {
                    "id": "sess_im_micro",
                    "topic": "梯度下降",
                    "title": "[AI课程] 梯度下降",
                    "messages": [],
                    "files": [
                        {"file_id": "micro_ready", "title": "梯度下降直观机制", "file_type": "micro_video"},
                    ],
                    "immersive_state": {
                        "course_outline": {
                            "title": "梯度下降核心机制",
                            "chapters": [{"chapter_id": 1, "title": "方向导数与最陡下降"}],
                        },
                        "chapters": [],
                    },
                }
            )
        if path.startswith("/api/sessions/"):
            return ok({"id": path.rsplit("/", 1)[-1], "messages": []})
        if path == "/api/immersive/suggestions":
            return ok({"suggestions": [{"text": "AI Agent Harness", "emoji": "⚡"}, {"text": "黎曼猜想", "emoji": "∞"}]})
        if path == "/api/video-learning/access":
            return ok(
                {
                    "enabled": True,
                    "allowed": True,
                    "modes": [
                        {"id": "quick", "label": "精讲快片", "description": "约 45–65 秒、3–4 镜，直击核心机制", "est_minutes": "8–20 分钟", "est_yuan": "1–2 元"},
                        {"id": "deep", "label": "完整深度片", "description": "约 120–150 秒、5–7 镜，系统拆解推导", "est_minutes": "25–60 分钟", "est_yuan": "3–5 元"},
                    ],
                    "styles": [
                        {"id": "auto", "label": "跟随我的学习画像", "hint": "自动按你的画像定制"},
                        {"id": "intuitive", "label": "直观类比优先", "hint": "多用几何直觉"},
                        {"id": "rigorous", "label": "硬核推导优先", "hint": "强调定义与边界"},
                    ],
                }
            )
        if path == "/api/video-learning":
            return ok({"items": list(lessons.values())})
        for lid, item in lessons.items():
            if path == f"/api/video-learning/{lid}":
                return ok(item)
            if path == f"/api/video-learning/{lid}/media/video":
                return route.fulfill(status=200, content_type="video/mp4", body=b"")
            if path == f"/api/video-learning/{lid}/media/subtitles":
                return route.fulfill(status=200, content_type="text/plain", body="1\n00:00:00,500 --> 00:00:05,000\n测试字幕\n")
        return ok({})

    page.route("**/api/**", handle_api)
    return bad_responses


def _assert_no_overflow(page, selectors: list[str], *, label: str) -> None:
    issues = page.evaluate(
        """(selectors) => {
          const out = [];
          for (const sel of selectors) {
            const el = document.querySelector(sel);
            if (!el) {
              out.push(`missing selector: ${sel}`);
              continue;
            }
            const rect = el.getBoundingClientRect();
            if (el.scrollWidth > el.clientWidth + 2) {
              out.push(`${sel} horizontal overflow: scrollWidth=${el.scrollWidth} > clientWidth=${el.clientWidth}`);
            }
            if (rect.right > window.innerWidth + 2) {
              out.push(`${sel} exceeds viewport: right=${Math.round(rect.right)} > vw=${window.innerWidth}`);
            }
          }
          return out;
        }""",
        selectors,
    )
    if issues:
        raise AssertionError(f"[{label}] 布局溢出或元素缺失:\n  - " + "\n  - ".join(issues))


def _assert_children_inside_parent(page, parent_sel: str, child_texts: list[str], *, label: str) -> None:
    issues = page.evaluate(
        """([parentSel, texts]) => {
          const parent = document.querySelector(parentSel);
          if (!parent) return [`missing parent ${parentSel}`];
          const pr = parent.getBoundingClientRect();
          const out = [];
          const candidates = Array.from(parent.querySelectorAll('label, button, span, strong, h4'));
          for (const text of texts) {
            const match = candidates.find(el => (el.textContent || '').includes(text) && el.getBoundingClientRect().width > 0);
            if (!match) {
              out.push(`text not visible: ${text}`);
              continue;
            }
            const r = match.getBoundingClientRect();
            if (r.right > pr.right + 2 || r.left < pr.left - 2) {
              out.push(`"${text}" clipped outside ${parentSel}: child=[${Math.round(r.left)}, ${Math.round(r.right)}], parent=[${Math.round(pr.left)}, ${Math.round(pr.right)}]`);
            }
          }
          return out;
        }""",
        [parent_sel, child_texts],
    )
    if issues:
        raise AssertionError(f"[{label}] 子元素裁切:\n  - " + "\n  - ".join(issues))


def main() -> int:
    if not (DIST / "index.html").is_file():
        print(f"ERROR: {DIST / 'index.html'} 不存在，请先运行 cd frontend && npx vite build", file=sys.stderr)
        return 2

    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    server, port = _start_spa_server(DIST)
    base_url = f"http://127.0.0.1:{port}"
    lessons = _mock_lessons()
    errors: list[str] = []

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            context.add_init_script(
                """
                localStorage.setItem('wesmartflow-token', 'fake-verify-jwt');
                localStorage.setItem('wesmartflow-user', JSON.stringify({user_id: 'u_test', user_name: '验收博士'}));
                """
            )
            page = context.new_page()
            page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            page.on(
                "console",
                lambda msg: errors.append(f"console.error: {msg.text}")
                if msg.type == "error" and "Failed to load resource" not in msg.text
                else None,
            )
            _install_api_mocks(page, lessons)

            # 1. /#/chat → 视频学习 Tab（桌面 1280×800 与 窄屏 430×844）
            for vw, vh, tag in ((1280, 800, "1280"), (430, 844, "430")):
                page.set_viewport_size({"width": vw, "height": vh})
                page.goto(f"{base_url}/#/chat", wait_until="networkidle")
                page.locator(".te-tab", has_text="视频学习").click()
                page.wait_for_selector(".te-panel-c")
                _assert_no_overflow(
                    page,
                    [".te-mode-switch", ".te-panel-c", ".te-video-controls", ".te-video-modes", ".te-video-prefs"],
                    label=f"chat_video_tab_{tag}",
                )
                _assert_children_inside_parent(
                    page,
                    ".te-mode-switch",
                    ["精讲快片", "完整深度片", "先确认剧本", "跟随画像", "直观类比", "严谨推导", "开始视频学习"],
                    label=f"chat_video_tab_{tag}",
                )
                page.screenshot(path=str(SHOTS_DIR / f"chat_video_tab_{tag}.png"), full_page=False)
                print(f"PASS chat_video_tab_{tag}")

            # 2. /#/video-learning 新建页（1280×800）
            page.set_viewport_size({"width": 1280, "height": 800})
            page.goto(f"{base_url}/#/video-learning", wait_until="networkidle")
            page.wait_for_selector(".vl-create-card")
            _assert_no_overflow(page, [".vl-page", ".vl-create-card", ".vl-mode-row"], label="vl_create_1280")
            _assert_children_inside_parent(
                page,
                ".vl-create-card",
                ["结合我的历史学习画像", "查看/修正画像", "开始量身制作视频"],
                label="vl_create_1280",
            )
            page.screenshot(path=str(SHOTS_DIR / "vl_create_1280.png"), full_page=False)
            print("PASS vl_create_1280")

            # 3. /#/video-learning?id=lesson_failed（长画像 + 展开详情 + 失败恢复按钮组）
            page.goto(f"{base_url}/#/video-learning?id=lesson_failed", wait_until="networkidle")
            page.wait_for_selector(".vl-profile-banner")
            page.get_by_role("button", name="查看详情").click()
            page.wait_for_selector(".vl-profile-detail")
            _assert_no_overflow(
                page,
                [".vl-page", ".vl-profile-banner", ".vl-summary-chips", ".vl-profile-detail", ".vl-progress-card"],
                label="vl_failed_detail_1280",
            )
            _assert_children_inside_parent(
                page,
                ".vl-profile-banner",
                ["因材施教定制依据", "画像不准？去修正", "已验证掌握", "实测薄弱", "曾接触·未测验"],
                label="vl_failed_detail_1280",
            )
            _assert_children_inside_parent(
                page,
                ".vl-progress-card",
                ["立即导出已有画面草稿", "从断点继续制作"],
                label="vl_failed_detail_1280",
            )
            page.screenshot(path=str(SHOTS_DIR / "vl_failed_detail_1280.png"), full_page=False)
            print("PASS vl_failed_detail_1280")

            # 4. /#/video-learning?id=lesson_script（待确认剧本态）
            page.goto(f"{base_url}/#/video-learning?id=lesson_script", wait_until="networkidle")
            page.wait_for_selector(".vl-script-card")
            _assert_no_overflow(page, [".vl-page", ".vl-script-card"], label="vl_script_1280")
            _assert_children_inside_parent(
                page,
                ".vl-script-card",
                ["确认剧本，开始制作画面", "按意见修订剧本"],
                label="vl_script_1280",
            )
            page.screenshot(path=str(SHOTS_DIR / "vl_script_1280.png"), full_page=False)
            print("PASS vl_script_1280")

            # 5. /#/video-learning?id=lesson_draft（草稿预览 + 逐镜修改态）
            page.goto(f"{base_url}/#/video-learning?id=lesson_draft", wait_until="networkidle")
            page.wait_for_selector(".vl-draft-bar")
            _assert_no_overflow(page, [".vl-page", ".vl-player-card", ".vl-draft-bar"], label="vl_draft_1280")
            _assert_children_inside_parent(
                page,
                ".vl-draft-bar",
                ["草稿预览片已就绪", "确认为正式成片"],
                label="vl_draft_1280",
            )
            page.screenshot(path=str(SHOTS_DIR / "vl_draft_1280.png"), full_page=False)
            print("PASS vl_draft_1280")

            # 6. /#/chat?session_id=sess_micro_ready（自由对话内嵌微动画就绪态 + 展开「改一下这镜」面板）
            page.goto(f"{base_url}/#/chat?session_id=sess_micro_ready", wait_until="networkidle")
            page.wait_for_selector(".mvc-ready")
            page.locator(".mvc-btn-secondary", has_text="改一下这镜").click()
            page.wait_for_selector(".mvc-revise-panel")
            _assert_no_overflow(
                page,
                [".mvc-root", ".mvc-header", ".mvc-actions", ".mvc-revise-panel", ".st-right"],
                label="chat_micro_ready_1280",
            )
            _assert_children_inside_parent(
                page,
                ".mvc-root",
                ["15秒微动画", "梯度下降直观机制", "追问这一步", "改一下这镜", "提交重做"],
                label="chat_micro_ready_1280",
            )
            _assert_children_inside_parent(
                page,
                ".st-right",
                ["15秒微动画"],
                label="chat_micro_ready_1280",
            )
            page.screenshot(path=str(SHOTS_DIR / "chat_micro_ready_1280.png"), full_page=False)
            print("PASS chat_micro_ready_1280")

            # 7. /#/chat?session_id=sess_micro_gen（自由对话内嵌微动画生成进度态，先离开 /chat 再进入触发组件挂载）
            page.goto(f"{base_url}/#/video-learning", wait_until="networkidle")
            page.goto(f"{base_url}/#/chat?session_id=sess_micro_gen", wait_until="networkidle")
            page.wait_for_selector(".mvc-generating")
            _assert_no_overflow(
                page,
                [".mvc-root", ".mvc-generating"],
                label="chat_micro_gen_1280",
            )
            _assert_children_inside_parent(
                page,
                ".mvc-generating",
                ["46%", "取消"],
                label="chat_micro_gen_1280",
            )
            page.screenshot(path=str(SHOTS_DIR / "chat_micro_gen_1280.png"), full_page=False)
            print("PASS chat_micro_gen_1280")

            # 8. /#/immersive?session_id=sess_im_micro（沉浸式学习内嵌微动画页 + 顶部「本章微动画」按钮）
            page.goto(f"{base_url}/#/immersive?session_id=sess_im_micro", wait_until="networkidle")
            page.wait_for_selector(".im-toolbar-micro-btn")
            page.wait_for_selector(".mvc-ready")
            _assert_no_overflow(
                page,
                [".slide-toolbar", ".mvc-root", ".mvc-actions"],
                label="immersive_micro_1280",
            )
            _assert_children_inside_parent(
                page,
                ".slide-toolbar",
                ["本章微动画"],
                label="immersive_micro_1280",
            )
            page.screenshot(path=str(SHOTS_DIR / "immersive_micro_1280.png"), full_page=False)
            print("PASS immersive_micro_1280")

            browser.close()
    finally:
        server.shutdown()

    if errors:
        print("FAIL runtime browser errors:\n  - " + "\n  - ".join(errors), file=sys.stderr)
        return 1

    print(f"ALL L3 UI CHECKS PASSED. Screenshots saved in {SHOTS_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
