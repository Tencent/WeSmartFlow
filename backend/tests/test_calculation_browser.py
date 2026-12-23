from services.explainer_video.lab.director.render.canvas import capture
from test_calculation_stage import MODEL

SOURCE = """const KEY_FRAMES=[[1.2,"共同数据已呈现"],[2.2,"输出同步更新"],[3.2,"最终关系"]];
function draw(ctx,t,d,A){A.backdrop(ctx,{grain:false});
 const M=A.calculation();
 const plane=A.plane(ctx,[100.0,160.0,700.0,500.0],{range:[0.0,4.0,0.0,8.0],grid:false});
 A.point(ctx,"position",M.ref("position"),{plane,radius:9.0});
 A.modelReadout(ctx,"value","输出",M.ref("output"),850.0,260.0,{digits:2});
 return {progress:t/d};}"""


def test_browser_consumes_the_exact_preflight_builder_and_rejects_an_unused_builder(
    tmp_path,
):
    shot = {
        "id": "shared",
        "duration": 4,
        "captions": [],
        "calculation_source": MODEL,
        "model_relations": [
            {
                "id": "same-output",
                "relation": "equal",
                "left": {"object": "position", "component": 1},
                "right": {"object": "value"},
                "when": [1, 3.8],
            },
            {
                "id": "internal-output",
                "relation": "equal",
                "left": {"node": "position", "component": 1},
                "right": {"node": "output"},
                "when": [1, 3.8],
            },
        ],
    }
    result = capture(tmp_path / "bound", shot, SOURCE)
    for state in result["worker"]["states"]:
        assert state["calculation_model"] == "process"
        assert state["model_bindings"]["value"]["value"] == 2 * state["seconds"]
        assert state["model_bindings"]["position"]["value"][1] == 2 * state["seconds"]
        assert state["model_bindings"]["position"]["component"] == "point"
        assert state["model_bindings"]["position"]["source_line"] == 5
    assert all(
        r["status"] == "passed" for r in result["worker"]["relation_observations"]
    )
    ignored = SOURCE.replace(
        "A.calculation()", 'A.model("other",{inputs:{output:1.0,position:[1.0,1.0]}})'
    )
    rejected = capture(tmp_path / "ignored", shot, ignored)
    assert any(
        r["kind"] == "calculation_binding_missing" for r in rejected["layout_issues"]
    )


def test_internal_arithmetic_stays_checked_through_a_fade(tmp_path):
    shot = {
        "id": "shared-fade",
        "duration": 4,
        "captions": [],
        "calculation_source": MODEL,
        "model_relations": [
            {
                "id": "internal",
                "relation": "equal",
                "left": {"node": "position", "component": 1},
                "right": {"node": "output"},
                "when": [1, 3.8],
            },
            {
                "id": "visible",
                "relation": "equal",
                "left": {"object": "position", "component": 1},
                "right": {"node": "output"},
                "when": [1, 3.8],
            },
        ],
    }
    faded = SOURCE.replace("A.point(ctx", "if (t >= 2) { A.point(ctx").replace(
        "return {progress", "} return {progress"
    )
    result = capture(tmp_path / "fade", shot, faded)
    rows = result["worker"]["relation_observations"]
    assert {row["status"] for row in rows if row["id"] == "internal"} == {"passed"}
    assert {row["status"] for row in rows if row["id"] == "visible"} == {
        "unobserved",
        "passed",
    }

    invisible = SOURCE.replace(" const plane", " ctx.globalAlpha = 0;\n const plane")
    result = capture(tmp_path / "invisible", shot, invisible)
    assert any(
        row["kind"] == "calculation_binding_missing" for row in result["layout_issues"]
    )
