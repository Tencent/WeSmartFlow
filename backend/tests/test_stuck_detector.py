"""The loop-breaker counts *consecutive* failures, and never counts the environment as the agent's fault.

11-16 (compound): eight successful record_fact calls, then six quote misses spread over the rest of the run —
longest run of failures was three. The cumulative counter had reached six and killed a topic that was working.
"""

import json

from agent_core.agent.stuck import STOP_AT, WARN_AT, StuckDetector


def step(tool, message, args=None, ok=False):
    payload = {"ok": True, "next": "go"} if ok else {"ok": False, "error": message}
    return [(tool, args or {"n": 1}, json.dumps(payload, ensure_ascii=False))]


def drive(detector, results):
    for item in results:
        _, stop = detector.observe(item)
        if stop:
            return stop
    return None


def test_failures_spread_over_a_working_run_do_not_stop_it():
    detector = StuckDetector()
    results = []
    for _ in range(3):
        results += [step("record_fact", "quote not found in source-a")]
    results += [step("record_fact", "ok", ok=True)]
    for _ in range(3):
        results += [step("record_fact", "quote not found in source-a")]
    results += [step("record_fact", "ok", ok=True)]
    results += [step("record_fact", "quote not found in source-a")] * 2
    assert drive(detector, results) is None
    assert detector.failures[next(iter(detector.failures))]["count"] >= 6


def test_six_in_a_row_still_stops_the_run():
    detector = StuckDetector()
    stop = drive(
        detector, [step("patch_story", "the patches changed nothing")] * STOP_AT
    )
    assert stop and "in a row" in stop


def test_new_failure_streak_warns_after_progress():
    detector = StuckDetector()
    failure = step("write_canvas", "invalid argument")
    success = step("write_canvas", "ok", ok=True)
    results = [failure] * WARN_AT + [success] + [failure] * (WARN_AT + 1)
    warnings = [i for i, sample in enumerate(results) if detector.observe(sample)[0]]
    assert warnings == [WARN_AT - 1, WARN_AT * 2]


def test_the_sandbox_and_the_reviewer_are_not_the_agents_fault():
    for message in (
        "write_canvas could not use these arguments: (_BrokerProtocolError: execution capability 已过期)",
        "visual reviewer unavailable (provider error, not a picture problem); no approval recorded",
    ):
        detector = StuckDetector()
        assert drive(detector, [step("write_canvas", message)] * 8) is None
        assert detector.failures == {}


def test_progressive_timing_fixes_do_not_false_stop_but_same_target_still_stops():
    """12-04 笛莎格定理：每轮修掉不同镜头/字幕的超速问题属于真实推进，不能因共用 94 字开头被误杀；同一目标连续 6 次仍熔断。"""
    from services.explainer_video.lab.director.stages.editorial import _error_key

    header = "Timing problems in this draft (fix ALL of them in one patch_story; each patch re-checks the whole draft):\n"
    rounds = [
        header
        + '- s1 caption 2 (patch: shot_id "s1", path "/captions/2"): 20 zh\n- s2 caption 0 (patch: shot_id "s2", path "/captions/0"): 20 zh',
        header
        + '- s2 caption 0 (patch: shot_id "s2", path "/captions/0"): 20 zh\n- s2 caption 2 (patch: shot_id "s2", path "/captions/2"): 20 zh',
        header
        + '- s2 caption 2 (patch: shot_id "s2", path "/captions/2"): 20 zh\n- s3 caption 0 (patch: shot_id "s3", path "/captions/0"): 20 zh',
        header
        + '- s3 caption 0 (patch: shot_id "s3", path "/captions/0"): 20 zh\n- s3 caption 1 (patch: shot_id "s3", path "/captions/1"): 20 zh',
        header
        + '- s3 caption 1 (patch: shot_id "s3", path "/captions/1"): 20 zh\n- s3 caption 3 (patch: shot_id "s3", path "/captions/3"): 20 zh',
        header + '- s3 caption 3 (patch: shot_id "s3", path "/captions/3"): 20 zh',
        "「连续第 3 次同样的失败（换参数也一样）」策略提示\n\n"
        + header
        + '- s4 caption 0 (patch: shot_id "s4", path "/captions/0"): 20 zh',
    ]
    # 每一轮目标集合不同，_error_key 和 StuckDetector 都不应合并为同一错误
    keys = [_error_key("patch_story", msg) for msg in rounds]
    assert len(set(keys)) == len(rounds), keys

    detector = StuckDetector()
    assert drive(detector, [step("patch_story", msg) for msg in rounds]) is None

    # 真正卡在同一个目标（s3 /captions/3）连续 STOP_AT 次，仍然必须正常熔断
    stuck_msg = (
        header + '- s3 caption 3 (patch: shot_id "s3", path "/captions/3"): 20 zh'
    )
    detector2 = StuckDetector()
    stop = drive(detector2, [step("patch_story", stuck_msg)] * STOP_AT)
    assert stop and "in a row" in stop
