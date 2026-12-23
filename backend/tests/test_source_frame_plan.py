"""Do not spend render attempts discovering a statically contradictory frame plan."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from services.explainer_video import VideoError
from services.explainer_video.lab.director.render.canvas import validate_source
from services.explainer_video.lab.director.stages.storyboard import (
    validate_source_frame_plan,
)


def source(declaration):
    return (
        declaration
        + "\nfunction draw(ctx,t,d,A) { A.backdrop(ctx, {grain:false}); return {time:t}; }"
    )


@pytest.mark.parametrize(
    "focus", ["标量输出与输入向量的对应", "分子头尾与油水边界的对应"]
)
def test_missing_completion_frame_is_rejected_without_rewriting_the_author_source(
    focus,
):
    board = {
        "visual_states": [
            {"start": 0, "end": 10, "complete_at": 9, "focus": focus},
            {"start": 10, "end": 20, "complete_at": 16, "focus": "最终比较"},
        ]
    }
    bad = source(
        'const KEY_FRAMES = [[7,"初始对象完整出现"],[11,"关系已完成"],[17,"最终比较完整出现"]];'
    )
    parsed = validate_source(bad)
    with pytest.raises(VideoError, match=r"\[9, 9.7\]s") as error:
        validate_source_frame_plan("s4", 20, board, parsed["key_frames"])
    assert focus in str(error.value) and "[7, 11, 17]" in str(error.value)
    good = source(
        'const KEY_FRAMES = [[7,"初始对象完整出现"],[9.5,"关系已完成"],[17,"最终比较完整出现"]];'
    )
    validate_source_frame_plan("s4", 20, board, validate_source(good)["key_frames"])


def test_parser_never_evaluates_dynamic_key_frames_and_legacy_sources_remain_valid():
    dynamic = source('const KEY_FRAMES = [1,2,3].map(t => [t,"动态表达式"]);')
    parsed = validate_source(dynamic)
    assert parsed["valid"] and parsed["key_frames"] is None
    with pytest.raises(VideoError, match="literal KEY_FRAMES"):
        validate_source_frame_plan(
            "s1",
            10,
            {"visual_states": [{"complete_at": 5, "end": 10, "focus": "关系"}]},
            None,
        )
    validate_source_frame_plan("legacy", 10, {}, None)
    negative = validate_source(
        source(
            'const KEY_FRAMES = [[-1,"不合法负时间"],[2,"一个完整状态"],[9,"最后完整状态"]];'
        )
    )
    assert negative["key_frames"][0][0] == -1


def test_native_write_rejects_bad_frame_times_without_making_a_version(tmp_path):
    from test_board_stage import ready_board
    from services.explainer_video.lab.director.stages.tools import source as tools

    session, _ = ready_board(tmp_path)
    sid = session.director.effective_story()["shots"][0]["id"]
    duration = session.director.shot(sid)["duration"]
    session.state["selected"] = {sid: "代表镜头"}
    session.state["storyboard"]["shots"][0]["visual_states"] = [
        {"start": 0, "end": 10, "complete_at": 9, "focus": "关系完整出现"},
        {"start": 10, "end": duration, "complete_at": duration - 2, "focus": "结果"},
    ]
    session.state["storyboard_review"]["key"] = session.storyboard_key()
    c = SimpleNamespace(session=session, director=session.director)
    write = tools.build(c)["write"]
    bad = source(
        f'const KEY_FRAMES = [[7,"初始对象完整出现"],[11,"关系已完成"],[{duration - 1},"最后完整状态"]];'
    )
    with pytest.raises(VideoError, match="before rendering"):
        write(sid, bad)
    assert (
        not session.state.get("versions")
        and sid not in session.director.state["components"]
    )


@pytest.fixture
def reviewed_daily_board(tmp_path, monkeypatch):
    from test_board_stage import board
    from test_editorial_agent import seed, story, verdict
    from services.explainer_video.lab.director.stages.editorial import EditorialSession
    from services.explainer_video.lab.director.stages.tools import board as board_tools
    from services.explainer_video.lab.director.stages.visual import VisualSession

    monkeypatch.setenv("EXPLAINER_REQUIRE_STORYBOARD", "1")
    monkeypatch.setenv("EXPLAINER_FILM_SECONDS", "100,120")
    task = {
        "topic": "A question",
        "cards": [{"title": "Light", "text": "A light ray."}],
    }
    (tmp_path / "course-video-task.json").write_text(json.dumps(task), encoding="utf-8")
    editorial = EditorialSession(tmp_path / "editorial", task["topic"])
    seed(editorial)
    draft = story()
    draft["shots"] = draft["shots"][:5]
    editorial.set_story(draft)
    editorial.save_review("science", verdict())
    editorial.save_review("story", verdict())
    editorial.submit()

    session = VisualSession(tmp_path / "visual", editorial.folder)
    shot_id = draft["hero_shot_id"]
    planned_frames = [
        [4, "入射光线完整显示"],
        [14, "散射关系完整显示"],
        [19, "公式与光路都可见"],
    ]
    plan = {
        "formulas": [r"I=\frac{P}{A}"],
        "key_frames": planned_frames,
        "visual_states": [
            {
                "start": 0,
                "end": 11,
                "complete_at": 3,
                "visible": ["入射光线"],
                "focus": "入射光线",
                "clear": [],
            },
            {
                "start": 11,
                "end": 22,
                "complete_at": 13,
                "visible": ["散射光线"],
                "focus": "散射光线",
                "clear": ["入射光线"],
            },
        ],
    }
    session.set_storyboard(
        board(draft, **{shot_id: plan}), theme="light", theme_reason="纸面示意更清楚"
    )
    context = SimpleNamespace(session=session, director=session.director, llm=None)
    assert asyncio.run(board_tools.build(context)["review_board"]())["pass"]
    session.state["selected"] = {shot_id: "代表镜头"}
    return session, shot_id, plan


def daily_source():
    return """function draw(ctx, t, d, A) {
  A.backdrop(ctx, {grain:false});
  A.heading(ctx, "光线的散射");
  A.line(ctx, 190, 365, 820 + 80 * A.ramp(t, 1, 18.0), 365, A.C.blue, 4.0);
  A.formula(ctx, 0, 620, 283, 34, A.C.ink, "center");
  return {time:t};
}"""


def test_reviewed_daily_board_is_passed_to_canvas_without_a_duplicate_frame_plan(
    reviewed_daily_board,
):
    from services.explainer_video.lab.director.stages.session import DirectorSession
    from services.explainer_video.lab.director.stages.tools import source as tools

    session, shot_id, plan = reviewed_daily_board
    shot = DirectorSession(session.folder).shot(shot_id)
    assert shot["strict_regions"]
    assert shot["board_formulas"] == plan["formulas"]
    assert shot["board_key_frames"] == plan["key_frames"]

    context = SimpleNamespace(session=session, director=session.director)
    drawing = daily_source()
    written = tools.build(context)["write"](shot_id, drawing)
    component = session.director.state["components"][shot_id]
    assert written["identity"] == component["identity"]
    assert component["source"] == drawing


def test_canvas_uses_the_reviewed_formula_and_evidence_times(
    reviewed_daily_board, tmp_path
):
    from services.explainer_video.lab.director.render.canvas import capture
    from services.explainer_video.lab.director.stages.storyboard import (
        formula_evidence_issues,
    )

    session, shot_id, plan = reviewed_daily_board
    result = capture(
        tmp_path / "capture", session.director.shot(shot_id), daily_source()
    )
    states = result["worker"]["states"]
    assert [frame["seconds"] for frame in states if frame.get("key_frame")] == [
        time for time, _ in plan["key_frames"]
    ]
    assert not formula_evidence_issues(plan, states)
