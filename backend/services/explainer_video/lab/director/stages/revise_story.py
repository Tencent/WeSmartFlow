"""Production-agent story revisions from concrete feedback, with immutable inputs."""

import argparse
import asyncio
import copy
import json
import re
from pathlib import Path

from .... import VideoError
from ....common import get_llm
from ....common import parse_json
from ....common import _save
from .produce import request, story_feedback
from .session import DirectorSession, validate_story


SHOT_ID = re.compile("[a-z][a-z0-9-]{1,47}")


def story_shape_problem(story):
    """故事稿的结构是否还能当"一份稿"用；返回第一处问题，或 None。

    11-11 制造业那门的合同段：一条补丁把 `/shots/3` 换成了一个字幕对象，`set_story` 先把这份坏稿存了下来
    （它允许存"时长不合规"的稿子，好让作者继续改），于是 /shots/3 从此没有 id，之后每条补丁都报
    "captions is not a field of /shots/3"，write_story 又因为时长不合格没有替换它——死锁在坏稿上。
    这里只查结构（形状），不查内容规则：内容不合规仍然照旧存下来供迭代。
    """
    if not isinstance(story, dict):
        return "story 不是一个对象"
    shots = story.get("shots")
    if not isinstance(shots, list):
        return "shots 不是数组"
    for index, shot in enumerate(shots):
        if not isinstance(shot, dict):
            return f"shots[{index}] 不是对象（现在是一个 {type(shot).__name__}）"
        sid = shot.get("id")
        if not isinstance(sid, str) or not SHOT_ID.fullmatch(sid):
            return f"shots[{index}] 没有合法 id（现在是 {sid!r}）"
        captions = shot.get("captions")
        if not isinstance(captions, list):
            return f"shots[{index}]（{sid}）没有 captions 数组"
        for j, caption in enumerate(captions):
            if not isinstance(caption, dict) or not {"start", "end", "zh", "en"} <= set(
                caption
            ):
                return f"shots[{index}].captions[{j}] 不是一个字幕对象"
    return None


def apply_story_patches(story, patches):
    result = copy.deepcopy(story)
    for patch in patches:
        if patch.get("op") != "replace":
            raise VideoError("story patches must replace existing values")
        parts = patch["path"].split("/")[1:]
        if patch.get("shot_id"):
            matches = [
                i
                for i, shot in enumerate(result["shots"])
                if shot["id"] == patch["shot_id"]
            ]
            if len(matches) != 1 or not parts or parts[0] == "shots":
                known = ", ".join(shot["id"] for shot in result["shots"])
                raise VideoError(
                    f"shot_id patch: shot_id {patch['shot_id']!r} "
                    + (
                        "is not a shot"
                        if len(matches) != 1
                        else "is fine, but path must be relative to that shot"
                    )
                    + f' (known shot ids: {known}). Example: {{"op":"replace","shot_id":"{result["shots"][0]["id"]}","path":"/captions","value":[...]}}; '
                    'for a field of the whole story omit shot_id and use e.g. "/logline"'
                )
            parts = ["shots", str(matches[0]), *parts]
        current = result
        walked = []
        # 用下标判断"是不是最后一段"：这里曾经写成 `part is parts[-1]`，而 Python 会把短字符串驻留成
        # 同一个对象，于是 /shots/3/captions/3 里的两个 "3" 被当成同一段，走到镜头索引就 break，
        # 把整个镜头替换成了字幕对象（制造业合同段就是这么坏掉的）。
        for position, part in enumerate(parts):
            if isinstance(current, list):
                if not part.isdigit() or int(part) >= len(current):
                    raise VideoError(
                        f"story patch path {patch['path']}"
                        + (
                            f" (shot {patch['shot_id']})"
                            if patch.get("shot_id")
                            else ""
                        )
                        + f': /{"/".join(walked)} has {len(current)} entries (indexes 0–{len(current) - 1}), so "{part}" does not exist. '
                        "replace only existing entries; to add or remove entries, replace the whole array"
                    )
            elif not isinstance(current, dict) or part not in current:
                raise VideoError(
                    f'story patch path {patch["path"]}: "{part}" is not a field of /{"/".join(walked)}'
                    + (
                        f" (fields: {', '.join(sorted(current))})"
                        if isinstance(current, dict)
                        else ""
                    )
                )
            if position == len(parts) - 1:
                break
            current = current[int(part)] if isinstance(current, list) else current[part]
            walked.append(part)
        key = int(parts[-1]) if isinstance(current, list) else parts[-1]
        if isinstance(current[key], (list, dict)) and type(current[key]) is not type(
            patch["value"]
        ):
            raise VideoError(
                "story patch cannot replace an array/object with another type: "
                + patch["path"]
            )
        current[key] = patch["value"]
    return result


async def revise(folder, feedback):
    session = DirectorSession(folder)
    story = session.state["story"]
    draft = folder / "story-revision-draft.json"
    if draft.exists():
        story = json.loads(draft.read_text())
    sources = json.loads((folder / "primary-sources.json").read_text())
    calculation = json.loads((folder / "calculation.json").read_text())
    llm = get_llm()
    # A previous semantic pass cannot authorize production after concrete blockers.
    session.state["story_review"] = None
    session.state["status"] = "story_revision_required"
    session.persist()
    problems = feedback
    for turn in range(6):
        prompt = (
            """你是本轮制作agent，修订你自己选定的完整科普剧本。
叙事方案和镜头顺序仍由你决定。外层只反馈实际问题，不提供参考片或其结构。
只输出JSON {patches:[{op:"replace",shot_id:"具体镜头id",path:"/captions",value:[你新写的字幕]}]}。
修改镜头必须用shot_id+镜头相对path，不要数数组索引，防止改错相邻镜头。
优先replace具体叶字段/单镜captions或action_timeline；不要重复输出未变化的大数组。所有实际文字/时钟/图形设计由你写。
总时长120–180秒，单镜4–30秒；每条字幕中文<=5.5字/秒、英文<=3词/秒；单条双语同起止。
学习目标、视觉证据和完整因果必须一致。开场/短收尾允许education.goal_ids=[]，全片覆盖全部目标即可。时间足够阅读且不靠长空白或重复总结凑时长。
不要只改explanation而漏改captions/action_timeline/logline；全部相关字段应一致。
具体需要修正："""
            + problems
        )
        response = await request(
            folder,
            llm,
            [
                {
                    "role": "system",
                    "content": "制作agent自主修改，返回精确替换补丁JSON。",
                },
                {
                    "role": "user",
                    "content": prompt
                    + "\n当前稿："
                    + json.dumps(story, ensure_ascii=False)
                    + "\n公开科学资料："
                    + json.dumps(sources, ensure_ascii=False)
                    + "\n计算："
                    + json.dumps(calculation, ensure_ascii=False),
                },
            ],
            f"revise-story-{turn}",
            18000,
        )
        try:
            story = apply_story_patches(story, parse_json(response.content)["patches"])
            _save(draft, story)
            validate_story(story)
            mechanical = story_feedback(story)
            if mechanical:
                raise VideoError(mechanical)
        except Exception as error:
            problems = (
                feedback + "\n机械检查：" + str(error) + "\n" + story_feedback(story)
            )
            print("story patch contract", str(error), flush=True)
            continue
        session.set_story(story)
        review_prompt = (
            """独立审完整剧本，不规定镜头顺序。结合上下文检查实际矛盾与解释缺口；
不要要求每镜重讲全文或每镜重复同一边界；某处已明确红光也散射，其余镜头不必再重复。开场/短收尾允许goal_ids为空；全片覆盖即可。不要把稳定画面读懂/观察的合理停留当成空白，也不把可选美术润色当阻塞。逐条核对反馈是否真正解决，
尤其字幕与动作的时序、重复空白凑时长、比较的条件/分母、定性与定量边界。
当前是文字稿，不能假装看过图。返回JSON {pass:bool,observed:[具体观察],
checks:{scientific_correctness:bool,explanation_sufficiency:bool,subtitle_contribution:bool,
visual_comfort:bool,temporal_match:bool,visible_causal_event:bool},problems:[最多3条实际阻塞],
suggestions:[可选],taste_score:1到5,explanation_score:1到5}。
原反馈："""
            + feedback
        )
        response = await request(
            folder,
            llm,
            [
                {
                    "role": "system",
                    "content": "独立科普编辑，事实、条件、时序优先，不凭空扩张任务。",
                },
                {
                    "role": "user",
                    "content": review_prompt
                    + "\n完整稿："
                    + json.dumps(story, ensure_ascii=False)
                    + "\n资料："
                    + json.dumps(sources, ensure_ascii=False),
                },
            ],
            f"revise-story-review-{turn}",
            6500,
        )
        verdict = parse_json(response.content)
        # Ask the reviewer to resolve contradictory decisions; never edit a
        # correct story just because a boolean disagrees with its own findings.
        for repair in range(2):
            if not (
                isinstance(verdict, dict)
                and verdict.get("pass") is False
                and not verdict.get("problems")
                and verdict.get("checks")
                and all(value is True for value in verdict["checks"].values())
            ):
                break
            response = await request(
                folder,
                llm,
                [
                    {"role": "system", "content": "校正你自己的审核决定，不修改剧本。"},
                    {
                        "role": "user",
                        "content": "你的检查全部为true、problems为空，却pass=false，结论与证据矛盾。请依据同一稿重核：若仍有真正阻塞，明确列出并将对应check设false；若没有，pass应为true。不要虚构阻塞。返回完整原审核JSON结构。\n当前稿："
                        + json.dumps(story, ensure_ascii=False)
                        + "\n你的审核："
                        + json.dumps(verdict, ensure_ascii=False),
                    },
                ],
                f"revise-story-review-decision-{turn}-{repair}",
                6500,
            )
            verdict = parse_json(response.content)
        try:
            session.accept_story_review(verdict)
        except Exception as error:
            problems = (
                feedback
                + "\n审查："
                + json.dumps(verdict, ensure_ascii=False)
                + "\n合同："
                + str(error)
            )
            continue
        print("story review", json.dumps(verdict, ensure_ascii=False), flush=True)
        if verdict["pass"]:
            _save(folder / "story-review.json", session.state["story_review"])
            return
        problems = feedback + "\n独立审查：" + json.dumps(verdict, ensure_ascii=False)
    raise VideoError("story revision still needs work")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--feedback", required=True, type=Path)
    args = parser.parse_args()
    asyncio.run(revise(args.folder, args.feedback.read_text()))
