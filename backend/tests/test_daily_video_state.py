"""每日课程视频状态机：页面与重试必须共用一个投影。

11-17：上市时机数据库是 running，内部却 needs_human_visual_judgement；旧实现仍显示生成中并会重试。
"""

from services.daily_courses import video_state


def test_running_cannot_hide_a_handoff():
    visual = {
        "status": "needs_human_visual_judgement",
        "handoff": {"s7": {"shot_id": "s7", "version": 15}},
        "shot_reviews": {"s7": {"pass": False}},
    }
    out = video_state.project(
        {"status": "running", "stage": "agent_film"}, visual=visual
    )
    assert out["status"] == "needs_admin"
    assert out["raw_status"] == "running"
    assert not out["active"] and not out["retryable"]
    assert out["handoff"][0]["shot_id"] == "s7"


def test_a_handoff_that_was_later_fixed_does_not_block_the_film():
    visual = {
        "status": "needs_agent_work",
        "handoff": {"s6": {"shot_id": "s6", "version": 15}},
        "shot_reviews": {"s6": {"pass": True}},
    }
    out = video_state.project({"status": "queued"}, visual=visual)
    assert out["status"] == "queued"
    assert out["handoff"] == []


def test_drawing_plan_handoff_uses_shot_id_from_session_key():
    from services.daily_courses.agent_videos import _shot_diagnostics

    visual = {
        "handoff": {
            "s2": {
                "scope": "drawing_plan",
                "stop_reason": "planning_conflict",
                "blockers": [{"rule": "planning", "evidence": "Measured conflict"}],
            },
        },
        "shot_reviews": {"s2": {"pass": False}},
    }
    assert (
        video_state.project({"status": "needs_admin"}, visual=visual)["handoff"][0][
            "shot_id"
        ]
        == "s2"
    )
    assert _shot_diagnostics(visual)[0]["shot_id"] == "s2"
    assert "shot_id" not in visual["handoff"]["s2"]


def test_an_unresolved_handoff_also_wins_over_queued():
    visual = {
        "status": "needs_agent_work",
        "handoff": {"s1": {"shot_id": "s1"}, "s6": {"shot_id": "s6"}},
        "shot_reviews": {"s1": {"pass": False}, "s6": {"pass": True}},
    }
    out = video_state.project({"status": "queued"}, visual=visual)
    assert out["status"] == "needs_admin"
    assert [row["shot_id"] for row in out["handoff"]] == ["s1"]


def test_the_three_production_stages_have_unambiguous_labels():
    for stage, expected in (
        ("agent_story", "writing"),
        ("agent_style", "storyboard"),
        ("agent_film", "rendering"),
    ):
        out = video_state.project({"status": "running", "stage": stage})
        assert out["status"] == expected and out["active"]


def test_terminal_review_state_wins_over_stale_session_data():
    visual = {
        "status": "needs_human_visual_judgement",
        "handoff": {"s1": {"shot_id": "s1"}},
        "shot_reviews": {"s1": {"pass": False}},
    }
    assert (
        video_state.project({"status": "pending_review"}, visual=visual)["status"]
        == "pending_review"
    )
    assert (
        video_state.project({"status": "canceled"}, visual=visual)["status"]
        == "canceled"
    )


def test_provider_and_environment_failures_are_not_content_failures():
    provider = video_state.project(
        {"status": "failed"}, visual={"provider_failure": {"detail": "length"}}
    )
    environment = video_state.project(
        {"status": "failed"}, visual={"environment_failure": {"detail": "expired"}}
    )
    assert provider["status"] == "provider_unavailable" and provider["retryable"]
    assert (
        environment["status"] == "environment_interrupted" and environment["retryable"]
    )


def test_a_needs_admin_failure_is_not_sent_back_to_the_queue(monkeypatch):
    from services.daily_courses import videos

    updates = []
    monkeypatch.setattr(
        videos, "get", lambda course_id: {"id": "v1", "status": "failed", "result": {}}
    )
    monkeypatch.setattr(
        videos.repo, "get_course", lambda course_id: {"date": "2026-11-17"}
    )
    monkeypatch.setattr(videos, "_projection", lambda video: {"needs_admin": True})
    monkeypatch.setattr(
        videos, "update", lambda *args, **kwargs: updates.append(kwargs) or True
    )

    videos._retry_at_tail("c1", "v1")
    assert updates[0]["status"] == "needs_admin"
    assert "不" in updates[0]["note"] or "停止" in updates[0]["note"]
