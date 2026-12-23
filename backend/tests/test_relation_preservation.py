"""A repair can recover its own verified consumers without inheriting approval."""

import json
from services.explainer_video.lab.director.core.relation_progress import (
    observe,
    preservation,
)


def requirement():
    return {
        "id": "same-value",
        "relation": "equal",
        "left": {"object": "mark"},
        "right": {"object": "value"},
        "when": [1, 3],
    }


def recorded(tmp_path):
    prior = tmp_path / "prior"
    prior.mkdir()
    source = """function draw(ctx,t,d,A){
 const M=A.calculation();
 A.segment(ctx,[100,300],[700,300],{id:"mark",value:M.ref("amount"),domain:[0,10]});
 A.text(ctx,{id:"value",value:M.ref("amount"),digits:1},800,300);
}"""
    (prior / "component.js").write_text(source)
    (prior / "preview.json").write_text(json.dumps({"identity": "before"}))
    (prior / "worker-result.json").write_text(
        json.dumps(
            {
                "states": [
                    {
                        "seconds": 2,
                        "model_bindings": {
                            "mark": {
                                "model": "shared",
                                "node": "amount",
                                "value": 4,
                                "alpha": 1,
                                "component": "segment",
                                "source_line": 3,
                            },
                            "value": {
                                "model": "shared",
                                "node": "amount",
                                "value": 4,
                                "alpha": 1,
                                "component": "text",
                                "source_line": 4,
                            },
                        },
                    }
                ]
            }
        )
    )
    state = {
        "versions": {
            "s1": [
                {
                    "identity": "before",
                    "directory": str(prior),
                    "n": 1,
                    "previewed": True,
                }
            ]
        }
    }
    observe(
        state,
        "s1",
        "before",
        [requirement()],
        [{"id": "same-value", "status": "passed", "seconds": 2}],
    )
    return state, prior


def test_preservation_names_the_previously_measured_consumers_and_exact_source(
    tmp_path,
):
    state, prior = recorded(tmp_path)
    observe(
        state,
        "s1",
        "after",
        [requirement()],
        [{"id": "same-value", "status": "unobserved", "seconds": 2}],
    )
    out = preservation(state, "s1", [requirement()])
    row = out["relations"][0]
    assert row["previous_identity"] == "before" and row["id"] == "same-value"
    assert {x["id"] for x in row["consumers"]} == {"mark", "value"}
    assert any(
        "A.segment" in x["source_excerpt"] and 'M.ref("amount")' in x["source_excerpt"]
        for x in row["consumers"]
    )
    assert "not approval" in out["scope"] and len(json.dumps(out)) < 6000


def test_changed_relation_or_missing_artifact_does_not_invent_a_preserved_proof(
    tmp_path,
):
    state, prior = recorded(tmp_path)
    changed = {**requirement(), "when": [1.5, 3]}
    assert not preservation(state, "s1", [changed])["relations"]
    (prior / "worker-result.json").unlink()
    assert not preservation(state, "s1", [requirement()])["relations"]


def test_mismatched_artifact_identity_cannot_supply_restoration_source(tmp_path):
    state, prior = recorded(tmp_path)
    (prior / "preview.json").write_text(json.dumps({"identity": "other"}))
    assert not preservation(state, "s1", [requirement()])["relations"]


def test_repair_receives_measured_arc_geometry_even_without_model_bindings(tmp_path):
    state, prior = recorded(tmp_path)
    arc_ratio = {
        "id": "motion",
        "relation": "arc_length_ratio",
        "arcs": ["outer", "inner"],
        "ratio": 3,
        "when": [2.5, 5],
    }
    source = "A.ring(ctx,x,y,r1,outerOptions);\nA.ring(ctx,x,y,r2,innerOptions);"
    (prior / "component.js").write_text(source)
    arc = {
        "type": "arc",
        "center": [450, 480],
        "start": -1.57,
        "sweep": 0.2,
        "alpha": 1,
        "clipped": False,
        "solid": True,
    }
    frame = {
        "seconds": 3,
        "geometry": {"outer": {**arc, "radius": 330}, "inner": {**arc, "radius": 110}},
        "scene": {
            "objects": [
                {"component": "ring", "line": 1},
                {"component": "ring", "line": 2},
            ]
        },
    }
    (prior / "worker-result.json").write_text(json.dumps({"states": [frame]}))
    observe(
        state,
        "s1",
        "before",
        [arc_ratio],
        [{"id": "motion", "seconds": 3, "status": "passed"}],
    )
    observe(
        state,
        "s1",
        "after",
        [arc_ratio],
        [{"id": "motion", "seconds": 3, "status": "unobserved"}],
    )
    before = json.dumps(state, sort_keys=True)
    (row,) = preservation(state, "s1", [arc_ratio])["relations"]
    assert row["previous_identity"] == "before" and row["previous_samples"] == 1
    sample = row["geometry_sample"]
    assert sample["seconds"] == 3 and [
        item["radius"] for item in sample["objects"]
    ] == [330, 110]
    assert [
        site["source_excerpt"] for site in sample["frame_draw_calls"]
    ] == source.splitlines()
    assert all("source_line" not in item for item in sample["objects"])
    assert json.dumps(state, sort_keys=True) == before

    frame["geometry"].pop("outer")
    frame["model_bindings"] = {"stranger": {"alpha": 1, "source_line": 2}}
    (prior / "worker-result.json").write_text(json.dumps({"states": [frame]}))
    assert not preservation(state, "s1", [arc_ratio])["relations"]
