"""Existing text and segments must consume a scalar without extra display objects."""

import pytest
from services.explainer_video import VideoError
from services.explainer_video.lab.director.render.canvas import capture


def shot():
    return {
        "id": "bound-marks",
        "duration": 3,
        "captions": [],
        "model_relations": [
            {
                "id": "same-observation",
                "relation": "equal",
                "left": {"object": "encoded-mark"},
                "right": {"object": "encoded-text"},
                "when": [0.5, 2.9],
            }
        ],
    }


def source(value=4, *, fake=False, progress=1, domain=(0, 10)):
    reference = '{model:"shared",node:"output"}' if fake else 'M.ref("output")'
    return (
        """const KEY_FRAMES=[[.6,"量的实际编码"],[1.5,"量与实际读数"],[2.5,"实际结果保持"]];
function draw(ctx,t,d,A){
 A.backdrop(ctx,{grain:false});
 const M=A.model("shared",{inputs:{output:VALUE}});
 A.segment(ctx,[200.0,400.0],[800.0,400.0],{id:"encoded-mark",value:REFERENCE,
   domain:[DOMAIN],width:8.0,color:"blue",progress:PROGRESS});
 A.text(ctx,{id:"encoded-text",value:REFERENCE,digits:1,prefix:"量 ",suffix:" u"},
   900.0,300.0,28.0,A.C.ink,"center","mono");
 return {equal:true};
}""".replace("VALUE", str(float(value)))
        .replace("REFERENCE", reference)
        .replace("PROGRESS", str(float(progress)))
        .replace("DOMAIN", ",".join(map(str, domain)))
    )


def test_one_scalar_changes_the_visible_segment_and_existing_text(tmp_path):
    for value in (2, 7):
        out = capture(tmp_path / str(value), shot(), source(value))
        state = out["worker"]["states"][0]
        bindings = state["model_bindings"]
        assert (
            bindings["encoded-mark"]["value"]
            == bindings["encoded-text"]["value"]
            == value
        )
        assert (
            bindings["encoded-mark"]["component"] == "segment"
            and bindings["encoded-text"]["component"] == "text"
        )
        geometry = state["geometry"]["encoded-mark"]
        assert geometry["points"][1] == pytest.approx([200 + 60 * value, 400])
        assert geometry["encoding"]["domain"] == [0, 10]
        label = next(
            row for row in state["labels"] if row.get("object_id") == "encoded-text"
        )
        assert label["text"] == f"量 {value:.1f} u"
        scene_text = next(
            obj
            for obj in state["scene"]["objects"]
            if obj["component"] == "text" and obj["line"] == label["source_line"]
        )
        assert scene_text["label"] == label["text"]
        assert all(
            row["status"] == "passed" for row in out["worker"]["relation_observations"]
        )
        assert not any(
            row["kind"].startswith(("model_", "calculation_"))
            for row in out["layout_issues"]
        )


def test_unconsumed_refs_and_returned_booleans_do_not_make_a_binding(tmp_path):
    src = source()
    src = src.replace('id:"encoded-mark",value:M.ref("output"),', "")
    src = src.replace(
        '{id:"encoded-text",value:M.ref("output"),digits:1,prefix:"量 ",suffix:" u"}',
        '"4.0"',
    )
    out = capture(tmp_path, shot(), src)
    assert any(row["kind"] == "model_binding_missing" for row in out["layout_issues"])


def test_fake_ref_and_out_of_scale_value_cannot_claim_a_visible_encoding(tmp_path):
    with pytest.raises(VideoError, match="opaque"):
        capture(tmp_path / "fake", shot(), source(fake=True))
    with pytest.raises(VideoError, match="domain"):
        capture(tmp_path / "range", shot(), source(12))


def test_segment_progress_is_visibility_not_an_independent_numeric_animation(tmp_path):
    out = capture(tmp_path, shot(), source(progress=0.4))
    state = out["worker"]["states"][0]
    assert state["geometry"]["encoded-mark"]["points"][1] == pytest.approx([440, 400])
    assert state["model_bindings"]["encoded-mark"]["alpha"] == pytest.approx(0.4)
    assert any(row["kind"] == "model_binding_missing" for row in out["layout_issues"])


def test_existing_collision_gate_still_checks_bound_text(tmp_path):
    src = source().replace(
        "return {equal:true};",
        """for(let i=0;i<24;i++){
      A.text(ctx,{id:"crowded-"+i,value:M.ref("output"),digits:1,prefix:"拥挤 "},900.0,300.0,28.0,A.C.ink);
    } return {equal:true};""",
    )
    out = capture(tmp_path, shot(), src)
    collisions = [
        row for row in out["layout_issues"] if row["kind"] == "text_collision"
    ]
    assert collisions and any(
        any(v for v in row.get("object_ids", [])) for row in collisions
    )
    assert any(
        any(v is not None for v in row.get("source_lines", [])) for row in collisions
    )


def test_scalar_selectors_are_not_silently_repaired_as_vectors(tmp_path):
    contract = shot()
    contract["model_relations"][0]["left"]["component"] = 1
    out = capture(tmp_path, contract, source())
    assert any(
        row.get("problem_code") == "component_out_of_range"
        for row in out["layout_issues"]
    )


def test_explicit_vector_component_drives_both_the_glyph_and_the_mark(tmp_path):
    src = (
        source()
        .replace("output:4.0", "output:[9.0,4.0]")
        .replace("digits:1", "component:1,digits:1")
        .replace("domain:[0,10]", "component:1,domain:[0,10]")
    )
    contract = shot()
    for side in ("left", "right"):
        contract["model_relations"][0][side]["component"] = 1
    out = capture(tmp_path, contract, src)
    state = out["worker"]["states"][0]
    assert state["model_bindings"]["encoded-text"]["value"] == 4
    assert state["model_bindings"]["encoded-text"]["source_component"] == 1
    assert any(row["text"] == "量 4.0 u" for row in state["labels"])
    assert state["geometry"]["encoded-mark"]["points"][1] == pytest.approx([440, 400])
    assert all(
        row["status"] == "passed" for row in out["worker"]["relation_observations"]
    )


def test_the_unshown_vector_component_cannot_pass_as_the_displayed_component(tmp_path):
    src = (
        source()
        .replace("output:4.0", "output:[9.0,4.0]")
        .replace("digits:1", "component:1,digits:1")
        .replace("domain:[0,10]", "component:1,domain:[0,10]")
    )
    contract = shot()
    contract["model_relations"][0]["left"]["component"] = 0
    out = capture(tmp_path, contract, src)
    assert any(
        row.get("problem_code") == "component_not_encoded"
        for row in out["layout_issues"]
    )


def test_wrong_model_shape_names_the_node_and_a_legal_repair(tmp_path):
    src = source().replace("output:4.0", "output:[9.0,4.0]")
    with pytest.raises(VideoError, match="output.*vector.*component"):
        capture(tmp_path, shot(), src)


def test_existing_readout_can_display_an_explicit_vector_component(tmp_path):
    src = (
        source()
        .replace("output:4.0", "output:[9.0,4.0]")
        .replace("domain:[0,10]", "component:1,domain:[0,10]")
    )
    src = src.replace(
        'A.text(ctx,{id:"encoded-text",value:M.ref("output"),digits:1,prefix:"量 ",suffix:" u"},\n   900.0,300.0,28.0,A.C.ink,"center","mono");',
        'A.modelReadout(ctx,"encoded-text","量",M.ref("output"),900.0,300.0,{component:1,digits:1});',
    )
    contract = shot()
    for side in ("left", "right"):
        contract["model_relations"][0][side]["component"] = 1
    out = capture(tmp_path, contract, src)
    assert all(
        row["status"] == "passed" for row in out["worker"]["relation_observations"]
    )
    assert any(row["text"] == "4.0" for row in out["worker"]["states"][0]["labels"])


def test_illegal_ref_index_names_its_actual_source_line_before_undefined_spreads(
    tmp_path,
):
    src = source().replace(
        "A.segment(ctx,", 'const wrong=M.ref("output")[1];\n A.segment(ctx,'
    )
    with pytest.raises(VideoError, match="output.*opaque.*M.value") as error:
        capture(tmp_path, shot(), src)
    assert "wrong=M.ref" in str(error.value)
