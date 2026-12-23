"""Actual browser evidence: wrong geometry cannot be approved by an artist's boolean."""

import pytest

from services.explainer_video.lab.director.render.canvas import capture


def shot():
    return {
        "id": "geometry",
        "duration": 4,
        "captions": [],
        "geometry": [
            {
                "id": "containment",
                "relation": "inside",
                "region": "domain",
                "points": ["input"],
                "when": [1, 3.9],
                "convex": True,
            }
        ],
    }


def source(x, y, component="point"):
    draw = (
        f'A.point(ctx,"input",[{x}.0,{y}.0],{{radius:7.0,color:A.C.coral,progress:1.0}});'
        if component == "point"
        else f"A.dot(ctx,{x}.0,{y}.0,7.0,A.C.coral,1.0);"
    )
    return (
        """const KEY_FRAMES = [[1.2,"关系完整出现"],[2.2,"比较完整出现"],[3.2,"结果完整保留"]];
function draw(ctx,t,d,A) {
  A.backdrop(ctx,{grain:false});
  ctx.translate(30.0,20.0);ctx.scale(1.1,0.9);
  A.region(ctx,"domain",[[200.0,180.0],[640.0,180.0],[200.0,500.0]],{color:"teal",fill:0.1,width:2.0,progress:1.0});
  """
        + draw
        + """
  return {inside:true,progress:t/d,geometry:{input:{point:[1,1],alpha:1}}};
}"""
    )


def test_actual_drawn_polygon_includes_boundary_and_rejects_a_point_inside_only_the_bbox(
    tmp_path,
):
    good = capture(tmp_path / "good", shot(), source(300, 250))
    assert not any(row["kind"].startswith("geometry_") for row in good["layout_issues"])
    actual = good["worker"]["states"][0]["geometry"]["input"]["point"]
    assert actual == pytest.approx([360, 245])
    bad = capture(tmp_path / "bad", shot(), source(500, 400))
    findings = [
        row for row in bad["layout_issues"] if row["kind"] == "geometry_violation"
    ]
    assert findings and findings[0]["actual_point"] == pytest.approx([580, 380])
    assert (
        not bad["technical_pass"]
        and bad["worker"]["states"][0]["state"]["inside"] is True
    )


def test_missing_actual_component_cannot_be_replaced_by_returned_geometry(tmp_path):
    result = capture(tmp_path, shot(), source(300, 250, component="dot"))
    assert any(row["kind"] == "geometry_unobserved" for row in result["layout_issues"])
    assert "input" not in result["worker"]["states"][0].get("geometry", {})


def test_transient_exit_between_the_review_thumbnails_is_detected(tmp_path):
    code = source(300, 250).replace(
        'A.point(ctx,"input",[300.0,250.0]',
        'A.point(ctx,"input",t > 1.4 && t < 1.7 ? [500.0,400.0] : [300.0,250.0]',
    )
    result = capture(tmp_path, shot(), code)
    # All declared thumbnails are correct; the separate temporal sweep catches
    # the actual violation in between them.
    assert all(
        row["geometry"]["input"]["point"] == pytest.approx([360, 245])
        for row in result["worker"]["states"]
    )
    assert any(
        row["kind"] == "geometry_violation" and row["seconds"] == 1.5
        for row in result["layout_issues"]
    )


def test_point_composes_scalar_refs_from_the_inherited_calculation(tmp_path):
    plan = {
        "id": "scalar-point",
        "duration": 4,
        "captions": [],
        "model_relations": [
            {
                "id": "same-x",
                "relation": "equal",
                "left": {"object": "p", "component": 0},
                "right": {"object": "q", "component": 0},
                "when": [1, 3],
            },
            {
                "id": "p-y",
                "relation": "equal",
                "left": {"object": "p", "component": 1},
                "right": {"node": "upper"},
                "when": [1, 3],
            },
            {
                "id": "q-y",
                "relation": "equal",
                "left": {"object": "q", "component": 1},
                "right": {"node": "lower"},
                "when": [1, 3],
            },
        ],
        "calculation_source": """function buildModel(t,d,A){
 return A.model("shared",{inputs:{x:t,upper:6,lower:3}});
}""",
    }
    code = """const KEY_FRAMES = [[1.0,"同一横坐标"],[2.0,"同源高度差"],[3.0,"比较完成"]];
function draw(ctx,t,d,A){
 const M=A.calculation();
 const plane=A.plane(ctx,[200.0,180.0,800.0,500.0],{x:[0.0,4.0],y:[0.0,8.0]});
 A.point(ctx,"p",[M.ref("x"),M.ref("upper")],{plane,color:"coral"});
 A.point(ctx,"q",[M.ref("x"),M.ref("lower")],{plane,color:"blue"});
}"""
    result = capture(tmp_path, plan, code)
    assert {row["status"] for row in result["worker"]["relation_observations"]} == {
        "passed"
    }
    frame = result["worker"]["states"][0]
    assert frame["model_bindings"]["p"]["coordinate_nodes"] == ["x", "upper"]
    assert frame["model_bindings"]["p"]["value"] == [1, 6]
    px, py = frame["geometry"]["p"]["point"]
    qx, qy = frame["geometry"]["q"]["point"]
    assert px == qx and py < qy


def test_point_on_model_curve_checks_motion_and_cropped_strokes(tmp_path):
    plan = {
        "id": "point-curve",
        "duration": 4,
        "captions": [],
        "geometry": [
            {
                "id": "on-graph",
                "relation": "point_on_curve",
                "point": "marker",
                "curve": "graph",
                "when": [1, 3.75],
            },
        ],
        "calculation_source": """function buildModel(t,d,A) {
 return A.model("moving-curve",{inputs:{samples:[[200,300],[400,220],[600,300]],marker:t>=1.5&&t<2.0?[400,290]:[300,260]}});
}""",
    }
    code = """const KEY_FRAMES = [[1.0,"曲线上一点"],[1.6,"点离开曲线"],[3.5,"点回到曲线"]];
function draw(ctx,t,d,A) {
 A.backdrop(ctx,{grain:false});const M=A.calculation();
 ctx.save();ctx.scale(1.1,1.1);
 A.point(ctx,"marker",M.ref("marker"),{color:"coral"});
 if (t>=2.0&&t<2.5){ctx.beginPath();ctx.rect(500.0,180.0,200.0,240.0);ctx.clip();}
 A.modelCurve(ctx,"graph",M.ref("samples"),{progress:t>=2.5&&t<3.0?0.5:1.0,dash:t>=3.0&&t<3.25?[6.0,4.0]:[],color:"blue"});
 ctx.restore();return {onGraph:true};
}"""
    result = capture(tmp_path, plan, code)
    rows = {
        row["seconds"]: row["status"]
        for row in result["worker"]["relation_observations"]
    }
    assert [rows[t] for t in (1.25, 1.5, 2.0, 2.5, 3.0, 3.5)] == [
        "passed",
        "failed",
        "unobserved",
        "unobserved",
        "unobserved",
        "passed",
    ]


def test_point_on_tracked_path_checks_only_the_stroke_drawn_in_each_frame(tmp_path):
    plan = {
        "id": "point-path",
        "duration": 6,
        "captions": [],
        "geometry": [
            {
                "id": "on-path",
                "relation": "point_on_curve",
                "point": "marker",
                "curve": "graph",
                "when": [1, 5],
            },
        ],
    }
    code = """const KEY_FRAMES = [[1.0,"折线尚未画到对照点"],[2.0,"折线完整"],[4.5,"闭合边经过对照点"]];
function draw(ctx,t,d,A) {
 A.backdrop(ctx,{grain:false});
 ctx.save();ctx.translate(20.0,10.0);
 const closed=t>=4.0;
 A.point(ctx,"marker",closed?[400.0,300.0]:[500.0,260.0],{color:"coral"});
 if(t>=2.5&&t<3.0){ctx.beginPath();ctx.rect(200.0,180.0,100.0,240.0);ctx.clip();}
 A.path(ctx,[[200.0,300.0],[400.0,220.0],[600.0,300.0]],{
   id:"graph",progress:t<1.5?0.5:1.0,close:closed,alpha:t>=3.0&&t<3.5?0.5:1.0,
   dash:t>=3.5&&t<4.0?[6.0,4.0]:[],color:"blue"
 });
 ctx.restore();
}"""
    result = capture(tmp_path, plan, code)
    rows = {
        row["seconds"]: row["status"]
        for row in result["worker"]["relation_observations"]
    }
    assert [rows[t] for t in (1.0, 2.0, 2.5, 3.0, 3.5, 4.5)] == [
        "failed",
        "passed",
        "unobserved",
        "unobserved",
        "unobserved",
        "passed",
    ]
    partial, _, closed = result["worker"]["states"]
    assert partial["geometry"]["graph"]["points"] == [[220, 310], [420, 230]]
    assert (
        closed["geometry"]["graph"]["points"][-1]
        == closed["geometry"]["graph"]["points"][0]
    )


def test_tracked_path_and_point_share_the_same_plane_transform(tmp_path):
    plan = {
        "id": "plane-path",
        "duration": 4,
        "captions": [],
        "geometry": [
            {
                "id": "on-path",
                "relation": "point_on_curve",
                "point": "marker",
                "curve": "graph",
                "when": [1, 3],
            },
        ],
    }
    code = """const KEY_FRAMES = [[1.0,"对照点在直线上"],[2.0,"保留相同坐标系"],[3.0,"核对曲线上的点"]];
function draw(ctx,t,d,A) {
 const plane=A.plane(ctx,[200.0,180.0,800.0,500.0],{range:[-2.0,2.0,0.0,8.0],grid:false,axes:false});
 A.path(ctx,[[-1.0,1.0],[0.0,3.0],[1.0,2.0]],{id:"graph",plane,color:"blue"});
 A.point(ctx,"marker",[-0.5,2.0],{plane,color:"coral"});
}"""
    result = capture(tmp_path, plan, code)
    assert {row["status"] for row in result["worker"]["relation_observations"]} == {
        "passed"
    }
    geometry = result["worker"]["states"][0]["geometry"]
    start, middle, _ = geometry["graph"]["points"]
    assert geometry["marker"]["point"] == pytest.approx(
        [(a + b) / 2 for a, b in zip(start, middle)]
    )
    assert start[0] > 200 and start[1] > middle[1]


def test_a_region_record_requires_an_actual_visible_outline(tmp_path):
    from services.explainer_video import VideoError

    code = source(300, 250).replace("fill:0.1,width:2.0", "fill:0.0,width:0.0")
    with pytest.raises(VideoError, match="visible finite outline"):
        capture(tmp_path, shot(), code)


@pytest.mark.parametrize(
    ("pivot", "primitive", "expected_kind"),
    [
        (280, "dimension", None),
        (520, "dimension", "geometry_violation"),
        (280, "segment", None),
        (520, "arrow", "geometry_violation"),
        (280, "curved-arrow", "geometry_unobserved"),
    ],
)
def test_rendered_length_ratio_uses_actual_endpoints(
    tmp_path, pivot, primitive, expected_kind
):
    plan = {
        "id": "dimension-ratio",
        "duration": 4,
        "captions": [],
        "geometry": [
            {
                "id": "distance-ratio",
                "relation": "length_ratio",
                "segments": ["short", "long"],
                "ratio": 0.25,
                "when": [1, 3.9],
            },
        ],
    }
    first = 'A.dimension(ctx,[200.0,320.0],pivot,{id:"short",label:"0.5 m"});'
    second = 'A.dimension(ctx,pivot,[600.0,320.0],{id:"long",label:"2 m"});'
    if primitive == "segment":
        first = 'A.segment(ctx,[200.0,320.0],pivot,{id:"short"});'
        second = 'A.segment(ctx,pivot,[600.0,320.0],{id:"long"});'
    if primitive in ("arrow", "curved-arrow"):
        first = (
            'A.arrow(ctx,200.0,320.0,pivot[0],320.0,{id:"short",bend:BEND});'.replace(
                "BEND", "0.15" if primitive == "curved-arrow" else "0.0"
            )
        )
        second = 'A.arrow(ctx,pivot[0],320.0,600.0,320.0,{id:"long"});'
    code = (
        """const KEY_FRAMES = [[1.2,"建立关系"],[2.2,"读出比例"],[3.2,"保留结果"]];
function draw(ctx,t,d,A) {
  A.backdrop(ctx,{grain:false});
  const pivot = [PIVOT.0,320.0];
  DRAW_FIRST
  DRAW_SECOND
  return {ratio:0.25};
}""".replace("PIVOT", str(pivot))
        .replace("DRAW_FIRST", first)
        .replace("DRAW_SECOND", second)
    )
    result = capture(tmp_path, plan, code)
    issues = [
        row
        for row in result["layout_issues"]
        if row.get("requirement_id") == "distance-ratio"
    ]
    assert {row["kind"] for row in issues} == (
        {expected_kind} if expected_kind else set()
    )
    if expected_kind != "geometry_unobserved":
        records = result["worker"]["states"][0]["geometry"]
        assert records["short"]["points"][1][0] == pivot
        assert records["long"]["points"][0][0] == pivot
