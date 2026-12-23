"""剧本补丁的结构守卫：补丁能改字段，不能把镜头换个东西（11-11 合同段死锁）。"""

import json

import pytest

from services.explainer_video import VideoError
from services.explainer_video.lab.director.stages.editorial import (
    EditorialSession,
    registry,
)
from services.explainer_video.lab.director.stages.revise_story import (
    apply_story_patches,
    story_shape_problem,
)

STORY = {
    "title": "t",
    "shots": [
        {
            "id": "s1",
            "duration": 8,
            "captions": [{"start": 0, "end": 4, "zh": "甲", "en": "a"}],
        },
        {
            "id": "s2",
            "duration": 8,
            "captions": [{"start": 0, "end": 4, "zh": "乙", "en": "b"}],
        },
    ],
}


def draft_of(tmp_path, story):
    (tmp_path / "editorial-draft.json").write_text(
        json.dumps(story, ensure_ascii=False), encoding="utf-8"
    )
    return EditorialSession(tmp_path, "A question")


def patch_tool(session):
    return registry(session, None).get("patch_story")


def test_a_caption_object_cannot_take_a_shots_place():
    """制造业那次：/shots/3 被换成 {en,end,start,zh}，从此没有 id，所有补丁都撞墙。"""
    broken = apply_story_patches(
        STORY,
        [
            {
                "op": "replace",
                "path": "/shots/1",
                "value": {"start": 0, "end": 4, "zh": "乙", "en": "b"},
            }
        ],
    )
    assert story_shape_problem(broken) == "shots[1] 没有合法 id（现在是 None）"
    assert story_shape_problem(STORY) is None


def test_patching_the_whole_shot_with_a_caption_is_refused_and_changes_nothing(
    tmp_path,
):
    session = draft_of(tmp_path, STORY)
    with pytest.raises(VideoError, match="would break the draft"):
        patch_tool(session).fn(
            patches=[
                {
                    "op": "replace",
                    "path": "/shots/1",
                    "value": {"start": 0, "end": 4, "zh": "乙", "en": "b"},
                }
            ]
        )
    on_disk = json.loads((tmp_path / "editorial-draft.json").read_text())
    assert on_disk == STORY  # 坏补丁不落盘


def test_a_broken_draft_is_rewritten_rather_than_patched(tmp_path):
    broken = json.loads(json.dumps(STORY))
    broken["shots"][1] = {"start": 0, "end": 4, "zh": "乙", "en": "b"}
    session = draft_of(tmp_path, broken)
    with pytest.raises(VideoError, match="write_story"):
        patch_tool(session).fn(
            patches=[{"op": "replace", "path": "/shots/0/duration", "value": 9}]
        )


def test_a_normal_field_patch_still_works(tmp_path):
    """改字段照旧生效：落盘的是补丁后的稿子，镜头还是镜头。"""
    session = draft_of(tmp_path, STORY)
    try:
        patch_tool(session).fn(
            patches=[
                {
                    "op": "replace",
                    "path": "/shots/0/captions/0",
                    "value": {"start": 0, "end": 4, "zh": "甲甲", "en": "aa"},
                }
            ]
        )
    except VideoError:
        # 这份最小稿子过不了内容校验（没有证据、没有 title），但补丁本身要落盘
        pass
    on_disk = json.loads((tmp_path / "editorial-draft.json").read_text())
    assert on_disk["shots"][0]["id"] == "s1"
    assert on_disk["shots"][0]["captions"][0]["zh"] == "甲甲"


def test_a_short_film_is_told_to_give_more_time_not_to_cut_words():
    """96 秒的稿子（低于 120 秒下界）不该再被要求删字：删字只会更短。"""
    from services.explainer_video.lab.director.stages.produce import timing_plan

    story = {
        "shots": [
            {
                "id": "s1",
                "duration": 40,
                "beats": [{"start": 0, "end": 40, "see": "一个画面"}],
                "captions": [
                    {"start": 0, "end": 4, "zh": "一" * 20, "en": "one two three"}
                ],
                "action_timeline": [
                    {"at": 0, "action": "a", "focus": "f"},
                    {"at": 10, "action": "b", "focus": "f"},
                    {"at": 20, "action": "c", "focus": "f"},
                ],
            }
        ]
    }
    plan = timing_plan(story, {"film_seconds": [120, 150], "shots": [1, 24]})
    assert "给足时间" in plan and "继续删字只会更短" in plan
    assert "片子偏短" in plan


def test_a_caption_reported_twice_gets_three_ways_out_and_resets_when_fixed():
    """同一条字幕连续超速：第二轮起不再重复"再砍 N 字"，直接给三条能走通的路。"""
    from services.explainer_video.lab.director.stages.produce import timing_plan

    story = {
        "shots": [
            {
                "id": "s1",
                "duration": 40,
                "beats": [{"start": 0, "end": 40, "see": "一个画面"}],
                "captions": [{"start": 0, "end": 4, "zh": "字" * 30, "en": "one two"}],
                "action_timeline": [
                    {"at": 0, "action": "a", "focus": "f"},
                    {"at": 10, "action": "b", "focus": "f"},
                    {"at": 20, "action": "c", "focus": "f"},
                ],
            }
        ]
    }
    limits = {"film_seconds": [10, 30], "shots": [1, 24]}
    slow = {}
    first = timing_plan(story, limits, slow)
    assert "三选一" not in first and slow["s1:0"]["count"] == 1

    second = timing_plan(story, limits, slow)
    assert "三选一" in second and "(a)" in second and "(c)" in second
    assert slow["s1:0"]["count"] == 2

    story["shots"][0]["captions"][0]["zh"] = "短"
    timing_plan(story, limits, slow)
    assert slow == {}  # 改好之后计数清零，不会一直升级
