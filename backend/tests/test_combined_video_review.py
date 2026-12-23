"""Daily-course cuts use one reviewer and restore only checked candidates."""

import asyncio
import json
from pathlib import Path

import pytest

from agent_core.llm.base import LLMResponse
from services.explainer_video.lab.director.render.canvas import capture
from services.explainer_video.lab.director.stages import parallel
from services.explainer_video.lab.director.stages.visual import VisualSession
from test_parallel_film import FakeAgent
from test_visual_agent import editorial_ready, make_preview, no_calibration


@pytest.mark.parametrize("better_revision", [True, False])
def test_combined_review_cap_and_version_selection(tmp_path, better_revision):
    editorial = editorial_ready(tmp_path / "editorial")
    editorial.state["combined_film_review"] = True
    editorial.persist()

    class Reviewer:
        model_name = "fixture-combined"
        calls = 0

        async def async_think(self, messages, **kwargs):
            self.calls += 1
            first = self.calls == 1
            improved = not first and better_revision
            return LLMResponse(
                content=json.dumps(
                    {
                        "observations": {
                            f"beat-{i}": f"Observed frame {i}" for i in range(6)
                        },
                        "blockers": []
                        if improved
                        else [
                            {
                                "shot_id": "beat-2",
                                "rule": "science",
                                "evidence": "Wrong relation at 2s",
                            }
                        ],
                        "explanation": 4 if first or improved else 2,
                        "aesthetics": 4,
                    }
                )
            )

    reviewer = Reviewer()
    session = VisualSession(
        tmp_path / "visual", editorial.folder, reviewer_model=reviewer.model_name
    )
    session.state.update(
        storyboard_required=False,
        pilot_parallel=True,
        status="style_ready_for_full_production",
    )
    session.persist()
    agent = FakeAgent(delay=0, rewrite={"beat-2"})

    def capture_with_review_hint(*args, **kwargs):
        preview = make_preview(*args, **kwargs)
        preview["layout_issues"] = [
            {
                "kind": "subject_too_small",
                "severity": "review_required",
                "evidence": "Check whether the subject is legible.",
            }
        ]
        return preview

    result = asyncio.run(
        parallel.run_film(
            session.folder,
            editorial.folder,
            raw=agent,
            review_raw=reviewer,
            capture_fn=capture_with_review_hint,
            calibrate_fn=no_calibration,
            export_fn=lambda _: {"video": "film.mp4"},
            concurrency=3,
        )
    )
    assert result["status"] == "film_ready_for_human_review", result
    assert reviewer.calls == result["film_review_rounds"] == 2
    persisted = json.loads(session.path.read_text())
    chosen = persisted["film_review_ledger"][int(better_revision)]["key"]
    assert all(
        row["key"] in persisted["film_reviews"]
        for row in persisted["film_review_ledger"]
    )
    assert persisted["selected_film_review_key"] == chosen
    traces = [
        json.loads(path.read_text())["context"]
        for path in session.folder.glob("visual-review-response-*.json")
    ]
    assert len(traces) == 2
    assert all(row["stage"] == "film_review" and row["images"] >= 6 for row in traces)
    assert all(len(row["dependencies"]["shot_identities"]) == 6 for row in traces)
    package = json.loads((session.folder / "candidate/review-package.json").read_text())
    assert package["publish"]["publishable"] is better_revision


def test_region_check_catches_one_frame_collision_and_accepts_separate_boxes(tmp_path):
    source = """
function draw(ctx,t,d,A) {
  A.backdrop(ctx,{grain:false});
  A.math(ctx,"F=ma",720,320,42,A.C.ink);
  const shift=t>=1.04 && t<1.08 ? 250 : 0;
  A.graphic(ctx,"spring",() => {
    A.path(ctx,[[300+shift,318],[340+shift,318],[355+shift,285],
      [375+shift,350],[395+shift,285],[415+shift,350],
      [435+shift,285],[455+shift,350],[475+shift,318],[520+shift,318]],
      {color:"blue",width:6});
  });
  return {};
}
"""
    shot = {"id": "spring", "duration": 3, "captions": [], "strict_regions": True}
    collision = capture(tmp_path, shot, source)
    issues = [
        row
        for row in collision["layout_issues"]
        if row["kind"] == "scene_region_text_obstruction"
    ]
    assert len(issues) == 1
    assert issues[0]["seconds"] == pytest.approx(25 / 24)
    assert issues[0]["elements"] == ["F = ma"]
    assert not collision["technical_pass"]

    separated = capture(tmp_path, shot, source.replace("? 250 : 0", "? 0 : 0"))
    assert not any(
        row["kind"].startswith("scene_region_") for row in separated["layout_issues"]
    )
    assert separated["technical_pass"]


def test_topic_specific_geometry_is_encoded_without_a_scene_template(tmp_path):
    source = """
function draw(ctx,t,d,A) {
  A.backdrop(ctx,{grain:false});
  A.heading(ctx,"三角形中的斯特瓦尔特定理");
  const x=300 + 160*A.clamp(t/d);
  A.graphic(ctx,"triangle and cevian",() => {
    A.path(ctx,[[170,460],[310,200],[540,460],[170,460]],{color:"ink",width:4});
    A.segment(ctx,[310,200],[x,460],{color:"blue",width:4});
    A.point(ctx,"d",[x,460],{color:"coral",radius:6});
  });
  A.math(ctx,"b^2m+c^2n=a(d^2+mn)",630,320,30,A.C.ink);
  return {};
}
"""
    shot = {
        "id": "stewart",
        "duration": 2,
        "strict_regions": True,
        "captions": [
            {
                "zh": "沿底边移动分点 D，线段 AD 随之改变。",
                "en": "Move D along the base. The length AD changes.",
                "start": 0,
                "end": 2,
            }
        ],
    }
    preview = capture(tmp_path, shot, source, video=True)
    assert preview["worker"]["region_frames"] == 48
    assert preview["technical_pass"], preview["layout_issues"]
    assert (Path(preview["directory"]) / "picture.mp4").stat().st_size > 0


@pytest.mark.parametrize(
    ("overlays", "expected"),
    [
        ("", None),
        (
            'A.heading(ctx,"First heading"); A.heading(ctx,"Second heading");',
            "scene_region_text_collision",
        ),
        (
            "ctx.fillStyle=A.C.paper;ctx.fillRect(370,295,160,50);",
            "scene_region_text_obstruction",
        ),
    ],
)
def test_card_label_allows_containment_but_checks_dense_or_covered_text(
    tmp_path, overlays, expected
):
    source = """
function draw(ctx,t,d,A) {
  A.backdrop(ctx,{grain:false});
  ctx.fillStyle=A.C.paper;
  ctx.fillRect(220,170,460,300);
  ctx.strokeStyle=A.C.blue;
  ctx.lineWidth=4;
  ctx.strokeRect(220,170,460,300);
  A.text(ctx,"My title",450,320,32,A.C.ink);
  OVERLAYS
}
""".replace("OVERLAYS", overlays)
    shot = {"id": "card", "duration": 2, "captions": [], "strict_regions": True}
    preview = capture(tmp_path, shot, source)
    kinds = {row["kind"] for row in preview["layout_issues"]}
    if expected:
        assert expected in kinds
        assert not preview["technical_pass"]
    else:
        assert not kinds
        assert preview["technical_pass"]


def test_layout_boxes_keep_clearance_during_motion_and_allow_padded_card_text(tmp_path):
    source = """
function draw(ctx,t,d,A) {
  A.backdrop(ctx,{grain:false});
  const card = [100,170,450,380];
  const object = [580,230,630,280];
  const label = A.placeBox([610,230,705,275], [482,170,1190,530], [[580,230,870,280]]);
  if (!label) throw Error("no label box");
  A.graphic(ctx,"card",() => {
    ctx.fillStyle=A.C.paper;
    ctx.fillRect(card[0],card[1],card[2]-card[0],card[3]-card[1]);
  },{separate:true});
  A.graphic(ctx,"explanation",() => {
    A.text(ctx,"Card note",275,265,22,A.C.ink);
  },{separate:true,parent:"card"});
  A.graphic(ctx,"fixed label",() => {
    A.text(ctx,"Read here",(label[0]+label[2])/2,(label[1]+label[3])/2,22,A.C.ink);
  },{separate:true});
  A.graphic(ctx,"moving object",() => {
    const x = object[0] + 240*A.ramp(t,0.3,2.6) + (t>=1.04 && t<1.08 ? 0 : 0);
    ctx.fillStyle=A.C.blue;
    ctx.fillRect(x,object[1],50,50);
  },{separate:true});
}
"""
    shot = {
        "id": "box-clearance",
        "duration": 3,
        "captions": [],
        "strict_regions": True,
    }
    clear = capture(tmp_path, shot, source)
    assert clear["technical_pass"], clear["layout_issues"]

    colliding_source = source.replace("? 0 : 0", "? -360 : 0")
    collision = capture(tmp_path, shot, colliding_source)
    issues = [
        row
        for row in collision["layout_issues"]
        if row["kind"] == "scene_region_box_violation"
    ]
    assert any(
        row["seconds"] == pytest.approx(25 / 24) and "moving object" in row["elements"]
        for row in issues
    )
    assert not collision["technical_pass"]

    overflowing = capture(
        tmp_path, shot, source.replace('"Card note",275,265', '"Card note",125,265')
    )
    assert any(
        row["kind"] == "scene_region_box_violation"
        and row["collision_key"][0] == "containment"
        for row in overflowing["layout_issues"]
    )
    assert not overflowing["technical_pass"]


def test_ungrouped_stroke_reports_its_unclipped_box_during_animation(tmp_path):
    source = """
function draw(ctx,t,d,A) {
  A.backdrop(ctx,{grain:false});
  const end = t >= 1.04 && t < 1.08 ? 4800 : 800;
  A.segment(ctx,[160,240],[end,240],{color:"blue",width:32});
}
"""
    shot = {"id": "animated-bar", "duration": 2, "captions": [], "strict_regions": True}
    preview = capture(tmp_path, shot, source)
    issue = next(
        row
        for row in preview["layout_issues"]
        if row["collision_key"] == ["canvas_overflow", "ungrouped drawing"]
    )
    assert issue["seconds"] == pytest.approx(25 / 24)
    assert issue["bounds"] == [[144, 224, 4816, 256]]
    assert not preview["technical_pass"]


def test_program_moves_a_legend_once_for_its_entire_shot(tmp_path):
    source = """
function draw(ctx,t,d,A) {
  A.backdrop(ctx,{grain:false});
  A.heading(ctx,"乐器振动");
  const tip = 270 + 40*A.ramp(t,0.2,1.8);
  A.line(ctx,140,tip,490,tip,A.C.blue,5.0);
  A.movable(ctx,"string-legend",() => {
    A.dot(ctx,237,291,4.0,A.C.blue);
    A.text(ctx,"振动中的琴弦",250,291,24.0,A.C.ink,"left");
  }, {axis:"y",maxShift:54.0});
}
"""
    shot = {"id": "sound", "duration": 2, "captions": [], "strict_regions": True}
    preview = capture(tmp_path, shot, source)
    (adjustment,) = preview["worker"]["layout_adjustments"]
    assert adjustment["name"] == "string-legend"
    assert adjustment["dx"] == 0 and adjustment["dy"] != 0
    bounds = [
        next(
            label["bounds"]
            for label in frame["labels"]
            if label["text"] == "振动中的琴弦"
        )
        for frame in preview["worker"]["states"]
    ]
    assert all(box == bounds[0] for box in bounds)
    assert not [
        row
        for row in preview["layout_issues"]
        if row["kind"].startswith("scene_region_")
    ]
