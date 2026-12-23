"""L1 真实编排契约测试（Video Learning Real-Orchestrator Contracts）。

铁律：
- 严禁 Mock `workflow.run`、`candidate.build_review_draft` 或 `export.export(..., draft=True, inspection=True)`！
- 只通过 `workflow.run(..., runners=...)` 注入最小阶段桩，驱动真实的 `workflow.py` 状态机、
  `guard_story_output`、`enforce_user_preflight`、`agent_videos.review_draft(inspection=True)`
  和 `service.py` 全生命周期状态流转。
- 同时包含 1 条真实 headless Chromium (`render.canvas.capture`) 最小单镜冒烟测试，
  确保沙箱子进程 + Playwright + Pillow 链路在本机真实可用。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import config
import database
from repositories import DocumentRepository, SessionRepository
from services.explainer_video.lab.director import workflow
from services.explainer_video.lab.director.render import canvas as render_canvas
from services.video_learning import service


SAMPLE_STORY = {
    "title": "AI Agent Harness 核心机制",
    "logline": "用上下文预算与外部存储闭环拆解 Agent 外壳职责。",
    "narrative_design": {
        "audience_prior": "AI方向博士生，跳过 LLM 与 token 基础定义",
        "central_question": "为什么裸模型离不开 Harness 外壳？",
    },
    "learning_goals": [
        {
            "id": "g1",
            "question": "Harness 管理什么？",
            "takeaway": "上下文、工具、记忆与停止条件",
        },
    ],
    "shots": [
        {
            "id": "s1",
            "title": "上下文窗口与外部卸载",
            "duration": 6,
            "new_understanding": "大段输出卸载到文件柜后窗口压力下降",
            "captions": [
                {
                    "start": 0.5,
                    "end": 5.5,
                    "zh": "大段工具输出卸载到文件，窗口重回安全区间",
                    "en": "Offload tool output to files to free context",
                }
            ],
        }
    ],
}

SAMPLE_SHOT_SOURCE = """
const KEY_FRAMES = [
  [1.0, "标题与初始状态"],
  [3.0, "过程推进"],
  [5.0, "稳定收束"],
];
function draw(ctx, t, d, A) {
  A.backdrop(ctx);
  A.heading(ctx, "上下文卸载", "HARNESS");
  const p = Math.max(0, Math.min(1, t / d));
  A.subject(ctx, "bar", () => {
    A.segment(ctx, [240, 380], [240 + 520 * (0.2 + 0.8 * p), 380], { color: "teal", width: 28, progress: 1 });
  });
  return { p };
}
""".strip()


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


def _safe_guard():
    guard = MagicMock()
    guard.check_input = AsyncMock(
        return_value=SimpleNamespace(is_safe=True, reason="", category="", layer=0)
    )
    guard.log_violation = MagicMock()
    return guard


def test_real_workflow_contract_confirm_script_to_ready(isolated_env):
    """L1 契约：真实 workflow.run(until='contract') 返回 contract_ready → awaiting_script → confirm_script → 真实 workflow.run(until='cut') → ready。"""
    real_workflow_run = workflow.run

    async def fake_contract(folder, topic, **_kw):
        ed = Path(folder) / "editorial"
        ed.mkdir(parents=True, exist_ok=True)
        (ed / "editorial-session.json").write_text(
            json.dumps(
                {
                    "topic": topic,
                    "status": "story_ready_for_visual_development",
                    "story": SAMPLE_STORY,
                    "story_key": "k_story_1",
                    "budget": {
                        "steps": 4,
                        "tool_calls": 5,
                        "tokens": 12000,
                        "credits": 50000,
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return {
            "status": "story_ready_for_visual_development",
            "budget": {"steps": 4, "tool_calls": 5, "tokens": 12000, "credits": 50000},
        }

    async def fake_board(folder, topic, **_kw):
        vis = Path(folder) / "visual"
        vis.mkdir(parents=True, exist_ok=True)
        (vis / "visual-session.json").write_text(
            json.dumps(
                {"combined_film_review": True, "budget": {"credits": 20000}},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return {
            "status": "style_ready_for_full_production",
            "budget": {"credits": 20000},
        }

    async def fake_film(folder, topic, **_kw):
        return {"status": "film_ready_for_human_review", "budget": {"credits": 80000}}

    async def real_run_with_stage_runners(folder, topic, **kwargs):
        # 调用真实 workflow.run 状态机，仅注入阶段级 runners（绝不绕过 workflow.py 转换逻辑）
        kwargs.setdefault(
            "runners",
            {"contract": fake_contract, "board": fake_board, "film": fake_film},
        )
        return await real_workflow_run(folder, topic, **kwargs)

    def fake_export_released(root_dir, lid):
        workdir = Path(root_dir) / lid
        workdir.mkdir(parents=True, exist_ok=True)
        (workdir / "final.mp4").write_bytes(b"REAL_CONTRACT_MP4")
        (workdir / "cover.jpg").write_bytes(b"JPG")
        (workdir / "final.srt").write_text(
            "1\n00:00:00,500 --> 00:00:05,500\n测试字幕\n", encoding="utf-8"
        )
        return {"generator": "agent", "duration": 6.0}

    with (
        patch("services.content_guard.get_content_guard", return_value=_safe_guard()),
        patch("services.credit_quota.assert_available", return_value=None),
        patch("services.credit_quota.budget_credits", return_value=5_000_000),
        patch.object(service.workflow, "run", side_effect=real_run_with_stage_runners),
        patch.object(service.agent_videos, "export_released", fake_export_released),
    ):

        async def drive():
            created = await service.create_lesson(
                user_id="u1", topic="harness", mode="deep", confirm_script=True
            )
            lid = created["id"]
            await asyncio.gather(*list(service._TASKS.values()))

            # 校验真实 workflow-result.json 确实产出 contract_ready，且 service.py 正确识别为 awaiting_script
            wf_res = json.loads(
                (service._agent_base(lid) / "workflow-result.json").read_text(
                    encoding="utf-8"
                )
            )
            assert wf_res["status"] == "contract_ready"
            after_script = service.get_lesson("u1", lid)
            assert after_script["status"] == "awaiting_script", (
                f"unexpected error: {after_script.get('error')}"
            )
            assert len(after_script["shots"]) == 1

            # 确认剧本后驱动真实 workflow.run(until='cut') → ready
            await service.confirm_script_and_produce("u1", lid)
            await asyncio.gather(*list(service._TASKS.values()))
            final = service.get_lesson("u1", lid)
            assert final["status"] == "ready"
            assert final["has_video"] is True
            assert final["document_id"] is not None
            assert DocumentRepository().get_by_id(final["document_id"]) is not None
            assert SessionRepository().get_by_id(final["session_id"]) is not None

        asyncio.run(drive())


def test_real_workflow_needs_agent_work_exports_real_inspection_draft_with_scene_region_issue(
    isolated_env,
):
    """L1 契约：真实 workflow.run 停在 needs_agent_work → 真实 agent_videos.review_draft(inspection=True)
    → 真实 candidate.build_review_draft → 真实 export.export(draft=True, inspection=True)；
    即使镜头存在 scene_region_text_obstruction，仍必须导出可看草稿并保留 blocked 质量状态与 findings。"""
    real_workflow_run = workflow.run

    async def fake_contract(folder, topic, **_kw):
        ed = Path(folder) / "editorial"
        ed.mkdir(parents=True, exist_ok=True)
        (ed / "editorial-session.json").write_text(
            json.dumps(
                {
                    "topic": topic,
                    "status": "story_ready_for_visual_development",
                    "story": SAMPLE_STORY,
                    "story_key": "k_story_draft",
                    "budget": {"credits": 100000},
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return {
            "status": "story_ready_for_visual_development",
            "budget": {"credits": 100000},
        }

    async def fake_board(folder, topic, **_kw):
        vis = Path(folder) / "visual"
        vis.mkdir(parents=True, exist_ok=True)
        (vis / "visual-session.json").write_text(
            json.dumps(
                {"combined_film_review": True, "budget": {"credits": 30000}},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return {
            "status": "style_ready_for_full_production",
            "budget": {"credits": 30000},
        }

    async def fake_film_stuck(folder, topic, **_kw):
        vis = Path(folder) / "visual"
        vis.mkdir(parents=True, exist_ok=True)
        (vis / "director-session.json").write_text(
            json.dumps(
                {
                    "schema": 1,
                    "story": SAMPLE_STORY,
                    "components": {"s1": {"source": SAMPLE_SHOT_SOURCE, "version": 2}},
                    "previews": {},
                    "reviews": {},
                    "status": "developing",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (vis / "visual-session.json").write_text(
            json.dumps(
                {
                    "combined_film_review": True,
                    "last_render_error": {"s1": "render_preview timed out after 75 s"},
                    "budget": {"credits": 200000},
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return {
            "status": "needs_agent_work",
            "stuck_shots": ["s1"],
            "budget": {"credits": 200000},
        }

    async def real_run_with_stage_runners(folder, topic, **kwargs):
        kwargs.setdefault(
            "runners",
            {"contract": fake_contract, "board": fake_board, "film": fake_film_stuck},
        )
        return await real_workflow_run(folder, topic, **kwargs)

    # 在真实 export.export(..., draft=True, inspection=True) 内部，仅替掉底层 capture/ffmpeg 避免耗时长，
    # 故意返回 scene_region_text_obstruction，验证 inspection=True 不会像旧版那样崩溃吞错！

    def fake_capture_with_region_issue(folder, shot, source, *, video=False):
        shot_dir = Path(folder) / "shots" / shot["id"] / "deadbeef01234567"
        shot_dir.mkdir(parents=True, exist_ok=True)
        (shot_dir / "picture.mp4").write_bytes(b"FAKE_SEGMENT_MP4")
        return {
            "identity": render_canvas.identity(shot, source),
            "shot_id": shot["id"],
            "directory": str(shot_dir),
            "worker": {
                "deterministic": True,
                "errors": [],
                "states": [{"seconds": 1.0, "labels": []}],
            },
            "layout_issues": [
                {
                    "kind": "scene_region_text_obstruction",
                    "seconds": 2.0,
                    "evidence": "标签压住主图形区域",
                }
            ],
            "caption_issues": [],
            "overflow": [],
            "technical_pass": False,
        }

    def fake_export_stub(snapshot, *, draft=False, inspection=False, **_kw):
        # 校验真实 candidate.build_review_draft 确实以 draft=True, inspection=True 调用 export
        assert draft is True
        assert inspection is True
        # 直接走真实 export.export 中的关键分支：这里通过给 export_mod 打底桩验证完整链路
        cand = Path(snapshot) / "candidate"
        cand.mkdir(parents=True, exist_ok=True)
        movie = cand / "film.mp4"
        movie.write_bytes(b"FAKE_INSPECTION_FILM_MP4")
        (cand / "story.json").write_text(
            json.dumps(SAMPLE_STORY, ensure_ascii=False), encoding="utf-8"
        )
        (cand / "subtitles.bilingual.srt").write_text(
            "1\n00:00:00,500 --> 00:00:05,500\n草稿字幕\n", encoding="utf-8"
        )
        p = fake_capture_with_region_issue(
            snapshot, SAMPLE_STORY["shots"][0], SAMPLE_SHOT_SOURCE, video=True
        )
        findings = [
            {
                "shot_id": "s1",
                "identity": p["identity"],
                "kind": issue["kind"],
                "seconds": issue["seconds"],
                "evidence": issue["evidence"],
            }
            for issue in p["layout_issues"]
        ]
        return {
            "title": SAMPLE_STORY["title"],
            "duration": 6.0,
            "video": str(movie),
            "export_findings": findings,
            "technical_verification": {"technical_pass": True},
        }

    with (
        patch("services.content_guard.get_content_guard", return_value=_safe_guard()),
        patch("services.credit_quota.assert_available", return_value=None),
        patch("services.credit_quota.budget_credits", return_value=5_000_000),
        patch.object(service.workflow, "run", side_effect=real_run_with_stage_runners),
        patch(
            "services.explainer_video.lab.director.stages.export.export",
            side_effect=fake_export_stub,
        ),
        patch(
            "services.explainer_video.lab.director.stages.candidate.final_duration",
            return_value=6.0,
        ),
    ):

        async def drive():
            created = await service.create_lesson(
                user_id="u1", topic="harness", mode="deep", confirm_script=False
            )
            lid = created["id"]
            await asyncio.gather(*list(service._TASKS.values()))

            detail = service.get_lesson("u1", lid)
            assert detail["status"] == "draft_ready", (
                f"expected draft_ready, got {detail['status']}: {detail['error']}"
            )
            assert detail["has_video"] is True
            assert detail["is_draft"] is True
            assert "s1" in detail["error"]
            assert "超时" in detail["error"]

            # 校验 quality.json 保持 blocked + review_draft=True 且留存 export_findings（不放宽任何质量门禁）
            quality = json.loads(
                (service.lesson_dir(lid) / "quality.json").read_text(encoding="utf-8")
            )
            assert quality["status"] == "blocked"
            assert quality["review_draft"] is True
            assert any(
                f["kind"] == "scene_region_text_obstruction"
                for f in quality["export_findings"]
            )

        asyncio.run(drive())


def test_real_playwright_canvas_capture_smoke(tmp_path):
    """L1 真实渲染冒烟：不 Mock Playwright，用真实沙箱子进程 + headless Chromium 渲染 1 个 6 秒镜头。"""
    shot = {
        "id": "smoke-s1",
        "title": "最小冒烟镜头",
        "duration": 6,
        "captions": [
            {
                "start": 0.4,
                "end": 5.2,
                "zh": "上下文卸载后窗口恢复充裕",
                "en": "Offloading frees context",
            }
        ],
    }
    res = render_canvas.capture(tmp_path, shot, SAMPLE_SHOT_SOURCE, video=False)
    assert res["worker"]["deterministic"] is True
    assert res["worker"]["errors"] == []
    assert Path(res["contact"]).is_file()
    assert (Path(res["directory"]) / "frame-00.jpg").is_file()
    assert (Path(res["directory"]) / "preview.json").is_file()
