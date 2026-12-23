"""Retaining an imperfect candidate must never manufacture a quality pass."""

from copy import deepcopy

import pytest

from services.explainer_video.lab.director.reviews.policy import review_passed
from services.explainer_video.lab.director.stages.tools.review import (
    approved_alternatives,
)
from services.explainer_video.lab.director.stages.tools.convergence import (
    runnable_shots,
)


@pytest.mark.parametrize(
    "defect",
    [
        {"aesthetic": {"pass": False}},
        {"aesthetic": {"pass": True, "handed_to_admin": True}},
        {"accepted_with_issues": True},
        {"unreviewed_candidate": True},
        {"blockers": [{"rule": "aesthetic", "evidence": "标签与线交织"}]},
        {"unresolved_blockers": [{"rule": "teach", "evidence": "没有可观察的推导"}]},
    ],
)
def test_old_synthetic_pass_flags_cannot_count_as_approved_or_reopen_handoff(defect):
    from services.explainer_video.lab.director.stages.parallel import (
        should_stop_for_handoff,
    )

    row = {"pass": True, **defect}
    assert not review_passed(row)
    assert (
        runnable_shots(["s1"], {"handoff": {"s1": {}}, "shot_reviews": {"s1": row}})
        == []
    )
    assert should_stop_for_handoff(
        ["s1"], {"handoff": {"s1": {}}, "shot_reviews": {"s1": row}}
    )


def test_explicit_admin_disposition_is_separate_and_keeps_its_provenance():
    row = {
        "pass": True,
        "accepted_with_issues": True,
        "aesthetic": {"pass": False},
        "accepted_action": "accept",
        "accepted_reason": "管理员已观看并明确接受",
        "blockers": [],
    }
    assert not review_passed(row)
    assert review_passed(row, allow_admin=True)
    assert runnable_shots(
        ["s1"], {"handoff": {"s1": {}}, "shot_reviews": {"s1": row}}
    ) == ["s1"]
    assert review_passed({"pass": True, "blockers": [], "aesthetic": {"pass": True}})


def test_side_by_side_ranking_cannot_promote_failed_or_higher_layer_rejected_versions():
    state = {"quality": {}, "versions": {"s1": []}, "shot_review_history": {}}
    for ident, score, review in [
        ("current", 4.0, {"pass": True}),
        ("failed-high-score", 4.9, {"pass": False, "aesthetic": {"pass": False}}),
        (
            "old-false-pass",
            4.8,
            {"pass": True, "aesthetic": {"handed_to_admin": True, "pass": True}},
        ),
        ("higher-layer-rejected", 4.7, {"pass": True}),
        (
            "actually-approved",
            4.3,
            {"pass": True, "blockers": [], "aesthetic": {"pass": True}},
        ),
    ]:
        state["quality"][ident] = {"shot_id": "s1", "mean": score}
        state["versions"]["s1"].append(
            {"identity": ident, "directory": "/tmp/retained-frame"}
        )
        state["shot_review_history"][ident] = review
    before = deepcopy(state)
    eligible = approved_alternatives(
        state, "s1", "current", lambda ident: ident == "higher-layer-rejected"
    )
    assert [ident for ident, _ in eligible] == ["actually-approved"]
    assert state == before


def test_jury_preserves_the_evidence_for_accepted_renderer_notes():
    from services.explainer_video.lab.director.reviews import shot_review
    from services.explainer_video.lab.director.stages.tools.review import (
        unsigned_waivers,
    )
    from test_visual_agent import shot_verdict

    spec = {"must_see": ["可见对象"], "hard_failures": []}
    verdicts = []
    for reason in ("网格留白服务阅读", "数学曲线不需要填成实心物体"):
        raw = shot_verdict("must_see 共 1 条")
        raw["accepted_issues"] = [{"kind": "stage_sparse", "why": reason}]
        verdicts.append(shot_review.normalize(raw, spec, [], waived={"stage_sparse"}))
    merged = shot_review.merge(verdicts, spec, [])
    assert merged["pass"]
    assert merged["accepted_issues"][0]["kind"] == "stage_sparse"
    assert merged["accepted_issues"][0]["judges"] == [0, 1]
    assert (
        unsigned_waivers(merged, {"waived_issues": [{"kind": "stage_sparse"}]}) == set()
    )
    assert unsigned_waivers(
        merged, {"waived_issues": [{"kind": "text_over_graphics"}]}
    ) == {"text_over_graphics"}
