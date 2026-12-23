"""A generic numeric graph drives geometry and readouts, verified in the real host."""

import pytest

from services.explainer_video import VideoError
from services.explainer_video.lab.director.render.canvas import capture


def shot():
    return {
        "id": "model",
        "duration": 4,
        "captions": [],
        "model_relations": [
            {
                "id": "value-equality",
                "relation": "equal",
                "left": {"object": "output-point", "component": 1},
                "right": {"object": "output-value"},
                "when": [1, 3.9],
            }
        ],
    }


def source(value=2, wrong=False, fake=False):
    displayed = 'M.ref("unrelated")' if wrong else 'M.ref("output")'
    point = "[2.0,4.0]" if fake else 'M.ref("position")'
    return (
        """const KEY_FRAMES = [[1.2,"状态与读数完整"],[2.2,"轨迹与状态完整"],[3.2,"最终结果完整"]];
function draw(ctx,t,d,A) {
 A.backdrop(ctx,{grain:false});
 const M = A.model("mechanism",{inputs:{input:INPUT,gain:2.0,unrelated:99.0},derived:{
  output:{deps:["input","gain"],compute:(x,g)=>x*g},
  position:{deps:["input","output"],compute:(x,y)=>[x,y]},
  samples:{deps:["gain"],compute:g=>[0.0,1.0,2.0,3.0].map(x=>[x,g*x])}
 }});
 const plane=A.plane(ctx,[100.0,160.0,700.0,500.0],{range:[0.0,6.0,0.0,12.0],grid:false,axes:true});
 A.modelCurve(ctx,"trajectory",M.ref("samples"),{plane:plane,color:"blue",width:3.0,progress:1.0});
 A.point(ctx,"output-point",POINT,{plane:plane,radius:7.0,color:A.C.coral,progress:1.0});
 A.modelReadout(ctx,"output-value","输出",DISPLAY,850.0,250.0,{digits:2,color:A.C.ink});
 return {equal:true, progress:t/d};
}""".replace("INPUT", str(float(value)))
        .replace("POINT", point)
        .replace("DISPLAY", displayed)
    )


def test_changing_one_input_changes_the_point_and_readout_from_the_same_graph(tmp_path):
    for value in (2, 4):
        result = capture(tmp_path / str(value), shot(), source(value))
        assert not any(
            row["kind"].startswith("model_") for row in result["layout_issues"]
        )
        frame = result["worker"]["states"][0]
        assert frame["model_bindings"]["output-point"]["value"] == [value, 2 * value]
        assert frame["model_bindings"]["output-value"]["value"] == 2 * value
        assert any(label["text"] == f"{2 * value:.2f}" for label in frame["labels"])
        assert frame["models"]["mechanism"]["dependencies"]["position"] == [
            "input",
            "output",
        ]
        assert all(
            row["status"] == "passed"
            for row in result["worker"]["relation_observations"]
        )


def test_changing_only_the_display_node_does_not_change_geometric_truth(tmp_path):
    result = capture(tmp_path, shot(), source(wrong=True))
    assert not result["technical_pass"]
    assert any(
        row["kind"] == "model_relation_violation" for row in result["layout_issues"]
    )
    assert result["worker"]["states"][0]["state"]["equal"] is True


def test_an_independent_point_array_cannot_impersonate_a_model_binding(tmp_path):
    result = capture(tmp_path, shot(), source(fake=True))
    assert any(
        row["kind"] == "model_binding_missing" for row in result["layout_issues"]
    )


def test_opaque_refs_cannot_be_forged_and_conflicting_same_frame_models_fail(tmp_path):
    fake = source().replace('M.ref("output")', '{model:"mechanism",node:"output"}')
    with pytest.raises(VideoError, match="opaque"):
        capture(tmp_path / "forged", shot(), fake)
    conflict = source().replace(
        "const plane=", 'A.model("mechanism",{inputs:{input:7.0}}); const plane='
    )
    with pytest.raises(VideoError, match="changed within"):
        capture(tmp_path / "conflict", shot(), conflict)
