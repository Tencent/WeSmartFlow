"""L1 内嵌 15 秒微动画（Micro-Animation）真实沙箱与契约测试。

铁律：
- 不 Mock `micro.run_micro_generation`、`render_canvas.capture` 或 `ffmpeg`！
- 用最小可控 FakeLLM 驱动真实 `micro.run_micro_generation` → 真实 Acorn AST 校验 →
  真实隔离进程组沙箱 + headless Chromium 渲染 → 真实防穿字/动效/溢出硬门禁 →
  真实 2 轮定向修复 → 真实 24fps MP4 编码 + ffmpeg 轻配乐混音 + 双语 SRT 导出 →
  真实 1 键自然语言修订 (`revise-shot`) → 真实 `GenerateMicroVideoTool` + `TurnCollector` 卡片协议。
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import config
import database
from agents.tools.generate_micro_video import GenerateMicroVideoTool
from models.session import SessionCreate
from repositories import DocumentRepository, SessionRepository
from services.turn_collector import TurnCollector
from services.video_learning import micro, repo, service


INVALID_ROUND1_SOURCE = """
const KEY_FRAMES = [[1.0, "a"], [3.0, "b"], [5.0, "c"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx);
  A.heading(ctx, "坏版本", "TEST");
  const r = Math.random();
  return { r };
}
""".strip()

VALID_MICRO_SOURCE = """
const KEY_FRAMES = [
  [1.2, "初始对照"],
  [3.0, "动态推进"],
  [4.8, "结论收束"],
];
function draw(ctx, t, d, A) {
  A.backdrop(ctx);
  A.heading(ctx, "梯度下降直观", "OPTIM");
  const p = A.ease(A.ramp(t, 0.4, d - 0.6));
  A.subject(ctx, "curve", () => {
    const pts = [];
    for (let i = 0; i <= 40; i += 1) {
      const u = -1 + (2 * i) / 40;
      pts.push([640 + u * 340, 440 - u * u * 180]);
    }
    A.path(ctx, pts, { color: "teal", width: 4, progress: 1 });
    const uBall = -0.85 + 0.85 * p;
    const bx = 640 + uBall * 340;
    const by = 440 - uBall * uBall * 180;
    A.dot(ctx, bx, by, 14, A.C.coral, 1);
    A.ring(ctx, bx, by, 18, { color: "ink", width: 2, progress: 1 });
    if (1 - p > 0.08) {
      A.vector(ctx, [bx, by], [bx + 70 * (1 - p), by + 36 * (1 - p)], { color: "sun", width: 3, progress: 1 });
    }
  });
  A.text(ctx, "沿负梯度逐步收敛到谷底", 640, 190, 22, A.C.ink, "center");
  A.math(ctx, "x_{t+1} = x_t - \\\\eta \\\\nabla f(x_t)", 640, 235, 24, A.C.blue, "center");
  return { p };
}
""".strip()

REVISED_MICRO_SOURCE = """
const KEY_FRAMES = [
  [1.2, "大步长初始"],
  [3.0, "稳定收敛"],
  [4.8, "谷底定格"],
];
function draw(ctx, t, d, A) {
  A.backdrop(ctx);
  A.heading(ctx, "梯度下降·放慢节奏", "OPTIM V2");
  const p = A.ease(A.ramp(t, 0.4, d - 0.6));
  A.subject(ctx, "curve_v2", () => {
    const pts = [];
    for (let i = 0; i <= 40; i += 1) {
      const u = -1 + (2 * i) / 40;
      pts.push([640 + u * 340, 450 - u * u * 170]);
    }
    A.path(ctx, pts, { color: "blue", width: 4, progress: 1 });
    const uBall = 0.85 - 0.85 * p;
    const bx = 640 + uBall * 340;
    const by = 450 - uBall * uBall * 170;
    A.dot(ctx, bx, by, 16, A.C.teal, 1);
    A.ring(ctx, bx, by, 20, { color: "ink", width: 2, progress: 1 });
  });
  A.text(ctx, "按意见放慢节奏后的步进演示", 640, 190, 22, A.C.ink, "center");
  return { p };
}
""".strip()


class _FakeLLM:
    def __init__(self, payloads: list[dict]):
        self.payloads = list(payloads)
        self.calls: list[list[dict]] = []
        self.model_name = "deepseek-v4-flash"

    async def async_think(self, messages, config=None):
        cfg = config or {}
        assert cfg.get("reasoning_effort") in ("none", "low", "medium"), cfg
        min_tok = 6000 if cfg.get("reasoning_effort") != "none" else 4000
        assert int(cfg.get("max_tokens") or 0) >= min_tok, cfg
        self.calls.append(list(messages))
        idx = min(len(self.calls) - 1, len(self.payloads) - 1)
        return SimpleNamespace(
            content=json.dumps(self.payloads[idx], ensure_ascii=False),
            is_error=False,
            usage={"prompt_tokens": 500, "completion_tokens": 400},
        )


def _safe_guard():
    guard = MagicMock()
    guard.check_input = AsyncMock(
        return_value=SimpleNamespace(is_safe=True, reason="", category="", layer=0)
    )
    guard.log_violation = MagicMock()
    return guard


@pytest.fixture
def isolated_env(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    sessions_dir = data_dir / "sessions"
    data_dir.mkdir(parents=True)
    sessions_dir.mkdir(parents=True)
    db_path = data_dir / "test.db"

    monkeypatch.setattr(config, "DATA_DIR", data_dir)
    monkeypatch.setattr(config, "DB_PATH", db_path)
    monkeypatch.setattr(config, "SESSIONS_DIR", sessions_dir)
    monkeypatch.setattr(database, "DB_PATH", db_path)
    import repositories.document_repo as doc_repo_mod
    import repositories.session_repo as sess_repo_mod

    monkeypatch.setattr(doc_repo_mod, "DATA_DIR", data_dir)
    monkeypatch.setattr(sess_repo_mod, "SESSIONS_DIR", sessions_dir)
    monkeypatch.setattr(sess_repo_mod, "_SESSIONS_DIR_RESOLVED", sessions_dir.resolve())

    monkeypatch.setenv("VIDEO_LEARNING_ENABLED", "true")
    monkeypatch.delenv("VIDEO_LEARNING_ALLOWLIST", raising=False)

    database.init_db()
    with database.get_db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO users (id, name, email, password_hash, preferences, created_at) "
            "VALUES ('u1', '博士甲', 'phd@example.com', '', '{}', datetime('now'))"
        )
    service._TASKS.clear()
    service._SEM = None
    yield tmp_path
    service._TASKS.clear()


def test_micro_video_real_chromium_repair_and_revision(isolated_env):
    """L1 真实端到端：第 1 轮违规源码被拦截→第 2 轮自动修复→真实 Chromium + ffmpeg 产出 MP4/cover/SRT→1 键修订。"""
    round1_payload = {
        "title": "梯度下降直观",
        "logline": "展示小球沿负梯度方向滚向谷底的过程",
        "new_understanding": "负梯度指向函数下降最快的局部方向",
        "duration": 6,
        "captions": [
            {
                "start": 0.4,
                "end": 5.4,
                "zh": "沿负梯度方向逐步收敛到谷底",
                "en": "Step along negative gradient",
            }
        ],
        "source": INVALID_ROUND1_SOURCE,
    }
    round2_payload = {
        **round1_payload,
        "source": VALID_MICRO_SOURCE,
    }
    revised_payload = {
        "title": "梯度下降·放慢节奏",
        "logline": "按用户意见放慢节奏重演收敛",
        "new_understanding": "步进更清晰可见",
        "duration": 6,
        "captions": [
            {
                "start": 0.4,
                "end": 5.4,
                "zh": "放慢节奏观察每一步梯度更新",
                "en": "Slowed step-by-step descent",
            }
        ],
        "source": REVISED_MICRO_SOURCE,
    }
    fake_llm = _FakeLLM([round1_payload, round2_payload])

    sess = SessionRepository().create("u1", SessionCreate(topic="深度学习优化"))
    SessionRepository().update_nodes_covered(
        sess.id, ["existing-node-1", "existing-node-2"]
    )

    async def scenario():
        with (
            patch(
                "services.content_guard.get_content_guard", return_value=_safe_guard()
            ),
            patch("services.credit_quota.assert_available"),
            patch.object(micro, "get_llm", return_value=fake_llm),
            patch(
                "services.explainer_video.lab.director.stages.visual.get_vision_llm",
                return_value=None,
            ),
        ):
            created = await service.create_micro_lesson(
                user_id="u1",
                topic="梯度下降直观",
                context_summary="用户对负梯度方向为什么最快下降感到困惑",
                session_id=sess.id,
                duration=12,
            )
            lid = created["id"]
            task = service._TASKS.get(lid)
            assert task is not None
            await task

            lesson = service.get_lesson("u1", lid)
            assert lesson["mode"] == "micro"
            assert lesson["status"] in ("ready", "draft_ready")
            assert lesson["has_video"] is True
            assert lesson["has_cover"] is True
            assert lesson["has_subtitles"] is True
            assert lesson["credits_spent"] > 0
            assert (
                len(fake_llm.calls) == 2
            )  # 第 1 轮 Math.random 被拦截，第 2 轮修复通过

            workdir = service.lesson_dir(lid)
            assert (workdir / "final.mp4").stat().st_size > 2000
            assert (workdir / "cover.jpg").stat().st_size > 500
            assert "沿负梯度方向" in (workdir / "final.srt").read_text(encoding="utf-8")
            draft = json.loads((workdir / "draft.json").read_text(encoding="utf-8"))
            assert draft["generator"] == "micro"
            assert "draw(ctx, t, d, A)" in draft["source"]

            # 校验已挂接到会话文件列表（刷新 Chat/Immersive 不丢），且不重复追加 explainer_video
            reloaded_sess = SessionRepository().get_by_id(sess.id)
            assert any(
                f.file_id == lid and f.file_type == "micro_video"
                for f in (reloaded_sess.files or [])
            )
            assert not any(
                f.file_type == "explainer_video" for f in (reloaded_sess.files or [])
            )
            # 校验原会话覆盖节点被保留并合并（P0 防覆盖回归）
            assert "existing-node-1" in (reloaded_sess.node_ids_covered or [])
            assert "existing-node-2" in (reloaded_sess.node_ids_covered or [])
            assert len(reloaded_sess.node_ids_covered or []) >= 3
            # 校验文档沉淀
            assert lesson.get("document_id")
            assert DocumentRepository().get_by_id(lesson["document_id"]) is not None

            # 1 键自然语言修订（revise-shot）
            rev_llm = _FakeLLM([revised_payload])
            with patch.object(micro, "get_llm", return_value=rev_llm):
                revised_resp = await service.request_shot_revision(
                    "u1",
                    lid,
                    shot_id=micro.MICRO_SHOT_ID,
                    note="放慢节奏讲更细",
                )
                assert revised_resp["status"] in ("queued", "revising")
                rev_task = service._TASKS.get(lid)
                assert rev_task is not None
                await rev_task

            after = service.get_lesson("u1", lid)
            assert after["status"] in ("ready", "draft_ready")
            assert after["title"] == "梯度下降·放慢节奏"
            # 确认修订 prompt 中确实带入了原源码和用户意见
            rev_prompt = rev_llm.calls[0][-1]["content"]
            assert "放慢节奏讲更细" in rev_prompt
            assert "梯度下降直观" in rev_prompt

    asyncio.run(scenario())


def test_generate_micro_video_tool_and_turn_collector_contract(isolated_env):
    """L1 协议契约：Agent 调用 generate_micro_video 非阻塞立即返回 lesson_id，TurnCollector 发出 file_created(micro_video)。"""
    sess = SessionRepository().create("u1", SessionCreate(topic="复变函数"))
    spawned: list[tuple[str, str]] = []

    async def scenario():
        with (
            patch(
                "services.content_guard.get_content_guard", return_value=_safe_guard()
            ),
            patch("services.credit_quota.assert_available"),
            patch.object(
                service,
                "_spawn",
                side_effect=lambda lid, action: spawned.append((lid, action)),
            ),
        ):
            tool = GenerateMicroVideoTool(user_id="u1", session_id=sess.id)
            raw = await tool.async_run(
                title="复数乘法即旋转缩放",
                topic="复数乘法即旋转缩放",
                context_summary="学生对 e^{iθ} 相乘对应几何旋转不直观",
                duration=15,
            )
            payload = json.loads(raw)
            assert payload["lesson_id"]
            assert payload["mode"] == "micro"
            assert spawned == [(payload["lesson_id"], "micro")]

            # 验证 TurnCollector 正确识别为 micro_video 卡片事件
            collector = TurnCollector()
            evt = collector.on_tool_result(
                "generate_micro_video",
                {"topic": "复数乘法即旋转缩放"},
                raw,
                index=0,
            )
            assert evt is not None
            assert evt.kind == "file_created"
            assert evt.payload["file_id"] == payload["lesson_id"]
            assert evt.payload["file_type"] == "micro_video"
            assert collector.files[0]["file_type"] == "micro_video"

            # 模拟第一个任务完成后，在同一 session 下再建第二个微动画，验证无 session_id 唯一键冲突
            repo.update(payload["lesson_id"], status="ready", progress=1.0)
            raw2 = await tool.async_run(
                title="欧拉公式单位圆轨迹",
                topic="欧拉公式单位圆轨迹",
                context_summary="接着上一问展示单位圆上的相位运动",
            )
            payload2 = json.loads(raw2)
            assert payload2["lesson_id"] != payload["lesson_id"]
            assert len(repo.list_by_user("u1")) == 2

    asyncio.run(scenario())


def test_micro_video_security_layout_and_lifecycle_invariants(isolated_env):
    """回归验证 P0/P1/P2 审查缺陷：media_token 不可冒充 Bearer、布局门禁全覆盖、模式并发隔离、修订续跑保留意见。"""
    from fastapi import HTTPException
    import dependencies
    from routers import video_learning as vl_router

    # P0-1: media_token 不能通过 decode_access_token 用于普通 API 鉴权
    mt = vl_router._issue_media_token("u1", "lesson_abc")
    with pytest.raises(HTTPException) as exc_info:
        dependencies.decode_access_token(mt)
    assert exc_info.value.status_code == 401

    # P1-4: _collect_preview_issues 必须拦截真实的 layout.py kind 名称
    issues = micro._collect_preview_issues(
        {
            "worker": {"deterministic": True, "errors": []},
            "motion": {"pass": True},
            "overflow": [],
            "caption_issues": [],
            "layout_issues": [
                {"kind": "text_collision", "evidence": "A 与 B 重叠"},
                {"kind": "text_low_contrast", "evidence": "对比度 1.8"},
                {"kind": "graphics_in_caption_band", "evidence": "图形进入字幕带"},
                {"kind": "math_unknown_command", "evidence": "未知命令 \\foo"},
            ],
        }
    )
    assert len(issues) == 4

    # P1-6: micro 与 full 任务并发锁互相隔离，且 resume 保留 revision_note
    sess = SessionRepository().create("u1", SessionCreate(topic="并发隔离"))
    repo.create(
        lesson_id="full1",
        user_id="u1",
        session_id=sess.id,
        topic="深度大课",
        mode="deep",
        style="auto",
        confirm_script=False,
        learner_profile={},
    )
    assert repo.has_active_for_user("u1", mode_group="full") is True
    assert repo.has_active_for_user("u1", mode_group="micro") is False

    # P2-9: 失败的微动画修订在 resume_lesson 时必须走 action='revise_micro' 而非丢弃修改意见
    repo.create(
        lesson_id="microrev1",
        user_id="u1",
        session_id=sess.id,
        topic="微动画修订续跑",
        mode="micro",
        style="auto",
        confirm_script=False,
        learner_profile={},
    )
    wdir = service.lesson_dir("microrev1")
    wdir.mkdir(parents=True, exist_ok=True)
    (wdir / "micro-task.json").write_text(
        json.dumps({"revision_note": "放慢第2步"}, ensure_ascii=False), encoding="utf-8"
    )
    repo.update("microrev1", status="failed", stage="agent_revision", error="临时中断")

    spawned_actions: list[tuple[str, str]] = []

    async def run_resume():
        with (
            patch("services.credit_quota.assert_available"),
            patch.object(
                service,
                "_spawn",
                side_effect=lambda lid, action: spawned_actions.append((lid, action)),
            ),
        ):
            await service.resume_lesson("u1", "microrev1")

    asyncio.run(run_resume())
    assert spawned_actions == [("microrev1", "revise_micro")]


def test_canvas_host_card_autofit_and_stage_autofit_prevent_clipping(tmp_path):
    """L1 真实沙箱回归：验证 A.card 自适应防爆框（s1/s4 模式）与 video=True 舞台安全区自动等比适配（s2 模式）。"""
    from services.explainer_video.lab.director.render import canvas as render_canvas

    # 1. A.card 窄框/矮双行框自动防爆框（复现 Harness s1「执行环境」与 s4「文件柜/持久存储」）
    card_src = """
const KEY_FRAMES = [[0.8, "card 初始"], [1.8, "card 稳定"], [2.6, "card 收尾"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "卡片防爆框测试", "LAYOUT GUARD");
  const p = A.ramp(t, 0.2, 2.5);
  A.subject(ctx, "cards", () => {
    const b1 = A.card(ctx, 120, 260, 60, 40, { title: "执行环境", color: "blue", align: "center" });
    const b2 = A.card(ctx, 150, 492, 260, 48, { title: "文件柜", sub: "持久存储", color: "teal" });
    A.segment(ctx, [b1.right + 40, 280], [b1.right + 40 + 200 * p, 280], { color: "coral", width: 4, progress: 1 });
  });
  return { p };
}
""".strip()
    card_shot = {"id": "card_fit", "duration": 3, "theme": "light", "captions": []}
    res_card = render_canvas.capture(
        tmp_path / "cards", card_shot, card_src, video=False
    )
    assert not res_card["worker"].get("errors")
    bad_kinds = {i["kind"] for i in res_card["layout_issues"]}
    assert "text_over_graphics" not in bad_kinds, res_card["layout_issues"]
    assert "text_out_of_bounds" not in bad_kinds, res_card["layout_issues"]
    assert "text_too_small" not in bad_kinds, res_card["layout_issues"]

    # 2. 越出标题带/字幕带的环形图（复现 Harness s2 顶部/底部被截断）
    ring_src = """
const KEY_FRAMES = [[0.6, "初始状态"], [1.4, "过程推进"], [2.2, "稳定收尾"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "四格接成一个循环", "REACT LOOP");
  const p = A.ramp(t, 0.2, 2.2);
  A.subject(ctx, "cycle", () => {
    A.ring(ctx, 420, 340, 160, { color: "blue", width: 3, progress: 0.4 + 0.6 * p });
    A.card(ctx, 345, 96, 150, 58, { title: "想", sub: "推理", color: "blue" });
    A.card(ctx, 345, 526, 150, 58, { title: "观察结果", sub: "真实输出", color: "coral" });
  });
  return { p };
}
""".strip()
    ring_shot = {
        "id": "ring_fit",
        "duration": 3,
        "theme": "light",
        "captions": [
            {
                "start": 0.2,
                "end": 2.8,
                "zh": "模型只占想这一步",
                "en": "Model only thinks",
            }
        ],
    }
    res_ring = render_canvas.capture(tmp_path / "ring", ring_shot, ring_src, video=True)
    assert not res_ring["worker"].get("errors")
    sf = res_ring["worker"].get("stage_fit") or {}
    assert sf.get("applied") is True, sf
    fb = sf["fittedBounds"]
    assert fb[1] >= 136 and fb[3] <= 546, sf
    assert 0.72 <= sf["scale"] < 1.0, sf

    # 3. 合法裁剪的 A.plane 网格绝不能误触发 stage_fit 缩小（P0 回归）
    plane_src = """
const KEY_FRAMES = [[0.5, "网格初始"], [1.5, "向量推进"], [2.4, "网格收尾"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "坐标网格", "PLANE");
  const p = A.ramp(t, 0.2, 2.4);
  A.subject(ctx, "grid", () => {
    const pl = A.plane(ctx, [120, 160, 720, 500], { range: [-2, 2, -2, 2] });
    A.vector(ctx, [0, 0], [1.5 * (0.2 + 0.8 * p), 1.0], { plane: pl, color: "coral" });
  });
  return { p };
}
""".strip()
    plane_shot = {"id": "plane_ok", "duration": 3, "theme": "light", "captions": []}
    res_plane = render_canvas.capture(
        tmp_path / "plane", plane_shot, plane_src, video=True
    )
    assert not res_plane["worker"].get("errors")
    assert (res_plane["worker"].get("stage_fit") or {}).get("applied") is False, (
        res_plane["worker"].get("stage_fit")
    )

    # 4. 回归：\\pmod 7 必须渲染为 (mod 7) 而非 (mod )7，且密集 A.axes 刻度不撞字（七骰子 s3 / 黎曼 s3）
    math_axes_src = """
const KEY_FRAMES = [[0.6, "公式与坐标初始"], [1.5, "公式与坐标稳定"], [2.4, "公式与坐标收尾"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "模运算与密集刻度", "MATH AXES");
  const p = A.ramp(t, 0.2, 2.2);
  A.subject(ctx, "axes_math", () => {
    const ax = A.axes(ctx, [140, 220, 620, 480], { x: [0, 1], y: [0, 10], xTicks: [0, 0.5, 0.52, 0.6, 1.0], yTicks: [0, 5, 10] });
    A.plot(ctx, ax, x => 2 + 6 * x * (0.3 + 0.7 * p), { color: "blue" });
    A.math(ctx, "10 \\\\equiv 3 \\\\pmod 7", 920, 280, 28, A.C.ink, "center");
    A.math(ctx, "10^6 \\\\equiv 1 \\\\pmod{7}", 920, 350, 28, A.C.teal, "center");
  });
  return { p };
}
""".strip()
    ma_shot = {"id": "math_axes", "duration": 3, "theme": "light", "captions": []}
    res_ma = render_canvas.capture(
        tmp_path / "math_axes", ma_shot, math_axes_src, video=False
    )
    assert not res_ma["worker"].get("errors")
    math_texts = [
        lx["text"]
        for lx in res_ma["worker"]["states"][1]["labels"]
        if lx.get("role") == "math"
    ]
    assert any("(mod 7)" in s or "(mod7)" in s for s in math_texts), math_texts
    assert not any("(mod )7" in s for s in math_texts), math_texts
    ma_kinds = {i["kind"] for i in res_ma["layout_issues"]}
    assert "text_collision" not in ma_kinds, res_ma["layout_issues"]

    # 5. 回归：100\\% 自动反转义、N_u 下标支持、eyebrow 自动剥离内部镜头编号 S5 ·
    san_src = """
const KEY_FRAMES = [[0.6, "清洗初始"], [1.5, "清洗稳定"], [2.4, "清洗收尾"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "边界验证", "S5 · 收束 · 机制与边界");
  const p = A.ramp(t, 0.2, 2.2);
  A.subject(ctx, "san", () => {
    A.card(ctx, 200, 240, 360, 72, { title: "山羊绒 ≥ 95% 可标 100\\\\%/纯", color: "teal" });
    A.segment(ctx, [200, 400], [200 + 300 * (0.2 + 0.8 * p), 400], { color: "blue", width: 4, progress: 1 });
  });
  return { p };
}
""".strip()
    san_shot = {
        "id": "san_ok",
        "duration": 3,
        "theme": "light",
        "captions": [
            {
                "start": 0.2,
                "end": 2.8,
                "zh": "临界规模 N_u 决定成败，纯度 100\\%",
                "en": "N_u sets threshold",
            }
        ],
    }
    res_san = render_canvas.capture(tmp_path / "san", san_shot, san_src, video=False)
    assert not res_san["worker"].get("errors")
    all_texts = [lx["text"] for lx in res_san["worker"]["states"][1]["labels"]]
    assert any("100%/纯" in s for s in all_texts), all_texts
    assert not any("\\%" in s for s in all_texts), all_texts
    assert not any(s.startswith("S5") for s in all_texts), all_texts
    assert any("Nᵤ" in s for s in all_texts), all_texts

    # 6. 回归：嵌套外框严格包裹内元素不再误报 10px spacing，而重叠兄弟框与越界父子框仍严格拦截
    nested_src = """
const KEY_FRAMES = [[0.6, "嵌套容器初始"], [1.5, "嵌套容器稳定"], [2.4, "嵌套容器收尾"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "外环包裹内盒", "NESTED BOX");
  const p = A.ramp(t, 0.2, 2.2);
  A.subject(ctx, "nested", () => {
    A.graphic(ctx, "outer-ring", () => {
      A.ring(ctx, 420, 340, 145, { color: "blue", width: 3, progress: 0.4 + 0.6 * p });
    }, { separate: true });
    A.graphic(ctx, "model-box", () => {
      A.card(ctx, 355, 305, 130, 70, { title: "模型", color: "teal" });
    }, { separate: true });
  });
  return { p };
}
""".strip()
    res_nested = render_canvas.capture(
        tmp_path / "nested_ok",
        {
            "id": "nested_ok",
            "duration": 3,
            "theme": "light",
            "captions": [],
            "strict_regions": True,
        },
        nested_src,
        video=False,
    )
    assert not res_nested["worker"].get("errors")
    nested_box_issues = [
        i
        for i in res_nested["layout_issues"]
        if i.get("kind") == "scene_region_box_violation"
    ]
    assert not nested_box_issues, nested_box_issues

    collide_src = """
const KEY_FRAMES = [[0.6, "兄弟碰撞初始"], [1.5, "兄弟碰撞稳定"], [2.4, "兄弟碰撞收尾"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "重叠兄弟框必须报错", "SIBLING COLLIDE");
  const p = A.ramp(t, 0.2, 2.2);
  A.subject(ctx, "sib", () => {
    A.graphic(ctx, "box-a", () => {
      A.card(ctx, 200, 260, 220, 90, { title: "左卡片", color: "blue" });
    }, { separate: true });
    A.graphic(ctx, "box-b", () => {
      A.card(ctx, 380, 260, 220, 90, { title: "右卡片", color: "coral" });
    }, { separate: true });
    A.segment(ctx, [200, 420], [200 + 260 * (0.2 + 0.8 * p), 420], { color: "teal", width: 3, progress: 1 });
  });
  return { p };
}
""".strip()
    res_collide = render_canvas.capture(
        tmp_path / "collide_bad",
        {
            "id": "collide_bad",
            "duration": 3,
            "theme": "light",
            "captions": [],
            "strict_regions": True,
        },
        collide_src,
        video=False,
    )
    assert any(
        i.get("kind") == "scene_region_box_violation"
        and "box-a" in (i.get("elements") or [])
        and "box-b" in (i.get("elements") or [])
        for i in res_collide["layout_issues"]
    ), res_collide["layout_issues"]

    # 7. 回归（对抗审阅 P1 #4）：非容器图表（axes/plot）内重叠小卡片绝对不能被豁免
    chart_overlap_src = """
const KEY_FRAMES = [[0.6, "图表碰撞初始"], [1.5, "图表碰撞稳定"], [2.4, "图表碰撞收尾"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "非容器图表叠加卡片必须报错", "CHART COLLIDE");
  const p = A.ramp(t, 0.2, 2.2);
  A.subject(ctx, "chart_ov", () => {
    A.graphic(ctx, "main-chart", () => {
      const ax = A.axes(ctx, [160, 180, 820, 500], { x: [0, 10], y: [0, 10] });
      A.plot(ctx, ax, x => 2 + 0.7 * x * (0.2 + 0.8 * p), { color: "blue" });
    }, { separate: true });
    A.graphic(ctx, "callout-card", () => {
      A.card(ctx, 340, 280, 150, 66, { title: "误盖数据", color: "coral" });
    }, { separate: true });
  });
  return { p };
}
""".strip()
    res_chart_ov = render_canvas.capture(
        tmp_path / "chart_ov",
        {
            "id": "chart_ov",
            "duration": 3,
            "theme": "light",
            "captions": [],
            "strict_regions": True,
        },
        chart_overlap_src,
        video=False,
    )
    assert any(
        i.get("kind") == "scene_region_box_violation"
        and "main-chart" in (i.get("elements") or [])
        and "callout-card" in (i.get("elements") or [])
        for i in res_chart_ov["layout_issues"]
    ), res_chart_ov["layout_issues"]


def test_publish_and_accept_gates_block_placeholder_and_severe_overflow(isolated_env):
    """占位镜头、严重越界/NaN/反转边界几何、损坏 quality.json 与缺失记录必须在所有发布/确认入口 fail-closed。"""
    import uuid
    from services.daily_courses import agent_videos, videos as dc_videos
    from services.explainer_video import VideoError
    from services.video_learning import repo as vl_repo, service as vl_service

    tmp_path = isolated_env

    # 1. 严重越界判定：5762 / 22031 / NaN / inverted 拦截；轻微 30px 边缘不误拦截
    report = {
        "export_findings": [
            {
                "shot_id": "s_minor",
                "kind": "scene_region_box_violation",
                "evidence": "“ungrouped drawing” extends outside the canvas at 3.0s",
                "bounds": [[166.5, 747.7, 743.5, 750.7]],
            },
            {
                "shot_id": "s_exploded",
                "kind": "scene_region_box_violation",
                "evidence": "“ungrouped drawing” extends outside the canvas at 5.2s",
                "bounds": [[22020.6, 291, 22030.6, 301]],
            },
            {
                "shot_id": "s_nan",
                "kind": "scene_region_box_violation",
                "evidence": "“ungrouped drawing” extends outside the canvas at 1.0s",
                "bounds": [[float("nan"), 10, 100, 100]],
            },
            {
                "shot_id": "s_inverted",
                "kind": "scene_region_box_violation",
                "evidence": "“ungrouped drawing” extends outside the canvas at 1.0s",
                "bounds": [[5000, 5000, 100, 100]],
            },
            {
                "shot_id": "s_placeholder",
                "kind": "placeholder",
                "evidence": "镜头 s_placeholder 导出失败：渲染超时",
            },
        ]
    }
    assert dc_videos._placeholder_shots(report) == ["s_placeholder"]
    assert dc_videos._severe_overflow_shots(report) == [
        "s_exploded",
        "s_nan",
        "s_inverted",
    ]

    # 2. force_publish 阻断占位镜头、严重越界与损坏的 quality.json（fail-closed）
    for vid, payload, match in (
        (
            "vid_placeholder_01",
            json.dumps(
                {"status": "blocked", "export_findings": [report["export_findings"][4]]}
            ),
            "仍是占位画面",
        ),
        (
            "vid_overflow_01",
            json.dumps(
                {"status": "blocked", "export_findings": [report["export_findings"][1]]}
            ),
            "严重越界几何",
        ),
        ("vid_corrupt_01", "{broken json", "损坏或无法读取"),
        ("vid_non_dict_01", "[]", "格式异常"),
    ):
        (tmp_path / vid).mkdir(parents=True)
        (tmp_path / vid / "quality.json").write_text(payload, encoding="utf-8")
        with pytest.raises(VideoError, match=match):
            agent_videos.force_publish(tmp_path, vid, "管理员测试强制发布")

    # 3. 用户侧 accept_draft 真实磁盘路径（lesson.result 无 export_findings，仅存于 quality.json / export-findings.json）
    with database.get_db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO sessions (id, user_id, title, created_at) "
            "VALUES ('sess_gate', 'u1', 'gate', datetime('now'))"
        )

    for label, disk_file, disk_payload, expected_msg in (
        (
            "ph_quality",
            "quality.json",
            {"export_findings": [report["export_findings"][4]]},
            "占位镜头",
        ),
        (
            "ov_findings",
            "export-findings.json",
            {"findings": [report["export_findings"][1]]},
            "严重越界爆炸几何",
        ),
        ("missing_findings", None, None, "缺少导出质量记录"),
    ):
        lid = uuid.uuid4().hex
        vl_repo.create(
            lesson_id=lid,
            user_id="u1",
            session_id="sess_gate",
            topic=f"gate_{label}",
            mode="quick",
            style="default",
            confirm_script=False,
            learner_profile={},
        )
        vl_repo.update(
            lid,
            status="draft_ready",
            result={"review_draft": True},
        )
        workdir = vl_service.lesson_dir(lid)
        workdir.mkdir(parents=True, exist_ok=True)
        (workdir / "final.mp4").write_bytes(b"fake")
        if disk_file is not None:
            (workdir / disk_file).write_text(
                json.dumps(disk_payload, ensure_ascii=False), encoding="utf-8"
            )
        with pytest.raises(VideoError, match=expected_msg):
            asyncio.run(vl_service.accept_draft("u1", lid))


def test_shot_review_and_editorial_fact_guards(tmp_path):
    """视觉审片保留原 0..9 索引并新增算术/方向/对照硬规则；编剧审查包含防幻觉守卫并支持 researching 会话迁移。"""
    from pathlib import Path
    from services.explainer_video.lab.director.reviews import shot_review
    from services.explainer_video.lab.director.stages import editorial

    assert len(shot_review.EXTRA_HARD_FAILURES) == 13
    assert "数量与算术自洽" in shot_review.EXTRA_HARD_FAILURES[10]
    assert "箭头与因果方向" in shot_review.EXTRA_HARD_FAILURES[11]
    assert "对照画面真实差异" in shot_review.EXTRA_HARD_FAILURES[12]

    prompt_text = shot_review.prompt(
        {"must_see": ["a"], "hard_failures": ["x"]}, [], []
    )
    assert "实际数清画面里的元素个数" in prompt_text
    assert "rule 一律写 science" in prompt_text

    backend_dir = Path(__file__).resolve().parents[1]
    ed_src = (
        backend_dir / "services/explainer_video/lab/director/stages/editorial.py"
    ).read_text(encoding="utf-8")
    assert "重大突破/开放问题核查" in ed_src
    sc_src = (
        backend_dir / "services/explainer_video/lab/director/docs/story_commission.md"
    ).read_text(encoding="utf-8")
    assert "千禧年数学难题" in sc_src

    # 回归（对抗审阅 P2 #7）：规则升级导致 editorial_identity 变化时，已存在的 researching 会话必须平滑迁移保留来源与事实卡
    sess_dir = tmp_path / "ed_migrate"
    s = editorial.EditorialSession(sess_dir, "黎曼猜想")
    s.state["identity"] = "legacy-identity-before-guard"
    s.state["status"] = "researching"
    s.state["facts"] = {"f1": {"id": "f1", "claim": "kept"}}
    s.state["reviews"] = {"science": {"pass": True}}
    s.persist()
    migrated = editorial.EditorialSession(sess_dir, "黎曼猜想")
    assert migrated.state["identity"] == editorial.editorial_identity()
    assert migrated.state["facts"] == {"f1": {"id": "f1", "claim": "kept"}}
    assert migrated.state["reviews"] == {}


def test_fine_grained_progress_bus_covers_editorial_board_shots_and_export():
    """验证编剧、分镜、并行逐镜与导出阶段均可实时产出单调递增的细粒度进度与状态文案。"""
    from types import SimpleNamespace
    from services.daily_courses import agent_videos
    from services.explainer_video.lab.director.core.progress import (
        bind_progress,
        make_export_progress,
        report_board_progress,
        report_editorial_progress,
        report_parallel_shots_progress,
    )

    events: list[tuple[str, float, float, str]] = []

    def report(stage: str, fraction: float, note: str) -> None:
        prog = (
            round(0.90 + 0.09 * fraction, 4)
            if stage == "export"
            else agent_videos.progress(stage, fraction)
        )
        events.append((stage, fraction, prog, note))

    with bind_progress(report):
        # 1. 编剧细分进度（研究 → 大纲 → 模型 → 写稿 → 双审 → 提交）
        ed_sess = SimpleNamespace(
            folder=None,
            state={
                "status": "researching",
                "sources": {"s1": {"status": "read"}, "s2": {"status": "read"}},
                "facts": {"f1": {}, "f2": {}},
                "brief": None,
                "brief_reviews": [],
                "teaching_model": None,
                "story": None,
                "reviews": {},
                "review_ledger": [],
            },
        )
        report_editorial_progress(ed_sess, last_tool="read_source")
        ed_sess.state["brief"] = {"core_question": "Q"}
        ed_sess.state["brief_reviews"] = [{"pass": True}]
        report_editorial_progress(ed_sess, last_tool="review_brief")
        ed_sess.state["story"] = {"shots": [{"id": "s1"}, {"id": "s2"}]}
        report_editorial_progress(ed_sess, last_tool="patch_story")
        ed_sess.state["status"] = "story_ready_for_visual_development"
        report_editorial_progress(ed_sess, last_tool="submit_story")

        # 2. 分镜规划细分进度
        vis_sess = SimpleNamespace(
            director=SimpleNamespace(
                state={
                    "story": {
                        "shots": [
                            {"id": "s1"},
                            {"id": "s2"},
                            {"id": "s3"},
                            {"id": "s4"},
                        ]
                    },
                    "previews": {},
                    "components": {},
                }
            ),
            state={
                "storyboard": {"shots": [{"id": "s1"}, {"id": "s2"}]},
                "selected": {},
                "versions": {},
                "shot_reviews": {},
                "handoff": {},
                "calculations": {},
            },
        )
        report_board_progress(vis_sess, last_tool="write_storyboard")
        vis_sess.state["selected"] = {"s1": {}}
        report_board_progress(vis_sess, last_tool="select_style_shots")

        # 3. 全片并行逐镜进度（s1 推导 → s1 渲染 → s4 技术预检通过 → s4 审片通过）
        scope = ["s1", "s2", "s3", "s4"]
        vis_sess.state["calculations"]["s1"] = {}
        report_parallel_shots_progress(
            vis_sess,
            scope,
            stage="agent_film",
            start=0.02,
            end=0.78,
            active_shot="s1",
            active_action="write_calculation",
        )
        vis_sess.state["versions"]["s1"] = [{"n": 1}, {"n": 2}]
        vis_sess.director.state["previews"]["s1"] = {
            "identity": "id1",
            "technical_pass": False,
        }
        report_parallel_shots_progress(
            vis_sess,
            scope,
            stage="agent_film",
            start=0.02,
            end=0.78,
            active_shot="s1",
            active_action="render_preview",
        )
        vis_sess.director.state["previews"]["s4"] = {
            "identity": "id4",
            "technical_pass": True,
        }
        vis_sess.state["shot_reviews"]["s4"] = {"identity": "id4", "pass": True}
        report_parallel_shots_progress(
            vis_sess,
            scope,
            stage="agent_film",
            start=0.02,
            end=0.78,
            active_shot="s1",
            active_action="render_preview",
        )

        # 4. 导出逐镜编码与合流进度
        export_cb = make_export_progress("agent_film", 0.89, 0.99, prefix="成片导出：")
        export_cb("render_shots", shot="s1", shots_done=0, shots_total=4)
        export_cb("render_shots", shot="s3", shots_done=2, shots_total=4)
        export_cb("concat")
        export_cb("sound")
        export_cb("composed")

    progs = [row[2] for row in events]
    assert progs == sorted(progs), f"progress must be monotonic: {events}"
    assert progs[0] < 0.15 and progs[-1] > 0.96, progs
    notes = [row[3] for row in events]
    assert any("事实卡" in n for n in notes), notes
    assert any("已规划 2/4 镜" in n for n in notes), notes
    assert any("已完成 1/4 镜" in n and "s1 沙箱渲染预演 v2" in n for n in notes), notes
    assert any("成片导出：正在高清编码第 3/4 镜（s3）" in n for n in notes), notes
    assert any("合成配乐与双语字幕" in n for n in notes), notes


def test_canvas_3d_intersect_helpers_and_micro_vision_self_check(isolated_env):
    """验证 A.intersect / A.proj3d / A.boundsOf、A.axes 退化框报错、以及 micro 视觉自检触发修复闭环。"""
    from services.explainer_video import VideoError
    from services.explainer_video.lab.director.render import canvas as render_canvas
    from services.video_learning import micro

    tmp_path = isolated_env

    # 1. A.proj3d + A.intersect + A.boundsOf 真实 Chromium 渲染零报错
    geo_src = """
const KEY_FRAMES = [[0.6, "三维双平面初始"], [1.5, "三维微转"], [2.4, "交点高亮"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "三维投影与精确求交", "PROJ3D");
  const yaw = 0.45 + 0.3 * A.ramp(t, 0.2, 2.4);
  const cam = { cx: 640, cy: 345, scale: 120, yaw, pitch: 0.42, fov: 7.5 };
  A.subject(ctx, "geo3d", () => {
    const pA = A.proj3d([-1.2, -0.5, 0], cam);
    const pB = A.proj3d([1.2, 0.6, 0.2], cam);
    const pC = A.proj3d([-1.0, 0.7, -0.3], cam);
    const pD = A.proj3d([1.1, -0.6, 0.1], cam);
    const hit = A.intersect(pA, pB, pC, pD);
    const bb = A.boundsOf([pA, pB, pC, pD]);
    A.segment(ctx, pA, pB, { color: "blue", width: 3, progress: 1 });
    A.segment(ctx, pC, pD, { color: "coral", width: 3, progress: 1 });
    if (hit && bb) A.dot(ctx, hit[0], hit[1], 7, A.C.sun, 1);
  });
  return { yaw };
}
""".strip()
    res_geo = render_canvas.capture(
        tmp_path / "geo3d",
        {"id": "geo3d", "duration": 3, "theme": "dark", "captions": []},
        geo_src,
        video=False,
    )
    assert not res_geo["worker"].get("errors"), res_geo["worker"]

    # 2. A.axes 零高度退化框与 A.plot 错传数组必须抛出清晰可执行报错
    bad_axes_src = """
const KEY_FRAMES = [[0.6, "退化坐标初始"], [1.5, "退化坐标过程"], [2.4, "退化坐标收尾"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  const ax = A.axes(ctx, [140, 480, 1140, 480], { x: [-2, 2], y: [0, 4] });
  A.plot(ctx, ax, x => x * x);
  return { t };
}
""".strip()
    with pytest.raises(VideoError, match="width>=40 and height>=40"):
        render_canvas.capture(
            tmp_path / "bad_axes",
            {"id": "bad_axes", "duration": 3, "theme": "dark", "captions": []},
            bad_axes_src,
            video=False,
        )

    # 3. 视觉自检：第 1 轮程序通过但视觉审片判 2/5 触发第 2 轮修复，第 2 轮视觉 5/5 通过并记录 vision_review
    class _FakeVisionLLM:
        def __init__(self):
            self.calls = 0
            self.model_name = "deepseek-v4-flash"

        async def async_think(self, messages, config=None):
            self.calls += 1
            if self.calls == 1:
                body = {
                    "pass": False,
                    "score": 2,
                    "issues": ["第1帧点悬空，请落到抛物线上"],
                }
            else:
                body = {"pass": True, "score": 5, "issues": []}
            return SimpleNamespace(
                content=json.dumps(body, ensure_ascii=False),
                is_error=False,
                usage={"prompt_tokens": 200, "completion_tokens": 80},
            )

    p1 = {
        "title": "视觉自检测试",
        "logline": "验证视觉闭环修复",
        "new_understanding": "步进收敛直观",
        "theme": "dark",
        "duration": 6,
        "captions": [
            {
                "start": 0.4,
                "end": 5.4,
                "zh": "沿曲线平稳步进到谷底",
                "en": "Step smoothly to valley",
            }
        ],
        "source": VALID_MICRO_SOURCE,
    }
    p2 = {**p1, "source": REVISED_MICRO_SOURCE}
    fake_author = _FakeLLM([p1, p2])
    fake_vision = _FakeVisionLLM()
    with patch("services.content_guard.get_content_guard", return_value=_safe_guard()):
        out = asyncio.run(
            micro.run_micro_generation(
                lesson={
                    "id": "vis_loop",
                    "user_id": "u1",
                    "topic": "梯度下降",
                    "learner_profile": {},
                },
                workdir=tmp_path / "vis_loop_out",
                duration=6,
                llm=fake_author,
                vision_llm=fake_vision,
            )
        )
    assert fake_vision.calls == 2
    assert len(fake_author.calls) == 2
    assert out["vision_review"]["checked"] is True
    assert out["vision_review"]["pass"] is True
    assert out["vision_review"]["score"] == 5


def test_micro_length_truncation_auto_fallback_to_none(tmp_path):
    """当首轮推理耗尽 max_tokens 返回 finish_reason='length' 且正文为空时，自动降级 reasoning_effort='none' 恢复产出。"""
    seen_efforts: list[str] = []

    class _LengthThenOkLLM:
        def __init__(self):
            self.calls = 0
            self.model_name = "deepseek-v4-flash"

        async def async_think(self, messages, config=None):
            self.calls += 1
            seen_efforts.append(str((config or {}).get("reasoning_effort")))
            if self.calls == 1:
                return SimpleNamespace(
                    content="",
                    is_error=False,
                    finish_reason="length",
                    usage={"prompt_tokens": 2000, "completion_tokens": 20000},
                )
            payload = {
                "title": "截断自动降级恢复",
                "logline": "验证 length 截断后降级 none 仍能产出成片",
                "new_understanding": "不因推理截断失败",
                "theme": "dark",
                "duration": 6,
                "captions": [
                    {
                        "start": 0.4,
                        "end": 5.4,
                        "zh": "自动降级后快速产出清晰动画",
                        "en": "Fast recovery after truncation",
                    }
                ],
                "source": VALID_MICRO_SOURCE,
            }
            return SimpleNamespace(
                content=json.dumps(payload, ensure_ascii=False),
                is_error=False,
                finish_reason="stop",
                usage={"prompt_tokens": 500, "completion_tokens": 400},
            )

    llm = _LengthThenOkLLM()
    with patch("services.content_guard.get_content_guard", return_value=_safe_guard()):
        out = asyncio.run(
            micro.run_micro_generation(
                lesson={
                    "id": "len_fb",
                    "user_id": "u1",
                    "topic": "笛沙格定理",
                    "learner_profile": {},
                },
                workdir=tmp_path / "len_fb_out",
                duration=6,
                llm=llm,
                vision_llm=None,
            )
        )
    assert seen_efforts == ["low", "none"]
    assert out["title"] == "截断自动降级恢复"
    assert (tmp_path / "len_fb_out" / "final.mp4").is_file()


def test_micro_two_stage_plan_then_code_efforts(tmp_path):
    """验证通用两阶段架构：Stage 1 分镜定稿走 reasoning_effort='low'，Stage 2 写源码与看图自修走 'none' 并合并分镜字段。"""
    seen_efforts: list[str] = []

    class _TwoStageLLM:
        def __init__(self):
            self.calls = 0
            self.model_name = "deepseek-v4-flash"

        async def async_think(self, messages, config=None):
            self.calls += 1
            seen_efforts.append(str((config or {}).get("reasoning_effort")))
            if self.calls == 1:
                body = {
                    "title": "傅里叶叠加直观",
                    "logline": "奇次谐波叠加逼近方波",
                    "new_understanding": "高频正弦波补齐方波棱角",
                    "theme": "dark",
                    "duration": 6,
                    "captions": [
                        {
                            "start": 0.4,
                            "end": 5.4,
                            "zh": "高次谐波叠加逼近方波",
                            "en": "Odd harmonics build a square wave",
                        }
                    ],
                    "visual_plan": {
                        "stage_layout": "居中坐标系",
                        "math_spec": "A.axes + A.plot",
                        "causal_links": "叠加箭头",
                        "beat1": "基频",
                        "beat2": "叠加",
                        "beat3": "逼近方波",
                    },
                }
            elif self.calls == 2:
                # 仅返回 source 字段，验证自动合并 Stage 1 锁定的 title/theme/captions
                body = {"source": VALID_MICRO_SOURCE}
            else:
                body = {"source": REVISED_MICRO_SOURCE}
            return SimpleNamespace(
                content=json.dumps(body, ensure_ascii=False),
                is_error=False,
                finish_reason="stop",
                usage={"prompt_tokens": 400, "completion_tokens": 300},
            )

    class _RejectThenPassVision:
        def __init__(self):
            self.calls = 0
            self.model_name = "deepseek-v4-flash"

        async def async_think(self, messages, config=None):
            self.calls += 1
            body = (
                {"pass": False, "score": 2, "issues": ["第1帧请补齐因果连线"]}
                if self.calls == 1
                else {"pass": True, "score": 5, "issues": []}
            )
            return SimpleNamespace(
                content=json.dumps(body, ensure_ascii=False),
                is_error=False,
                finish_reason="stop",
                usage={"prompt_tokens": 200, "completion_tokens": 60},
            )

    llm = _TwoStageLLM()
    vllm = _RejectThenPassVision()
    with patch("services.content_guard.get_content_guard", return_value=_safe_guard()):
        out = asyncio.run(
            micro.run_micro_generation(
                lesson={
                    "id": "two_stage",
                    "user_id": "u1",
                    "topic": "傅里叶级数",
                    "learner_profile": {},
                },
                workdir=tmp_path / "two_stage_out",
                duration=6,
                llm=llm,
                vision_llm=vllm,
            )
        )
    assert seen_efforts == ["low", "none", "none"]
    assert out["title"] == "傅里叶叠加直观"
    assert out["vision_review"]["score"] == 5
    draft = json.loads(
        (tmp_path / "two_stage_out" / "draft.json").read_text(encoding="utf-8")
    )
    assert draft["story"]["shots"][0]["theme"] == "dark"
