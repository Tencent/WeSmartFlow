"""Architectural regressions from the read-only unification audit."""

from copy import deepcopy
from types import SimpleNamespace

from services.explainer_video.lab.director.reviews import ladder
from services.explainer_video.lab.director.stages.tools import convergence
from services.explainer_video.lab.director.stages.review_package import publishability


def test_diagnosis_and_restructure_each_get_an_attempt_before_the_shared_stop():
    session = SimpleNamespace(
        state={"budget_limits": {}}, folder=None, log=lambda *a, **k: None
    )
    observations = []
    for n in range(1, 5):
        step = ladder.observe_checks(session, "s1", f"v{n}", ["text_collision"])
        observations.append(
            (step["level"], convergence.churn_reason(session.state, "s1"))
        )
    assert observations == [(1, None), (2, None), (3, None), (4, "same_review_rule")]
    # Re-reading identical evidence must not buy or consume another attempt.
    before = deepcopy(session.state)
    ladder.observe_checks(session, "s1", "v4", ["text_collision"])
    assert session.state == before


def test_changing_error_names_does_not_skip_the_repair_feedback_before_total_failure_cap():
    session = SimpleNamespace(
        state={"budget_limits": {}}, folder=None, log=lambda *a, **k: None
    )
    stages = []
    for n, kind in enumerate(
        ("text_collision", "text_too_small", "text_low_contrast", "text_out_of_bounds"),
        1,
    ):
        step = ladder.observe_checks(session, "s1", f"v{n}", [kind])
        session.state.setdefault("technical_failures", {})["s1"] = {"count": n}
        stages.append((step["level"], convergence.churn_reason(session.state, "s1")))
    assert stages == [(1, None), (2, None), (3, None), (4, "technical_failures")]


def test_current_content_rejection_blocks_publication_without_a_retention_flag():
    row = {
        "shot_id": "s1",
        "identity": "current",
        "review": {
            "pass": False,
            "accepted_with_issues": False,
            "blockers": [{"rule": "science", "evidence": "当前图示与已核实事实冲突"}],
        },
    }
    out = publishability([row], [])
    assert not out["publishable"] and out["blocking"][0]["rule"] == "science"


def test_unknown_review_is_not_a_publication_approval():
    out = publishability([{"shot_id": "s1", "identity": "current", "review": {}}], [])
    assert not out["publishable"] and out["blocking"]


def test_same_composition_measurement_has_one_routing_policy():
    from services.explainer_video.lab.director.checks.findings import (
        normalize,
        reviewable,
    )

    rows = normalize(
        [
            {
                "kind": "hollow",
                "seconds": 3,
                "density": 0.02,
                "evidence": "内部密度 .02",
            },
            {
                "kind": "subject_hollow",
                "seconds": 3,
                "density": 0.02,
                "evidence": "内部墨迹较少",
            },
        ]
    )
    assert len(rows) == 1 and rows[0]["kind"] == "subject_hollow"
    assert rows[0]["severity"] == "review_required" and reviewable(rows)
    assert not reviewable(
        normalize(rows + [{"kind": "text_collision", "evidence": "两个标签相交"}])
    )
    assert not reviewable(
        normalize([{"kind": "text_faint", "evidence": "文字长期半透明"}])
    )


def test_normalizing_findings_preserves_hard_defect_sample_times_for_compaction():
    from services.explainer_video.lab.director.checks.findings import normalize
    from services.explainer_video.lab.director.stages.tools.common import compact_issues

    rows = normalize(
        [
            {"kind": "text_collision", "seconds": t, "texts": ["a", "b"]}
            for t in (1, 2, 3)
        ]
    )
    assert [r["seconds"] for r in rows] == [1, 2, 3]
    result = compact_issues(rows)[0]
    assert (
        result["count"] == 3
        and result["first_seconds"] == 1
        and result["last_seconds"] == 3
    )


def test_shared_readout_collision_reports_actual_intersection_and_opacities():
    from services.explainer_video.lab.director.checks.layout import collisions

    old = {
        "text": "Force = ?",
        "source_line": 8,
        "bounds": [20, 20, 110, 40],
        "alpha": 1,
    }
    new = {
        "text": "Force = 7 N",
        "source_line": 9,
        "bounds": [20, 20, 125, 40],
        "alpha": 0.35,
    }
    (issue,) = collisions([old, new], seconds=12.15)
    assert issue["source_lines"] == [8, 9] and issue["opacities"] == [1, 0.35]
    assert issue["intersection"] == [90, 20]
    assert "successive values in one readout" in issue["evidence"]
    assert not collisions([{**old, "alpha": 0.65}, new], seconds=12.15)


def test_same_visible_text_at_distinct_drawing_sites_keeps_both_findings():
    from services.explainer_video.lab.director.checks.findings import normalize
    from services.explainer_video.lab.director.checks.layout import text_over_graphics
    from services.explainer_video.lab.director.stages.tools.common import compact_issues

    row = {
        "text": "x",
        "bounds": [0, 0, 60, 20],
        "edge_fraction": 0.05,
        "edge_pixels": 60,
    }
    issues = text_over_graphics(
        [(1.0, [{**row, "source_line": line} for line in (4, 8)])]
    )
    compact = compact_issues(normalize(issues))
    assert [issue["source_line"] for issue in compact] == [4, 8]
    assert all(issue["severity"] == "review_required" for issue in compact)


def test_declared_geometry_and_text_defects_never_become_composition_proxies():
    from services.explainer_video.lab.director.checks.findings import normalize

    hard = normalize(
        [
            {"kind": name, "evidence": "当前帧有明确违规"}
            for name in (
                "physics",
                "text_collision",
                "text_low_contrast",
                "graphics_in_heading_band",
                "text_masks_graphics",
                "visual_completion_unobserved",
            )
        ]
    )
    assert all(row["severity"] == "blocker" for row in hard)


def test_limited_repair_feedback_surfaces_blockers_and_concrete_overlap_first():
    from services.explainer_video.lab.director.stages.tools.common import compact_issues

    layout = [
        {"kind": "stage_mostly_empty", "evidence": "Empty area"},
        {"kind": "stage_sparse", "evidence": "Low ink coverage"},
        {"kind": "text_over_graphics", "evidence": "A line crosses a label"},
        {"kind": "graphics_in_heading_band", "evidence": "The arrow enters the title"},
    ]
    selected = compact_issues(layout, limit=2)
    assert [row["kind"] for row in selected] == [
        "graphics_in_heading_band",
        "text_over_graphics",
        "more",
    ]
    session = SimpleNamespace(
        state={"versions": {"s2": [{"identity": "current"}]}},
        director=SimpleNamespace(
            state={
                "previews": {
                    "s2": {
                        "identity": "current",
                        "technical_pass": False,
                        "layout_issues": layout,
                    },
                }
            }
        ),
        persist=lambda: None,
    )
    convergence.mark_churn_handoff(session, "s2", "technical_failures")
    assert session.state["handoff"]["s2"]["suggestion"][:2] == [
        "The arrow enters the title",
        "A line crosses a label",
    ]


def test_failed_current_aesthetic_blocks_summary_without_admin_attention():
    row = {
        "shot_id": "s1",
        "identity": "current",
        "review": {
            "pass": True,
            "blockers": [],
            "aesthetic": {"pass": False, "handed_to_admin": True},
        },
    }
    out = publishability([row], [])
    assert not out["publishable"] and out["blocking"]


def test_current_truth_and_explicit_human_acceptance_are_both_preserved():
    row = {
        "shot_id": "s1",
        "identity": "current",
        "review": {"pass": True, "blockers": []},
    }
    assert publishability([row], [])["publishable"]
    row["review"].update(identity="older")
    assert not publishability([row], [])["publishable"]
    row["review"].update(
        identity="current",
        accepted_action="accept",
        accepted_reason="已看过并接受",
        aesthetic={"pass": False},
    )
    assert publishability([row], [])["publishable"]
    row["review"]["pass"] = False
    assert not publishability([row], [])["publishable"]


def test_waiving_an_art_note_cannot_supply_a_missing_content_review():
    row = {"shot_id": "s1", "identity": "current", "review": {}}
    art = [{"shot_id": "s1", "rule": "aesthetic", "evidence": "留白待确认"}]
    waiver = [
        {
            "shot_id": "s1",
            "identity": "current",
            "rule": "aesthetic",
            "reviewer": "admin",
            "reason": "留白可以接受",
        }
    ]
    result = publishability([row], [], art=art, waivers=waiver)
    assert not result["publishable"]
    assert any(r["rule"] == "review" for r in result["blocking"])
