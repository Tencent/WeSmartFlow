"""发布判定里的"管理员显式接受"：只有这条路能让带问题的片子发出去，且必须留痕、随版本失效。"""

import pytest

from services.explainer_video import VideoError
from services.explainer_video.lab.director.stages.review_package import publishability

SHOT = {
    "shot_id": "s1",
    "identity": "abc123",
    "review": {
        "accepted_with_issues": True,
        "unresolved_blockers": [
            {"rule": "must_see:1", "evidence": "虚线路径没有连到零件"},
        ],
    },
}


def test_a_content_blocker_keeps_the_film_unpublishable_by_default():
    result = publishability([SHOT], [])
    assert result["publishable"] is False and len(result["blocking"]) == 1
    assert "NOT publishable" in result["note"]


def test_an_unresolved_explanation_gap_is_a_content_blocker():
    shot = {
        **SHOT,
        "review": {
            "accepted_with_issues": True,
            "unresolved_blockers": [
                {"rule": "teach", "evidence": "只有结果，没有观众能跟上的原因或推导"}
            ],
        },
    }
    result = publishability([shot], [])
    assert result["publishable"] is False
    assert result["blocking"][0]["rule"] == "teach"


def test_an_explicit_waiver_for_the_same_version_unblocks_it():
    waiver = {
        "shot_id": "s1",
        "rule": "must_see:1",
        "identity": "abc123",
        "reviewer": "admin",
        "reason": "看过：这条要求过严，画面能读懂",
    }
    result = publishability([SHOT], [], waivers=[waiver])
    assert result["publishable"] is True and result["blocking"] == []
    assert result["waived"][0]["waived_by"] == "admin"
    assert "explicitly accepted" in result["note"]


def test_a_waiver_stops_applying_once_the_shot_changes():
    """镜头改过了，旧豁免不能盖住新错误。"""
    waiver = {
        "shot_id": "s1",
        "rule": "must_see:1",
        "identity": "older-version",
        "reviewer": "admin",
        "reason": "看过",
    }
    result = publishability([SHOT], [], waivers=[waiver])
    assert result["publishable"] is False and result["waived"] == []


def test_aesthetic_can_be_accepted_too():
    art = [{"rule": "aesthetic", "evidence": "美术 3.07/5"}]
    result = publishability([], [], art=art)
    assert result["publishable"] is False
    waiver = {
        "shot_id": None,
        "rule": "aesthetic",
        "reviewer": "admin",
        "reason": "这一版就这样发",
    }
    assert publishability([], [], art=art, waivers=[waiver])["publishable"] is True


def test_an_aesthetic_waiver_binds_to_the_version_the_admin_looked_at():
    """11-13 soap2: art rows carried no identity, so the waiver the admin wrote (shot + current identity)
    never matched and "接受这一条" silently did nothing — the film stayed unpublishable."""
    shots = [
        {
            "shot_id": "s3",
            "identity": "art-version",
            "review": {"pass": True, "accepted_with_issues": False},
        }
    ]
    art = [
        {"shot_id": "s3", "rule": "aesthetic", "score": 3.43, "evidence": "美术 3.43/5"}
    ]
    assert publishability(shots, [], art=art)["publishable"] is False
    waiver = {
        "shot_id": "s3",
        "rule": "aesthetic",
        "identity": "art-version",
        "reviewer": "admin",
        "reason": "看过成片，可以发",
    }
    accepted = publishability(shots, [], art=art, waivers=[waiver])
    assert accepted["publishable"] is True and accepted["blocking"] == []
    assert accepted["waived"][0]["identity"] == "art-version"
    moved = [{**shots[0], "identity": "newer-version"}]
    assert publishability(moved, [], art=art, waivers=[waiver])["publishable"] is False


def test_waiving_needs_a_reason_and_a_content_rule(tmp_path):
    from services.explainer_video.lab.director.stages.visual import VisualSession
    from test_visual_agent import editorial_ready

    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    with pytest.raises(VideoError, match="reason"):
        session.waive([{"shot_id": "beat-0", "rule": "must_see:1"}])
    with pytest.raises(VideoError, match="not a content rule"):
        session.waive(
            [{"shot_id": "beat-0", "rule": "stage_sparse", "reason": "留白是有意的"}]
        )
    rows = session.waive(
        [{"shot_id": "beat-0", "rule": "must_see:1", "reason": "看过，可接受"}]
    )
    assert (
        rows[0]["reviewer"] == "admin"
        and session.state["admin_waivers"][0]["id"] == "waive-1"
    )


def test_publishability_blocks_only_on_the_kept_versions_own_findings():
    """发布判定只认"这一版审片自己提的"。

    accept_with_issues 存的是 blockers + earlier_blockers（别的版本提过、保留版没审到）。
    把"可能还在"也当成"还在"，一个镜头会堆成 7 条、整片堆成 27 条（amgm 实测）。
    """
    from services.explainer_video.lab.director.stages.review_package import (
        publishability,
    )

    shots = [
        {
            "shot_id": "s1",
            "identity": "a" * 16,
            "review": {
                "accepted_with_issues": True,
                "blockers": [{"rule": "must_see:0", "evidence": "这一版自己的问题"}],
                "unresolved_blockers": [
                    {"rule": "must_see:0", "evidence": "这一版自己的问题"},
                    {"rule": "science", "evidence": "另一个版本提过、这一版没提"},
                ],
            },
        }
    ]
    out = publishability(shots, [])
    assert out["publishable"] is False
    assert len(out["blocking"]) == 1 and out["blocking"][0]["rule"] == "must_see:0"
    assert len(out["unverified"]) == 1 and out["unverified"][0]["rule"] == "science"
    assert "another reviewed version" in out["unverified"][0]["note"]

    # 历史问题不变成当前blocker，但当前通过结论仍需明确记录。
    shots[0]["review"]["blockers"] = []
    out = publishability(shots, [])
    assert not out["publishable"] and len(out["unverified"]) == 2
    shots[0]["review"]["pass"] = True
    shots[0]["review"]["accepted_with_issues"] = False
    shots[0]["review"]["unresolved_blockers"] = []
    out = publishability(shots, [])
    assert out["blocking"] == []
    assert out["publishable"] is True


def test_an_aesthetic_score_inside_the_margin_is_recorded_not_blocking():
    """11-14: soap2's s3 sat at 3.43 against a 3.5 floor and kept a finished film unpublishable. The floor's own
    calibration (sd 0.33) says that gap is judge noise, so it is shown to the admin but does not block."""
    shots = [
        {
            "shot_id": "s3",
            "identity": "v1",
            "review": {"pass": True, "accepted_with_issues": False},
        }
    ]
    near = [
        {
            "shot_id": "s3",
            "rule": "aesthetic",
            "score": 3.43,
            "within_noise": True,
        }
    ]
    out = publishability(shots, [], art=near)
    assert out["publishable"] is True and out["blocking"] == []
    assert out["unverified"][0]["shot_id"] == "s3"
    far = [{**near[0], "within_noise": False, "score": 2.61}]
    blocked = publishability(shots, [], art=far)
    assert blocked["publishable"] is False and blocked["blocking"][0]["score"] == 2.61


def test_the_aesthetic_floor_acts_only_outside_the_noise_margin():
    from services.explainer_video.lab.director.reviews import aesthetic_review as art

    def scored(mean, dim=3.0):
        return {"mean": mean, "scores": {k: dim for k in art.QUALITY}}

    assert art.quality_fails(scored(3.43)) and not art.clearly_low(scored(3.43))
    assert art.clearly_low(scored(3.1))
    assert art.clearly_low(scored(3.4, dim=2.0))


def test_a_fixed_finding_that_comes_back_is_marked_as_a_regression():
    """11-14 (T7): pnp2's s5 items were resolved, broken again, and returned to the blocking list as if new."""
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
    out = publishability(shots, [], holds=holds)
    assert out["publishable"] is False
    assert out["blocking"][0]["regression"] is True
    assert "regression" not in publishability(shots, [], holds={})["blocking"][0]


def test_a_film_built_before_the_last_edit_is_not_publishable():
    """11-15: soap2's s1 was edited after export and the package still said "ready to publish"."""
    shots = [
        {
            "shot_id": "s1",
            "identity": "v2",
            "review": {"pass": True, "accepted_with_issues": False},
        }
    ]
    assert publishability(shots, [])["publishable"] is True
    out = publishability(shots, [], stale=["s1"])
    assert out["publishable"] is False
    assert out["blocking"][0]["rule"] == "stale"
    assert "export again" in out["blocking"][0]["evidence"]
