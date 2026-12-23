import math

import pytest

from services.explainer_video.lab.director.render.canvas import capture
from test_arc_geometry import requirement


def test_model_radii_share_a_scale_and_measure_the_drawn_radius_segments(tmp_path):
    ratio = {
        "id": "radius-ratio",
        "relation": "length_ratio",
        "segments": ["inner-radius", "outer-radius"],
        "ratio": 300 / 500,
        "when": [1, 3],
    }
    shot = {
        "id": "model-radii",
        "duration": 4,
        "captions": [],
        "geometry": [ratio],
        "calculation_source": """function buildModel(t,d,A) {
 return A.model("circles",{inputs:{inner:300.0,outer:500.0}});
}""",
    }
    source = """const KEY_FRAMES = [[1.0,"两条半径"],[2.0,"切换尺度"],[3.0,"对比结果"]];
function draw(ctx,t,d,A) {
 A.backdrop(ctx,{grain:false});
 const M=A.calculation(), center=[640.0,340.0];
 const radiusScale=t<1.75?0.2:0.3;
 const inner=A.ring(ctx,center[0],center[1],M.ref("inner"),{id:"inner",radiusScale,color:"coral"});
 const outer=A.ring(ctx,center[0],center[1],M.ref("outer"),{id:"outer",radiusScale,color:"blue"});
 A.segment(ctx,center,inner.at(Math.PI),{id:"inner-radius",color:"coral"});
 A.segment(ctx,center,outer.at(0.0),{id:"outer-radius",color:"blue"});
}"""
    preview = capture(tmp_path, shot, source)
    observations = preview["worker"]["relation_observations"]
    assert {row["status"] for row in observations if row["id"] == ratio["id"]} == {
        "passed"
    }
    first, second, _ = preview["worker"]["states"]
    assert [frame["geometry"]["outer"]["radius"] for frame in (first, second)] == [
        100,
        150,
    ]
    assert [frame["geometry"]["inner"]["radius"] for frame in (first, second)] == [
        60,
        90,
    ]
    assert first["model_bindings"]["inner"]["value"] == 300


def test_arc_ratio_rechecks_changed_sweep_transform_and_clip(tmp_path):
    shot = {
        "id": "arc-motion",
        "duration": 4,
        "captions": [],
        "geometry": [requirement()],
        "calculation_source": """function buildModel(t,d,A) {
 return A.model("motion",{inputs:{radius:60.0}});
}""",
    }
    source = """const KEY_FRAMES = [[1.0,"长弧与短弧"],[1.5,"弧形拉伸"],[2.5,"扫角变化"]];
function draw(ctx,t,d,A) {
 A.backdrop(ctx,{grain:false});
 const M=A.calculation();
 ctx.save();
 ctx.translate(640.0,340.0);
 ctx.rotate(0.3);
 ctx.scale(-1.5,1.5);
 A.ring(ctx,0.0,0.0,M.ref("radius"),{id:"inner",from:0.6,to:0.2,color:"ink"});
 ctx.save();
 if(t>=1.5 && t<2.0) ctx.scale(2.0,1.0);
 if(t>=2.0 && t<2.5){ctx.beginPath();ctx.rect(0.0,0.0,4.0,4.0);ctx.clip();}
 A.ring(ctx,0.0,0.0,90.0,{id:"outer",from:0.0,to:0.8,progress:t>=2.5?0.5:1.0,color:"blue"});
 ctx.restore();
 ctx.restore();
 return {ratio:3.0};
}"""
    result = capture(tmp_path, shot, source)
    rows = result["worker"]["relation_observations"]
    assert {row["status"] for row in rows if 1 <= row["seconds"] < 1.5} == {"passed"}
    assert {row["status"] for row in rows if 1.5 <= row["seconds"] < 2.5} == {
        "unobserved"
    }
    assert {row["status"] for row in rows if 2.5 <= row["seconds"] < 3} == {"failed"}
    frame = result["worker"]["states"][0]
    arc = frame["geometry"]["inner"]
    assert arc["radius"] == pytest.approx(90)
    assert arc["sweep"] == pytest.approx(0.4)
    assert math.cos(arc["start"]) == pytest.approx(-math.cos(0.3 - 0.6))
    assert frame["model_bindings"]["inner"]["node"] == "radius"
    assert not any(
        row["kind"] == "calculation_binding_missing" for row in result["layout_issues"]
    )


def test_offstage_arc_feedback_and_recovered_visible_radius_pair(tmp_path):
    plan = {
        "id": "scale-indicator",
        "duration": 4,
        "captions": [],
        "geometry": [requirement()],
    }
    code = """const KEY_FRAMES = [[1.0,"两段圆弧"],[1.5,"范围对照"],[2.5,"对照完成"]];
function draw(ctx,t,d,A) {
 A.backdrop(ctx,{grain:false});
 const scale = t < 2.0 ? 1.0 : 0.4;
 A.ring(ctx,430.0,470.0,600.0*scale,{id:"outer",from:-Math.PI/2.0,to:-Math.PI/2.0+0.2,color:"blue"});
 A.ring(ctx,430.0,470.0,200.0*scale,{id:"inner",from:-Math.PI/2.0,to:-Math.PI/2.0+0.2,color:"coral"});
 return {};
}"""
    result = capture(tmp_path, plan, code)
    observations = result["worker"]["relation_observations"]
    assert {r["status"] for r in observations if r["seconds"] < 2} == {"unobserved"}
    assert {r["status"] for r in observations if r["seconds"] >= 2} == {"passed"}
    errors = [
        r for r in result["layout_issues"] if r.get("requirement_id") == "travel-ratio"
    ]
    assert errors
    assert all(
        r["problem_code"] == "arc_outside_stage" and r["object_id"] == "outer"
        for r in errors
    )
    assert errors[0]["overflow_px"]["top"] == pytest.approx(258)


def test_drawn_arc_tip_matches_segment_endpoint_after_progress_and_transform(tmp_path):
    attach = {
        "id": "tip-attached",
        "relation": "coincident",
        "when": [1, 3],
        "anchors": [
            {"object": "outer", "at": "end"},
            {"object": "pointer", "at": "end"},
        ],
    }
    plan = {
        "id": "track-tip",
        "duration": 4,
        "captions": [],
        "geometry": [requirement(), attach],
    }
    source = """const KEY_FRAMES = [[1.0,"同一位置"],[1.5,"轨迹分离"],[2.5,"重新重合"]];
function draw(ctx,t,d,A) {
 A.backdrop(ctx,{grain:false});
 ctx.save();
 ctx.translate(620.0,340.0);
 ctx.rotate(0.3);
 ctx.scale(-1.5,1.5);
 const progress=A.ramp(t,0.0,3.0);
 const a=-0.8*progress;
 A.ring(ctx,0.0,0.0,90.0,{id:"outer",from:0.0,to:-0.8,progress:progress,color:"blue"});
 A.ring(ctx,0.0,0.0,30.0,{id:"inner",from:0.0,to:-0.8,progress:progress,color:"coral"});
 if(t>=2.0&&t<2.5){ctx.beginPath();ctx.rect(0.0,0.0,4.0,4.0);ctx.clip();}
 const shift=t>=1.5&&t<2.0 ? 20.0 : 0.0;
 A.segment(ctx,[0.0,0.0],[90.0*Math.cos(a)+shift,90.0*Math.sin(a)],{id:"pointer",color:"ink"});
 ctx.restore();
 return {};
}"""
    preview = capture(tmp_path, plan, source)
    observations = preview["worker"]["relation_observations"]
    assert {row["status"] for row in observations if row["id"] == "travel-ratio"} == {
        "passed"
    }
    anchored = [row for row in observations if row["id"] == "tip-attached"]
    assert {row["status"] for row in anchored if 1 <= row["seconds"] < 1.5} == {
        "passed"
    }
    assert {row["status"] for row in anchored if 1.5 <= row["seconds"] < 2} == {
        "failed"
    }
    assert {row["status"] for row in anchored if 2 <= row["seconds"] < 2.5} == {
        "unobserved"
    }
    assert {row["status"] for row in anchored if 2.5 <= row["seconds"] < 3} == {
        "passed"
    }
