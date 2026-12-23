"""每日课程视频的唯一状态投影。

数据库记录队列，editorial/visual-session 记录制作现场；页面与重试都只能从这里取结论，
不能再各自解释 running / needs_agent_work / needs_human_visual_judgement。
"""

from __future__ import annotations

TERMINAL = {"pending_review", "approved", "rejected", "canceled"}
ACTIVE = {"queued", "writing", "storyboard", "rendering"}
STAGE = {
    "agent_story": "writing",
    "agent_style": "storyboard",
    "agent_film": "rendering",
}
LABELS = {
    "queued": "排队中",
    "writing": "检索与写稿中",
    "storyboard": "分镜与代表镜头制作中",
    "rendering": "逐镜制作与审片中",
    "needs_admin": "需要人工处理",
    "provider_unavailable": "审片服务暂不可用",
    "environment_interrupted": "运行环境已中断",
    "pending_review": "待人工审核",
    "approved": "已审核发布",
    "rejected": "已驳回",
    "canceled": "已停止",
    "failed": "生成失败",
}


def active_handoff(visual: dict | None) -> list[dict]:
    """转人工且仍未过审的镜头；后来已修好的旧 handoff 不再拦住整片。"""
    visual = visual or {}
    reviews = visual.get("shot_reviews") or {}
    return [
        {**row, "shot_id": sid}
        for sid, row in (visual.get("handoff") or {}).items()
        if not (reviews.get(sid) or {}).get("pass")
    ]


def needs_human(visual: dict | None) -> bool:
    visual = visual or {}
    return (
        bool(active_handoff(visual))
        or visual.get("status") == "needs_human_visual_judgement"
    )


def project(
    video: dict, *, editorial: dict | None = None, visual: dict | None = None
) -> dict:
    """把队列状态与制作现场合成一个页面/重试共用的状态。

    优先级：人工审核终态 > 转人工 > 服务/环境故障 > 队列与制作阶段。
    这样 queued/running 永远不会盖住 needs_human_visual_judgement。
    """
    raw = video.get("status") or "queued"
    visual = visual or {}
    editorial = editorial or {}
    if raw in TERMINAL:
        status = raw
    elif needs_human(visual):
        status = "needs_admin"
    elif visual.get("environment_failure") or raw == "environment_interrupted":
        status = "environment_interrupted"
    elif visual.get("provider_failure") or raw == "provider_unavailable":
        status = "provider_unavailable"
    elif raw == "queued":
        status = "queued"
    elif raw == "running":
        status = STAGE.get(video.get("stage"), "rendering")
    else:
        status = "failed"
    internal = visual.get("status") or editorial.get("status") or ""
    return {
        "status": status,
        "label": LABELS.get(status, status),
        "raw_status": raw,
        "internal_status": internal,
        "active": status in ACTIVE,
        "needs_admin": status == "needs_admin",
        "retryable": status
        in {"failed", "provider_unavailable", "environment_interrupted"},
        "handoff": active_handoff(visual),
    }
