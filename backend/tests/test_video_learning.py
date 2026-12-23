"""个性化视频学习（Video Learning）端到端确定性回归测试。

覆盖：
1. 因材施教画像构建（千人千面：不同画像/知识大脑产出不同 audience_prior 与切入策略）
2. EditorialSession 读取 learner-video-task.json（quick/deep 档位与个性化上下文）
3. 灰度开关与白名单鉴权
4. 完整生命周期（创建 → 剧本确认/修改 → 出片/草稿降级 → 逐镜意见返修 → 观看记录）
5. 全站数据打通（[AI视频] 会话、explainer_video 文档、知识大脑节点、Learning Map 证据、L2 画像反哺、study_logs、媒体鉴权）
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import config
import database
from dependencies import get_current_user
from models.node import NodeCreate
from repositories import (
    DocumentRepository,
    NodeRepository,
    ProfileFactRepository,
    ProfileOverviewRepository,
    SessionRepository,
)
from routers import video_learning as vl_router
from services.explainer_video.lab.director.stages.editorial import EditorialSession
from services.video_learning import access, learner_context, repo, service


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

    database.init_db()
    with database.get_db() as conn:
        for uid, name, email in (
            ("u1", "研究生甲", "grad@example.com"),
            ("u2", "初中生乙", "junior@example.com"),
        ):
            conn.execute(
                "INSERT OR IGNORE INTO users (id, name, email, password_hash, preferences, created_at) "
                "VALUES (?, ?, ?, '', '{}', datetime('now'))",
                (uid, name, email),
            )
    service._TASKS.clear()
    service._SEM = None
    yield tmp_path
    service._TASKS.clear()


def test_different_learners_get_distinct_personalized_profiles(isolated_env):
    """同一主题「梯度」，研究生与初中生得到完全不同的先验起点、已掌握跳步与讲解风格。"""
    facts = ProfileFactRepository()
    overviews = ProfileOverviewRepository()
    nodes = NodeRepository()

    # 用户 u1：熟悉微积分/偏导的研究生，偏好硬核推导
    facts.upsert_candidate(
        "u1",
        category="basic",
        key="education",
        value="计算机方向研究生，熟悉线性代数与多元微积分",
        evidence_type="explicit",
        confidence=0.95,
        importance=0.9,
    )
    overviews.upsert(
        "u1", learning_level="研究生水平", dialogue_preference="直接给数学定义与推导"
    )
    n1 = nodes.create(
        "u1",
        NodeCreate(
            title="偏导数",
            description="多元函数对单个变量求导",
            tags=["微积分", "梯度"],
        ),
    )
    with database.get_db() as conn:
        conn.execute("UPDATE nodes SET mastery_level=0.9 WHERE id=?", (n1.id,))

    # 用户 u2：刚开始接触斜率与导数的中学生，偏好直观类比
    facts.upsert_candidate(
        "u2",
        category="basic",
        key="education",
        value="初三学生，刚接触函数图像与斜率",
        evidence_type="explicit",
        confidence=0.95,
        importance=0.9,
    )
    overviews.upsert(
        "u2", learning_level="初中高年级", dialogue_preference="多用生活比喻和画面演示"
    )
    n2 = nodes.create(
        "u2",
        NodeCreate(
            title="导数与切线斜率", description="函数变化率", tags=["梯度", "斜率"]
        ),
    )
    with database.get_db() as conn:
        conn.execute("UPDATE nodes SET mastery_level=0.25 WHERE id=?", (n2.id,))

    p1 = learner_context.build_learner_profile(
        "u1", "梯度为什么指向最陡方向", mode="quick", style="rigorous"
    )
    p2 = learner_context.build_learner_profile(
        "u2", "梯度为什么指向最陡方向", mode="quick", style="intuitive"
    )

    assert "偏导数" in p1["audience_prior"]
    assert "研究生" in p1["audience_prior"]
    assert "硬核推导优先" in p1["preferred_style"]

    assert "导数与切线斜率" in p2["audience_prior"]
    assert "初中" in p2["audience_prior"]
    assert "直观类比优先" in p2["preferred_style"]
    assert p1["audience_prior"] != p2["audience_prior"]


def test_editorial_session_loads_learner_task_and_quick_production_limits(tmp_path):
    agent_dir = tmp_path / "agent"
    agent_dir.mkdir()
    (agent_dir / "learner-video-task.json").write_text(
        json.dumps(
            {
                "schema": 1,
                "topic": "梯度",
                "mode": "quick",
                "production": {"film_seconds": [45, 65], "shots": [3, 4]},
                "learner_profile": {
                    "audience_prior": "已掌握导数与向量点积",
                    "preferred_style": "硬核推导优先",
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    ed = EditorialSession(agent_dir / "editorial", "梯度")
    assert ed.state["production"]["film_seconds"] == [45, 65]
    assert ed.state["production"]["shots"] == [3, 4]
    assert ed.state["learner_profile"]["audience_prior"] == "已掌握导数与向量点积"
    assert ed.state["combined_film_review"] is True


def test_grayscale_access_control(isolated_env, monkeypatch):
    monkeypatch.setenv("VIDEO_LEARNING_ENABLED", "false")
    ok, _ = access.can_access("u1")
    assert ok is False

    monkeypatch.setenv("VIDEO_LEARNING_ENABLED", "true")
    monkeypatch.setenv("VIDEO_LEARNING_ALLOWLIST", "u1,vip@example.com")
    assert access.can_access("u1")[0] is True
    assert access.can_access("u2")[0] is False

    monkeypatch.setenv("VIDEO_LEARNING_ALLOWLIST", "junior@example.com")
    assert access.can_access("u2")[0] is True
    assert access.can_access("u1")[0] is False

    monkeypatch.delenv("VIDEO_LEARNING_ALLOWLIST", raising=False)
    assert access.can_access("u1")[0] is True
    assert access.can_access("u2")[0] is True


def test_full_user_video_lifecycle_and_sitewide_data_integration(
    isolated_env, monkeypatch
):
    """完整链路：创建(先确认剧本) → 修订剧本(反哺画像) → 确认制作 → 登记文档/节点/证据 → 媒体鉴权 → 观看记账。"""
    monkeypatch.setenv("VIDEO_LEARNING_ENABLED", "true")
    monkeypatch.delenv("VIDEO_LEARNING_ALLOWLIST", raising=False)

    safe_guard = MagicMock()
    safe_guard.check_input = AsyncMock(
        return_value=SimpleNamespace(is_safe=True, reason="", category="", layer=0)
    )
    safe_guard.log_violation = MagicMock()

    sample_story = {
        "title": "梯度：为何指向最陡上坡",
        "logline": "用方向导数与点积几何直观解释梯度方向。",
        "narrative_design": {
            "audience_prior": "已掌握导数与向量基础",
            "central_question": "为什么梯度方向上升最快？",
        },
        "learning_goals": [
            {
                "id": "g1",
                "question": "方向导数是什么？",
                "takeaway": "沿单位向量方向的变化率",
            },
            {
                "id": "g2",
                "question": "为何沿梯度最大？",
                "takeaway": "由点积余弦在夹角为0时取最大",
            },
        ],
        "teaching_model": {
            "quantities": [
                {"id": "grad_f", "meaning": "梯度向量", "unit": "dimensionless"},
                {"id": "dir_deriv", "meaning": "方向导数", "unit": "dimensionless"},
            ]
        },
        "shots": [
            {
                "id": "s1",
                "title": "山坡与等高线",
                "duration": 18,
                "new_understanding": "把二元函数看成地形高度",
                "captions": [
                    {
                        "start": 0.5,
                        "end": 6.0,
                        "zh": "站在山坡上，往哪走最陡？",
                        "en": "Which way is steepest?",
                    }
                ],
            },
            {
                "id": "s2",
                "title": "点积决定上升速度",
                "duration": 22,
                "new_understanding": "方向导数等于梯度与单位方向的点积",
                "captions": [
                    {
                        "start": 0.5,
                        "end": 7.0,
                        "zh": "夹角为零时余弦最大",
                        "en": "Cosine peaks at zero angle",
                    }
                ],
            },
        ],
    }

    async def fake_workflow_run(
        base,
        topic,
        *,
        until=None,
        report=None,
        limits=None,
        user_id=None,
        moderate=None,
        **_kw,
    ):
        assert user_id == "u1"
        ed_dir = Path(base) / "editorial"
        ed_dir.mkdir(parents=True, exist_ok=True)
        (ed_dir / "editorial-session.json").write_text(
            json.dumps(
                {"story": sample_story, "budget": {"credits": 120000}},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        if until == "contract":
            if report:
                report("agent_story", 1.0, "剧本就绪")
            return {"status": "contract_ready", "stage": "contract"}
        if report:
            report("agent_film", 1.0, "逐镜完成")
        return {"status": "film_ready_for_human_review"}

    def fake_export_released(root_dir, lid):
        workdir = Path(root_dir) / lid
        workdir.mkdir(parents=True, exist_ok=True)
        (workdir / "final.mp4").write_bytes(b"FAKE_MP4_STREAM")
        (workdir / "cover.jpg").write_bytes(b"FAKE_JPG")
        (workdir / "final.srt").write_text(
            "1\n00:00:00,500 --> 00:00:06,000\n站在山坡上\n", encoding="utf-8"
        )
        return {"generator": "agent", "duration": 40.0}

    app = FastAPI()
    app.include_router(vl_router.router)
    current_uid = {"v": "u1"}
    app.dependency_overrides[get_current_user] = lambda: current_uid["v"]

    with (
        patch("services.content_guard.get_content_guard", return_value=safe_guard),
        patch("services.credit_quota.assert_available", return_value=None),
        patch("services.credit_quota.budget_credits", return_value=5_000_000),
        patch.object(service.workflow, "run", fake_workflow_run),
        patch.object(service.agent_videos, "export_released", fake_export_released),
    ):

        async def drive():
            # 1. 创建（开启先确认剧本）
            created = await service.create_lesson(
                user_id="u1",
                topic="梯度为什么指向最陡方向",
                mode="deep",
                style="intuitive",
                confirm_script=True,
            )
            lid = created["id"]
            sid = created["session_id"]
            await asyncio.gather(*list(service._TASKS.values()))

            # 验证会话融入学习历史（[AI视频] 前缀）
            sess = SessionRepository().get_by_id(sid)
            assert sess is not None and sess.title.startswith("[AI视频]")

            # 验证停在 awaiting_script，且剧本完整可读
            after_script = service.get_lesson("u1", lid)
            assert after_script["status"] == "awaiting_script"
            assert len(after_script["shots"]) == 2

            # 2. 用户提剧本修改意见 → 反哺 L2 画像
            await service.revise_script("u1", lid, "第2镜不要跳过点积推导，画清楚夹角")
            await asyncio.gather(*list(service._TASKS.values()))
            prefs = [
                f["value"]
                for f in ProfileFactRepository().list_active("u1")
                if f["source_ref"] == "video_learning_feedback"
            ]
            assert any("点积推导" in p for p in prefs)

            # 3. 确认剧本 → 自动完成出片 + 文档登记 + 知识大脑沉淀
            await service.confirm_script_and_produce("u1", lid)
            await asyncio.gather(*list(service._TASKS.values()))

            final = service.get_lesson("u1", lid)
            assert final["status"] == "ready"
            assert final["has_video"] is True
            assert final["document_id"] is not None
            assert len(final["node_ids"]) >= 2

            # 验证 documents 表已登记 explainer_video 产物
            doc = DocumentRepository().get_by_id(final["document_id"])
            assert doc is not None
            assert doc.file_type == "explainer_video"
            assert doc.generated_from_session_id == sid
            assert len(doc.node_ids) >= 2

            # 验证 Learning Map 写入了 source_type='video' 证据
            with database.get_db() as conn:
                ev_count = conn.execute(
                    "SELECT count(*) FROM learning_evidence WHERE user_id='u1' AND source_type='video'"
                ).fetchone()[0]
            assert ev_count >= 1
            return lid, sid

        lid, sid = asyncio.run(drive())

        # 4. 通过 FastAPI TestClient 验证接口、按 session 查询、观看热力图、以及媒体流鉴权
        with TestClient(app) as client:
            by_sess = client.get(f"/api/video-learning/by-session/{sid}")
            assert by_sess.status_code == 200
            detail = by_sess.json()
            assert detail["id"] == lid
            assert detail["video_url"]

            # 无鉴权直接访问媒体 → 401
            assert (
                client.get(f"/api/video-learning/{lid}/media/video").status_code == 401
            )

            # 合法签名 media_token → 200 且返回 MP4 内容
            resp = client.get(detail["video_url"])
            assert resp.status_code == 200
            assert resp.content == b"FAKE_MP4_STREAM"

            # 另一用户 u2 访问 u1 的任务 → 404
            current_uid["v"] = "u2"
            assert client.get(f"/api/video-learning/{lid}").status_code == 404

            # 切回 u1 记录观看完成 → 写入 study_logs
            current_uid["v"] = "u1"
            wc = client.post(
                f"/api/video-learning/{lid}/watch-complete", json={"minutes": 5}
            )
            assert wc.status_code == 200
            assert wc.json()["minutes"] == 5
            with database.get_db() as conn:
                logs = conn.execute(
                    "SELECT minutes FROM study_logs WHERE user_id='u1' AND session_id=?",
                    (sid,),
                ).fetchall()
            assert any(r[0] == 5 for r in logs)


def test_profile_summary_concise_and_filters_unrelated_weak_nodes(isolated_env):
    """长段 learning_level 必须压缩后再进 summary_lines；无关薄弱节点不得混入重点突破；支持关闭历史画像或自定义背景。"""
    overviews = ProfileOverviewRepository()
    nodes = NodeRepository()
    long_level = (
        "当前学段为初中，但学习内容明显超前。已具备平面几何、射影几何（了解无穷远点）、"
        "极限与微积分基础，尚未学无穷级数；系统统计显示整体掌握度极低（平均0.09，200个知识点全部处于薄弱态）。"
    )
    overviews.upsert("u1", learning_level=long_level)
    n_unrelated = nodes.create(
        "u1",
        NodeCreate(
            title="插件可随时挂载与卸载",
            description="系统架构插件生命周期",
            tags=["架构"],
        ),
    )
    n_related_weak = nodes.create(
        "u1",
        NodeCreate(
            title="傅立叶正变换", description="频域积分表示", tags=["傅立叶变换"]
        ),
    )
    n_related_unassessed = nodes.create(
        "u1",
        NodeCreate(
            title="离散傅立叶变换", description="有限点频谱采样", tags=["傅立叶变换"]
        ),
    )
    with database.get_db() as conn:
        # 仅 n_related_weak 有真实复习/测验记录，才归为实测薄弱；未测验的归为 explored_concepts
        conn.execute(
            "UPDATE nodes SET mastery_level=0.1, repetitions=1, last_review_at='2026-12-01' WHERE id=?",
            (n_related_weak.id,),
        )
        conn.execute(
            "UPDATE nodes SET mastery_level=0.1, repetitions=0, last_review_at=NULL WHERE id IN (?, ?)",
            (n_unrelated.id, n_related_unassessed.id),
        )

    prof = learner_context.build_learner_profile(
        "u1", "傅立叶变换", mode="quick", style="auto"
    )
    # 仅保留相关实测薄弱节点，无关节点与未测验节点不得混入 weak_concepts
    weak_titles = [w["title"] for w in prof["weak_concepts"]]
    explored_titles = [e["title"] for e in prof["explored_concepts"]]
    assert "傅立叶正变换" in weak_titles
    assert "离散傅立叶变换" not in weak_titles
    assert "离散傅立叶变换" in explored_titles
    assert "插件可随时挂载与卸载" not in weak_titles
    assert "插件可随时挂载与卸载" not in explored_titles
    # 前端展示摘要必须简短可读，不得把 100+ 字整段塞进标签
    level_chips = [
        line for line in prof["summary_lines"] if line.startswith("水平适配：")
    ]
    assert len(level_chips) == 1
    assert len(level_chips[0]) <= 52

    # 关闭历史画像 + 自定义背景时，不得再带入历史“初中”标签
    prof_custom = learner_context.build_learner_profile(
        "u1",
        "傅立叶变换",
        mode="quick",
        style="auto",
        use_profile=False,
        custom_background="本科工科背景，熟悉微积分",
    )
    assert "初中" not in prof_custom["audience_prior"]
    assert "本科工科背景" in prof_custom["audience_prior"]
    assert any(
        "本次背景：本科工科背景" in line for line in prof_custom["summary_lines"]
    )


def test_needs_agent_work_uses_inspection_draft_and_recovery_actions(
    isolated_env, monkeypatch
):
    """12-03 回归：needs_agent_work 且已有镜头源码时应以 inspection=True 导出草稿；失败时提供准确诊断、断点续跑与免费导草稿。"""
    monkeypatch.setenv("VIDEO_LEARNING_ENABLED", "true")
    monkeypatch.delenv("VIDEO_LEARNING_ALLOWLIST", raising=False)

    safe_guard = MagicMock()
    safe_guard.check_input = AsyncMock(
        return_value=SimpleNamespace(is_safe=True, reason="", category="", layer=0)
    )
    safe_guard.log_violation = MagicMock()

    sample_story = {
        "title": "傅立叶变换直观拆解",
        "logline": "旋转指针停住单一频率。",
        "shots": [
            {
                "id": "spin-freeze",
                "title": "停住旋转指针",
                "duration": 15,
                "captions": [],
            },
        ],
    }

    def _seed_visual_files(base: Path, *, with_timeout: bool = True):
        ed_dir = base / "editorial"
        vis_dir = base / "visual"
        ed_dir.mkdir(parents=True, exist_ok=True)
        vis_dir.mkdir(parents=True, exist_ok=True)
        (ed_dir / "editorial-session.json").write_text(
            json.dumps(
                {"story": sample_story, "budget": {"credits": 300000}},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (vis_dir / "director-session.json").write_text(
            json.dumps(
                {
                    "components": {
                        "spin-freeze": {
                            "source": "function draw(ctx,t,d,A){ return {}; }"
                        }
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        if with_timeout:
            (vis_dir / "visual-session.json").write_text(
                json.dumps(
                    {
                        "render_timeouts": {"spin-freeze": 3},
                        "technical_failures": {
                            "spin-freeze": {"count": 1, "identities": []}
                        },
                        "last_render_error": {
                            "spin-freeze": "render_preview timed out after 75 s (timeout 3 for spin-freeze)"
                        },
                        "budget": {"credits": 600000},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

    seen_inspection = []
    observed_timeouts_on_run = []

    def fake_review_draft(root_dir, lid, *, inspection=False, **_kw):
        seen_inspection.append(inspection)
        assert inspection is True, (
            "必须以 inspection=True 导出草稿，否则会被 scene_region 挡住并吞掉"
        )
        workdir = Path(root_dir) / lid
        workdir.mkdir(parents=True, exist_ok=True)
        (workdir / "final.mp4").write_bytes(b"FAKE_DRAFT_MP4")
        return {"generator": "agent", "review_draft": True, "duration": 15.0}

    async def fake_workflow_stuck(base, topic, **_kw):
        vis_path = Path(base) / "visual" / "visual-session.json"
        if vis_path.is_file():
            existing = json.loads(vis_path.read_text(encoding="utf-8"))
            observed_timeouts_on_run.append(
                (existing.get("render_timeouts"), existing.get("technical_failures"))
            )
        _seed_visual_files(Path(base))
        return {"status": "needs_agent_work", "stuck_shots": ["spin-freeze"]}

    with (
        patch("services.content_guard.get_content_guard", return_value=safe_guard),
        patch("services.credit_quota.assert_available", return_value=None),
        patch("services.credit_quota.budget_credits", return_value=5_000_000),
        patch.object(service.workflow, "run", fake_workflow_stuck),
        patch.object(service.agent_videos, "review_draft", fake_review_draft),
    ):

        async def drive():
            created = await service.create_lesson(
                user_id="u1", topic="傅立叶变换", mode="deep"
            )
            lid = created["id"]
            await asyncio.gather(*list(service._TASKS.values()))
            detail = service.get_lesson("u1", lid)
            assert detail["status"] == "draft_ready"
            assert detail["has_video"] is True
            assert detail["has_shot_sources"] is True
            assert seen_inspection == [True]
            assert "spin-freeze" in detail["error"]
            assert "超时" in detail["error"]

            # 模拟历史已失败任务：验证免费导草稿 + 断点续跑会清理 render_timeouts
            repo.update(lid, status="failed", error="旧失败原因")
            await service.export_draft_lesson("u1", lid)
            await asyncio.gather(*list(service._TASKS.values()))
            assert service.get_lesson("u1", lid)["status"] == "draft_ready"

            repo.update(lid, status="failed", error="旧失败原因")
            await service.resume_lesson("u1", lid)
            await asyncio.gather(*list(service._TASKS.values()))
            # resume_lesson 在启动 workflow.run 前必须已清空超时计数器与技术失败计数
            assert observed_timeouts_on_run == [({}, {})]

        asyncio.run(drive())


def test_sandbox_run_isolated_kills_child_process_group_on_timeout(tmp_path):
    """超时时必须连同子进程组一并清理，不能留下后台孤儿进程持续抢占 CPU。"""
    import os
    import subprocess
    import sys
    import time

    from services.explainer_video.lab.director.render.sandbox import run_isolated

    pid_file = tmp_path / "child.pid"
    script = (
        "import subprocess, sys, time\n"
        "from pathlib import Path\n"
        f"p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"Path({str(pid_file)!r}).write_text(str(p.pid))\n"
        "time.sleep(60)\n"
    )
    with pytest.raises(subprocess.TimeoutExpired):
        run_isolated(
            [sys.executable, "-c", script],
            input_text="",
            timeout=0.6,
            env={"PATH": os.getenv("PATH", "/usr/bin:/bin")},
            cwd=tmp_path,
        )
    assert pid_file.is_file()
    child_pid = int(pid_file.read_text().strip())
    # 等待内核回收 SIGKILL 的子进程
    deadline = time.monotonic() + 2.0
    alive = True
    while time.monotonic() < deadline:
        try:
            os.kill(child_pid, 0)
            time.sleep(0.05)
        except ProcessLookupError:
            alive = False
            break
    assert alive is False, f"child process {child_pid} survived parent TimeoutExpired"


def test_user_about_overrides_stale_middle_school_overview_immediately(isolated_env):
    """回归：用户在「关于我」填写「AI方向博士生」后，视频学习与全站画像都必须立刻以自填背景为准，压制历史「初中」推断。"""
    from models.user import UserAbout
    from services.profile_service import ProfileMemoryService
    from services.user_service import UserService

    facts = ProfileFactRepository()
    overviews = ProfileOverviewRepository()

    # 模拟历史误判的旧事实与已编译 overview
    facts.upsert_candidate(
        "u1",
        category="basic",
        key="grade",
        value="初中阶段（学习初中平面几何）",
        evidence_type="explicit",
        confidence=0.9,
        importance=0.9,
        source_ref="consolidate",
    )
    overviews.upsert(
        "u1",
        overall_judgement="初中阶段但求知欲极强的自学者",
        learning_level="当前学段为初中，但学习内容明显超前。",
        dialogue_preference="多用生活类比",
    )

    # 场景 A：历史版本保存了 self_reported_background 但尚未触发新 sync（overview 仍是旧的）
    facts.upsert_candidate(
        "u1",
        category="basic",
        key="self_reported_background",
        value="AI方向博士生",
        evidence_type="explicit",
        confidence=1.0,
        importance=0.8,
        source_ref="user_about",
    )
    prof = learner_context.build_learner_profile(
        "u1", "傅立叶变换", mode="quick", style="auto"
    )
    assert "AI方向博士生" in prof["audience_prior"]
    assert "初中" not in prof["audience_prior"]
    assert any("学习背景：AI方向博士生" in line for line in prof["summary_lines"])
    assert not any("初中" in line for line in prof["summary_lines"])

    tutor_text = ProfileMemoryService().build_activated_profile_text("u1")
    assert "AI方向博士生" in tutor_text
    assert "初中" not in tutor_text

    # 场景 B：通过「关于我」保存时，自动归档冲突的 basic/grade 并立即刷新 overview
    UserService()._sync_user_info_to_profile(  # noqa: SLF001
        "u1",
        about=UserAbout(background="AI方向博士生", style="直入数学核心与代码直觉"),
    )
    active_basic_keys = {
        f["key"] for f in facts.list_active("u1") if f.get("category") == "basic"
    }
    assert "self_reported_background" in active_basic_keys
    assert "grade" not in active_basic_keys

    ov = overviews.get("u1")
    assert ov["learning_level"] == "AI方向博士生"
    assert "初中" not in (ov.get("overall_judgement") or "")
    assert ov["dialogue_preference"] == "直入数学核心与代码直觉"


def test_mastery_evidence_distinguishes_unassessed_from_verified_weak_sitewide(
    isolated_env,
):
    """全站回归（源头快照 + 自由对话/知识卡片工具 + 沉浸画像 + 视频学习）：未测验节点绝不得判为薄弱或拉低平均掌握度。"""
    from agents.tools.get_node import GetNodeTool
    from agents.tools.search_nodes import SearchNodesTool
    from services.profile_service import ProfileMemoryService

    facts = ProfileFactRepository()
    overviews = ProfileOverviewRepository()
    nodes = NodeRepository()

    facts.upsert_candidate(
        "u1",
        category="basic",
        key="self_reported_background",
        value="AI方向博士生",
        evidence_type="explicit",
        confidence=1.0,
        importance=0.95,
        source_ref="user_about",
    )

    n_unassessed = nodes.create(
        "u1",
        NodeCreate(
            title="黎曼猜想", description="非平凡零点分布在临界线", tags=["数论"]
        ),
    )
    n_verified_weak = nodes.create(
        "u1",
        NodeCreate(
            title="调和级数", description="发散级数经典例子", tags=["数论", "黎曼猜想"]
        ),
    )
    n_mastered = nodes.create(
        "u1",
        NodeCreate(
            title="复平面与解析延拓", description="复变函数延拓", tags=["黎曼猜想"]
        ),
    )
    with database.get_db() as conn:
        # 黎曼猜想：仅探索未测验（repetitions=0, last_review_at=NULL）
        conn.execute(
            "UPDATE nodes SET mastery_level=0.1, repetitions=0, last_review_at=NULL WHERE id=?",
            (n_unassessed.id,),
        )
        # 调和级数：有真实测验/复习低分
        conn.execute(
            "UPDATE nodes SET mastery_level=0.25, repetitions=2, last_review_at='2026-12-02' WHERE id=?",
            (n_verified_weak.id,),
        )
        # 复平面：已验证掌握
        conn.execute(
            "UPDATE nodes SET mastery_level=0.85, repetitions=3, last_review_at='2026-12-02' WHERE id=?",
            (n_mastered.id,),
        )

    # 1. 画像源头快照：average_mastery 仅统计已校验节点（(0.25+0.85)/2 = 0.55），未测验单独计数
    snap = overviews.build_source_snapshot("u1")
    k = snap["knowledge"]
    assert k["total_nodes"] == 3
    assert k["assessed_nodes"] == 2
    assert k["mastered_nodes"] == 1
    assert k["verified_weak_nodes"] == 1
    assert k["unassessed_nodes"] == 1
    assert k["average_mastery"] == 0.55
    assert [x["title"] for x in k["recent_weak_nodes"]] == ["调和级数"]
    assert [x["title"] for x in k["recent_unassessed_nodes"]] == ["黎曼猜想"]

    # 2. 自由对话 / 知识卡片工具：search_nodes 与 get_node 准确区分「已探索·未测验」与「实测薄弱」
    search_out = SearchNodesTool("u1").run(query="黎曼猜想", limit=5)
    assert "已探索·未测验" in search_out
    assert "勿当零基础" in search_out

    weak_search = SearchNodesTool("u1").run(query="调和级数", limit=5)
    assert "实测薄弱" in weak_search

    detail_json = json.loads(GetNodeTool("u1").run(node_id=n_unassessed.id))
    assert detail_json["mastery_status"] == "unassessed"
    assert "未测验" in detail_json["mastery_label"]

    # 3. 当用户全库 0 个实测薄弱时，ProfileMemoryService 与视频学习都会压制陈旧的「全薄弱/均为0」文案
    with database.get_db() as conn:
        conn.execute(
            "UPDATE nodes SET mastery_level=0.1, repetitions=0, last_review_at=NULL WHERE id=?",
            (n_verified_weak.id,),
        )
    overviews.upsert(
        "u1",
        learning_level="AI方向博士生",
        knowledge_scope="但知识图谱200个知识点无一标记掌握，复变函数、导数均为0",
        weakness_summary="基础知识掌握普遍薄弱（平均掌握度0.09，无已掌握节点）",
        source_snapshot=overviews.build_source_snapshot("u1"),
    )
    tutor_profile = ProfileMemoryService().build_activated_profile_text("u1")
    assert "AI方向博士生" in tutor_profile
    assert "均为0" not in tutor_profile
    assert "普遍薄弱" not in tutor_profile
    assert "未测验" in tutor_profile

    video_prof = learner_context.build_learner_profile(
        "u1", "黎曼猜想", mode="quick", style="auto"
    )
    assert video_prof["weak_concepts"] == []
    assert any(e["title"] == "黎曼猜想" for e in video_prof["explored_concepts"])
    assert "均为0" not in video_prof["audience_prior"]
    assert "普遍薄弱" not in video_prof["audience_prior"]
    assert "严禁把未测验当零基础" in video_prof["audience_prior"]
    assert any(
        line.startswith("曾接触（未测验）：") for line in video_prof["summary_lines"]
    )


def test_editorial_stuck_surfaces_real_diagnosis_and_resume_clears_poisoned_history(
    isolated_env, monkeypatch
):
    """12-04 回归：编剧在 set_teaching_model 陷入重复调用卡死时，应透出具体预检原因；续跑时清掉失败计数并归档污染的对话历史（保留已检索资料）。"""
    monkeypatch.setenv("VIDEO_LEARNING_ENABLED", "true")
    monkeypatch.delenv("VIDEO_LEARNING_ALLOWLIST", raising=False)

    safe_guard = MagicMock()
    safe_guard.check_input = AsyncMock(
        return_value=SimpleNamespace(is_safe=True, reason="", category="", layer=0)
    )
    safe_guard.log_violation = MagicMock()

    run_count = {"n": 0}
    observed_on_resume = {}

    async def fake_workflow_run(base, topic, *, until=None, **_kw):
        run_count["n"] += 1
        ed_dir = Path(base) / "editorial"
        ed_dir.mkdir(parents=True, exist_ok=True)
        ed_path = ed_dir / "editorial-session.json"
        hist_path = ed_dir / "editorial-history.json"
        if run_count["n"] == 1:
            ed_path.write_text(
                json.dumps(
                    {
                        "status": "needs_agent_work",
                        "sources": {
                            "s1": {"status": "read", "url": "https://example.com"}
                        },
                        "facts": {
                            "f1": {"claim": "Context compaction reduces token pressure"}
                        },
                        "tool_failure_streak": {
                            "set_teaching_model": {
                                "n": 4,
                                "error": "calculation calc_context_fill: relations failed: used=80 greater_or_equal 100=100",
                            }
                        },
                        "budget": {"credits": 250000},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            hist_path.write_text(
                json.dumps([{"role": "assistant", "content": "stuck"}]),
                encoding="utf-8",
            )
            return {
                "status": "needs_agent_work",
                "stage": "editorial",
                "final": {
                    "reason": "stuck",
                    "detail": "stopped: set_teaching_model failed 6 times",
                },
            }
        # 第二次（resume_lesson 触发）：验证已清 streak、归档旧 history、保留 sources/facts
        ed = json.loads(ed_path.read_text(encoding="utf-8"))
        observed_on_resume["streak"] = ed.get("tool_failure_streak")
        observed_on_resume["status"] = ed.get("status")
        observed_on_resume["sources"] = ed.get("sources")
        observed_on_resume["history_exists"] = hist_path.exists()
        observed_on_resume["archived_histories"] = list(
            ed_dir.glob("editorial-history.stuck-*.json")
        )
        ed["status"] = "story_ready_for_visual_development"
        ed["story"] = {
            "title": "AI Agent Harness 机制拆解",
            "shots": [
                {"id": "s1", "title": "上下文压缩", "duration": 15, "captions": []}
            ],
        }
        ed_path.write_text(json.dumps(ed, ensure_ascii=False), encoding="utf-8")
        return {"status": "contract_ready", "stage": "contract"}

    with (
        patch("services.content_guard.get_content_guard", return_value=safe_guard),
        patch("services.credit_quota.assert_available", return_value=None),
        patch("services.credit_quota.budget_credits", return_value=5_000_000),
        patch.object(service.workflow, "run", fake_workflow_run),
    ):

        async def drive():
            created = await service.create_lesson(
                user_id="u1", topic="harness", mode="deep", confirm_script=True
            )
            lid = created["id"]
            await asyncio.gather(*list(service._TASKS.values()))
            failed = service.get_lesson("u1", lid)
            assert failed["status"] == "failed"
            assert "数学模型数值预检未通过" in failed["error"]
            assert "calc_context_fill" in failed["error"]

            await service.resume_lesson("u1", lid)
            await asyncio.gather(*list(service._TASKS.values()))
            resumed = service.get_lesson("u1", lid)
            assert resumed["status"] == "awaiting_script"
            assert observed_on_resume["streak"] == {}
            assert observed_on_resume["status"] == "researching"
            assert "s1" in (observed_on_resume["sources"] or {})
            assert observed_on_resume["history_exists"] is False
            assert len(observed_on_resume["archived_histories"]) == 1

            # 场景：历史误判失败但剧本已过审，点击断点续跑直接 0 成本秒进 awaiting_script
            repo.update(lid, status="failed", error="旧状态误判")
            calls_before = run_count["n"]
            recovered = await service.resume_lesson("u1", lid)
            assert recovered["status"] == "awaiting_script"
            assert run_count["n"] == calls_before

        asyncio.run(drive())
