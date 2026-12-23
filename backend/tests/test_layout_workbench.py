import json

import pytest
from playwright.sync_api import sync_playwright

from services.explainer_video import VideoError
from services.explainer_video.lab.director.render.canvas import validate_source
from services.explainer_video.lab.director.stages.layout_adjustment import (
    edit_page,
    inspection_source,
    save_boxes,
    shots,
)
from services.explainer_video.common import digest


def test_individual_boxes_keep_their_edits_across_frames_and_exports(tmp_path):
    source = """// The emoji exercises Acorn's UTF-16 offsets 🧪
function draw(ctx,t,d,A) {
  A.backdrop(ctx,{grain:false});
  for (const [i, name] of ["第一张", "第二张"].entries()) {
    if (i === 0 && t > 2.5) continue;
    A["text"](ctx,name,300+230*i+20*t,210,32,A.C.ink);
  }
  ctx.fillStyle=A.C.blue;
  ctx.beginPath(); ctx.rect(100+20*t,300,80,40); ctx.fill();
  return {};
}"""
    sid = "s1"
    shot = {"id": sid, "title": "动画", "duration": 4, "captions": []}
    session = tmp_path / "director-session.json"
    session.write_text(
        json.dumps(
            {"story": {"shots": [shot]}, "components": {sid: {"source": source}}}
        )
    )
    assert shots(tmp_path) == [{"shot_id": sid, "title": shot["title"]}]
    editor = tmp_path / "edit.html"
    editor.write_text(edit_page(tmp_path, sid))
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.goto(editor.as_uri())
        page.locator("#elements button").first.wait_for()

        def bounds(at):
            return page.evaluate(
                """at => {
                window.__directorState(at, true);
                return Object.fromEntries(window.workbench.boxes().map(box => [box.text || box.name, box]));
            }""",
                at,
            )

        before = [bounds(at) for at in (1, 2, 3)]
        assert before[0]["第一张"]["id"] != before[0]["第二张"]["id"]
        assert before[0]["第二张"]["id"] == before[1]["第二张"]["id"]
        assert before[0]["第二张"]["id"] == before[2]["第二张"]["id"]
        path = before[1]["路径"]
        text = before[1]["第二张"]
        changes = {
            path["id"]: {"dx": 36, "dy": -10, "scale": 1.25, "anchor": [140, 300]},
            text["id"]: {"dx": -50, "dy": 15, "scale": 1, "anchor": [580, 210]},
        }
        with pytest.raises(VideoError, match="源码版本"):
            save_boxes(tmp_path, sid, "0" * 64, changes)
        with pytest.raises(VideoError, match="元素已不存在"):
            save_boxes(tmp_path, sid, digest(source), {"99999:1": changes[text["id"]]})
        save_boxes(tmp_path, sid, digest(source), changes)
        export = inspection_source(tmp_path, sid, source)
        validate_source(export)
        assert json.loads(session.read_text())["components"][sid]["source"] == source
        assert (
            inspection_source(tmp_path, sid, source + "\n// updated")
            == source + "\n// updated"
        )
        editor.write_text(edit_page(tmp_path, sid))
        page.reload()
        page.locator("#elements button").first.wait_for()
        for at, original in zip((1, 2, 3), before):
            adjusted = bounds(at)
            assert adjusted.get("第一张") == original.get("第一张")
            l, t, r, b = original["第二张"]["bounds"]  # noqa: E741
            assert adjusted["第二张"]["bounds"] == pytest.approx(
                [l - 50, t + 15, r - 50, b + 15]
            )
            l, t, r, b = original["路径"]["bounds"]  # noqa: E741
            assert adjusted["路径"]["bounds"] == pytest.approx(
                [
                    (l - 140) * 1.25 + 176,
                    (t - 300) * 1.25 + 290,
                    (r - 140) * 1.25 + 176,
                    (b - 300) * 1.25 + 290,
                ]
            )
        browser.close()
