"""数据段：只写分镜，程序复核每镜的 data 声明（管理员 11-11 分段推进）。"""

import json

import pytest

from services.explainer_video import VideoError
from services.explainer_video.lab.director.stages.visual import (
    VisualSession,
    registry,
)
from test_visual_agent import editorial_ready


def test_planned_formula_requires_visible_math_in_the_preview():
    from services.explainer_video.lab.director.stages.storyboard import (
        formula_evidence_issues,
    )

    entry = {"formulas": [r"T = 2\pi\sqrt{a^3/\mu}"]}
    label = {
        "role": "math",
        "alpha": 1,
        "bounds": [0, 0, 80, 22],
        "tex": r"T=2\pi \sqrt{a^3/\mu}",
    }
    assert not formula_evidence_issues(entry, [{"labels": [label]}])
    for incomplete in ({**label, "alpha": 0.5}, {**label, "tex": r"T=2\pi"}):
        (issue,) = formula_evidence_issues(entry, [{"labels": [incomplete]}])
        assert issue["kind"] == "storyboard_formula_unobserved"


def board(story, **overrides):
    """一份能过结构校验的最小分镜：每镜一个 heading 与一个区域。"""
    shots = []
    for shot in story["shots"]:
        d = float(shot["duration"])
        entry = {
            "shot_id": shot["id"],
            "heading": "一个标题",
            "regions": {"stage": ["主体"], "side": ["读数"]},
            "formulas": [],
            "sequence": [
                {"at": 0, "action": "introduce", "element": "主体"},
                {"at": d / 2, "action": "emphasize", "element": "读数"},
            ],
            "color_links": [],
            "live_values": [],
            "key_frames": [[0.5, "开始"], [d / 2, "中段"], [d - 0.5, "结束"]],
        }
        entry.update(overrides.get(shot["id"]) or {})
        shots.append(entry)
    return shots


def ready_board(tmp_path, data_by_index=None):
    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    overrides = {
        editorial.state["story"]["shots"][index]["id"]: {"data": data}
        for index, data in (data_by_index or {}).items()
    }
    board_shots = board(editorial.state["story"], **overrides)
    session.set_storyboard(board_shots, theme="light", theme_reason="纸面示意更清楚")
    session.state["storyboard_review"] = {
        "key": session.storyboard_key(),
        "pass": True,
        "issues": [],
    }
    session.persist()
    return session, editorial


def test_the_board_segment_only_has_the_storyboard_tools(tmp_path):
    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    names = {
        tool.name for tool in registry(session, None, board_only=True).list_tools()
    }
    assert names == {
        "inspect_visual",
        "write_storyboard",
        "patch_storyboard",
        "review_storyboard",
        "finish_board",
    }
    full = {tool.name for tool in registry(session, None).list_tools()}
    assert "select_style_shots" in full and "select_style_shots" not in names


def test_planning_defaults_to_affected_shots_and_can_read_card_source(tmp_path):
    session, editorial = ready_board(tmp_path)
    sid, neighbour = [shot["id"] for shot in editorial.state["story"]["shots"][:2]]
    session.course_materials = {
        "cards": [{"title": "Formula", "text": r"$T=2\pi r/v$"}]
    }
    session.state["storyboard_review"]["blockers"] = [
        {"shot_id": sid, "evidence": "needs a formula"}
    ]
    tools = registry(session, None, board_only=True)
    inspect = tools.get("inspect_visual").fn
    compact = inspect()
    assert compact["affected_shots"] == [sid] and list(compact["shots"]) == [sid]
    assert list(inspect(shots=[neighbour])["shots"]) == [neighbour]
    assert len(inspect(full=True)["story"]["shots"]) > 1
    assert tools.get("read_course_card").fn(1)["text"] == r"$T=2\pi r/v$"


def test_finishing_the_board_stops_the_segment_and_writes_the_report(tmp_path):
    session, editorial = ready_board(
        tmp_path, {0: {"kind": "parts", "parts": [73, 27], "total": 100}}
    )
    result = session.finish_board()
    assert result["stopped"] and result["status"] == "board_ready"
    assert session.state["status"] == "board_ready"
    saved = json.loads((session.folder / "board-report.json").read_text())
    assert saved["declared"] == 1
    assert len(saved["no_data"]) == len(editorial.state["story"]["shots"]) - 1
    assert saved["review"]["pass"] is True


def test_a_declaration_that_does_not_add_up_stops_the_segment(tmp_path):
    session, editorial = ready_board(
        tmp_path, {0: {"kind": "parts", "parts": [73, 27, 10], "total": 100}}
    )
    with pytest.raises(VideoError, match="不自洽"):
        session.finish_board()
    assert session.state["status"] != "board_ready"


def test_an_unreviewed_storyboard_cannot_be_finished(tmp_path):
    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    session.set_storyboard(
        board(editorial.state["story"]), theme="light", theme_reason="纸面示意更清楚"
    )
    with pytest.raises(VideoError, match="not reviewed"):
        session.finish_board()


def test_the_declaration_is_read_from_the_storyboard_not_the_story(tmp_path):
    """数据声明属于分镜（数据段的产品），不该写进已经定稿的剧本镜头。"""
    session, editorial = ready_board(
        tmp_path, {0: {"kind": "parts", "parts": [40, 60], "total": 100}}
    )
    assert session.declared_data(editorial.state["story"]["shots"][0]["id"]) == {
        "kind": "parts",
        "parts": [40, 60],
        "total": 100,
    }
    assert editorial.state["story"]["shots"][0].get("data") is None


def test_a_used_up_storyboard_budget_freezes_the_board(tmp_path):
    """预算用尽后再改分镜，会让"已审"对不上当前板子，finish_board 永远过不去（11-12 soap2 死锁）。"""
    editorial = editorial_ready(tmp_path / "editorial")
    session = VisualSession(tmp_path / "visual", editorial.folder)
    shots = board(editorial.state["story"])
    session.set_storyboard(shots, theme="light", theme_reason="纸面示意更清楚")
    session.state["storyboard_reviews"] = [
        {"key": f"k{i}", "pass": False, "blockers": [], "budget_exhausted": i == 3}
        for i in range(4)
    ]
    session.persist()

    with pytest.raises(VideoError, match="frozen"):
        session.set_storyboard(
            shots,
            theme="dark",
            theme_reason="发光数字与光晕在深色底上更清楚，适合讲发光链条",
        )

    # 管理员给了一次重审额度：允许再改一轮，交给 review_storyboard 用掉
    session.state["storyboard_review_extensions"] = 1
    session.persist()
    session.set_storyboard(
        shots,
        theme="dark",
        theme_reason="发光数字与光晕在深色底上更清楚，适合讲发光链条",
    )
    assert session.state["storyboard"]["theme"] == "dark"


def test_findings_about_captions_do_not_block_the_storyboard():
    """分镜改不了字幕与 must_see：这类意见转给字幕更正流程，不能让它挡在分镜这一轮。

    11-12 四场分镜审查全部"4 轮预算用尽"，pnp2 的 7 条、amgm 的 1 条里绝大多数是
    "字幕把'没有已知算法'说成'不存在'"这类只能改字幕的意见——作者做不到，只能空转。
    """
    from services.explainer_video.lab.director.stages import storyboard

    story = {
        "shots": [
            {
                "id": "s1",
                "duration": 10,
                "captions": [{"start": 0, "end": 3, "zh": "甲"}],
            }
        ]
    }
    raw = {
        "shots": [
            {
                "shot_id": "s1",
                "issues": [
                    {
                        "severity": "blocker",
                        "owner": "contract",
                        "rule": "science",
                        "evidence": "字幕把'没有已知算法'说成'不存在'，请改字幕",
                    },
                    {
                        "severity": "blocker",
                        "owner": "board",
                        "rule": "coverage",
                        "evidence": "must_see 的第三个方块没有出现在任何关键帧",
                    },
                ],
            }
        ]
    }
    verdict = storyboard.verdict(raw, story)
    assert verdict["pass"] is False  # 画面那条仍然是 blocker
    assert (
        len(verdict["blockers"]) == 1 and verdict["blockers"][0]["rule"] == "coverage"
    )
    assert len(verdict["contract_followups"]) == 1
    assert verdict["contract_followups"][0]["why_here"] == "contract"

    # 只有字幕类意见时，分镜这一轮就该过
    only_contract = {
        "shots": [{"shot_id": "s1", "issues": raw["shots"][0]["issues"][:1]}]
    }
    assert storyboard.verdict(only_contract, story)["pass"] is True

    # 没标 owner 的老格式仍按 blocker 算（向后兼容，不能让存量意见悄悄放行）
    legacy = {
        "shots": [
            {
                "shot_id": "s1",
                "issues": [{"severity": "blocker", "rule": "science", "evidence": "x"}],
            }
        ]
    }
    assert storyboard.verdict(legacy, story)["pass"] is False
