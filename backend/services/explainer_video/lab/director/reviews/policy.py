"""Production requirements supplied by the user, separate from topic geometry."""

from ....common import digest

PRODUCTION_POLICY = {
    "version": "science-explainer-2026-10-30.3",
    "duration_seconds": [120, 180],
    "voice": "none",
    "languages": ["zh", "en"],
    "priority": [
        "scientific_correctness",
        "learning_value",
        "visual_comfort",
        "aesthetics",
    ],
    "revision_owner": "production_agent",
    "manual_video_edits": False,
    "reference_use": "excluded: footage, analysis, scripts, shot order and reference-derived teaching order",
    "narrative_owner": "production_agent compares directions and chooses concept dependencies and shot order",
}
POLICY_KEY = digest(PRODUCTION_POLICY)

REVIEW_CHECKS = (
    "scientific_correctness",
    "explanation_sufficiency",
    "subtitle_contribution",
    "visual_comfort",
    "temporal_match",
    "visible_causal_event",
)


def review_passed(review, *, allow_admin=False):
    """A stopped attempt or retained candidate is never automatic quality approval."""
    if not isinstance(review, dict) or review.get("pass") is not True:
        return False
    if (
        allow_admin
        and review.get("accepted_action") in ("accept", "simplify")
        and review.get("accepted_reason")
        and not review.get("blockers")
    ):
        return True
    aes = review.get("aesthetic") or {}
    return not (
        review.get("blockers")
        or review.get("accepted_with_issues")
        or review.get("unreviewed_candidate")
        or review.get("unresolved_blockers")
        or aes.get("pass") is False
        or aes.get("handed_to_admin")
    )


def quality_state(review, current_identity=None):
    """Version-bound quality verdict, independent from media availability and execution."""
    review = review if isinstance(review, dict) else {}
    if (
        current_identity
        and review.get("identity")
        and review["identity"] != current_identity
    ):
        return {"verdict": "unknown", "reason": "审查属于旧版本，需要当前版本证据"}
    if review.get("blockers") or (
        "blockers" not in review and review.get("unresolved_blockers")
    ):
        return {"verdict": "failed", "reason": "当前版本仍有未解决问题"}
    aes = review.get("aesthetic") or {}
    if (
        review.get("accepted_action") in ("accept", "simplify")
        and review.get("accepted_reason")
        and review_passed(review, allow_admin=True)
    ):
        return {"verdict": "human_accepted", "reason": review["accepted_reason"]}
    if aes.get("pass") is False or aes.get("handed_to_admin"):
        return {"verdict": "failed", "reason": "美术未过或已转人工，停止不构成批准"}
    if review.get("unreviewed_candidate"):
        return {"verdict": "unknown", "reason": "保留候选尚无完整内容审查"}
    if review_passed(review):
        return {"verdict": "passed", "reason": "当前版本审查通过"}
    return {
        "verdict": "unknown" if review.get("pass") is None else "failed",
        "reason": "缺少当前版本的明确通过结论",
    }


def review_prompt(shot):
    """One rubric for both model-driven shot entry points; no fixed anatomy."""
    import json

    return """审核真实时序帧，不把剧本里的设想当成已经看见。若shot有teaching_contract，核对共享量/单位/条件与可见字幕、过程是否一致；幕后定义不能替代观众必须知道的条件。计算一致也不能代替机制解释。科普优先：
1. scientific_correctness：图形、比例、单位、因果、模型边界是否正确。检查全部学习点，不因气氛好就放行。
2. explanation_sufficiency：普通观众能否从动作和文字明白“是什么、为什么、怎样改变”；剧情追踪不能替代机制。学习目标：见镜头education字段。
3. subtitle_contribution：中英字幕是否真正补足解释/对照/条件，而非只有“跟着光走”“它来了”等导览或口号；对象名称、单位与关键条件可用画面小标签。不以字数多少作语义判断。
4. visual_comfort：角色/人脸/眼睛位置是否自然、比例是否一致、是否出现悬空眼球、畸形侧脸、恐怖感或无意义器官特写。哪怕光线精确落在瞳孔，诡异视觉仍是阻塞。优先熟悉的小人、完整人物、品牌角色或明确标注的示意，不能为光路强行加解剖部位。
5. temporal_match：字幕讲的现象是否在当前时间发生，双语是否同时可读，有无相邻两条字幕叠印/语义抢跑/英文新增主张。
6. visible_causal_event：明确事件是否真的完成，变化不来自字幕、角标或装饰闪动。静帧不能证明连续运动，未知需如实说明。
审美：颜色有语义、构图清楚、标签有层级、实体可辨，明快图解、图表和公式可用；不要套用全片黑底霓虹和虚构剧情。可选润色列suggestions，真正阻塞列problems。不规定镜头顺序，不要求每镜堆卡片。
只返回完整JSON：{pass:bool, observed:[具体图像观察], checks:{scientific_correctness:bool, explanation_sufficiency:bool, subtitle_contribution:bool, visual_comfort:bool, temporal_match:bool, visible_causal_event:bool}, problems:[具体阻塞], suggestions:[可选改进], taste_score:1到5, explanation_score:1到5}。
所有checks必须明确回答；有一项不成立不能pass。分数不是独立证据，必须与观察和checks一致。不要要求透射阳光一定显著变色，也不要要求每个科普题材有眼睛/角色/剧情。镜头：""" + json.dumps(
        shot, ensure_ascii=False
    )


def validate_review(review):
    """Missing semantic checks never inherit an older, less strict pass."""
    from .... import VideoError

    if not isinstance(review, dict) or type(review.get("pass")) is not bool:
        raise VideoError("review needs a boolean pass")
    if (
        not isinstance(review.get("observed"), list)
        or not review["observed"]
        or any(
            not isinstance(item, str) or not item.strip() for item in review["observed"]
        )
    ):
        raise VideoError("review needs actual image observations")
    if not isinstance(review.get("problems"), list):
        raise VideoError("review needs problems")
    checks = review.get("checks")
    if not isinstance(checks, dict) or any(
        type(checks.get(key)) is not bool for key in REVIEW_CHECKS
    ):
        raise VideoError(
            "review needs explicit science, learning, subtitle, visual-comfort and timing checks"
        )
    for key in ("taste_score", "explanation_score"):
        score = review.get(key)
        if (
            isinstance(score, bool)
            or not isinstance(score, (int, float))
            or not 1 <= score <= 5
        ):
            raise VideoError("review needs a finite 1–5 " + key)
    if review["pass"] and (
        review["problems"]
        or not all(checks[key] for key in REVIEW_CHECKS)
        or min(review["taste_score"], review["explanation_score"]) < 4
    ):
        raise VideoError(
            "review cannot pass unresolved scientific, educational or visual-comfort failures"
        )
    return review
