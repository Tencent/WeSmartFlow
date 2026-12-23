"""Relation regression feedback is returned through the production preview tool."""

import asyncio
import json

from services.explainer_video.lab.director.stages.visual import registry
from test_board_stage import ready_board
from test_director_film import SOURCE
from test_visual_agent import make_preview, no_calibration


def test_fixing_a_new_relation_does_not_hide_an_old_one_lost_by_the_revision(tmp_path):
    session, _ = ready_board(tmp_path)
    board = session.state["storyboard"]
    sid = board["shots"][0]["shot_id"]
    board["shots"][0]["model_relations"] = [
        {
            "id": "kept",
            "relation": "equal",
            "left": {"object": "a"},
            "right": {"object": "b"},
            "when": [1, 4],
        },
        {
            "id": "fixed",
            "relation": "equal",
            "left": {"object": "a"},
            "right": {"object": "c"},
            "when": [1, 4],
        },
    ]
    session.set_storyboard(
        board["shots"], theme=board["theme"], theme_reason=board["theme_reason"]
    )
    session.state["storyboard_review"] = {"key": session.storyboard_key(), "pass": True}
    session.state["selected"] = {sid: "测试关系保持"}
    calls = []

    def preview(folder, shot, source):
        p = make_preview(folder, shot, source)
        calls.append(p["identity"])
        p["worker"]["relation_observations"] = [
            {
                "id": "kept",
                "seconds": 2,
                "status": "passed" if len(calls) == 1 else "unobserved",
                "evidence": "旧关系缺证据",
            },
            {
                "id": "fixed",
                "seconds": 2,
                "status": "failed" if len(calls) == 1 else "passed",
                "evidence": "新关系已修复",
            },
        ]
        return p

    tools = registry(session, None, capture_fn=preview, calibrate_fn=no_calibration)

    async def call(name, **kwargs):
        return [
            json.loads(row) async for row in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    async def run():
        await call("write_canvas", shot_id=sid, source=SOURCE)
        first = await call("render_preview", shot_id=sid)
        await call("write_canvas", shot_id=sid, source=SOURCE.replace("50", "61"))
        second = await call("render_preview", shot_id=sid)
        return first, second

    first, second = asyncio.run(run())
    assert not first["relation_progress"]["regressions"]
    assert second["relation_progress"]["regressions"][0]["requirement_id"] == "kept"
    assert not second["technical_pass"] and not second["review_eligible"]
    assert any(row["kind"] == "relation_regression" for row in second["layout_issues"])
    assert {r["id"] for r in second["binding_feedback"]["requirements"]} == {
        "kept",
        "fixed",
    }
    trace = [
        json.loads(row)
        for row in (session.folder / "decisions.jsonl").read_text().splitlines()
    ]
    relations = [row for row in trace if row["plugin"] == "core.relation_progress"]
    assert len(relations) == 2 and relations[-1]["identity"] == calls[-1]
    assert relations[-1]["regressions"][0]["previous_identity"] == calls[0]
