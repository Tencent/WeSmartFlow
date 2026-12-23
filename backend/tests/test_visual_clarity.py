"""Readability evidence must detect crowding even without intersecting text."""

import json

from services.explainer_video.lab.director.checks import readability


def label(text, x, y, w=100, h=22, alpha=1, role=None):
    return {
        "text": text,
        "bounds": [x, y, x + w, y + h],
        "size": h,
        "alpha": alpha,
        "role": role,
    }


def test_unintersecting_close_lines_still_explain_a_crowded_group():
    states = [
        {
            "seconds": 2,
            "labels": [
                label("第一行说明", 100, 200),
                label("第二行说明", 100, 225),
                label("第三行说明", 100, 250),
            ],
        }
    ]
    r = readability.report({"worker": {"states": states}, "layout_issues": []})
    assert r["crowded_groups"]
    assert not r["blocking_issues"], (
        "crowding measurement is evidence, not a taste verdict"
    )
    assert r["repair_strategy"] == "restructure"


def test_tick_labels_and_math_spans_are_not_scored_as_three_paragraphs():
    states = [
        {
            "seconds": 2,
            "labels": [
                label("0", 100, 200, 12),
                label("1", 125, 200, 12),
                label("2", 150, 200, 12),
                label("x", 400, 200, 15, role="math"),
                label("+", 417, 200, 15, role="math"),
                label("y", 434, 200, 15, role="math"),
            ],
        }
    ]
    assert readability.report({"worker": {"states": states}})["crowded_groups"] == []


def test_removing_overlap_by_fading_is_not_a_quality_improvement():
    before = {
        "layout_issues": [{"kind": "text_collision", "texts": ["A", "B"]}],
        "worker": {"states": []},
    }
    after = {
        "layout_issues": [
            {"kind": "text_faint", "text": "A"},
            {"kind": "key_frame_in_transition", "text": "B"},
        ],
        "worker": {"states": []},
    }
    assert readability.report(after)["blocking_issues"]
    assert readability.compare(readability.report(before), readability.report(after))[
        "new_blockers"
    ]
    assert (
        readability.compare(readability.report(before), readability.report(after))[
            "accepted_improvement"
        ]
        is False
    )


def test_problem_groups_are_not_raw_frame_counts():
    p = {
        "layout_issues": [
            {"kind": "text_collision", "texts": ["A", "B"], "seconds": i / 4}
            for i in range(20)
        ],
        "worker": {"states": []},
    }
    assert len(readability.report(p)["blocking_issues"]) == 1


def test_text_block_uses_measured_wrap_and_refuses_to_shrink_or_drop_text(tmp_path):
    from services.explainer_video.lab.director.render.canvas import capture

    source = """const KEY_FRAMES=[[1.0,"first state"],[2.0,"second state"],[3.0,"third state"]];
function draw(ctx,t,d,A){
 A.backdrop(ctx,{grain:false});
 const b=A.textBlock(ctx,"显存容量是有限的，请求长度会改变可用空间。",[160.0,200.0,480.0,400.0],{size:28.0,color:"ink",lineHeight:1.5});
 A.dot(ctx,800.0+t*25.0,350.0,50.0,"blue");
 return {lines:b.lines,bounds:b.box,overflow:b.overflow};
}"""
    shot = {
        "id": "clarity",
        "duration": 4,
        "captions": [{"start": 0, "end": 4, "zh": "布局验证。", "en": "Layout check."}],
    }
    p = capture(tmp_path, shot, source)
    assert not p["worker"]["errors"]
    for s in p["worker"]["states"]:
        assert s["state"]["lines"] >= 2
        texts = [l for l in s["labels"] if l.get("block_id")]  # noqa: E741
        assert (
            "".join(l["text"] for l in texts)  # noqa: E741
            == "显存容量是有限的，请求长度会改变可用空间。"
        )
        assert all(l["size"] == 28 for l in texts)  # noqa: E741
        assert max(l["bounds"][2] for l in texts) <= 480  # noqa: E741
    assert not [i for i in p["layout_issues"] if i["kind"] == "text_collision"]
    broken = source.replace("[160.0,200.0,480.0,400.0]", "[160.0,200.0,190.0,220.0]")
    import pytest
    from services.explainer_video import VideoError

    with pytest.raises(VideoError, match="textBlock"):
        capture(tmp_path / "too_small", shot, broken)


def test_crowded_text_is_a_severe_visual_finding_even_without_collision():
    from services.explainer_video.lab.director.reviews import aesthetic_review as art

    assert "text_crowded" in art.SEVERE and "line_tangle" in art.SEVERE
    raw = {
        "findings": {
            k: {
                "present": k == "text_crowded",
                "evidence": "三组解释同时挤在右侧，读不出先后"
                if k == "text_crowded"
                else "",
            }
            for k in art.CHECKS
        },
        "compare": "clearly_worse",
        "fixes": ["按节拍分组出场，把解释移到字幕"],
    }
    result = art.normalize(raw)
    assert not result["pass"]
    assert any(b["check"] == "text_crowded" for b in result["blockers"])


def test_bad_new_candidate_does_not_replace_better_reference_or_reset_on_rerender():
    state = {}
    base = {
        "identity": "v1",
        "contact": "v1.jpg",
        "worker": {"states": []},
        "layout_issues": [{"kind": "text_collision", "texts": ["a", "b"]}],
    }
    readability.observe(state, "s1", base)
    bad = {
        "identity": "v2",
        "contact": "v2.jpg",
        "worker": {"states": []},
        "layout_issues": [{"kind": "text_faint", "text": "a"}],
    }
    out = readability.observe(state, "s1", bad)
    assert out["best_observed_identity"] == "v1"
    assert out["comparison_to_best"]["accepted_improvement"] is False
    readability.observe(state, "s1", bad)
    assert state["layout_progress"]["s1"]["stalled"] == 1
    out = readability.observe(state, "s1", {**bad, "identity": "v3"})
    assert out["repair_strategy"] == "restructure"
    clean = {**base, "identity": "v4", "contact": "v4.jpg", "layout_issues": []}
    assert readability.observe(state, "s1", clean)["best_observed_identity"] == "v4"
    assert state["layout_progress"]["s1"]["stalled"] == 0
    json.dumps(state)


def test_chart_panel_reserves_separate_title_value_axis_and_unit_regions(tmp_path):
    from services.explainer_video.lab.director.render.canvas import capture

    source = """const KEY_FRAMES=[[1.0,"first comparison"],[2.0,"second comparison"],[3.0,"final comparison"]];
function draw(ctx,t,d,A){
 A.backdrop(ctx,{grain:false});
 const ax=A.chartPanel(ctx,[90.0,150.0,610.0,530.0],{
  id:"latency",title:"P99 TTFT (ms)",value:"420 → 6100 ms",color:"coral",
  x:[0.0,3.0],y:[0.0,7000.0],xTicks:[0.0,1.0,2.0,3.0],yTicks:[0.0,3500.0,7000.0],
  xLabel:"分钟",data:[[0.0,420.0],[1.5,420.0],[3.0,6100.0]],progress:1.0});
 A.dot(ctx,900.0+t*10.0,300.0,45.0,"blue");
 return {plot:ax.box};
}"""
    shot = {
        "id": "panel",
        "duration": 4,
        "captions": [
            {"start": 0, "end": 4, "zh": "尾延迟上升。", "en": "Tail latency rises."}
        ],
    }
    p = capture(tmp_path, shot, source)
    assert not p["worker"]["errors"]
    assert not [
        i
        for i in p["layout_issues"]
        if i["kind"] in readability.BLOCKING | {"text_over_graphics"}
    ]
    for st in p["worker"]["states"]:
        assert st["state"]["plot"][1] >= 230
        assert any(l["text"] == "分钟" for l in st["labels"])  # noqa: E741


def test_production_write_records_layout_plan_without_granting_approval(tmp_path):
    import asyncio
    from test_visual_agent import film_ready, make_preview, no_calibration
    from test_director_film import SOURCE
    from services.explainer_video.lab.director.stages.visual import registry

    session, reviewer, call = film_ready(tmp_path)
    tools = registry(
        session, reviewer, capture_fn=make_preview, calibrate_fn=no_calibration
    )
    plan = (
        "第一拍只有对象和短标签，第二拍整组退出后再显示另一组比较，文字区域不与路径共用"
    )
    result = asyncio.run(
        call(
            tools,
            "write_canvas",
            shot_id="beat-0",
            source=SOURCE.replace("50", "53"),
            layout_plan=plan,
        )
    )
    assert result["ok"]
    stored = session.state["layout_plans"]["beat-0"]
    assert stored["identity"] == result["identity"] and stored["verified"] is False
    assert stored["plan"] == plan
