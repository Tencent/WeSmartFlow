"""两阶段多镜精讲快片（quick_film）+ director 底层修复（calculation.cjs / data_model.js / editorial.py）契约单测。"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import config
import database
from services.explainer_video import VideoError
from services.explainer_video.lab.director.render import calculation as render_calc
from services.explainer_video.lab.director.stages import editorial
from services.video_learning import quick_film, service


SHOT_SRC_A = """
const KEY_FRAMES = [[1.5, "初始状态展示"], [5.0, "过程平滑展开"], [8.5, "结果清晰定格"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "镜头演示 A", "QUICK FILM");
  A.subject(ctx, "main", () => {
    const p = A.ease(A.ramp(t, 0.2, 8.0));
    A.segment(ctx, [260, 340], [A.lerp(360, 960, p), 340], { color: "teal", width: 4 });
    A.dot(ctx, A.lerp(360, 960, p), 340, 10, A.C.coral, 1);
  });
  return { t };
}
""".strip()

SHOT_SRC_B = """
const KEY_FRAMES = [[1.5, "对比状态展示"], [5.0, "半径平滑扩张"], [8.5, "收束结论定格"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "镜头演示 B", "QUICK FILM");
  A.subject(ctx, "main", () => {
    const p = A.ease(A.ramp(t, 0.2, 8.0));
    A.ring(ctx, 640, 340, A.lerp(40, 110, p), { color: "blue", width: 3 });
    A.dot(ctx, 640, 340, 8, A.C.sun, 1);
  });
  return { t };
}
""".strip()

SHOT_SRC_REVISED = """
const KEY_FRAMES = [[1.5, "修订初态展示"], [5.0, "修订中段展开"], [8.5, "修订终态定格"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "修订后的镜头", "REVISED");
  A.subject(ctx, "main", () => {
    const p = A.ease(A.ramp(t, 0.2, 8.0));
    A.segment(ctx, [300, 400], [A.lerp(400, 980, p), 260], { color: "sun", width: 5 });
  });
  return { t };
}
""".strip()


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
    monkeypatch.setenv("EXPLAINER_VIDEO_SANDBOX", "off")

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


def test_track2_calculation_helpers_and_timestamp_error():
    """Track 2: calculation.cjs 支持 A.proj3d/A.intersect/A.boundsOf，且 -Infinity 报错携带精确时刻 t。"""
    ok_src = """
    function buildModel(t, d, A) {
      const p1 = A.proj3d([0, 0, 0], { cx: 640, cy: 345, scale: 100, yaw: 0.3, pitch: 0.2, fov: 7.5 });
      const p2 = A.proj3d([1, 1, 0], { cx: 640, cy: 345, scale: 100, yaw: 0.3, pitch: 0.2, fov: 7.5 });
      const hit = A.intersect([0, 0], [10, 10], [0, 10], [10, 0]);
      const box = A.boundsOf([p1, p2, hit]);
      return A.model("geom-ok", { inputs: { p1, p2, hit, box } });
    }
    """
    rows = render_calc.evaluate(ok_src, 10.0, [0.0, 5.0])
    assert len(rows) == 2
    assert rows[0]["values"]["hit"] == [5, 5]

    bad_src = """
    function buildModel(t, d, A) {
      return A.model("div-zero", { inputs: { bad: -1 / t } });
    }
    """
    with pytest.raises(VideoError) as exc_info:
        render_calc.evaluate(bad_src, 10.0, [0.0, 5.0])
    msg = str(exc_info.value)
    assert "-Infinity" in msg
    assert "at t=0s" in msg


def test_track2_editorial_error_key_distinguishes_teaching_model_checks():
    """Track 2: set_teaching_model 失败签名保留具体失败 check ID，修掉几项即重置连败计数。"""
    k1 = editorial._error_key(
        "set_teaching_model",
        "calculation calc_compare: relations failed: check chk_fp at t=0: fp=999 equal 9900=9900; check chk_ppv at t=0: ppv=0.09016 equal 0.0909=0.0909",
    )
    k2 = editorial._error_key(
        "set_teaching_model",
        "calculation calc_compare: relations failed: check chk_ppv at t=0: ppv=0.09016 equal 0.0909=0.0909",
    )
    assert k1 != k2
    assert "chk_fp,chk_ppv" in k1
    assert k2.endswith("|chk_ppv")


def test_track1_quick_film_confirm_script_produce_and_revise_shot(
    isolated_env, monkeypatch
):
    """Track 1 真实端到端：confirm_script → Stage 1(low) → 确认剧本 → 并发 2 镜 Stage 2(none) + FFmpeg 拼接 → 单镜修订复用缓存。"""
    # 校验默认至少 3 镜硬门禁（防 Stage 1 截断退化成 1 镜）
    with pytest.raises(VideoError, match="3–4 个完整镜头"):
        quick_film._normalize_quick_story(
            {
                "title": "单镜截断",
                "shots": [
                    {
                        "id": "s1",
                        "title": "唯一镜",
                        "duration": 14,
                        "captions": [
                            {"start": 0.4, "end": 12, "zh": "测试", "en": "test"}
                        ],
                    }
                ],
            },
            "欧拉公式",
        )
    monkeypatch.setattr(quick_film, "MIN_QUICK_SHOTS", 2)
    seen_efforts: list[str] = []

    class _QuickFakeLLM:
        def __init__(self):
            self.model_name = "deepseek-v4-flash"
            self.plan_calls = 0
            self.shot_calls = 0

        async def async_think(self, messages, config=None):
            eff = str((config or {}).get("reasoning_effort"))
            seen_efforts.append(eff)
            user_txt = str(messages[-1].get("content") or "")
            if "目标规格：精讲快片" in user_txt:
                self.plan_calls += 1
                body = {
                    "title": "傅里叶叠加快片",
                    "logline": "两镜看懂谐波叠加与收敛",
                    "theme": "dark",
                    "shared_visual_grammar": "青色=合成波，金色=目标方波",
                    "learning_goals": [
                        {
                            "id": "g1",
                            "question": "正弦如何逼近方波",
                            "takeaway": "奇次谐波叠加",
                        }
                    ],
                    "shots": [
                        {
                            "id": "s1",
                            "title": "基频建立",
                            "duration": 10,
                            "new_understanding": "基频勾勒周期",
                            "captions": [
                                {
                                    "start": 0.4,
                                    "end": 9.4,
                                    "zh": "先看基频正弦波",
                                    "en": "Start with fundamental",
                                }
                            ],
                            "visual_plan": {
                                "stage_layout": "居中",
                                "math_spec": "正弦",
                                "causal_links": "箭头",
                                "beat1": "画波",
                                "beat2": "延伸",
                                "beat3": "定格",
                            },
                        },
                        {
                            "id": "s2",
                            "title": "高次叠加",
                            "duration": 10,
                            "new_understanding": "边缘变陡",
                            "captions": [
                                {
                                    "start": 0.4,
                                    "end": 9.4,
                                    "zh": "叠加高次谐波边缘立起",
                                    "en": "Higher harmonics sharpen edges",
                                }
                            ],
                            "visual_plan": {
                                "stage_layout": "居中",
                                "math_spec": "叠加",
                                "causal_links": "箭头",
                                "beat1": "叠加",
                                "beat2": "立起",
                                "beat3": "结论",
                            },
                        },
                    ],
                }
            elif "用户修改意见" in user_txt:
                body = {"source": SHOT_SRC_REVISED}
            else:
                self.shot_calls += 1
                body = {
                    "source": SHOT_SRC_A if '"id": "s1"' in user_txt else SHOT_SRC_B
                }
            return SimpleNamespace(
                content=json.dumps(body, ensure_ascii=False),
                is_error=False,
                finish_reason="stop",
                usage={"prompt_tokens": 300, "completion_tokens": 250},
            )

    fake_llm = _QuickFakeLLM()

    async def scenario():
        with (
            patch(
                "services.content_guard.get_content_guard", return_value=_safe_guard()
            ),
            patch("services.credit_quota.assert_available", return_value=None),
            patch("services.credit_quota.budget_credits", return_value=5_000_000),
            patch.object(quick_film, "get_llm", return_value=fake_llm),
            patch.object(
                quick_film,
                "plan_narrative_arc",
                AsyncMock(return_value=None),
            ),
            patch.object(
                quick_film.concept_modeler,
                "build_and_verify_concept_model",
                AsyncMock(return_value=None),
            ),
            patch(
                "services.explainer_video.lab.director.stages.visual.get_vision_llm",
                return_value=None,
            ),
        ):
            # 1. 创建精讲快片（开启先确认剧本）
            created = await service.create_lesson(
                user_id="u1",
                topic="傅里叶级数逼近方波",
                mode="quick",
                confirm_script=True,
            )
            lid = created["id"]
            await asyncio.gather(*list(service._TASKS.values()))

            after_script = service.get_lesson("u1", lid)
            assert after_script["status"] == "awaiting_script", after_script.get(
                "error"
            )
            assert len(after_script["shots"]) == 2
            assert seen_efforts == ["low"]

            # 2. 确认剧本 → 并发制作 2 镜 + FFmpeg 拼接成片
            await service.confirm_script_and_produce("u1", lid)
            await asyncio.gather(*list(service._TASKS.values()))

            ready = service.get_lesson("u1", lid)
            assert ready["status"] in ("ready", "draft_ready"), ready.get("error")
            assert ready["has_video"] is True
            assert ready["has_cover"] is True
            assert ready["has_subtitles"] is True
            assert ready["credits_spent"] > 0
            workdir = service.lesson_dir(lid)
            assert (workdir / "final.mp4").stat().st_size > 4000
            assert "基频正弦波" in (workdir / "final.srt").read_text(encoding="utf-8")
            assert "叠加高次谐波" in (workdir / "final.srt").read_text(encoding="utf-8")
            assert seen_efforts == ["low", "none", "none"]

            # 3. 仅修订 s2，验证 s1 无需重调 LLM
            calls_before = fake_llm.shot_calls
            await service.request_shot_revision(
                "u1", lid, shot_id="s2", note="把线条加粗换金色"
            )
            await asyncio.gather(*list(service._TASKS.values()))
            revised = service.get_lesson("u1", lid)
            assert revised["status"] in ("ready", "draft_ready"), revised.get("error")
            assert fake_llm.shot_calls == calls_before  # 走了修订分支仅重做 s2
            assert seen_efforts == ["low", "none", "none", "none"]
            draft = json.loads((workdir / "draft.json").read_text(encoding="utf-8"))
            assert draft["generator"] == "quick_film"
            assert "修订后的镜头" in draft["sources"]["s2"]
            assert "镜头演示 A" in draft["sources"]["s1"]

    asyncio.run(scenario())


def test_scene3d_depth_sorted_planes_surface_and_intersect3d(tmp_path):
    """验证 A.scene3d 在真实 Chromium 中能确定性渲染相交双玻璃平面 + 光照 3D 曲面 + S.intersect3d 且零越界。"""
    from services.explainer_video.lab.director.render import canvas as render_canvas

    src = """
const KEY_FRAMES = [[1.0, "相交双平面初态"], [2.5, "光照曲面与射线"], [4.0, "环绕视角终态"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "真 3D 深度排序场景验证", "SCENE 3D");
  const yaw = -0.55 + 0.45 * A.ease(A.ramp(t, 0, d));
  A.subject(ctx, "scene3d_demo", () => {
    const S = A.scene3d(ctx, { box: [90, 148, 1190, 528], yaw, pitch: 0.40, fov: 8.5, bounds: 3.0 });
    S.floorGrid({ y: -1.5, range: [-2.4, 2.4], step: 0.8, alpha: 0.20 });
    S.axes({ range: [-2.2, 2.2], labels: ["x", "y", "z"], alpha: 0.45 });
    // 两张正交玻璃平面
    S.plane([[-2, -1.2, 0], [2, -1.2, 0], [2, 1.2, 0], [-2, 1.2, 0]], { color: "blue", fill: 0.24, grid: 6 });
    S.plane([[-2, 0, -1.2], [2, 0, -1.2], [2, 0, 1.2], [-2, 0, 1.2]], { color: "coral", fill: 0.22, grid: 6 });
    // 高斯钟形 3D 光照曲面
    S.surface((u, v) => 1.2 * Math.exp(-0.6 * (u * u + v * v)) - 0.5, {
      u: [-1.8, 1.8], v: [-1.8, 1.8], steps: 12, colorLow: "blue", colorHigh: "sun", fill: 0.78, wire: 0.22
    });
    const hit = S.intersect3d([-1, 0, -1], [1, 0, 1], [-1, 0, 1], [1, 0, -1]);
    S.line([-2.2, 0, 0], [2.2, 0, 0], { color: "teal", width: 3.5, glow: true });
    S.arrow([0, 0, 0], [0, 1.5, 0], { color: "sun", width: 3 });
    if (hit) S.point(hit, { r: 7, color: "sun", glow: true, ring: true });
    S.render();
  });
  return { t };
}
""".strip()

    preview = render_canvas.capture(
        tmp_path / "s3d",
        {
            "id": "s3d-1",
            "duration": 5.0,
            "theme": "dark",
            "captions": [
                {
                    "start": 0.4,
                    "end": 4.6,
                    "zh": "三维玻璃平面与光照曲面深度排序渲染",
                    "en": "Depth-sorted 3D planes and lit surface",
                }
            ],
        },
        src,
        video=False,
    )
    worker = preview.get("worker") or {}
    assert worker.get("deterministic") is True
    assert not worker.get("errors")
    bad = [
        i
        for i in (preview.get("layout_issues") or [])
        if i.get("kind")
        in (
            "graphics_in_heading_band",
            "graphics_in_caption_band",
            "text_out_of_bounds",
        )
    ]
    assert not bad, bad
    assert (Path(preview["directory"]) / "contact.jpg").is_file()


def test_axes_and_bars_reject_xywh_and_xtick_collision(tmp_path):
    """验证 A.axes 拦截 [x, y, w, h] 误传，且 A.bars 拦截与 A.axes 数字刻度的横轴碰撞。"""
    import pytest
    from services.explainer_video import VideoError
    from services.explainer_video.lab.director.render import canvas as render_canvas

    shot = {
        "id": "guard-2d",
        "duration": 3.0,
        "theme": "light",
        "captions": [
            {"start": 0.4, "end": 2.6, "zh": "校验坐标轴参数", "en": "Axes box guard"}
        ],
    }

    kf = 'const KEY_FRAMES = [[0.6, "frame one"], [1.5, "frame two"], [2.4, "frame three"]];\n'
    bad_x = (
        kf + "function draw(ctx, t, d, A) {\n"
        "  A.backdrop(ctx, { grain: false });\n"
        "  A.axes(ctx, [660, 195, 520, 320], { x: [0, 1], y: [0, 5] });\n"
        "  return { t };\n}\n"
    )
    with pytest.raises(VideoError, match="NOT \\[x, y, width, height\\]"):
        render_canvas.capture(tmp_path / "bad_x", shot, bad_x, video=False)

    bad_h = (
        kf + "function draw(ctx, t, d, A) {\n"
        "  A.backdrop(ctx, { grain: false });\n"
        "  A.axes(ctx, [180, 450, 920, 80], { x: [-30, 30], y: [-1, 1] });\n"
        "  return { t };\n}\n"
    )
    with pytest.raises(VideoError, match="NOT \\[x, y, width, height\\]"):
        render_canvas.capture(tmp_path / "bad_h", shot, bad_h, video=False)

    bad_bars = (
        kf + "function draw(ctx, t, d, A) {\n"
        "  A.backdrop(ctx, { grain: false });\n"
        "  const ax = A.axes(ctx, [200, 190, 1080, 490], { x: [0, 3], y: [0, 100] });\n"
        '  A.bars(ctx, ax, [{ label: "2025", value: 80, color: "blue" }, { label: "2030", value: 60, color: "teal" }]);\n'
        "  return { t };\n}\n"
    )
    with pytest.raises(VideoError, match="xTicks: 0"):
        render_canvas.capture(tmp_path / "bad_bars", shot, bad_bars, video=False)

    ok_bars = (
        kf + "function draw(ctx, t, d, A) {\n"
        "  A.backdrop(ctx, { grain: false });\n"
        '  A.heading(ctx, "柱状图无碰撞验证", "2D GUARD");\n'
        "  const p = A.ramp(t, 0.2, 2.2);\n"
        '  A.subject(ctx, "bars_ok", () => {\n'
        "    const ax = A.axes(ctx, [200, 190, 1080, 490], { x: [0, 2], y: [0, 100], xTicks: 0 });\n"
        '    A.bars(ctx, ax, [{ label: "2025", value: 80, color: "blue" }, { label: "2030", value: 60, color: "teal" }], { progress: p });\n'
        "  });\n"
        "  return { t };\n}\n"
    )
    preview = render_canvas.capture(tmp_path / "ok_bars", shot, ok_bars, video=False)
    assert not (preview.get("worker") or {}).get("errors")


def test_long_mode_routes_to_quick_film_with_five_long_shots(tmp_path, monkeypatch):
    """验证 long 档位已接入 access_status、create_lesson 与 5×20–24s 长镜头参数路由。"""
    import config
    import database
    from services.video_learning import access, quick_film, service

    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setattr(database, "DB_PATH", str(tmp_path / "test.db"))
    database.init_db()
    with database.get_db() as conn:
        conn.execute(
            "INSERT INTO users (id, email, name, password_hash, created_at) VALUES ('u1','u1@t.com','U1','h','2026-01-01')"
        )

    status = access.access_status("u1")
    mode_ids = [m["id"] for m in status["modes"]]
    assert mode_ids == ["micro", "quick", "long", "deep"]
    long_spec = next(m for m in status["modes"] if m["id"] == "long")
    assert long_spec["production"]["shots"] == [5, 5]
    assert long_spec["production"]["shot_seconds"] == [20, 24]

    captured_kwargs: dict = {}

    async def _fake_plan(**kwargs):
        captured_kwargs.update(kwargs)
        return {"story": {"title": "测试长片", "shots": []}, "visual_plans": {}}

    async def scenario():
        with (
            patch(
                "services.content_guard.get_content_guard", return_value=_safe_guard()
            ),
            patch("services.credit_quota.assert_available", return_value=None),
            patch("services.credit_quota.budget_credits", return_value=5_000_000),
            patch.object(quick_film, "plan_quick_story", side_effect=_fake_plan),
        ):
            created = await service.create_lesson(
                user_id="u1",
                topic="地球四季与地轴倾角",
                mode="long",
                confirm_script=True,
            )
            lid = created["id"]
            await asyncio.gather(*list(service._TASKS.values()))
            lesson = service.get_lesson("u1", lid)
            assert lesson["mode"] == "long"
            assert lesson["mode_label"] == access.MODE_SPECS["long"]["label"]
            assert lesson["status"] == "awaiting_script", lesson.get("error")
            assert captured_kwargs["target_shots"] == (5, 5)
            assert captured_kwargs["shot_dur_range"] == (20, 24)

    asyncio.run(scenario())


def test_grid_and_tree_render_in_real_chromium(tmp_path):
    """验证 A.grid 与 A.tree 在真实 Chromium 中零报错、零越界、零穿字确定性渲染。"""
    from services.explainer_video.lab.director.render import canvas as render_canvas

    src = """
const KEY_FRAMES = [[1.0, "网格与树初态"], [2.5, "高亮与剪枝路径"], [4.0, "完整展示终态"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "解题原语：网格与概率树", "PROBLEM PRIMITIVES");
  const p = A.ease(A.ramp(t, 0.2, 3.2));
  A.subject(ctx, "grid_and_tree", () => {
    A.grid(ctx, [80, 175, 480, 495], {
      rows: 4, cols: 4, checker: true, gap: 4, progress: p,
      cellFn: (r, c) => {
        if (r === 0 && c === 0) return { crossed: true, color: "coral" };
        if (r === 3 && c === 3) return { crossed: true, color: "coral" };
        if (r === 1 && c === 1) return { color: "sun", highlight: true, label: "A" };
        return {};
      },
    });
    A.tree(ctx, [540, 175, 1190, 495], {
      id: "root", label: "3门选1", color: "blue",
      children: [
        { id: "win", label: "初选车", sub: "换门输", edge: "1/3", color: "coral", dim: t > 2.0 },
        { id: "lose", label: "初选羊", sub: "换门必赢", edge: "2/3", color: "teal", highlight: t > 1.8 },
      ],
    }, { direction: "right", progress: p });
  });
  return { t };
}
""".strip()

    preview = render_canvas.capture(
        tmp_path / "grid_tree",
        {
            "id": "gt-1",
            "duration": 5.0,
            "theme": "dark",
            "captions": [
                {
                    "start": 0.4,
                    "end": 4.6,
                    "zh": "棋盘网格与概率树解题原语渲染验证",
                    "en": "Grid and tree problem primitives",
                }
            ],
        },
        src,
        video=False,
    )
    worker = preview.get("worker") or {}
    assert worker.get("deterministic") is True
    assert not worker.get("errors")
    bad = [
        i
        for i in (preview.get("layout_issues") or [])
        if i.get("kind")
        in (
            "graphics_in_heading_band",
            "graphics_in_caption_band",
            "text_out_of_bounds",
            "text_too_small",
        )
    ]
    assert not bad, bad
    assert (Path(preview["directory"]) / "contact.jpg").is_file()


def test_text_on_card_and_card_overlap_caught_while_lines_and_container_pass(tmp_path):
    """验证封闭 A.card 内叠画 A.math 或嵌套 A.card 会被零耗时捕获，而 A.card({lines}) 与 A.container 零报错通过。"""
    from services.explainer_video.lab.director.render import canvas as render_canvas

    shot = {
        "id": "card-guard",
        "duration": 3.0,
        "theme": "dark",
        "captions": [
            {
                "start": 0.4,
                "end": 2.6,
                "zh": "校验卡片叠字拦截",
                "en": "Card overlay guard",
            }
        ],
    }
    bad_src = (
        'const KEY_FRAMES = [[0.6, "frame one"], [1.5, "frame two"], [2.4, "frame three"]];\n'
        "function draw(ctx, t, d, A) {\n"
        "  A.backdrop(ctx, { grain: false });\n"
        '  A.heading(ctx, "错误叠字示范", "BAD");\n'
        "  const p = A.ramp(t, 0.2, 2.2);\n"
        '  A.subject(ctx, "bad_card", () => {\n'
        '    A.card(ctx, 120, 170, 420, 260, { title: "递推关系", sub: "n人问题", color: "blue", align: "center" });\n'
        '    A.math(ctx, "P_2 = \\\\frac{1}{2}", 330, 300, 24, A.C.teal, "center");\n'
        '    A.card(ctx, 160, 320, 140, 64, { title: "子卡", sub: "1/n", color: "teal", align: "center" });\n'
        "    A.dot(ctx, 800 + 120 * p, 300, 8, A.C.sun, 1);\n"
        "  });\n"
        "  return { t };\n}\n"
    )
    bad_prev = render_canvas.capture(tmp_path / "bad_card", shot, bad_src, video=False)
    kinds = {i.get("kind") for i in (bad_prev.get("layout_issues") or [])}
    assert "text_on_card" in kinds, kinds
    assert "card_overlap" in kinds, kinds

    good_src = (
        'const KEY_FRAMES = [[0.6, "frame one"], [1.5, "frame two"], [2.4, "frame three"]];\n'
        "function draw(ctx, t, d, A) {\n"
        "  A.backdrop(ctx, { grain: false });\n"
        '  A.heading(ctx, "清爽无重叠卡片", "CLEAN");\n'
        "  const p = A.ramp(t, 0.2, 2.2);\n"
        '  A.subject(ctx, "clean_card", () => {\n'
        '    A.card(ctx, 90, 175, 420, 220, { title: "一次操作", lines: ["红 -1", "绿 -1", "蓝 +2"], color: "teal", align: "left" });\n'
        '    A.container(ctx, 580, 175, 580, 260, { label: "递推公式", color: "blue" });\n'
        '    A.math(ctx, "P_2 = \\\\frac{1}{2}", 870, 290, 28, A.C.ink, "center");\n'
        "    A.dot(ctx, 640 + 380 * p, 390, 8, A.C.sun, 1);\n"
        "  });\n"
        "  return { t };\n}\n"
    )
    good_prev = render_canvas.capture(
        tmp_path / "good_card", shot, good_src, video=False
    )
    good_kinds = {i.get("kind") for i in (good_prev.get("layout_issues") or [])}
    assert "text_on_card" not in good_kinds and "card_overlap" not in good_kinds, (
        good_kinds
    )


def test_problem_genre_stage0_python_verify_and_storyboard(tmp_path):
    """验证 genre='problem' 会先跑 Stage 0 解题 + OS 沙箱 Python 验算并把 verified_facts 注入 Stage 1 分镜。"""
    from services.video_learning import quick_film

    seen_systems: list[str] = []
    seen_users: list[str] = []

    class _FakeProblemLLM:
        model_name = "deepseek-v4-flash"

        async def async_think(self, messages, config=None):
            sys_txt = str(messages[0].get("content") or "")
            usr_txt = str(messages[-1].get("content") or "")
            seen_systems.append(sys_txt)
            seen_users.append(usr_txt)
            if "金牌解题教练" in sys_txt:
                body = {
                    "problem_statement": "5个海盗分100金币，至少50%同意通过否则喂鲨鱼。",
                    "problem_type": "game_theory",
                    "intuition_trap": "直觉以为老大要均分给所有人才能保命。",
                    "aha_insight": "从2个海盗开始逆向归纳，只需收买原本拿0枚的人。",
                    "step_by_step": [
                        {"step": 1, "label": "2人情形", "detail": "2号拿100，1号拿0"},
                        {
                            "step": 2,
                            "label": "5人情形",
                            "detail": "5号给1号、3号各1枚，自留98枚",
                        },
                    ],
                    "final_answer": "最年长海盗拿 98 枚，1 号和 3 号各拿 1 枚（98, 0, 1, 0, 1）",
                    "general_takeaway": "多步博弈先看终局，从最后一步倒推。",
                    "verify_python": (
                        "import json\n"
                        "alloc = [98, 0, 1, 0, 1]\n"
                        "assert sum(alloc) == 100 and len(alloc) == 5\n"
                        "print(json.dumps({'five_pirates': alloc, 'votes': 3}))\n"
                    ),
                }
            else:
                body = {
                    "title": "五海盗分金币之谜",
                    "logline": "从终局倒推看懂逆向归纳",
                    "theme": "dark",
                    "shared_visual_grammar": "金色=金币与提案者，珊瑚红=淘汰，青色=赞成票",
                    "learning_goals": [
                        {"id": "g1", "question": "怎么分？", "takeaway": "逆向归纳"}
                    ],
                    "shots": [
                        {
                            "id": "s1",
                            "title": "五海盗规则",
                            "duration": 20,
                            "new_understanding": "立悬念",
                            "captions": [
                                {
                                    "start": 0.4,
                                    "end": 18,
                                    "zh": "五海盗分百金，老大怎么提议？",
                                    "en": "Five pirates split 100 coins.",
                                }
                            ],
                            "visual_plan": {"stage_layout": "居中"},
                        },
                        {
                            "id": "s2",
                            "title": "均分陷阱",
                            "duration": 20,
                            "new_understanding": "直觉会翻车",
                            "captions": [
                                {
                                    "start": 0.4,
                                    "end": 18,
                                    "zh": "平均分给每人20枚，大家会同意吗？",
                                    "en": "Does an equal split pass?",
                                }
                            ],
                            "visual_plan": {"stage_layout": "居中"},
                        },
                        {
                            "id": "s3",
                            "title": "从两人倒推",
                            "duration": 20,
                            "new_understanding": "逆向归纳",
                            "captions": [
                                {
                                    "start": 0.4,
                                    "end": 18,
                                    "zh": "从最后两人开始倒推每步筹码",
                                    "en": "Work backward from two pirates.",
                                }
                            ],
                            "visual_plan": {"stage_layout": "居中"},
                        },
                        {
                            "id": "s4",
                            "title": "五人精确票型",
                            "duration": 20,
                            "new_understanding": "收买0金者",
                            "captions": [
                                {
                                    "start": 0.4,
                                    "end": 18,
                                    "zh": "只需给1号和3号各1枚即可过半",
                                    "en": "Bribe pirates 1 and 3 with 1 coin each.",
                                }
                            ],
                            "visual_plan": {"stage_layout": "居中"},
                        },
                        {
                            "id": "s5",
                            "title": "98枚与通解",
                            "duration": 20,
                            "new_understanding": "逆向归纳通解",
                            "captions": [
                                {
                                    "start": 0.4,
                                    "end": 18,
                                    "zh": "终局倒推，老大稳拿98枚金币",
                                    "en": "Backward induction yields 98 coins.",
                                }
                            ],
                            "visual_plan": {"stage_layout": "居中"},
                        },
                    ],
                }
            return SimpleNamespace(
                content=json.dumps(body, ensure_ascii=False),
                is_error=False,
                finish_reason="stop",
                usage={"prompt_tokens": 200, "completion_tokens": 200},
            )

    async def scenario():
        with patch(
            "services.content_guard.get_content_guard", return_value=_safe_guard()
        ):
            plan_doc = await quick_film.plan_quick_story(
                lesson={
                    "id": "p1",
                    "user_id": "u1",
                    "topic": "疯狂海盗分100金币",
                    "mode": "long",
                    "genre": "problem",
                },
                workdir=tmp_path / "pirates",
                llm=_FakeProblemLLM(),
                target_shots=(5, 5),
                shot_dur_range=(20, 24),
                genre="problem",
            )
        assert plan_doc["genre"] == "problem"
        sol = plan_doc["problem_solution"]
        assert sol["python_verified"] is True
        assert '"five_pirates": [98, 0, 1, 0, 1]' in sol["verified_facts"]
        assert len(plan_doc["story"]["shots"]) == 5
        assert any("悬念破局式题目讲解" in s for s in seen_systems)
        assert any("five_pirates" in u and "[98, 0, 1, 0, 1]" in u for u in seen_users)

    asyncio.run(scenario())


def test_tree_auto_expands_and_timeline_hides_missing_at(tmp_path):
    """回归：A.tree 长节点文案自动扩框不溢出，A.timeline 省略 at 时不渲染原始 0/1/2 索引。"""
    from services.explainer_video.lab.director.render import canvas as render_canvas

    src = """
const KEY_FRAMES = [[1.0, "决策树完整展开"], [2.2, "时间轴清晰展示"], [3.6, "全览稳定收尾"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "微瑕修复回归验证", "TREE & TIMELINE");
  A.subject(ctx, "tree_box", () => {
    A.tree(ctx, [80, 150, 1200, 350], {
      label: "开A开B→关B留A→观察",
      children: [
        { label: "亮热", sub: "→ A", highlight: true, color: "sun" },
        { label: "灭热", sub: "→ B", color: "teal" },
        { label: "灭冷", sub: "→ C 或 D", color: "coral" },
      ],
    }, { direction: "right", progress: 1 });
  });
  A.subject(ctx, "tl_box", () => {
    A.timeline(ctx, 180, 1100, 465, [
      { label: "第1-5场", sub: "五组各5匹", color: "blue" },
      { label: "第6场", sub: "冠军赛", color: "teal" },
      { label: "第7场", sub: "五候选决战", color: "sun" },
    ], { progress: 1 });
  });
  return { t };
}
""".strip()

    preview = render_canvas.capture(
        tmp_path / "tree_tl",
        {
            "id": "fix-1",
            "duration": 4.0,
            "theme": "dark",
            "captions": [
                {
                    "start": 0.3,
                    "end": 3.7,
                    "zh": "验证树节点自动扩框与无索引时间轴",
                    "en": "Verify auto-width tree and clean timeline",
                }
            ],
        },
        src,
        video=False,
    )
    worker = preview.get("worker") or {}
    assert not worker.get("errors")
    bad = [
        i
        for i in (preview.get("layout_issues") or [])
        if i.get("kind")
        in ("text_over_graphics", "text_too_small", "text_out_of_bounds")
    ]
    assert not bad, bad
    # 验证时间轴未把 0/1/2 当作文字绘制出来
    drawn_texts = {
        str(lbl.get("text") or "")
        for st in (worker.get("states") or [])
        for lbl in (st.get("labels") or [])
    }
    assert "开A开B→关B留A→观察" in drawn_texts
    assert "第1-5场" in drawn_texts
    assert not ({"0", "1", "2"} & drawn_texts), drawn_texts


def test_service_checkpoint_revise_genre_and_spoiler_guard(isolated_env):
    """回归：quick-plan.json 识别为可续跑检查点；解题结论制作中防剧透、完成后可见；单镜修改透传 genre。"""
    from repositories import SessionRepository
    from models.session import SessionCreate
    from services.video_learning import repo

    sess = SessionRepository().create("u1", SessionCreate(topic="25匹马"))
    lid = "a1b2c3d4e5f60718293a4b5c6d7e8f90"
    workdir = service.lesson_dir(lid)
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / "quick-plan.json").write_text(
        json.dumps({"story": {"title": "赛马", "shots": []}}), encoding="utf-8"
    )
    (workdir / "problem-solution.json").write_text(
        json.dumps(
            {
                "final_answer": "最少7场",
                "python_verified": True,
                "intuition_trap": "6场不够",
            }
        ),
        encoding="utf-8",
    )
    repo.create(
        lesson_id=lid,
        user_id="u1",
        session_id=sess.id,
        topic="25匹马",
        mode="long",
        style="auto",
        confirm_script=False,
        learner_profile={"genre": "problem"},
    )
    repo.update(lid, status="producing")
    during = service.get_lesson("u1", lid)
    assert during["has_checkpoint"] is True
    assert during["genre"] == "problem"
    assert during["problem_solution"] is None  # 制作中绝不剧透

    repo.update(lid, status="ready")
    after = service.get_lesson("u1", lid)
    assert after["problem_solution"]["final_answer"] == "最少7场"
    assert after["problem_solution"]["python_verified"] is True

    # 验证 revise_quick 正确透传 genre="problem"
    captured = {}

    async def fake_run_quick_film(**kwargs):
        captured.update(kwargs)
        (workdir / "final.mp4").write_bytes(b"FAKE")
        return {"title": "赛马", "duration": 110.0, "shots": 5, "credits_spent": 100}

    (workdir / "quick-task.json").write_text(
        json.dumps({"revision_shot_id": "s2", "revision_note": "把红叉放大"}),
        encoding="utf-8",
    )
    with patch.object(
        service.quick_film, "run_quick_film", side_effect=fake_run_quick_film
    ):
        asyncio.run(
            service._execute_action(
                repo.get(lid), action="revise_quick", report=lambda *a: None
            )
        )
    assert captured.get("genre") == "problem"
    assert captured.get("revision_shot_id") == "s2"


def test_daily_course_agent_videos_routes_quick_long_engine(tmp_path):
    """回归：每日课程 materials.json 指定 engine=quick_long 时走 5 镜长镜头引擎并写通 quality.json。"""
    from services.daily_courses import agent_videos, videos
    from services.video_learning import quick_film

    vid = "b" * 32
    workdir = tmp_path / vid
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / "materials.json").write_text(
        json.dumps(
            {
                "title": "美联储为何降息",
                "knowledge_point": "泰勒规则与利率传导",
                "outline": [{"title": "就业与通胀双目标", "goal": "理解政策权衡"}],
                "engine": "quick_long",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    seen = {}

    async def fake_quick_film(**kwargs):
        seen.update(kwargs)
        (workdir / "final.mp4").write_bytes(b"MP4")
        (workdir / "cover.jpg").write_bytes(b"JPG")
        (workdir / "final.srt").write_text("1\n", encoding="utf-8")
        return {
            "title": "美联储为何降息",
            "duration": 110.0,
            "shots": 5,
            "credits_spent": 210000,
        }

    with patch.object(quick_film, "run_quick_film", side_effect=fake_quick_film):
        res = asyncio.run(
            agent_videos.produce(tmp_path, vid, "美联储为何降息", lambda *a: None)
        )

    assert res["engine"] == "quick_long"
    assert res["duration"] == 110.0
    assert seen["target_shots"] == (5, 5)
    assert seen["shot_dur_range"] == (20, 24)
    q = json.loads((workdir / "quality.json").read_text(encoding="utf-8"))
    assert q["status"] == "passed"
    assert q["engine"] == "quick_long"
    assert all(q["gates"].get(g) == "passed" for g in agent_videos.GATES)
    assert videos.video_engine() == "quick_long"


def test_concept_modeler_gates_qualitative_and_verifies_math_physics(tmp_path):
    """验证通用 Stage 0.5 概念模型预验算：定性主题 0 开销跳过，数理/物理主题沙箱 assert 并注入共享模型。"""
    from services.video_learning import concept_modeler

    # 1) 纯定性/人文/流程/职场类 -> 0 开销跳过
    assert (
        concept_modeler.needs_quantitative_model("日常物品接触防护与科学洗手指南")
        is False
    )
    assert (
        concept_modeler.needs_quantitative_model(
            "复式记账法为何支撑了现代商业 500 年：有借必有贷的平衡机制"
        )
        is False
    )
    assert concept_modeler.needs_quantitative_model("职场向上沟通与汇报技巧") is False
    assert concept_modeler.needs_quantitative_model("唐诗宋词的意境审美对比") is False
    # 2) 明确数理/物理/几何/跨学科定量 -> 必触发
    assert (
        concept_modeler.needs_quantitative_model("笛沙格定理：透视三角形的三线共点")
        is True
    )
    assert (
        concept_modeler.needs_quantitative_model("开普勒第二定律与行星轨道面积速率")
        is True
    )
    assert (
        concept_modeler.needs_quantitative_model(
            "最速降线问题：重力作用下小球从高处滚到低处，最快路径为何不是直线而是先陡后缓的摆线？"
        )
        is True
    )
    assert (
        concept_modeler.needs_quantitative_model(
            "双曲抛物面（马鞍面）与鞍点：为什么沿一个方向看是极小值，换一个垂直方向看却是极大值？"
        )
        is True
    )
    assert (
        concept_modeler.needs_quantitative_model("心理学中的贝叶斯推断与认知更新")
        is True
    )
    # 3) 大白话自然现象/生活几何（不含专业术语）-> 默认放行至 Stage 0.5 语义裁决（绝不因词表遗漏而跳过）
    assert concept_modeler.needs_quantitative_model("为什么肥皂泡总是球形的？") is True
    assert (
        concept_modeler.needs_quantitative_model("为什么井盖大多做成圆形而不是正方形？")
        is True
    )
    assert (
        concept_modeler.needs_quantitative_model("为什么蜂巢是正六边形而不是三角形？")
        is True
    )
    assert (
        concept_modeler.needs_quantitative_model("为什么彩虹总是弯弯的圆弧？") is True
    )

    class _FakeModelerLLM:
        def __init__(self):
            self.calls = 0

        async def async_think(self, messages, config=None):
            self.calls += 1
            body = {
                "needs_model": True,
                "model_type": "physics_sim",
                "camera": {"up": "z", "yaw": 0.68, "pitch": 0.34},
                "visual_summary": "椭圆轨道焦点在右偏，近地点速度大于远地点，相等时间扫过相等面积。",
                "invariants": ["r_peri * v_peri == r_apo * v_apo (角动量守恒)"],
                "verify_python": (
                    "import json, math\n"
                    "a, e = 2.0, 0.5\n"
                    "c = a * e\n"
                    "r_peri, r_apo = a - c, a + c\n"
                    "v_peri, v_apo = 3.0, 1.0\n"
                    "assert abs(r_peri * v_peri - r_apo * v_apo) < 1e-9\n"
                    "print(json.dumps({'a': a, 'e': e, 'focus': [c, 0, 0], 'r_peri': r_peri, 'r_apo': r_apo}))\n"
                ),
            }
            return SimpleNamespace(
                content=json.dumps(body, ensure_ascii=False),
                is_error=False,
                finish_reason="stop",
                usage={"prompt_tokens": 100, "completion_tokens": 120},
            )

    llm = _FakeModelerLLM()
    skipped = asyncio.run(
        concept_modeler.build_and_verify_concept_model(
            topic="退休规划入门：读懂养老金与办理流程",
            llm=llm,
            workdir=tmp_path / "qual",
        )
    )
    assert skipped is None
    assert llm.calls == 0

    mod = asyncio.run(
        concept_modeler.build_and_verify_concept_model(
            topic="开普勒第二定律：行星轨道与面积守恒",
            llm=llm,
            workdir=tmp_path / "kepler",
        )
    )
    assert mod is not None
    assert mod["python_verified"] is True
    assert mod["model_type"] == "physics_sim"
    assert mod["camera"] == {"up": "z", "yaw": 0.68, "pitch": 0.34}
    assert '"r_peri": 1.0' in mod["verified_model"]
    assert llm.calls == 1


def test_scene3d_z_up_renders_vertical_z_axis_and_xy_floor(tmp_path):
    """验证 A.scene3d 传入 up: 'z' 后 +Z 严格竖直朝上，且双圆锥/地面网格/坐标轴无报错确定性渲染。"""
    from services.explainer_video.lab.director.render import canvas as render_canvas

    src = """
const KEY_FRAMES = [[0.6, "z-up cone"], [1.8, "slice plane"], [3.2, "hyperbola"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "Z-up 双圆锥测试", "Z-UP 3D");
  const p = A.ramp(t, 0.2, 3.0);
  A.subject(ctx, "cone3d", () => {
    const S = A.scene3d(ctx, { box: [100, 150, 1180, 525], up: "z", yaw: 0.68, pitch: 0.32 });
    S.fit([[-2, -2, -2], [2, 2, 2]]);
    const topP = S.project([0, 0, 2]);
    const botP = S.project([0, 0, -2]);
    if (!(topP[1] < botP[1] - 80)) {
      throw new Error("z-up broken: topY=" + topP[1] + " botY=" + botP[1]);
    }
    S.floorGrid({ z: -2.0, range: [-2.2, 2.2], step: 0.7 });
    S.axes({ range: [-2.1, 2.1], labels: ["x", "y", "z"] });
    S.surface((u, v) => [Math.abs(v) * Math.cos(u), Math.abs(v) * Math.sin(u), v], {
      u: [0, Math.PI * 2], v: [-1.8, 1.8], uSteps: 14, vSteps: 10,
      colorLow: "blue", colorHigh: "teal", fill: 0.42, wire: 0.22,
    });
    S.plane([[0.8, -1.8, -1.8], [0.8, 1.8, -1.8], [0.8, 1.8, 1.8], [0.8, -1.8, 1.8]], {
      color: "coral", fill: 0.22, grid: 5, progress: p,
    });
    S.point([0, 0, 0], { r: 6, color: "sun", label: "O" });
    S.render();
  });
  return { t };
}
""".strip()

    preview = render_canvas.capture(
        tmp_path / "zup_cone",
        {
            "id": "zup-1",
            "duration": 4.0,
            "theme": "dark",
            "captions": [
                {
                    "start": 0.3,
                    "end": 3.7,
                    "zh": "右手 Z-up 双圆锥竖直站立测试",
                    "en": "Right-handed Z-up vertical double cone",
                }
            ],
        },
        src,
        video=False,
    )
    worker = preview.get("worker") or {}
    assert worker.get("deterministic") is True
    assert not worker.get("errors"), worker.get("errors")
    assert (Path(preview["directory"]) / "contact.jpg").is_file()


def test_axes_left_gutter_palette_tokens_and_math_thin_space(tmp_path):
    """验证 30 镜压测暴露的 3 项引擎根因已彻底修复：
    1) A.axes 在 x0=100 偏左时自动留出纵轴刻度左槽，零 text_over_graphics 自碰撞；
    2) A.text/A.math 传 'sun'/'blue'/'gold' 自动映射到亮色主题色板（不退化成黑字或 #0000ff）；
    3) A.math 对单反斜杠吃掉后形成的 '+, n_1' 自动归一化为细空格，绝不出现字面逗号。
    """
    from services.explainer_video.lab.director.render import canvas as render_canvas

    src = r"""
const KEY_FRAMES = [[0.6, "axes and palette"], [1.8, "math thin space"], [3.0, "clean"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "引擎三项根因回归测试", "3BLUE1BROWN · ENGINE GUARD");
  const p = A.ramp(t, 0.2, 2.4);
  A.subject(ctx, "fermat_guard", () => {
    const ax = A.axes(ctx, [100, 170, 680, 515], { x: [-0.6, 0.9], y: [4.80, 4.95] });
    A.plot(ctx, ax, x => 4.847 + 0.35 * (x - 0.16) * (x - 0.16), { color: "blue", width: 3, progress: p });
    A.container(ctx, 740, 180, 450, 290, { label: "数值验证", color: "teal" });
    A.text(ctx, "= 4.8912", 780, 255, 22, "blue", "left");
    A.math(ctx, "= 4.8469", 780, 315, 22, "sun", "left");
    A.math(ctx, "+, n_1 \\sin\\theta_1", 780, 375, 24, "gold", "left");
    A.dot(ctx, ax.X(0.16), ax.Y(4.847), 7, "sun", p);
  });
  return { t };
}
""".strip()

    preview = render_canvas.capture(
        tmp_path / "engine_guard",
        {
            "id": "eg-1",
            "duration": 3.6,
            "theme": "dark",
            "captions": [
                {
                    "start": 0.3,
                    "end": 3.3,
                    "zh": "校验纵轴刻度左槽、色板解析与公式细空格",
                    "en": "Axes gutter, palette token, math space",
                }
            ],
        },
        src,
        video=False,
    )
    worker = preview.get("worker") or {}
    assert worker.get("deterministic") is True
    assert not worker.get("errors"), worker.get("errors")
    issues = preview.get("layout_issues") or []
    assert not [i for i in issues if i.get("kind") == "text_over_graphics"], issues
    # 验证调色板字符串正确解析（绝不能是 CSS 暗蓝 #0000ff 或纯黑 #000000），且公式无字面 "+,"
    all_labels = [
        lbl for st in (worker.get("states") or []) for lbl in (st.get("labels") or [])
    ]
    math_vals = [lbl for lbl in all_labels if "4.8469" in str(lbl.get("text"))]
    assert (
        math_vals
        and str(math_vals[0].get("color")).startswith("#")
        and str(math_vals[0].get("color")).lower() != "#000000"
    ), math_vals
    blue_vals = [lbl for lbl in all_labels if "4.8912" in str(lbl.get("text"))]
    assert blue_vals and str(blue_vals[0].get("color")).lower() != "#0000ff", blue_vals
    sin_vals = [lbl for lbl in all_labels if "sin" in str(lbl.get("text"))]
    assert sin_vals and "+," not in str(sin_vals[0].get("text")), sin_vals
    eyebrow_vals = [lbl for lbl in all_labels if lbl.get("role") == "eyebrow"]
    assert (
        eyebrow_vals
        and "WESMARTFLOW" in str(eyebrow_vals[0].get("text"))
        and "3BLUE1BROWN" not in str(eyebrow_vals[0].get("text")).upper()
    ), eyebrow_vals


def test_accept_draft_works_for_quick_film_with_or_without_quality_json(tmp_path):
    """验证 quick/long 模式草稿确认成片不再误报『草稿缺少导出质量记录』（兼容新旧草稿）。"""
    from services.video_learning import service

    workdir = tmp_path / "lesson_quick_1"
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / "final.mp4").write_bytes(b"MP4")
    (workdir / "draft.json").write_text(
        json.dumps(
            {
                "generator": "quick_film",
                "title": "角动量：旋转中那支不变的箭头",
                "shots": [{"id": "s1", "title": "t", "duration": 22.0}],
                "shot_issues": {"s1": []},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    fake_lesson = {
        "id": "lesson_quick_1",
        "user_id": "u1",
        "topic": "角动量",
        "mode": "long",
        "status": "draft_ready",
        "result": {"review_draft": True},
    }
    updates = {}

    def fake_update(lid, **kw):
        updates.update(kw)
        fake_lesson.update(kw)

    with (
        patch.object(service, "_own", return_value=fake_lesson),
        patch.object(service, "lesson_dir", return_value=workdir),
        patch.object(service, "_load_story", return_value={"title": "角动量"}),
        patch.object(
            service.postprocess, "register_video_document", return_value="doc-1"
        ),
        patch.object(service.postprocess, "extract_and_link_nodes"),
        patch.object(service.repo, "update", side_effect=fake_update),
        patch.object(service.repo, "get", return_value=fake_lesson),
        patch.object(service, "_credits_spent", return_value=100),
        patch.object(service, "present", side_effect=lambda x: x),
    ):
        res = asyncio.run(service.accept_draft("u1", "lesson_quick_1"))
    assert res["status"] == "ready"
    assert updates["status"] == "ready"


def test_axes_equal_aspect_and_scene3d_revolve_lift(tmp_path):
    """验证 A.axes({ equal: true }) 严格 1:1 等比例保角，以及 A.scene3d S.revolve 实现 2D->3D 旋转升维。"""
    from services.explainer_video.lab.director.render import canvas as render_canvas

    src = """
const KEY_FRAMES = [[0.6, "2d equal axes"], [1.8, "revolve sweeping"], [3.0, "3d paraboloid"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "等比例坐标轴与2D转3D升维测试", "WESMARTFLOW · 2D TO 3D");
  const p = A.ramp(t, 0.2, 2.6);
  A.subject(ctx, "lift_demo", () => {
    const ax = A.axes(ctx, [80, 165, 580, 505], { x: [-2.4, 2.4], y: [-1.4, 1.8], equal: true });
    const sx = Math.abs(ax.X(1) - ax.X(0));
    const sy = Math.abs(ax.Y(1) - ax.Y(0));
    if (Math.abs(sx - sy) > 0.5) {
      throw new Error("equal aspect failed: sx=" + sx + " sy=" + sy);
    }
    A.plot(ctx, ax, x => 0.4 * x * x - 1.0, { color: "sun", width: 3, progress: 1 });
    const S = A.scene3d(ctx, { box: [630, 155, 1200, 520], up: "z", yaw: 0.68, pitch: A.lerp(1.35, 0.34, A.ease(p)) });
    const prof = [];
    for (let i = 0; i <= 18; i++) {
      const r = 1.6 * i / 18;
      prof.push([r, 0.55 * r * r - 0.8]);
    }
    S.fit([[-1.7, -1.7, -0.9], [1.7, 1.7, 1.2]]);
    S.revolve(prof, { axis: "z", progress: Math.max(0.08, p), steps: 20, colorLow: "blue", colorHigh: "teal", fill: 0.45, wire: 0.25 });
    S.point([0, 0, -0.8 + 1 / (4 * 0.55)], { r: 6, color: "sun", label: "F" });
    S.render();
  });
  return { t };
}
""".strip()

    preview = render_canvas.capture(
        tmp_path / "equal_revolve",
        {
            "id": "eq-rev-1",
            "duration": 3.6,
            "theme": "dark",
            "captions": [
                {
                    "start": 0.3,
                    "end": 3.3,
                    "zh": "校验等比例 2D 坐标与 2D 到 3D 旋转升维",
                    "en": "Equal 2D axes and 2D-to-3D revolve lift",
                }
            ],
        },
        src,
        video=False,
    )
    worker = preview.get("worker") or {}
    assert worker.get("deterministic") is True
    assert not worker.get("errors"), worker.get("errors")
    assert (Path(preview["directory"]) / "contact.jpg").is_file()


def test_axes_xrange_alias_and_fractional_ticks_no_collision(tmp_path):
    """验证 A.axes 兼容 xRange/yRange 别名、小数步长刻度且左下角零碰撞。"""
    from services.explainer_video.lab.director.render import canvas as render_canvas

    src = """
const KEY_FRAMES = [[0.6, "alias check"], [1.8, "curve drawn"], [2.6, "done"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "坐标轴别名与小数刻度测试", "WESMARTFLOW · AXES");
  A.subject(ctx, "axes_alias", () => {
    const ax = A.axes(ctx, [140, 180, 740, 505], {
      xRange: [-0.05, 1.1],
      yRange: [-0.1, 0.55],
      equal: true,
      xTicks: 0.2,
      yTicks: 0.1,
    });
    if (ax.x[0] !== -0.05 || ax.x[1] !== 1.1 || ax.y[0] !== -0.1 || ax.y[1] !== 0.55) {
      throw new Error("xRange/yRange alias failed: " + JSON.stringify({ x: ax.x, y: ax.y }));
    }
    if (ax._xTicksCount < 4) {
      throw new Error("fractional xTicks failed: count=" + ax._xTicksCount);
    }
    A.plot(ctx, ax, x => Math.max(0, x - x * x), { color: "coral", width: 3, progress: A.ramp(t, 0.2, 2.0) });
  });
  return { t };
}
""".strip()

    preview = render_canvas.capture(
        tmp_path / "axes_alias",
        {
            "id": "axes-alias-1",
            "duration": 3.0,
            "theme": "dark",
            "captions": [
                {
                    "start": 0.3,
                    "end": 2.7,
                    "zh": "验证 xRange 别名与小数刻度步长",
                    "en": "Verify xRange alias and fractional tick steps",
                }
            ],
        },
        src,
        video=False,
    )
    worker = preview.get("worker") or {}
    assert worker.get("deterministic") is True
    assert not worker.get("errors"), worker.get("errors")
    collisions = [
        i
        for i in (preview.get("layout_issues") or [])
        if "collision" in str(i.get("kind") or "")
    ]
    assert not collisions, collisions


def test_universal_label_pill_heatmap_and_surface_singularity_guard(tmp_path):
    """验证 3 项通用引擎升级：
    1) A.label 在密集曲线旁自动启用防压线半透明胶囊，零 text_over_graphics / text_masks_graphics；
    2) A.heatmap 平滑渲染 2D 连续标量场（波动干涉/势场等）无错；
    3) S.surface 对 1/r 奇点自动软截断（含 zClamp），无 NaN/越界。
    """
    from services.explainer_video.lab.director.render import canvas as render_canvas

    src = """
const KEY_FRAMES = [[0.6, "heatmap and label"], [1.8, "3d surface clamped"], [2.6, "done"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "通用标量场与奇点软截断测试", "WESMARTFLOW · ENGINE");
  const p = A.ramp(t, 0.2, 2.2);
  A.subject(ctx, "universal_demo", () => {
    const ax = A.axes(ctx, [90, 175, 590, 505], { x: [-2.5, 2.5], y: [-1.8, 1.8], equal: true, xTicks: 0, yTicks: 0 });
    const hm = A.heatmap(ctx, ax, (x, y) => {
      const r1 = Math.hypot(x + 1.0, y), r2 = Math.hypot(x - 1.0, y);
      return Math.cos(4.2 * (r1 - r2));
    }, { palette: "wave", alpha: 0.72, progress: Math.max(0.15, p) });
    if (!hm || !Array.isArray(hm.zRange)) throw new Error("heatmap failed");
    A.plot(ctx, ax, x => 0.6 * Math.sin(2.5 * x), { color: "sun", width: 2.6, progress: 1 });
    A.label(ctx, "P", ax.X(0.4), ax.Y(0.6 * Math.sin(1.0)), { color: "sun", side: "above", pill: true });

    const S = A.scene3d(ctx, { box: [640, 160, 1200, 515], up: "z", yaw: 0.68, pitch: 0.36 });
    S.fit([[-2, -2, -2], [2, 2, 2]]);
    S.surface((u, v) => {
      const r1 = Math.hypot(u + 0.8, v), r2 = Math.hypot(u - 0.8, v);
      return 1 / Math.max(0.01, r1) - 1 / Math.max(0.01, r2);
    }, { u: [-2, 2], v: [-2, 2], steps: 16, colorLow: "blue", colorHigh: "coral", fill: 0.82, wire: 0.2, zClamp: [-2.0, 2.0] });
    S.render();
  });
  return { t };
}
""".strip()

    preview = render_canvas.capture(
        tmp_path / "universal_engine",
        {
            "id": "univ-eng-1",
            "duration": 3.0,
            "theme": "dark",
            "captions": [
                {
                    "start": 0.3,
                    "end": 2.7,
                    "zh": "校验连续热图、防压线标注与奇点曲面保护",
                    "en": "Verify heatmap, pill label, and singularity guard",
                }
            ],
        },
        src,
        video=False,
    )
    worker = preview.get("worker") or {}
    assert worker.get("deterministic") is True
    assert not worker.get("errors"), worker.get("errors")
    bad = [
        i
        for i in (preview.get("layout_issues") or [])
        if i.get("kind")
        in ("text_over_graphics", "text_masks_graphics", "text_collision")
    ]
    assert not bad, bad
    assert (Path(preview["directory"]) / "contact.jpg").is_file()


def test_heading_band_buried_text_detection_and_stagefit_no_cut(tmp_path):
    """验证标题栏遮挡根因修复：
    1) cut_by_heading 能拦截完全埋进标题带（b[1] < 132 且 b[3] <= 124）的非标题文字；
    2) computeStageFit 对超顶画面缩放至安全区（fittedBounds[1] >= 140），不再因 0.72 地板把内容切在标题栏；
    3) ellipseBounds 精确测量扁椭圆（不再把 rx=390, ry=190 误算成 y=-60..720）。
    """
    from services.explainer_video.lab.director.checks.layout import cut_by_heading
    from services.explainer_video.lab.director.checks import readability
    from services.explainer_video.lab.director.render import canvas as render_canvas

    assert "graphics_in_heading_band" in readability.BLOCKING
    title = [
        {
            "text": "WESMARTFLOW",
            "role": "eyebrow",
            "isHeading": True,
            "bounds": [64, 52, 220, 66],
            "size": 14,
        },
        {
            "text": "复利标题",
            "isHeading": True,
            "bounds": [64, 88, 320, 120],
            "size": 34,
        },
    ]
    buried = {"text": "30年", "bounds": [1100, 96, 1140, 114], "size": 18}
    assert [i["text"] for i in cut_by_heading(title + [buried], seconds=1.0)] == [
        "30年"
    ]

    # 水平大椭圆在 [250, 140, 1030, 520] 内：不应被误算为 y=-60..720 而触发 stage_fit 缩放
    ellipse_src = """
const KEY_FRAMES = [[0.4, "start"], [1.0, "midway"], [1.6, "ellipse"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "椭圆边界精确测量", "WESMARTFLOW · FIT");
  A.subject(ctx, "loop", () => {
    ctx.save();
    ctx.beginPath();
    ctx.ellipse(640, 340, 390, 180, 0, 0, Math.PI * 2 * A.ramp(t, 0.1, 1.4));
    ctx.strokeStyle = A.C.sun;
    ctx.lineWidth = 3;
    ctx.stroke();
    ctx.restore();
  });
  return { t };
}
""".strip()
    ev = render_canvas.capture(
        tmp_path / "ellipse_fit",
        {
            "id": "el-1",
            "duration": 2.0,
            "theme": "dark",
            "captions": [
                {
                    "start": 0.2,
                    "end": 1.8,
                    "zh": "校验椭圆安全边界",
                    "en": "Verify ellipse bounds",
                }
            ],
        },
        ellipse_src,
        video=True,
    )
    sf = (ev.get("worker") or {}).get("stage_fit") or {}
    assert not sf.get("applied"), sf

    # 超顶曲线+文字（类似每日课程 839a16aa4c s4）：video=True 下 stage_fit 必须完整压回 y >= 140
    tall_src = """
const KEY_FRAMES = [[0.4, "start"], [1.0, "grow"], [1.6, "peak"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "超顶画面自动完整缩回安全区", "WESMARTFLOW · FIT");
  A.subject(ctx, "tall", () => {
    const ax = A.axes(ctx, [130, 190, 1150, 520], { x: [0, 30], y: [0, 180] });
    A.plot(ctx, ax, x => 10 * Math.pow(1.12, x), { color: "teal", width: 3, progress: A.ramp(t, 0.1, 1.2) });
    const yTop = ax.Y(10 * Math.pow(1.12, 30));
    A.segment(ctx, [ax.X(30), ax.Y(0)], [ax.X(30), yTop], { color: "sun", width: 2 });
    A.text(ctx, "30年", ax.X(30), yTop - 18, 18, "sun", "center");
  });
  return { t };
}
""".strip()
    tv = render_canvas.capture(
        tmp_path / "tall_fit",
        {
            "id": "tall-1",
            "duration": 2.0,
            "theme": "dark",
            "captions": [
                {
                    "start": 0.2,
                    "end": 1.8,
                    "zh": "校验超顶不切标题栏",
                    "en": "Verify top fit",
                }
            ],
        },
        tall_src,
        video=True,
    )
    tsf = (tv.get("worker") or {}).get("stage_fit") or {}
    assert tsf.get("applied") is True, tsf
    assert tsf["fittedBounds"][1] >= 138, tsf

    # 3D 前景物体超出 S.box（类似小行星采样 s4/s5）：S.render() 自动等比微缩拉回安全内框
    s3d_overflow_src = """
const KEY_FRAMES = [[0.4, "start"], [1.0, "midway"], [1.6, "overflow rescued"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "三维视口前景自动防裁切", "WESMARTFLOW · 3D");
  A.subject(ctx, "s3d_rescue", () => {
    const S = A.scene3d(ctx, { box: [70, 148, 760, 528], yaw: 0.3, pitch: 0.3, fov: 8.5, bounds: 3.0 });
    S.fit([[-1, -1, -1], [1, 1, 1]]);
    S.point([2.4, 2.2, 1.5], { r: 8, color: "sun", label: "probe" });
    S.line([0, 0, 0], [2.4, 2.2, 1.5], { color: "teal", width: 2.5, progress: A.ramp(t, 0.1, 1.4) });
    const rr = S.render();
    if (!rr || !rr.autoRescued) throw new Error("expected S.render autoRescued=true");
  });
  return { t };
}
""".strip()
    rv = render_canvas.capture(
        tmp_path / "s3d_rescue",
        {
            "id": "s3d-r1",
            "duration": 2.0,
            "theme": "dark",
            "captions": [
                {
                    "start": 0.2,
                    "end": 1.8,
                    "zh": "校验三维视口防裁切",
                    "en": "Verify 3D viewport rescue",
                }
            ],
        },
        s3d_overflow_src,
        video=False,
    )
    assert not (rv.get("worker") or {}).get("errors"), (rv.get("worker") or {}).get(
        "errors"
    )


def test_opening_hook_problem_solver_and_series_routing():
    """验证每日一题/绿皮书/LLM演进的背景透传、problem_object/rule_demo 规范化与开场对象阐述分流。"""
    from services.daily_courses.agent_videos import _quick_long_lesson_from_materials
    from services.video_learning import problem_solver, quick_film

    norm = problem_solver._normalize_solution(
        {
            "problem_object": "一枚公平硬币，每次独立出现正面 H 或反面 T，概率各 1/2",
            "problem_statement": "分别求首次出现连续图案 HTH 与 HHT 的期望抛掷次数。",
            "rule_demo": "抛出 T-H-H-T 时，第 4 次首次出现 HHT，本轮记 N=4。",
            "final_answer": "HTH 为 10 次，HHT 为 8 次",
        },
        "HTH vs HHT",
    )
    assert "公平硬币" in norm["problem_object"]
    assert "T-H-H-T" in norm["rule_demo"]

    # 兼容旧字段名 scene_hook / toy_example
    legacy_norm = problem_solver._normalize_solution(
        {
            "scene_hook": "100 名乘客依次登机",
            "toy_example": "n=3 样例",
            "final_answer": "1/2",
        },
        "醉汉登机",
    )
    assert legacy_norm["problem_object"] == "100 名乘客依次登机"
    assert legacy_norm["rule_demo"] == "n=3 样例"

    math_lesson = _quick_long_lesson_from_materials(
        "v-math",
        "黑板 gcd-lcm",
        {
            "title": "黑板 gcd-lcm",
            "category": "math_problem",
            "genre": "problem",
            "knowledge_point": "证明有限步停止",
            "math_problem": {
                "statement": "黑板上写着 n 个正整数，每次擦掉 a,b 写上 gcd,lcm。",
                "solution": "素因子指数排序。",
            },
            "sources": [{"title": "2026 竞赛每日一题"}],
        },
    )
    assert math_lesson["series_kind"] == "math_problem"
    assert "完整题面" in math_lesson["learner_profile"]["background_summary"]
    assert "gcd" in math_lesson["learner_profile"]["background_summary"]

    llm_lesson = _quick_long_lesson_from_materials(
        "v-llm",
        "DeepSeek-V3 MLA",
        {
            "title": "DeepSeek-V3 MLA",
            "category": "llm_evolution",
            "genre": "concept",
            "summary": "2024 年底 DeepSeek-V3 用 MLA 压掉 93% KV Cache。",
            "sources": [{"title": "[2024 · DeepSeek] DeepSeek-V3 Technical Report"}],
        },
    )
    assert llm_lesson["series_kind"] == "llm_evolution"
    assert "DeepSeek-V3" in llm_lesson["learner_profile"]["background_summary"]

    prompt_llm = quick_film._build_plan_user_prompt(
        topic="DeepSeek-V3 MLA",
        profile=llm_lesson["learner_profile"],
        target_shots=(7, 8),
        shot_dur_range=(22, 26),
        genre="concept",
        series_kind="llm_evolution",
    )
    assert "LLM 技术演进专题" in prompt_llm
    assert "不提前讲新架构模块名" in prompt_llm

    prompt_quant = quick_film._build_plan_user_prompt(
        topic="HTH vs HHT",
        profile={"series_kind": "quant_greenbook"},
        target_shots=(5, 5),
        shot_dur_range=(20, 24),
        genre="problem",
        series_kind="quant_greenbook",
        problem_solution=norm,
    )
    assert "量化绿皮书专题" in prompt_quant
    assert "rule_demo" in prompt_quant
    assert "problem_object" in prompt_quant
    assert "绝对禁止提前引入解题构造" in prompt_quant

    # 验证课程 4 张卡片（含第 3 张递推与第 4 张通解）全部完整进入 background_summary，且过滤脏草稿 solution
    quant_lesson = _quick_long_lesson_from_materials(
        "v-quant",
        "HTH vs HHT",
        {
            "title": "HTH vs HHT",
            "category": "quant_greenbook",
            "genre": "problem",
            "knowledge_point": "求首次出现 HTH 与 HHT 的期望次数",
            "math_problem": {
                "statement": "反复独立抛公平硬币，求首次出现 HTH 与 HHT 的期望次数。",
                "solution": "总资金=8+4+2=14？但已知E[N]=8，矛盾。不对，需仔细检查。",
            },
            "cards": [
                {"title": "题面与直觉陷阱", "text": "A" * 500},
                {"title": "动态可视化建模", "text": "状态机转移方程 E_HH = 2"},
                {"title": "核心推导与神来之笔", "text": "递推求解 E_HHT=8, E_HTH=10"},
                {"title": "面试追问与变式迁移", "text": "通解公式 sum 2^k"},
            ],
        },
    )
    bg = quant_lesson["learner_profile"]["background_summary"]
    assert "卡片3·核心推导与神来之笔" in bg
    assert "递推求解 E_HHT=8, E_HTH=10" in bg
    assert "卡片4·面试追问与变式迁移" in bg
    assert "sum 2^k" in bg
    assert "矛盾" not in bg
    assert "需仔细" not in bg


def test_ablation_flags_resolution_and_defaults():
    """验证 quick_film 消融开关合并逻辑与默认生产全开配置。"""
    from services.video_learning import quick_film

    defaults = quick_film.resolve_ablation_flags(None)
    assert defaults["enable_story_first"] is True
    assert defaults["enable_python_grounding"] is True
    assert defaults["enable_layout_guardrails"] is True
    assert defaults["enable_vision_reflection"] is True
    assert defaults["audience_level"] == "auto"

    ablated = quick_film.resolve_ablation_flags(
        {
            "enable_python_grounding": False,
            "enable_vision_reflection": False,
            "audience_level": "GENERAL",
        }
    )
    assert ablated["enable_python_grounding"] is False
    assert ablated["enable_vision_reflection"] is False
    assert ablated["enable_layout_guardrails"] is True
    assert ablated["audience_level"] == "general"


def test_resolve_audience_level_and_story_arc_guardrails():
    """验证受众分层解析优先级，以及 Stage 0.2 叙事弧线硬护栏（禁止前置镜抢跑坐标、通识最多 1 镜数学、文史全跳过）。"""
    # 1. 受众分层优先级：ablation_flags > lesson.style > profile.audience_level > profile 关键词 > standard
    assert quick_film.resolve_audience_level({"style": "auto"}) == "standard"
    assert quick_film.resolve_audience_level({"style": "intuitive"}) == "general"
    assert quick_film.resolve_audience_level({"style": "rigorous"}) == "advanced"
    assert (
        quick_film.resolve_audience_level(
            {"style": "rigorous"},
            {"audience_level": "general"},
        )
        == "general"
    )
    assert (
        quick_film.resolve_audience_level(
            {"style": "auto", "learner_profile": {"audience_prior": "零基础通识科普"}},
        )
        == "general"
    )
    assert (
        quick_film.resolve_audience_level(
            {"style": "auto", "learner_profile": {"audience_prior": "博士生硬核推导"}},
        )
        == "advanced"
    )

    # 2. 即使 LLM 误把全部 5 镜标为 needs_math_model=True，护栏仍强行守住认知顺序
    aggressive_raw = {
        "narrative_mode": "intuition_story",
        "central_tension": "速度叠加直觉撞上光速不变实验事实",
        "concrete_experiment": "高速列车光钟思想实验",
        "abstraction_relief": "用闵可夫斯基不变量统一时间与空间变化",
        "math_model_scope": "仅为 s3-s4 验算双曲线与光锥",
        "beat_outline": [
            {
                "shot": f"s{i}",
                "role": "formal_mechanism",
                "needs_math_model": True,
                "visual_focus": f"镜{i}",
                "summary": f"推进{i}",
            }
            for i in range(1, 6)
        ],
    }
    arc_std = quick_film._normalize_story_arc(
        aggressive_raw, target_shots=(5, 5), audience_level="standard"
    )
    assert arc_std["beat_outline"][0]["needs_math_model"] is False
    assert arc_std["beat_outline"][1]["needs_math_model"] is False
    assert arc_std["math_model_shots"] == ["s3", "s4", "s5"]

    arc_gen = quick_film._normalize_story_arc(
        aggressive_raw, target_shots=(5, 5), audience_level="general"
    )
    assert arc_gen["beat_outline"][0]["needs_math_model"] is False
    assert arc_gen["beat_outline"][1]["needs_math_model"] is False
    assert arc_gen["beat_outline"][-1]["needs_math_model"] is False
    assert len(arc_gen["math_model_shots"]) <= 1

    arc_adv = quick_film._normalize_story_arc(
        aggressive_raw, target_shots=(5, 5), audience_level="advanced"
    )
    assert arc_adv["beat_outline"][0]["needs_math_model"] is False
    assert "s2" in arc_adv["math_model_shots"]

    # 3. 文史/时空叙事模式自动清空全部数学模型依赖
    hum_raw = {**aggressive_raw, "narrative_mode": "spatio_temporal"}
    arc_hum = quick_film._normalize_story_arc(
        hum_raw, target_shots=(5, 5), audience_level="standard"
    )
    assert arc_hum["math_model_shots"] == []
    assert arc_hum["math_model_scope"] == ""


def test_story_first_stage_order_skip_and_shot_coordinate_withholding(tmp_path):
    """验证 Stage 0.2 先于 Stage 0.5 执行、全直觉弧线跳过 Stage 0.5，且 Stage 2 对直觉镜扣留抽象坐标 JSON。"""
    call_order: list[str] = []
    cm_contexts: list[str] = []

    class _StoryFirstFakeLLM:
        def __init__(self, *, spatio_temporal: bool = False):
            self.model_name = "deepseek-v4-flash"
            self.spatio_temporal = spatio_temporal

        async def async_think(self, messages, config=None):
            sys_txt = str(messages[0].get("content") or "")
            if "故事弧线总架构师" in sys_txt:
                call_order.append("stage_0_2_arc")
                body = {
                    "narrative_mode": "spatio_temporal"
                    if self.spatio_temporal
                    else "intuition_story",
                    "central_tension": "速度叠加 vs 光速恒定"
                    if not self.spatio_temporal
                    else "关中崛起如何破局六国合纵",
                    "concrete_experiment": "列车光子钟上下反弹"
                    if not self.spatio_temporal
                    else "函谷关攻防地理推演",
                    "abstraction_relief": "引入闵可夫斯基时空间隔"
                    if not self.spatio_temporal
                    else "",
                    "math_model_scope": "仅为 s3 建模闵可夫斯基双曲线"
                    if not self.spatio_temporal
                    else "",
                    "beat_outline": [
                        {
                            "shot": "s1",
                            "role": "hook_tension",
                            "needs_math_model": False,
                            "visual_focus": "高铁扔球与光速对比",
                            "summary": "抛出光速不变冲突",
                        },
                        {
                            "shot": "s2",
                            "role": "intuitive_experiment",
                            "needs_math_model": False,
                            "visual_focus": "车厢光子钟",
                            "summary": "斜边更长推出时间变慢",
                        },
                        {
                            "shot": "s3",
                            "role": "formal_mechanism",
                            "needs_math_model": not self.spatio_temporal,
                            "visual_focus": "闵可夫斯基时空图",
                            "summary": "不变间隔 s2=(ct)2-x2",
                        },
                        {
                            "shot": "s4",
                            "role": "real_world_echo",
                            "needs_math_model": False,
                            "visual_focus": "GPS 卫星校准",
                            "summary": "现实印证收束",
                        },
                    ],
                }
            else:
                call_order.append("stage_1_plan")
                body = {
                    "title": "狭义相对论故事化精讲",
                    "logline": "从光速冲突与光钟实验直抵时空间隔",
                    "theme": "dark",
                    "shared_visual_grammar": "青色=光脉冲，金色=不变量",
                    "learning_goals": [
                        {
                            "id": "g1",
                            "question": "为何动钟变慢",
                            "takeaway": "光速不变导致斜边耗时更长",
                        }
                    ],
                    "shots": [
                        {
                            "id": f"s{i}",
                            "title": f"第{i}镜",
                            "duration": 15,
                            "new_understanding": f"推进{i}",
                            "captions": [
                                {
                                    "start": 0.4,
                                    "end": 14.2,
                                    "zh": f"第{i}镜字幕",
                                    "en": f"Shot {i}",
                                }
                            ],
                            "visual_plan": {
                                "stage_layout": "居中",
                                "math_spec": "demo",
                                "causal_links": "arrow",
                                "beat1": "a",
                                "beat2": "b",
                                "beat3": "c",
                            },
                        }
                        for i in range(1, 5)
                    ],
                }
            return SimpleNamespace(
                content=json.dumps(body, ensure_ascii=False),
                is_error=False,
                finish_reason="stop",
                usage={"prompt_tokens": 100, "completion_tokens": 120},
            )

    async def _fake_cm(**kwargs):
        call_order.append("stage_0_5_cm")
        cm_contexts.append(str(kwargs.get("extra_context") or ""))
        return {
            "needs_model": True,
            "model_type": "geometry_2d",
            "python_verified": True,
            "visual_summary": "Minkowski hyperbola",
            "invariants": ["s^2 = (ct)^2 - x^2 = 3"],
            "verified_model": '{"SECRET_MINKOWSKI_COORDS": [1.0, 2.0]}',
        }

    async def _fake_hg(**kwargs):
        call_order.append("stage_0_3_humanities")
        return {
            "needs_ledger": True,
            "domain": "history_geo",
            "needs_map": True,
            "map_preset": "china_central",
            "era_span": "前 230 年 — 前 221 年",
            "theme_recommendation": "dark",
            "core_thesis": "秦凭关中地利远交近攻统一六国",
            "factions": [
                {
                    "id": "qin",
                    "name": "秦",
                    "color": "coral",
                    "territory_preset": "qin",
                }
            ],
            "places": [
                {
                    "name": "咸阳",
                    "lon": 108.71,
                    "lat": 34.33,
                    "kind": "capital",
                    "gazetteer_verified": True,
                }
            ],
            "events": [
                {
                    "id": "e1",
                    "year": -230,
                    "year_label": "前 230 年",
                    "title": "秦灭韩",
                    "actors": ["秦王嬴政"],
                    "from_place": "咸阳",
                    "to_place": "新郑",
                    "causal_mechanism": "破中原咽喉",
                }
            ],
            "primary_sources": [
                {
                    "source": "《史记》",
                    "date": "前 221 年",
                    "lines": ["六王毕，四海一"],
                    "highlights": ["四海一"],
                    "annotation": "大一统",
                }
            ],
            "verification": {
                "verified": True,
                "event_count": 1,
                "gazetteer_matched": 1,
                "gazetteer_total": 1,
                "chronology_sorted": True,
                "primary_source_count": 1,
            },
        }

    async def scenario():
        with (
            patch(
                "services.content_guard.get_content_guard", return_value=_safe_guard()
            ),
            patch.object(
                quick_film.concept_modeler,
                "build_and_verify_concept_model",
                side_effect=_fake_cm,
            ),
            patch.object(
                quick_film.humanities_grounder,
                "build_and_verify_ledger",
                side_effect=_fake_hg,
            ),
        ):
            # A. 完整 Story-First：先 Stage 0.2 -> 再 Stage 0.5（带限定范围）-> 再 Stage 1
            plan_full = await quick_film.plan_quick_story(
                lesson={
                    "id": "rel-1",
                    "user_id": "u1",
                    "topic": "狭义相对论",
                    "style": "auto",
                },
                workdir=tmp_path / "full",
                llm=_StoryFirstFakeLLM(spatio_temporal=False),
                target_shots=(4, 4),
                enable_concept_model=True,
                ablation_flags={"enable_story_first": True},
            )
            assert call_order == ["stage_0_2_arc", "stage_0_5_cm", "stage_1_plan"]
            assert "仅需为后半程数学/几何镜头 s3" in cm_contexts[0]
            assert plan_full["audience_level"] == "standard"
            assert plan_full["story_arc"]["math_model_shots"] == ["s3"]

            # B. 纯消融关闭 Story-First：直接走 Stage 0.5 -> Stage 1（跳过 Stage 0.2）
            call_order.clear()
            plan_ab = await quick_film.plan_quick_story(
                lesson={
                    "id": "rel-2",
                    "user_id": "u1",
                    "topic": "狭义相对论",
                    "style": "auto",
                },
                workdir=tmp_path / "no_story",
                llm=_StoryFirstFakeLLM(spatio_temporal=False),
                target_shots=(4, 4),
                enable_concept_model=True,
                ablation_flags={"enable_story_first": False},
            )
            assert call_order == ["stage_0_5_cm", "stage_1_plan"]
            assert "story_arc" not in plan_ab

            # C. 文史时空模式：走 Stage 0.2 -> Stage 0.3 文史账本 -> Stage 1，并 0 开销跳过 Stage 0.5 数学建模
            call_order.clear()
            plan_hum = await quick_film.plan_quick_story(
                lesson={
                    "id": "hum-1",
                    "user_id": "u1",
                    "topic": "秦灭六国",
                    "style": "auto",
                },
                workdir=tmp_path / "hum",
                llm=_StoryFirstFakeLLM(spatio_temporal=True),
                target_shots=(4, 4),
                enable_concept_model=True,
                ablation_flags={"enable_story_first": True},
            )
            assert call_order == [
                "stage_0_2_arc",
                "stage_0_3_humanities",
                "stage_1_plan",
            ]
            assert "concept_model" not in plan_hum
            assert plan_hum["humanities_ledger"]["map_preset"] == "china_central"

            # D. 验证 Stage 2 _author_single_shot 对 s1（needs_math_model=False）扣留抽象坐标，仅对 s3 注入！
            seen_author_prompts: dict[str, str] = {}

            class _CaptureAuthorLLM:
                model_name = "deepseek-v4-flash"

                async def async_think(self, messages, config=None):
                    txt = str(messages[-1].get("content") or "")
                    sid = "s1" if '"id": "s1"' in txt else "s3"
                    seen_author_prompts[sid] = txt
                    return SimpleNamespace(
                        content=json.dumps({"source": SHOT_SRC_A}, ensure_ascii=False),
                        is_error=False,
                        finish_reason="stop",
                        usage={"prompt_tokens": 50, "completion_tokens": 50},
                    )

            fake_preview = {
                "directory": str(tmp_path),
                "layout_issues": [],
                "worker": {"deterministic": True, "errors": []},
            }
            beats = {b["shot"]: b for b in plan_full["story_arc"]["beat_outline"]}
            with patch.object(
                quick_film.render_canvas, "capture", return_value=fake_preview
            ):
                await quick_film._author_single_shot(
                    story=plan_full["story"],
                    shot=plan_full["story"]["shots"][0],
                    shot_index=1,
                    shot_total=4,
                    visual_plan=plan_full["visual_plans"]["s1"],
                    visual_dir=tmp_path / "vis",
                    topic="狭义相对论",
                    user_id="u1",
                    model=_CaptureAuthorLLM(),
                    v_model=None,
                    is_mock_llm=True,
                    record_credits=lambda *_: None,
                    on_tick=lambda *_: None,
                    totals={"credits": 0},
                    genre="concept",
                    concept_model=plan_full["concept_model"],
                    shot_beat=beats["s1"],
                    audience_level="standard",
                    ablation_flags={"enable_story_first": True},
                )
                await quick_film._author_single_shot(
                    story=plan_full["story"],
                    shot=plan_full["story"]["shots"][2],
                    shot_index=3,
                    shot_total=4,
                    visual_plan=plan_full["visual_plans"]["s3"],
                    visual_dir=tmp_path / "vis",
                    topic="狭义相对论",
                    user_id="u1",
                    model=_CaptureAuthorLLM(),
                    v_model=None,
                    is_mock_llm=True,
                    record_credits=lambda *_: None,
                    on_tick=lambda *_: None,
                    totals={"credits": 0},
                    genre="concept",
                    concept_model=plan_full["concept_model"],
                    shot_beat=beats["s3"],
                    audience_level="standard",
                    ablation_flags={"enable_story_first": True},
                )
            assert "SECRET_MINKOWSKI_COORDS" not in seen_author_prompts["s1"]
            assert "严禁抢跑抽象坐标" in seen_author_prompts["s1"]
            assert "SECRET_MINKOWSKI_COORDS" in seen_author_prompts["s3"]

    asyncio.run(scenario())


def test_humanities_grounder_gazetteer_snap_chronology_and_map_excerpt_render(
    tmp_path,
):
    """验证 Stage 0.3 离线地名坐标纠偏、公元前纪年排序、文献高亮清洗，以及 A.map + A.excerpt 真渲染零碰撞。"""
    from services.explainer_video.lab.director.render import canvas as render_canvas
    from services.video_learning import humanities_grounder

    # 1. 地名词典与别名查询
    assert humanities_grounder.lookup_place("西安")["name"] == "长安"
    assert humanities_grounder.lookup_place("荆州")["name"] == "郢"
    assert humanities_grounder.lookup_place("Hangu Pass")["name"] == "函谷关"
    assert humanities_grounder.needs_humanities_ledger("秦灭六国与郡县制") is True
    assert humanities_grounder.needs_humanities_ledger("欧拉公式三维螺旋") is False

    # 2. 故意传入飘移坐标、乱序年份和幻觉高亮，验证纯 Python 确定性纠偏
    dirty_raw = {
        "needs_ledger": True,
        "domain": "history_geo",
        "needs_map": True,
        "map_preset": "china_central",
        "era_span": "前 230 年 — 前 221 年",
        "core_thesis": "秦凭关中地利远交近攻十年一统六国",
        "factions": [
            {"id": "qin", "name": "秦", "color": "coral", "territory_preset": "qin"}
        ],
        "places": [
            {"name": "咸阳", "lon": 99.0, "lat": 20.0, "kind": "capital"},
        ],
        "events": [
            {
                "id": "e2",
                "year": -221,
                "year_label": "前 221 年",
                "title": "秦灭齐天下一统",
                "from_place": "邯郸",
                "to_place": "临淄",
                "causal_mechanism": "孤立无援不战而降",
            },
            {
                "id": "e1",
                "year": -230,
                "year_label": "前 230 年",
                "title": "秦灭韩",
                "from_place": "咸阳",
                "via_places": ["函谷关"],
                "to_place": "新郑",
                "causal_mechanism": "破中原咽喉",
            },
        ],
        "primary_sources": [
            {
                "source": "《史记·秦始皇本纪》",
                "date": "前 221 年",
                "lines": ["秦初并天下，", "分天下以为三十六郡。"],
                "highlights": ["初并天下", "完全不存在的幻觉词"],
                "annotation": "郡县制确立",
            }
        ],
    }
    clean = humanities_grounder.verify_and_snap_ledger(dirty_raw, "秦灭六国")
    assert clean["verification"]["verified"] is True
    assert [e["year"] for e in clean["events"]] == [-230, -221]
    places_by_name = {p["name"]: p for p in clean["places"]}
    assert places_by_name["咸阳"]["lon"] == 108.71
    assert places_by_name["咸阳"]["lat"] == 34.33
    assert places_by_name["咸阳"]["gazetteer_verified"] is True
    assert "函谷关" in places_by_name and "临淄" in places_by_name
    assert clean["primary_sources"][0]["highlights"] == ["初并天下"]

    # 3. 真实离线 Chromium 渲染 A.map + A.excerpt，校验确定性与零碰撞
    src = """
const KEY_FRAMES = [[0.6, "七国地图初态"], [1.4, "秦军东出推进"], [2.2, "史记文献高亮"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "文史双引擎契约验证", "WESMARTFLOW · 历史推演");
  A.subject(ctx, "hum_map_excerpt", () => {
    const p = A.ease(A.ramp(t, 0.2, 2.0));
    const M = A.map(ctx, [68, 146, 835, 534], { preset: "china_central", year: "公元前 230 年", eraSub: "秦灭韩" });
    M.territory("qin", { color: "coral", label: "秦" });
    M.territory("han", { color: "blue", ownerColor: "coral", annexProgress: p, label: p > 0.7 ? "" : "韩" });
    M.route(["咸阳", "函谷关", "新郑"], { color: "sun", progress: p });
    M.city("咸阳", { kind: "capital", side: "left" });
    M.yearBar(["前230 灭韩", "前221 灭齐"], p);
    A.excerpt(ctx, [862, 148, 1212, 532], {
      source: "《史记·秦始皇本纪》",
      date: "前 221 年",
      lines: ["秦初并天下，", "分天下以为三十六郡，", "车同轨，书同文字。"],
      highlights: ["初并天下", "三十六郡", "车同轨，书同文字"],
      annotation: "从分封诸侯到中央郡县制",
      color: "sun",
      progress: p,
    });
  });
  return { t };
}
""".strip()
    ev = render_canvas.capture(
        tmp_path / "hum_map_test",
        {
            "id": "hum-m1",
            "duration": 2.6,
            "theme": "dark",
            "captions": [
                {
                    "start": 0.2,
                    "end": 2.4,
                    "zh": "离线地理底图推演与典籍高亮验证",
                    "en": "Offline GIS map replay and archival highlight check",
                }
            ],
        },
        src,
        video=False,
    )
    assert (ev.get("worker") or {}).get("deterministic") is True
    assert not (ev.get("worker") or {}).get("errors")
    assert not (ev.get("layout_issues") or []), ev.get("layout_issues")

    # 4. 验证 A.drama（朝堂权谋 + 水墨江月）与 skip_checks 快速 24fps 编码通道
    drama_src = """
const KEY_FRAMES = [[0.5, "朝堂人物初现"], [1.1, "金锭贿赂与进谗"], [1.7, "诏杀名将定格"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "跨学科人物剧场验证", "WESMARTFLOW · 人物切镜");
  A.subject(ctx, "drama_test", () => {
    const p = A.ease(A.ramp(t, 0.2, 1.8));
    const D = A.drama(ctx, "full", { backdrop: "palace", banner: "公元前 229 年 · 邯郸" });
    D.actor("spy", 230, 395, { role: "minister", name: "秦使", color: "coral" });
    D.actor("king", 640, 390, { role: "emperor", name: "赵王迁", color: "sun", spotlight: true });
    D.actor("limu", 1040, 395, { role: "general", name: "李牧", color: "blue", facing: "left", status: p > 0.7 ? "fallen" : "active", crossProgress: p });
    D.action("spy", "king", { kind: "bribe", label: "重金反间", progress: p });
    D.action("king", "limu", { kind: "betray", label: "诏杀良将", progress: p });
    D.quote("limu", "井陉未破先毁长城", { color: "blue", progress: p });
  });
  return { t };
}
""".strip()
    dev = render_canvas.capture(
        tmp_path / "drama_test",
        {
            "id": "drama-1",
            "duration": 2.2,
            "theme": "dark",
            "captions": [
                {
                    "start": 0.2,
                    "end": 2.0,
                    "zh": "人物切镜剧场与快速编码通道验证",
                    "en": "Character cutaway theater and fast encode verification",
                }
            ],
        },
        drama_src,
        video=False,
    )
    assert (dev.get("worker") or {}).get("deterministic") is True
    assert not (dev.get("worker") or {}).get("errors")
    assert not (dev.get("layout_issues") or []), dev.get("layout_issues")
    fast_enc = render_canvas.capture(
        tmp_path / "drama_test",
        {
            "id": "drama-1",
            "duration": 2.2,
            "theme": "dark",
            "captions": [
                {
                    "start": 0.2,
                    "end": 2.0,
                    "zh": "人物切镜剧场与快速编码通道验证",
                    "en": "Character cutaway theater and fast encode verification",
                }
            ],
        },
        drama_src,
        video=True,
        skip_checks=True,
    )
    assert (Path(fast_enc["directory"]) / "picture.mp4").stat().st_size > 2000


def test_spatio_temporal_continuity_verifier_and_visual_craft(tmp_path):
    """严格对抗验证时空连续性 6 大不变量：时代防火墙、零盲区人物/UI碰撞、180°跨镜站位、动态地名与M.journey、A.compare。"""
    from services.explainer_video.lab.director.render import canvas as render_canvas
    from services.video_learning import humanities_grounder, quick_film

    # 1. Stage 0.3 文明时代自动判定与角色规范化：布雷顿森林必锁 modern_intl，尼克松误写 emperor 必强纠 statesman
    bw_ledger = humanities_grounder.verify_and_snap_ledger(
        {
            "needs_ledger": True,
            "domain": "institution_econ",
            "visual_era": "ancient_cn",  # 故意传错，检验确定性纠错！
            "needs_map": True,
            "map_preset": "atlantic",
            "cast_blocking": [
                {
                    "id": "connally",
                    "name": "康纳利",
                    "role": "minister",
                    "color": "blue",
                    "home_slot": "left",
                },
                {
                    "id": "nixon",
                    "name": "尼克松",
                    "role": "emperor",
                    "color": "coral",
                    "home_slot": "left",
                },
            ],
            "places": [
                {"name": "布雷顿森林", "lon": 0, "lat": 0},
                {"name": "诺克斯堡", "lon": 0, "lat": 0},
            ],
            "events": [
                {
                    "year": 1971,
                    "title": "关闭黄金窗口",
                    "from_place": "华盛顿",
                    "to_place": "诺克斯堡",
                },
                {
                    "year": 1944,
                    "title": "布雷顿森林建制",
                    "from_place": "伦敦",
                    "to_place": "布雷顿森林",
                },
            ],
            "primary_sources": [],
        },
        "布雷顿森林体系的建立、特里芬难题与瓦解",
    )
    assert bw_ledger["visual_era"] == "modern_intl"
    roles_by_id = {c["id"]: c for c in bw_ledger["cast_blocking"]}
    assert roles_by_id["nixon"]["role"] == "statesman"
    assert roles_by_id["connally"]["role"] == "economist"
    assert roles_by_id["connally"]["home_slot"] != roles_by_id["nixon"]["home_slot"]
    assert [e["year"] for e in bw_ledger["events"]] == [1944, 1971]

    # 2. 对抗测试 A：现代政要串用 palace/emperor + 竖直叠放人物 + 时间轴拦腰切人物 + 180°站位反转 -> 必须全部捕获！
    bad_drama_src = """
const KEY_FRAMES = [[0.5, "错误堆叠帧1"], [1.1, "错误堆叠帧2"], [1.7, "错误堆叠帧3"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "对抗碰撞与串戏测试", "ADVERSARIAL");
  A.subject(ctx, "bad_drama", () => {
    const D = A.drama(ctx, "full", { backdrop: "palace", banner: "1971 · 白宫深夜" });
    D.actor("connally", 900, 320, { role: "minister", name: "康纳利", color: "blue" });
    D.actor("nixon", 900, 420, { role: "emperor", name: "尼克松", color: "coral" });
    A.timeline(ctx, 180, 1100, 400, [{ at: 1960, label: "特里芬" }, { at: 1971, label: "关窗" }], { progress: 1 });
    A.dot(ctx, 120 + 200 * A.ramp(t, 0.1, 1.9), 260, 6, "sun", 1);
  });
  return { t };
}
""".strip()
    bad_prev = render_canvas.capture(
        tmp_path / "bad_drama",
        {
            "id": "bad-d1",
            "duration": 2.2,
            "theme": "dark",
            "continuity": {
                "visual_era": "modern_intl",
                "cast_blocking": bw_ledger["cast_blocking"],
            },
            "captions": [
                {"start": 0.2, "end": 2.0, "zh": "测试硬拦截", "en": "Test hard gates"}
            ],
        },
        bad_drama_src,
        video=False,
    )
    bad_kinds = {i.get("kind") for i in (bad_prev.get("layout_issues") or [])}
    assert "era_anachronism" in bad_kinds, bad_kinds
    assert "actor_overlap" in bad_kinds, bad_kinds
    assert "actor_ui_overlap" in bad_kinds, bad_kinds
    assert "blocking_violation" in bad_kinds, bad_kinds

    # 3. 对抗测试 B：未解析地名与空地图帧 -> 必须触发 missing_map_place + empty_map_frame
    bad_map_src = """
const KEY_FRAMES = [[0.5, "空地图第1帧"], [1.1, "空地图第2帧"], [1.7, "空地图第3帧"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "空地图检测", "MAP GUARD");
  A.subject(ctx, "bad_map", () => {
    const M = A.map(ctx, "full", { preset: "china_central", fullBleed: true });
    M.city("完全不存在的火星城");
    A.dot(ctx, 200 + 200 * A.ramp(t, 0.1, 1.9), 260, 6, "sun", 1);
  });
  return { t };
}
""".strip()
    bad_map_prev = render_canvas.capture(
        tmp_path / "bad_map",
        {
            "id": "bad-m1",
            "duration": 2.2,
            "theme": "dark",
            "captions": [
                {
                    "start": 0.2,
                    "end": 2.0,
                    "zh": "空地图报错测试",
                    "en": "Empty map check",
                }
            ],
        },
        bad_map_src,
        video=False,
    )
    bad_map_kinds = {i.get("kind") for i in (bad_map_prev.get("layout_issues") or [])}
    assert "missing_map_place" in bad_map_kinds, bad_map_kinds
    assert "empty_map_frame" in bad_map_kinds, bad_map_kinds

    # 4. 正向精品测试：现代西装 left_panel + 宋代汴京→黄州 M.journey（保留“汴京”而非“大梁”）+ A.compare -> 全部 0 问题！
    good_modern_src = """
const KEY_FRAMES = [[0.5, "会议开场"], [1.1, "观点交锋"], [1.7, "尼克松讲话高亮"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "布雷顿森林现代剧场", "WESMARTFLOW · 金融史");
  A.subject(ctx, "modern_stage", () => {
    const p = A.ease(A.ramp(t, 0.15, 1.7));
    const D = A.drama(ctx, "full", { era: "modern_intl", backdrop: "war_room", layout: "left_panel", banner: "1971 年 8 月 · 白宫内阁室" });
    D.actor("connally", "left", { role: "economist", name: "康纳利", title: "财政部长", color: "blue", spotlight: true });
    D.actor("nixon", "right", { role: "statesman", name: "尼克松", title: "美国总统", color: "coral", spotlight: true });
    D.action("connally", "nixon", { kind: "debate", label: "关闭窗口", color: "sun", progress: p });
    A.excerpt(ctx, D.panelBox, {
      source: "尼克松电视讲话",
      date: "1971.08.15",
      lines: ["我指示财政部长，", "暂时停止美元兑换黄金", "或其他储备资产。"],
      highlights: ["暂时停止美元兑换黄金"],
      annotation: "布雷顿森林体系核心支柱瓦解",
      color: "sun",
      progress: p,
    });
  });
  return { t };
}
""".strip()
    gm_prev = render_canvas.capture(
        tmp_path / "good_modern",
        {
            "id": "gm-1",
            "duration": 2.2,
            "theme": "dark",
            "continuity": {
                "visual_era": "modern_intl",
                "cast_blocking": bw_ledger["cast_blocking"],
            },
            "captions": [
                {
                    "start": 0.2,
                    "end": 2.0,
                    "zh": "现代西装人物与右栏原典零碰撞",
                    "en": "Modern statesmen and archival panel",
                }
            ],
        },
        good_modern_src,
        video=False,
    )
    assert not (gm_prev.get("worker") or {}).get("errors")
    assert not (gm_prev.get("layout_issues") or []), gm_prev.get("layout_issues")

    good_song_src = """
const KEY_FRAMES = [[0.5, "汴京出发"], [1.1, "千里南贬黄州"], [1.7, "水月双观对照"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "贬谪黄州与物我双观", "WESMARTFLOW · 前赤壁赋");
  if (t < 1.35) {
    A.subject(ctx, "exile_map", () => {
      const p = A.ease(A.ramp(t, 0.15, 1.1));
      const M = A.map(ctx, "full", { preset: "china_central", fullBleed: true, fitPlaces: ["汴京", "黄州"], showGeoNames: true, year: "元丰二年（1079）", eraSub: "乌台诗案 · 千里南贬" });
      M.journey(["汴京", "黄州"], { color: "sun", label: "南贬黄州", showDistance: true, progress: p });
      M.city("汴京", { kind: "capital", color: "sun" });
      M.city("黄州", { kind: "city", color: "blue" });
    });
  } else {
    A.subject(ctx, "compare_stage", () => {
      const p = A.ease(A.ramp(t, 1.38, 1.65));
      A.drama(ctx, "full", { era: "ancient_cn", backdrop: "moon_river", banner: "元丰五年 · 赤壁秋夜", boat: false });
      A.compare(ctx, [100, 206, 1180, 518], {
        left: { title: "自其变者而观之", sub: "天地曾不能以一瞬", lines: ["江水日夜奔流", "人生短暂须臾"], color: "coral" },
        right: { title: "自其不变者而观之", sub: "物与我皆无尽也", lines: ["江流未尝真正消逝", "明月盈虚终莫消长"], color: "blue" },
        bridge: "变与不变，本是一体两面",
        progress: p,
      });
    });
  }
  return { t };
}
""".strip()
    gs_prev = render_canvas.capture(
        tmp_path / "good_song",
        {
            "id": "gs-1",
            "duration": 2.2,
            "theme": "dark",
            "extra_places": [
                {"name": "黄州", "lon": 114.88, "lat": 30.45, "kind": "city"}
            ],
            "continuity": {"visual_era": "ancient_cn", "cast_blocking": []},
            "captions": [
                {
                    "start": 0.2,
                    "end": 2.0,
                    "zh": "汴京南贬黄州与深色双栏思辨对照",
                    "en": "Song exile journey and dark compare panel",
                }
            ],
        },
        good_song_src,
        video=False,
    )
    assert not (gs_prev.get("worker") or {}).get("errors")
    assert not (gs_prev.get("layout_issues") or []), gs_prev.get("layout_issues")
    song_labels = {
        str(lb.get("text") or "")
        for st in ((gs_prev.get("worker") or {}).get("states") or [])
        for lb in (st.get("labels") or [])
    }
    assert "汴京" in song_labels and "大梁" not in song_labels, song_labels
    assert "黄州" in song_labels, song_labels

    # 5. 跨镜头连续性审计器验证
    audit = quick_film.audit_film_continuity(
        {
            "s1": {
                "issues": [],
                "actors_summary": [
                    {"id": "su", "name": "苏子", "x": 330},
                    {"id": "ke", "name": "客", "x": 950},
                ],
            },
            "s2": {
                "issues": [],
                "actors_summary": [
                    {"id": "su", "name": "苏子", "x": 950},
                    {"id": "ke", "name": "客", "x": 330},
                ],
            },
        },
        [
            {"id": "s1", "time_window": {"start_year": 1971}},
            {"id": "s2", "time_window": {"start_year": 1948}},
        ],
        {"visual_era": "ancient_cn"},
    )
    assert audit["cross_shot_cast_flips"] == 2
    assert audit["temporal_inversions"] == 1
    assert audit["continuity_pass"] is False


def test_root_cause_rc1_to_rc8_guards(tmp_path):
    """端到端对抗验证 45 镜逐镜审计归纳出的 RC-1 至 RC-8 全部根因守卫（真实 Chromium + Python）。"""
    import asyncio
    from types import SimpleNamespace
    from services.explainer_video.lab.director.render import canvas as render_canvas
    from services.video_learning import humanities_grounder, micro, quick_film

    # 1. RC-4 (actor_graphics_overlap) + RC-8a (raw_actor_id) + RC-8c (excerpt_truncated) + RC-7a (canvas_date_drift)
    bad_rc_src = """
const KEY_FRAMES = [[0.5, "违例初态第1帧"], [1.1, "违例中段第2帧"], [1.7, "违例终态第3帧"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "对抗根因守卫测试", "WESMARTFLOW · 测试");
  A.subject(ctx, "bad_stage", () => {
    const D = A.drama(ctx, "full", { era: "ancient_cn", backdrop: "battlefield", layout: "left_panel", banner: "1678 年 · 淄川" });
    D.actor("ych", "left", { role: "cn_general", name: "袁崇焕", title: "辽东督师", color: "coral" });
    D.actor("g1", "right", { color: "muted" });
    // Raw spears/tents drawn directly across Yuan Chonghuan's portrait (x=205, y=404) -> MUST trigger actor_graphics_overlap!
    ctx.save();
    ctx.strokeStyle = "#f4ca64";
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(160, 350); ctx.lineTo(250, 440);
    ctx.moveTo(250, 350); ctx.lineTo(160, 440);
    ctx.stroke();
    ctx.restore();
    // Tiny excerpt box (h=125) with 5 lines -> MUST trigger excerpt_truncated!
    A.excerpt(ctx, [680, 170, 1210, 295], {
      source: "《红楼梦》第四十一回",
      date: "1791 年",
      lines: [
        "把才下来的茄子把皮镟了，",
        "只要净肉，切成碎钉子，",
        "用鸡油炸了，再用鸡脯子肉",
        "并香菌、新笋、蘑菇、五香腐干、",
        "各色干果子，俱切成丁子，用鸡汤煨干。"
      ],
      annotation: "十只鸡配一道茄鲞",
      color: "sun",
      progress: 1,
    });
  });
  return { t };
}
""".strip()
    bad_prev = render_canvas.capture(
        tmp_path / "bad_rc_guards",
        {
            "id": "rc-bad",
            "duration": 2.2,
            "theme": "dark",
            "time_window": {
                "start_year": 1670,
                "end_year": 1670,
                "label": "1670 年 · 淄川",
            },
            "continuity": {"visual_era": "ancient_cn", "cast_blocking": []},
            "captions": [
                {
                    "start": 0.2,
                    "end": 2.0,
                    "zh": "对抗测试同时触发四类根因阻断",
                    "en": "Adversarial multi-guard check",
                }
            ],
        },
        bad_rc_src,
        video=False,
    )
    bad_kinds = {
        str(x.get("kind") or "") for x in (bad_prev.get("layout_issues") or [])
    }
    assert "actor_graphics_overlap" in bad_kinds, bad_kinds
    assert "raw_actor_id" in bad_kinds, bad_kinds
    assert "excerpt_truncated" in bad_kinds, bad_kinds
    assert "canvas_date_drift" in bad_kinds, bad_kinds
    # Verify micro._collect_preview_issues blocks ALL 4!
    collected = micro._collect_preview_issues(bad_prev)
    joined_c = "\n".join(collected)
    for tag in (
        "[actor_graphics_overlap]",
        "[raw_actor_id]",
        "[excerpt_truncated]",
        "[canvas_date_drift]",
    ):
        assert tag in joined_c, f"Missing blocking tag {tag} in {collected}"

    # 2. Positive check: global_mixed (cn_lady + west_colonist + unnamed passerby name:"") & modern city_morning (modern_thinker + modern_youth) + banner:"auto" + full-height excerpt -> ZERO issues!
    good_mixed_src = """
const KEY_FRAMES = [[0.5, "跨文明角色登场"], [1.1, "清晨现代思想对话"], [1.7, "完整原典零截断"]];
function draw(ctx, t, d, A) {
  A.backdrop(ctx, { grain: false });
  A.heading(ctx, "跨文明与现代剧场正例", "WESMARTFLOW · 测试");
  if (t < 1.0) {
    A.subject(ctx, "global_stage", () => {
      const D = A.drama(ctx, "full", { era: "global_mixed", backdrop: "study_cn", layout: "left_panel", banner: "auto" });
      D.actor("feng", "left", { era: "ancient_cn", role: "cn_lady", name: "王熙凤", title: "荣国府管家", color: "coral" });
      D.actor("gov", "right", { era: "classical_west", role: "west_colonist", name: "马尼拉总督", title: "西班牙驻菲", color: "blue" });
      A.excerpt(ctx, D.panelBox, {
        source: "《遵生八笺》",
        date: "1591 年",
        lines: ["番椒丛生，白花，", "果俨似秃笔头，", "味辣色红，甚可观。"],
        highlights: ["番椒丛生", "甚可观"],
        annotation: "中国最早辣椒文献记载",
        color: "sun",
        progress: 1,
      });
    });
  } else {
    A.subject(ctx, "morning_stage", () => {
      const D = A.drama(ctx, "full", { era: "modern_intl", backdrop: "city_morning", layout: "duel", banner: "auto" });
      D.actor("sartre", "left", { role: "modern_thinker", name: "萨特", title: "存在主义", color: "teal" });
      D.actor("youth", "right", { role: "modern_youth", name: "现代打工人", title: "清晨走出写字楼", color: "sun" });
      D.action("sartre", "youth", { kind: "alliance", label: "存在先于本质", progress: 1 });
    });
  }
  return { t };
}
""".strip()
    good_prev = render_canvas.capture(
        tmp_path / "good_rc_guards",
        {
            "id": "rc-good",
            "duration": 2.2,
            "theme": "dark",
            "time_window": {
                "start_year": 1591,
                "end_year": 1591,
                "label": "1591 年 · 跨文明与清晨",
            },
            "continuity": {"visual_era": "global_mixed", "cast_blocking": []},
            "captions": [
                {
                    "start": 0.2,
                    "end": 2.0,
                    "zh": "跨文明与清晨剧场全部零碰撞通过",
                    "en": "Global mixed and city morning pass cleanly",
                }
            ],
        },
        good_mixed_src,
        video=False,
    )
    assert not (good_prev.get("worker") or {}).get("errors")
    assert not (good_prev.get("layout_issues") or []), good_prev.get("layout_issues")

    # 3. RC-5: Deterministic factual traps + global_mixed inference
    assert (
        humanities_grounder.infer_visual_era(
            "物的社会史：白糖与辣椒如何借哥伦布大交换改变明清中国川湘饮食",
            "history_geo",
            [{"year": 1571}],
        )
        == "global_mixed"
    )
    traps = humanities_grounder.check_deterministic_fact_traps(
        {
            "core_thesis": "甘蔗起源于美洲，两株美洲植物改变世界",
            "primary_sources": [
                {"source": "《本草纲目》", "lines": ["番椒味辛温无毒"]},
                {
                    "source": "《聊斋志异》",
                    "date": "1715年",
                    "lines": ["写鬼写妖高人一等，刺贪刺虐入骨三分"],
                },
                {
                    "source": "《程允元日记》",
                    "date": "1720年",
                    "lines": ["把才下来的茄子把皮创了"],
                },
            ],
        }
    )
    assert len(traps) == 5, traps

    # 4. RC-1: Vision review retries on transient empty response and succeeds on attempt 2
    img_p = Path(good_prev["directory"]) / "contact.jpg"
    assert img_p.is_file()

    class _FlakyVisionLLM:
        def __init__(self):
            self.calls = 0

        async def async_think(self, *args, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return SimpleNamespace(content="", is_error=True)
            return SimpleNamespace(
                content='{"pass": true, "score": 5, "issues": []}', is_error=False
            )

    flaky = _FlakyVisionLLM()
    vres, _ = asyncio.run(
        micro._vision_review_contact(
            flaky,
            img_p,
            {"title": "测试", "shots": [{"captions": []}]},
            "测试主题",
        )
    )
    assert flaky.calls == 2
    assert vres["checked"] is True and vres["pass"] is True and vres["score"] == 5

    # 5. RC-2: audit_film_continuity surfaces text_collision / actor_graphics_overlap / raw_actor_id / canvas_date_drift
    audit2 = quick_film.audit_film_continuity(
        {
            "s1": {
                "issues": [
                    "[text_collision] Visible text ink bounds intersect by 62×17px",
                    "[raw_actor_id] g1",
                    "[canvas_date_drift] 1678",
                ],
                "actors_summary": [],
            }
        },
        [{"id": "s1", "time_window": {"start_year": 1670, "mode": "forward"}}],
        {"visual_era": "ancient_cn"},
    )
    assert audit2["raw_actor_ids"] == 1
    assert audit2["canvas_date_drifts"] == 1
    assert audit2["stage_overlaps"] == 1
    assert audit2["continuity_pass"] is False
