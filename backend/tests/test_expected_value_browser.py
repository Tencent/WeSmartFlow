from services.explainer_video.lab.director.render.canvas import capture


SOURCE = """const KEY_FRAMES=[[.6,"实际数值完整显示"],[1.4,"一个读数与编码"],[2.5,"最终结果保持"]];
function draw(ctx,t,d,A){
 A.backdrop(ctx,{grain:false});
 const M=A.calculation();
 A.text(ctx,{id:"actual-value",value:M.ref("amount"),digits:0},500.0,300.0,34.0,A.C.ink);
}"""
MODEL = 'function buildModel(t,d,A){return A.model("shared",{inputs:{amount:12.0}});}'


def test_single_visible_value_uses_an_independent_expected_contract_number(tmp_path):
    shot = {
        "id": "expected",
        "duration": 3,
        "captions": [],
        "calculation_source": MODEL,
        "model_relations": [
            {
                "id": "matches-expected",
                "relation": "equal",
                "left": {"object": "actual-value"},
                "right": {"value": 12},
                "when": [0.5, 2.9],
            }
        ],
    }
    good = capture(tmp_path / "good", shot, SOURCE)
    assert all(
        row["status"] == "passed" for row in good["worker"]["relation_observations"]
    )
    assert list(good["worker"]["states"][0]["model_bindings"]) == ["actual-value"]
    shot["calculation_source"] = MODEL.replace("12.0", "13.0")
    bad = capture(tmp_path / "bad", shot, SOURCE)
    assert any(
        row["kind"] == "model_relation_violation" for row in bad["layout_issues"]
    )
