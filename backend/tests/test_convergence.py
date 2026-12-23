"""批 A 回放：11-18《大模型服务限流背后》33 轮审片 0 通过、1436 次模型调用、8 镜转人工、没出片。

事故不是「模型笨」，是循环没有确定性收敛条件：
1. `budget` 记着 1242 steps / 1232 tool_calls / 4112 万 tokens，但 `budget_limits` 五项全是 null —— 有计量、无上限；
2. `reviews/ladder.py` 已经数出 `review:science` 在 s1 连 4 轮、s5 连 6 轮，但 `level_for()` 只把提示升级到 level 2，循环照跑；
3. `accept_with_issues` 要求候选版本 `reviewed + technical_pass + directory + history`，s2/s7 两镜 15 版里合格候选是 0，直接返回 None 转人工；
4. `MAX_TECHNICAL_FAILURES=10` 且 `auto_budget` 还自动刷新一次，同一参数能磨到 20 版。

先看这些用例变红，再改实现（tests/test.md 的规矩）。fixture 来自真实会话，不联网、不调模型。
"""

import json
from pathlib import Path

import pytest

try:
    from services.explainer_video.lab.director.stages.tools import convergence
except ImportError:
    convergence = None

from services.explainer_video.lab.director.stages import parallel
from services.explainer_video.lab.director.stages.tools import common


FIXTURE = Path(__file__).parent / "fixtures" / "limited-throughput-review-ledger.json"


def mod():
    if convergence is None:
        pytest.fail("stages/tools/convergence.py 尚未实现")
    return convergence


@pytest.fixture(scope="module")
def real():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_fixture_is_the_real_incident(real):
    """守护：回放数据本身就是那次事故，别被后人改成「编出来的例子」。"""
    state = real["state"]
    ledger = state["review_ledger"]
    assert sum(len(rows) for rows in ledger.values()) == 33
    assert sum(1 for rows in ledger.values() for row in rows if row["pass"]) == 0
    assert len(state["handoff"]) == 8
    assert all(v is None for v in state["budget_limits"].values())
    assert state["budget"]["steps"] == 1242
    assert state["ladder"]["s5"]["review_streak"]["review:science"] == 6


def test_production_limits_are_real_caps_not_null(real):
    """五项全 null 是事故本身；生产链路必须有真正的累计上限。"""
    limits = mod().production_limits(real["state"])
    for key in ("max_steps", "max_tool_calls", "max_tokens", "timeout"):
        assert limits.get(key), f"{key} 不能是 None/0"


def test_production_limits_lift_the_cap_for_a_resume(real):
    """续跑时上限必须大于已消耗，否则 worker 第一步就 BudgetExceeded（11-16 事故）。"""
    limits = mod().production_limits(real["state"])
    used = real["state"]["budget"]
    assert limits["max_steps"] > used["steps"]
    assert limits["max_tool_calls"] > used["tool_calls"]
    assert limits["max_tokens"] > used["tokens"]


def test_explicit_zero_still_means_unlimited(real):
    """调用方显式传 0 = 不设累计上限，不能被默认值悄悄覆盖。"""
    limits = mod().production_limits(real["state"], {"max_steps": 0})
    assert limits["max_steps"] == 0


def test_repeated_review_rule_stops_before_the_15_version_cap(real):
    """历史多次失败仍受有限修复周期与总版本上限约束。"""
    state = real["state"]
    for sid in ("s1", "s5", "s4", "s9"):
        assert mod().churn_reason(state, sid) in ("same_review_rule", "version_cap"), (
            sid
        )


def test_no_churn_reason_for_a_healthy_shot():
    state = {
        "budget": {"steps": 3, "tool_calls": 3, "tokens": 3000},
        "ladder": {"s1": {"review_streak": {"review:science": 1}, "streak": {}}},
        "technical_failures": {},
        "versions": {"s1": [{"n": 1, "technical_pass": True, "directory": True}]},
    }
    assert mod().churn_reason(state, "s1") is None


def test_changing_measured_causes_do_not_accumulate_as_one_failed_repair():
    from types import SimpleNamespace
    from services.explainer_video.lab.director.reviews import ladder

    session = SimpleNamespace(
        state={"technical_failures": {}}, log=lambda *args, **kwargs: None
    )
    row = {"identities": [], "count": 0}
    for i, code in enumerate(
        [
            "arc_missing",
            "arc_outside_stage",
            "anchors_apart",
            "anchors_apart",
            "anchors_apart",
            "anchors_apart",
        ]
    ):
        kind = (
            "geometry_violation" if code == "anchors_apart" else "geometry_unobserved"
        )
        issues = [
            {"kind": kind, "requirement_id": "trace", "problem_code": code},
            {"kind": "stage_sparse"},
        ]
        kinds = [kind, "stage_sparse"]
        row = mod().technical_failure_row(row, str(i), kinds, issues)
        session.state["technical_failures"]["s1"] = row
        step = ladder.observe_checks(session, "s1", str(i), kinds)
        assert row["count"] == [1, 1, 1, 2, 3, 4][i]
        assert (step["level"] == 4) == (i == 5)
        assert (mod().churn_reason(session.state, "s1") is not None) == (i == 5)


def test_budget_overrun_is_reported_as_a_stop_reason(real):
    state = {
        "budget": {"steps": 99999, "tool_calls": 99999, "tokens": 99999999},
        "ladder": {},
        "technical_failures": {},
        "versions": {},
    }
    assert mod().churn_reason(state, "s1") == "budget"


def test_technical_failures_and_version_cap_are_bounded(real):
    assert common.MAX_TECHNICAL_FAILURES == 4
    assert (
        mod().churn_reason(
            {
                "budget": {},
                "ladder": {},
                "technical_failures": {"s1": {"count": 4, "identities": []}},
                "versions": {"s1": []},
            },
            "s1",
        )
        == "technical_failures"
    )
    assert (
        mod().churn_reason(
            {
                "budget": {},
                "ladder": {},
                "technical_failures": {},
                "versions": {"s1": [{"n": i} for i in range(15)]},
            },
            "s1",
        )
        == "version_cap"
    )


def test_explicit_repair_uses_the_same_baseline_for_churn_and_source_writes():
    versions = [{"n": number} for number in range(1, 16)]
    state = {"versions": {"s1": versions}, "run_version_base": {"s1": 0, "s2": 4}}
    assert mod().churn_reason(state, "s1") == "version_cap"
    mod().begin_repair_cycle(state, "s1", "single recorded repair")
    assert state["run_version_base"] == {"s1": 15, "s2": 4}
    assert state["repair_cycles"]["s1"]["version_base"] == 15
    assert state["versions"]["s1"] == versions
    assert mod().churn_reason(state, "s1") is None


def test_unreviewed_shots_still_have_an_exportable_version(real):
    """s2 / s7 的「已审片且技术通过」候选是 0，但必须有版本可用于出片。"""
    state = real["state"]
    for sid in ("s2", "s7"):
        strict = [
            row
            for row in state["versions"][sid]
            if row["reviewed"] and row["technical_pass"] and row["directory"]
        ]
        assert strict == [], "这个用例的前提就是严格候选为空"
        best = mod().best_available_version(state, sid)
        assert best is not None, f"{sid} 不能因为没有审片记录就无法出片"
        assert best.get("directory")
    assert mod().fallback_candidates(state, "s2"), "逃生口要有可用候选"


def test_best_available_version_prefers_a_technically_passing_one():
    state = {
        "versions": {
            "s1": [
                {"n": 1, "technical_pass": True, "directory": True},
                {"n": 2, "technical_pass": False, "directory": True},
                {"n": 3, "technical_pass": True, "directory": True},
                {"n": 4, "technical_pass": False, "directory": False},
            ]
        }
    }
    assert mod().best_available_version(state, "s1")["n"] == 3


def test_identical_render_is_detected_immediately(real):
    """同参数 render_preview 重复不该磨到 10 次。"""
    state = {"technical_failures": {"s1": {"count": 1, "identities": ["abc"]}}}
    assert mod().repeat_preview(state, "s1", "abc") is True
    assert mod().repeat_preview(state, "s1", "def") is False
    assert mod().repeat_preview(real["state"], "s6", "unique-identity") is False


def test_churn_handoff_leads_to_deterministic_stop(real):
    """早停后由既有闸门收尾，不再把同一批镜头派回 worker。"""
    state = real["state"]
    remaining = list(state["review_ledger"])
    stopped = [sid for sid in remaining if mod().churn_reason(state, sid)]
    assert stopped, "真实事故里至少应有镜头命中早停"
    handoff = {sid: {} for sid in stopped}
    handoff.update({sid: {} for sid in state["handoff"]})
    assert parallel.should_stop_for_handoff(remaining, {**state, "handoff": handoff})


def test_both_film_paths_install_the_budget_limits():
    """11-18 回归中发现的漏接：并行 run_film 才是生产默认路径，只改串行等于没接线。"""
    import inspect

    from services.explainer_video.lab.director.stages import parallel, visual

    assert "production_limits" in inspect.getsource(visual.run)
    assert "production_limits" in inspect.getsource(parallel.run_film)
    assert "budget_limits" in inspect.getsource(parallel.run_film)


def test_churn_handoff_always_explains_why_it_stopped():
    """事故里 8 条 handoff 的 blockers / suggestion 全是空数组，管理员无从取舍。"""

    class Session:
        def __init__(self):
            self.state = {"handoff": {}, "shot_reviews": {}, "versions": {}}

        def log(self, *args, **kwargs):
            pass

        def persist(self):
            pass

    session = Session()
    assert mod().mark_churn_handoff(session, "s2", "same_review_rule") is True
    row = session.state["handoff"]["s2"]
    assert row["suggestion"] and row["suggestion"][0]
    assert "诊断与结构重排" in row["suggestion"][0]
    assert row["stop_reason"] == "same_review_rule"
    assert mod().mark_churn_handoff(session, "s2", "budget") is False
