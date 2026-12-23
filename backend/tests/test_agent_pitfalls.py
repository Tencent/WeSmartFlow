"""视频 agent 防回归快速测试。

全部使用小型确定性样例：不联网、不调用模型、不读写生产数据库。
每个用例对应 test.md 里至少一次真实事故；新增事故必须先在这里补一个会失败的例子。
"""

import asyncio
import json
import os
import time
from types import SimpleNamespace

import pytest

from agent_core.agent.stuck import STOP_AT, StuckDetector
from services.daily_courses import agent_videos, video_state, videos
from services.explainer_video import VideoError
from services.explainer_video.lab.director.reviews import aesthetic_review, shot_review
from services.explainer_video.lab.director.stages import parallel, review_package
from services.explainer_video.lab.director.stages.session import contract_view
from services.explainer_video.lab.director.stages.tools.colours import colour_error
from services.explainer_video.lab.director.stages.tools.common import compact_attention
from services.explainer_video.lab.director.stages.tools.review import (
    PROVIDER_GIVE_UP,
    provider_exhausted,
    truncated_message,
)
from services.explainer_video.lab.director.checks.geometry import (
    check,
    composition_issues,
)


def _step(tool, message, ok=False):
    payload = {"ok": True, "next": "go"} if ok else {"ok": False, "error": message}
    return [(tool, {"n": 1}, json.dumps(payload, ensure_ascii=False))]


def _drive(detector, results):
    for result in results:
        _, stop = detector.observe(result)
        if stop:
            return stop
    return None


def _verdict(previous):
    return {
        "perception": {
            k: "x"
            for k in (
                "light_sources",
                "shadows",
                "rays_and_arrows",
                "contacts_and_scale",
            )
        },
        "observations": ["seen"],
        "physical_consistency": {"consistent": True, "evidence": "ok"},
        "viewer_takeaway": {
            "belief": "b",
            "correct": True,
            "evidence": "e",
            "fix_in": "captions",
        },
        "learner": {"can_follow": True, "missing_step": ""},
        "must_see": [{"index": 0, "visible": True, "seconds": "1", "evidence": "ev"}],
        "previous_blockers": previous,
        "issues": [],
        "pass": True,
    }


# 1. 失败计数：compound 曾有 8 次成功、零散失败，却被累计 6 次错误误杀。
def test_scattered_failures_do_not_kill_a_working_run():
    detector = StuckDetector()
    seq = [_step("record_fact", "quote not found")] * 3
    seq += [_step("record_fact", "ok", ok=True)]
    seq += [_step("record_fact", "quote not found")] * 3
    seq += [_step("record_fact", "ok", ok=True)]
    assert _drive(detector, seq) is None


def test_six_identical_failures_in_a_row_still_stop():
    detector = StuckDetector()
    stop = _drive(detector, [_step("patch_story", "patch changed nothing")] * STOP_AT)
    assert stop and "in a row" in stop


def test_sandbox_and_reviewer_outages_are_not_agent_failures():
    for message in (
        "_BrokerProtocolError: execution capability 已过期",
        "visual reviewer unavailable (provider error)",
    ):
        detector = StuckDetector()
        assert _drive(detector, [_step("render_preview", message)] * 8) is None
        assert detector.failures == {}


# 2. 失败阶梯：模型每次换引文，旧实现按参数计数，永远不给换策略提示。
def test_failure_ladder_fires_even_when_arguments_change():
    from services.explainer_video.lab.director.stages.editorial import EditorialTool

    class Session:
        def __init__(self):
            self.state = {"tool_calls": 0}
            self.lock = asyncio.Lock()

        def persist(self):
            pass

        def log(self, *args, **kwargs):
            pass

    def fn(**kwargs):
        raise ValueError(f"quote not found in source-x: {kwargs['quote']}")

    tool = EditorialTool(
        "record_fact", "record", {"quote": {"type": "string"}}, ["quote"], fn, Session()
    )

    async def run():
        rows = []
        for quote in ("第一段改写", "第二段改写", "第三段改写"):
            rows.append(
                json.loads([x async for x in tool.async_stream_run(quote=quote)][-1])
            )
        return rows

    rows = asyncio.run(run())
    assert "第 3 次同样的失败" in rows[2]["error"]
    assert "逐字片段" in rows[2]["error"]


# 3. 审片 JSON 边界：编出 index 9、漏答一条，都不能让整部片崩溃或被误放行。
def test_reviewer_invented_index_is_ignored_not_an_index_error():
    priors = [{"index": 0, "rule": "must_see:0", "evidence": "第一处"}]
    verdict = _verdict(
        [
            {"index": 0, "status": "fixed", "evidence": "ev"},
            {"index": 9, "status": "still_present", "evidence": "invented"},
        ]
    )
    out = shot_review.normalize(
        verdict, {"must_see": ["a"], "hard_failures": []}, priors
    )
    assert [row["status"] for row in out["previous_blockers"]] == ["fixed"]
    assert out["previous_blockers_unanswered"] == []


def test_reviewer_missing_answer_remains_blocked():
    priors = [
        {"index": 0, "rule": "must_see:0", "evidence": "第一处"},
        {"index": 1, "rule": "science", "evidence": "第二处"},
    ]
    out = shot_review.normalize(
        _verdict([{"index": 0, "status": "fixed", "evidence": "ev"}]),
        {"must_see": ["a"], "hard_failures": []},
        priors,
    )
    assert out["previous_blockers"][1]["status"] == "still_present"
    assert out["previous_blockers_unanswered"] == [1]
    assert not out["pass"]


def test_contract_never_exceeds_twelve_items():
    beats = [
        {"start": i, "end": i + 1, "see": f"第{i}个物体出现并标出名称和数值"}
        for i in range(20)
    ]
    shot = contract_view({"id": "s1", "duration": 20, "captions": [], "beats": beats})
    spec = shot_review.contract(
        shot, {"shots": [], "visual_bible": {}}, {"hard_failures": []}
    )
    assert len(spec["must_see"]) == shot_review.MAX_CONTRACT_ITEMS
    assert len(spec["must_see_windows"]) == shot_review.MAX_CONTRACT_ITEMS


# 4. 画布颜色：line/dot 会解析调色板，text/math 生吃颜色；常量写法也必须检查。
def test_colour_validation_knows_call_conventions_and_constants():
    assert "A.C.ink" in colour_error(
        'function draw(ctx,t,d,A){A.text(ctx,"x",0,0,20,"ink","center","sans");}'
    )
    assert colour_error('function draw(ctx,t,d,A){A.dot(ctx,1,1,3,"sun");}') == ""
    assert (
        colour_error('function draw(ctx,t,d,A){A.label(ctx,"x",0,0,{color:"ink"});}')
        == ""
    )
    assert "sunlight" in colour_error(
        'function draw(ctx,t,d,A){const SUN="sunlight";A.line(ctx,0,0,1,1,SUN,2);}'
    )


# 5. 几何：真实令牌悬空 15px；飞行块不能因未声明关系而被误伤。
def test_real_floating_token_and_flying_object():
    boxes = {
        "L73": [229.0, 519.0, 632.0, 522.0],
        "L85": [282.0, 474.0, 312.0, 504.0],
        "L114": [235.0, 465.0, 265.0, 495.0],
    }
    violations = check(
        [dict(a="L85", relation="on_top_of", b="L73")], boxes, seconds=6.5
    )
    assert len(violations) == 1 and "-15" in violations[0]["reason"]
    assert check([dict(a="L114", relation="above", b="L73")], boxes, seconds=6.5) == []


def test_composition_thresholds_match_real_frames():
    def frame(fraction, empty):
        return {
            "seconds": 3,
            "composition": {
                "subjects": [{"stage_fraction": fraction, "density": 0.2}],
                "largest_empty": {"fraction": empty},
            },
        }

    assert [x["kind"] for x in composition_issues([frame(0.348, 0.521)])] == [
        "empty_area"
    ]
    assert composition_issues([frame(0.322, 0.347)]) == []  # 已发布的 recall 不得误伤
    assert composition_issues([frame(0.256, 0.223)]) == []


# 6. 上下文与成片时效：payload 必须有上限，只有写入晚于渲染才算成片过期。
def test_open_findings_are_compact_and_capped():
    blocker = {"rule": "science", "seconds": 3, "evidence": "很长的证据" * 200}
    rows = [{"shot_id": "s1", "blockers": [blocker, blocker]} for _ in range(12)]
    compact = compact_attention(rows)
    assert len(compact) == 8
    assert all(len(row["evidence"]) <= 200 for row in compact)


def test_stale_film_requires_a_write_newer_than_the_render(tmp_path):
    rendered = tmp_path / "shot-a"
    rendered.mkdir()
    old = time.time() - 600
    os.utime(rendered, (old, old))
    director = SimpleNamespace(
        state={
            "components": {"s1": {}, "s2": {}},
            "previews": {
                "s1": {"directory": str(rendered)},
                "s2": {"directory": str(rendered)},
            },
        }
    )
    session = SimpleNamespace(
        director=director,
        state={"versions": {"s1": [{"at": old - 60}], "s2": [{"at": time.time()}]}},
    )
    assert review_package.stale_shots(session) == ["s2"]


# 7. 预算与锁：续跑上限低于历史消耗要立刻报错；两个进程不能抢一部片。
def test_budget_cap_below_spent_is_rejected():
    session = SimpleNamespace(state={"budget": {"steps": 728, "tokens": 27_000_000}})
    with pytest.raises(VideoError, match="已消耗"):
        parallel.check_budget_headroom(session, {"max_steps": 400})
    parallel.check_budget_headroom(
        session, {"max_steps": 1400, "max_tokens": 60_000_000}
    )


def test_two_processes_cannot_drive_the_same_film(tmp_path):
    with parallel.RunLock(tmp_path):
        with pytest.raises(VideoError, match="已经有进程在跑"):
            with parallel.RunLock(tmp_path):
                pass
    with parallel.RunLock(tmp_path):
        assert (tmp_path / ".run.lock").exists()


# 8. 状态机：转人工不能被 running/queued 覆盖，已解决的 handoff 不得误拦。
def test_running_cannot_hide_needs_admin():
    visual = {
        "status": "needs_human_visual_judgement",
        "handoff": {"s7": {"shot_id": "s7"}},
        "shot_reviews": {"s7": {"pass": False}},
    }
    out = video_state.project(
        {"status": "running", "stage": "agent_film"}, visual=visual
    )
    assert out["status"] == "needs_admin" and not out["retryable"]


def test_fixed_handoff_no_longer_blocks_queue():
    visual = {
        "handoff": {"s6": {"shot_id": "s6"}},
        "shot_reviews": {"s6": {"pass": True}},
    }
    assert (
        video_state.project({"status": "queued"}, visual=visual)["status"] == "queued"
    )


def test_needs_admin_is_not_auto_requeued(monkeypatch):
    updates = []
    monkeypatch.setattr(
        videos, "get", lambda cid: {"id": "v1", "status": "failed", "result": {}}
    )
    monkeypatch.setattr(videos.repo, "get_course", lambda cid: {"date": "2026-11-17"})
    monkeypatch.setattr(videos, "_projection", lambda video: {"needs_admin": True})
    monkeypatch.setattr(
        videos, "update", lambda *args, **kwargs: updates.append(kwargs) or True
    )
    videos._retry_at_tail("c1", "v1")
    assert updates[0]["status"] == "needs_admin"


# 9. 故障分类与熔断：输出截断是合同太大，连续 provider 故障三次后停止重试。
def test_truncation_is_not_a_provider_outage():
    assert "contract-size" in truncated_message()
    assert "unavailable" not in truncated_message()


def test_provider_breaker_stops_after_three_errors():
    assert not provider_exhausted(
        SimpleNamespace(state={"provider_failure": {"count": PROVIDER_GIVE_UP - 1}})
    )
    assert provider_exhausted(
        SimpleNamespace(state={"provider_failure": {"count": PROVIDER_GIVE_UP}})
    )


# 10. 美术噪声与回归：3.43 属噪声，2.61 仍挡；修好后又坏回来必须标 regression。
def test_aesthetic_noise_margin():
    def scored(mean, dim=3.0):
        return {"mean": mean, "scores": {key: dim for key in aesthetic_review.QUALITY}}

    assert not aesthetic_review.clearly_low(scored(3.43))
    assert aesthetic_review.clearly_low(scored(3.1))
    assert aesthetic_review.clearly_low(scored(3.4, dim=2.0))


def test_fixed_finding_that_returns_is_a_regression():
    shots = [
        {
            "shot_id": "s5",
            "identity": "v1",
            "review": {
                "accepted_with_issues": True,
                "unresolved_blockers": [
                    {
                        "rule": "must_see:0",
                        "evidence": "3秒帧中只见两条交叉蓝色箭头，没有每行每列每块的箭头",
                    }
                ],
            },
        }
    ]
    holds = {
        "s5": [
            {
                "rule": "must_see:0",
                "evidence": "3秒帧中只见两条交叉蓝色箭头，未见每行、每列、每块各有箭头指向子句",
            }
        ]
    }
    out = review_package.publishability(shots, [], holds=holds)
    assert out["blocking"][0]["regression"] is True


# 11. 诊断与接受：展示要说明历史和下一步；接受保留证据，但不再被 shot_gate 旧 blocker 卡住。
def test_handoff_diagnosis_explains_history_and_options(tmp_path):
    base = tmp_path / "v1" / "agent" / "visual"
    base.mkdir(parents=True)
    state = {
        "versions": {"s1": [{"n": n} for n in range(1, 16)]},
        "review_ledger": {
            "s1": [
                {"version": 1, "issues": ["数字互相重叠"]},
                {"version": 2, "issues": ["多个数字挤在一起并明显互相重叠"]},
            ]
        },
        "shot_reviews": {
            "s1": {
                "pass": False,
                "blockers": [{"rule": "must_see:3", "evidence": "没有推近"}],
            }
        },
        "handoff": {
            "s1": {
                "shot_id": "s1",
                "suggestion": ["推近到少数圆点"],
                "options": ["改", "简化", "接受"],
            }
        },
    }
    (base / "visual-session.json").write_text(json.dumps(state, ensure_ascii=False))
    out = agent_videos.diagnosis(tmp_path, "v1")
    row = out["shot_diagnostics"][0]
    assert row["versions"] == 15 and row["review_rounds"] == 2
    assert row["repeated"] == [{"rule": "数字或文字互相重叠", "count": 2}]
    assert len(row["options"]) == 3
    assert not any(item.get("scope") == "handoff" for item in out["items"])


def test_accept_handoff_preserves_evidence_and_unblocks(tmp_path, monkeypatch):
    class Director:
        def __init__(self):
            self.state = {
                "reviews": {},
                "previews": {"s1": {"identity": "v15", "technical_pass": True}},
            }

        def persist(self):
            pass

    class Session:
        def __init__(self):
            self.state = {
                "status": "needs_human_visual_judgement",
                "handoff": {"s1": {"shot_id": "s1"}},
                "shot_reviews": {
                    "s1": {
                        "identity": "v15",
                        "pass": False,
                        "blockers": [{"rule": "science", "evidence": "范围过宽"}],
                    }
                },
            }
            self.director = Director()

        def waive(self, items, **kwargs):
            pass

        def persist(self):
            pass

    session = Session()
    monkeypatch.setattr(agent_videos, "_session", lambda base: session)
    out = agent_videos.resolve_handoff(
        tmp_path, "v1", "s1", "accept", "管理员看过，接受这一版"
    )
    accepted = session.state["shot_reviews"]["s1"]
    assert out["remaining"] == []
    assert accepted["pass"] is True and accepted["blockers"] == []
    assert accepted["unresolved_blockers"][0]["evidence"] == "范围过宽"
    assert session.state["status"] == "needs_agent_work"


# 12. 出片收尾：全部镜头就绪后必须自动整片审查并提交，不能靠模型记得。
def test_ready_film_is_reviewed_and_submitted_deterministically(tmp_path, monkeypatch):
    session = SimpleNamespace(
        folder=tmp_path,
        state={
            "editorial_folder": str(tmp_path / "editorial"),
            "film_review_ledger": [],
        },
        film_status=lambda: {"remaining": []},
        open_feedback=lambda: [],
    )
    called = []

    class Tool:
        def __init__(self, name):
            self.name = name

        async def fn(self):
            called.append(self.name)
            if self.name == "review_film":
                session.state["film_review_ledger"].append({"round": 1})
                return {"pass": True, "blockers": []}
            session.state["status"] = "film_ready_for_human_review"
            return {"video": "film.mp4", "review_package": "pkg.json"}

    monkeypatch.setattr(parallel, "VisualSession", lambda *args, **kwargs: session)
    monkeypatch.setattr(
        parallel,
        "registry",
        lambda *args, **kwargs: SimpleNamespace(get=lambda name: Tool(name)),
    )
    monkeypatch.setattr(
        parallel,
        "VisualLLM",
        lambda *args, **kwargs: SimpleNamespace(model_name="fixture"),
    )
    monkeypatch.setattr(
        parallel, "get_vision_llm", lambda: SimpleNamespace(model_name="fixture")
    )
    out = asyncio.run(
        parallel.finalize_if_ready(
            tmp_path, tmp_path / "editorial", {"status": "needs_agent_work"}
        )
    )
    assert called == ["review_film", "submit_film"]
    assert out["video"] == "film.mp4"
