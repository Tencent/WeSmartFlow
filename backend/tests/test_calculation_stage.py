"""Preflight values and rendered values share the same authored function."""

import asyncio
import json
from copy import deepcopy
import pytest
from services.explainer_video import VideoError
from services.explainer_video.lab.director.render.calculation import evaluate
from services.explainer_video.lab.director.render.canvas import identity
from services.explainer_video.lab.director.stages.visual import registry
from test_board_stage import ready_board

MODEL = """function buildModel(t,d,A) { return A.model("process", {inputs:{elapsed:t,gain:2.0},derived:{
 output:{deps:["elapsed","gain"],compute:(t,g)=>t*g},
 position:{deps:["elapsed","output"],compute:(t,y)=>[t,y]}
 }}); }"""


def test_preflight_executes_dependencies_and_rejects_nonfinite_missing_and_unbounded_work():
    rows = evaluate(MODEL, 4)
    assert [r["values"]["position"] for r in rows] == [[0, 0], [2, 4], [4, 8]]
    bounded = MODEL.replace("elapsed:t", "elapsed:A.lerp(1.0,3.0,A.ramp(t,0.0,d))")
    assert [r["values"]["position"] for r in evaluate(bounded, 4)] == [
        [1, 2],
        [2, 4],
        [3, 6],
    ]
    for source in (
        MODEL.replace("t*g", "t/0.0"),
        MODEL.replace('"gain"]', '"absent"]'),
        "function buildModel(t,d,A) { while(true){} }",
        "function buildModel(t,d,A) { return process.env; }",
    ):
        with pytest.raises(VideoError, match="rejected"):
            evaluate(source, 4)


def test_calculation_is_the_effective_shot_input_and_invalidates_old_render_identity(
    tmp_path,
):
    session, ed = ready_board(tmp_path)
    sid = ed.state["story"]["shots"][0]["id"]
    session.state["pilot_parallel"] = False
    session.state["selected"] = {sid: "Test shared calculation"}
    tools = registry(session, None)

    async def call():
        return [
            json.loads(r)
            async for r in tools.get("write_calculation").async_stream_run(
                shot_id=sid, source=MODEL
            )
        ][-1]

    before = identity(session.director.shot(sid), "source")
    result = asyncio.run(call())
    assert result["ok"] and result["samples"][1]["values"]["output"] > 0
    assert result["sample_count"] == 3
    assert [sample["seconds"] for sample in result["samples"]] == [
        0,
        ed.state["story"]["shots"][0]["duration"],
    ]
    assert "A.text" in result["consumer_api"]["scalar_text"]
    assert session.director.shot(sid)["calculation_source"] == MODEL
    assert identity(session.director.shot(sid), "source") != before
    assert asyncio.run(call())["unchanged"]


def test_parallel_worker_can_read_saved_numeric_evidence_after_reopening(tmp_path):
    from services.explainer_video.lab.director.stages.parallel import worker_tools
    from services.explainer_video.lab.director.stages.visual import VisualSession

    session, editorial = ready_board(tmp_path)
    shot, other = editorial.state["story"]["shots"][:2]
    sid = shot["id"]
    session.state.update(pilot_parallel=False, selected={sid: "Shared calculation"})
    session.persist()

    async def run_tool(tools, name, **kwargs):
        return [
            json.loads(row) async for row in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    result = asyncio.run(
        run_tool(
            worker_tools(registry(session, None), session, sid),
            "write_calculation",
            source=MODEL,
        )
    )
    assert result["ok"], result
    reopened = VisualSession(
        session.folder, editorial.folder, reviewer_model=session.reviewer_model
    )
    evidence = {
        "evidence_id": result["evidence_id"],
        "node": "position",
        "sample_offset": 1,
    }
    page = asyncio.run(
        run_tool(
            worker_tools(registry(reopened, None), reopened, sid),
            "read_calculation_evidence",
            **evidence,
        )
    )
    assert page["ok"], page
    assert page["samples"][0]["value"] == [shot["duration"] / 2, shot["duration"]]
    rejected = asyncio.run(
        run_tool(
            worker_tools(registry(reopened, None), reopened, other["id"]),
            "read_calculation_evidence",
            **evidence,
        )
    )
    assert not rejected["ok"]


def test_internal_relations_are_checked_before_saving_without_inventing_visible_objects(
    tmp_path,
):
    session, ed = ready_board(tmp_path)
    sid = ed.state["story"]["shots"][0]["id"]
    session.state.update(
        pilot_parallel=False, selected={sid: "Test an internal relation"}
    )
    session.director.state["model_contracts"] = {
        sid: [
            {
                "id": "shared-output",
                "relation": "equal",
                "left": {"node": "position", "component": 1},
                "right": {"node": "output"},
                "when": [1, 4],
            }
        ]
    }
    tools = registry(session, None)

    async def call(source, times=None):
        return [
            json.loads(r)
            async for r in tools.get("write_calculation").async_stream_run(
                shot_id=sid, source=source, times=times
            )
        ][-1]

    good = asyncio.run(call(MODEL))
    assert good["ok"] and good["internal_checks"]
    bad = asyncio.run(call(MODEL.replace("[t,y]", "[t,y+1.0]")))
    assert not bad["ok"] and "内部关系" in bad["error"]
    assert session.director.state["calculation_contracts"][sid]["source"] == MODEL
    uncovered = asyncio.run(call(MODEL, [0]))
    assert not uncovered["ok"] and "did not cover" in uncovered["error"]


def test_failed_source_update_does_not_partially_replace_the_calculation(
    tmp_path, monkeypatch
):
    from types import SimpleNamespace
    from services.explainer_video.lab.director.stages.tools.calculation import build

    session, ed = ready_board(tmp_path)
    sid = ed.state["story"]["shots"][0]["id"]
    session.state.update(pilot_parallel=False, selected={sid: "A versioned model"})
    original = {"source": MODEL, "source_digest": "old-model"}
    session.director.state["calculation_contracts"] = {sid: deepcopy(original)}
    session.director.state["components"][sid] = {
        "source": "existing source",
        "identity": "old-identity",
    }
    session.director.persist()

    def reject(*args):
        raise VideoError("current source cannot be revised")

    writer = build(
        SimpleNamespace(session=session, director=session.director, write=reject)
    )["write_calculation"]
    with pytest.raises(VideoError, match="cannot be revised"):
        writer(sid, MODEL.replace("gain:2.0", "gain:3.0"))
    assert session.director.state["calculation_contracts"][sid] == original
    saved = json.loads(session.director.path.read_text())
    assert saved["calculation_contracts"][sid] == original
    assert saved["components"][sid]["identity"] == "old-identity"
