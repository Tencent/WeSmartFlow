"""按段推进：一次只跑一段，产物落盘，出错了只回这一段重跑（管理员 11-11）。

段序：research（找证据）→ contract（写可判的话）→ board（图上的数）→ canvas（照合同画）→ cut（拼接与判定）。
`EXPLAINER_UNTIL=research` 只跑到研究段就停；默认 cut，与旧的一次跑完一致。

停下不是报错：到段尾的那一刻，这一段有自己的完成状态（研究段是 `research_ready`），
下游看到配置的终点在自己之前，就如实停下并报告，而不是把它记成"未通过"。
"""

from __future__ import annotations

import os

from .... import VideoError

SEGMENTS = ("research", "contract", "board", "canvas", "cut")
DEFAULT = "cut"
ENV = "EXPLAINER_UNTIL"

# 段名有几种叫法：产物名（facts/beats/board/canvas/cut）和管理员口头的段名都能认。
ALIASES = {
    "research": "research",
    "facts": "research",
    "证据": "research",
    "contract": "contract",
    "beats": "contract",
    "合同": "contract",
    "board": "board",
    "data": "board",
    "数据": "board",
    "canvas": "canvas",
    "draw": "canvas",
    "绘制": "canvas",
    "cut": "cut",
    "film": "cut",
    "all": "cut",
    "full": "cut",
    "整片": "cut",
}


def stop_at(explicit=None):
    """配置的终点段（含这一段）。"""
    raw = explicit if explicit is not None else os.getenv(ENV)
    raw = (raw or DEFAULT).strip().lower()
    if raw not in ALIASES:
        raise VideoError(
            f"unknown segment {raw!r} in {ENV}; use one of "
            + " / ".join(SEGMENTS)
            + " (also accepted: "
            + " / ".join(sorted(set(ALIASES) - set(SEGMENTS)))
            + ")"
        )
    return ALIASES[raw]


def allowed(segment, explicit=None):
    """这一段是否在终点之内（可以跑）。"""
    return SEGMENTS.index(segment) <= SEGMENTS.index(stop_at(explicit))


def ends_here(segment, explicit=None):
    """这一段是否是终点（跑完就停）。"""
    return SEGMENTS.index(stop_at(explicit)) == SEGMENTS.index(segment)


def stage_of_status(status):
    """一个状态属于哪一段：报告里用来说明停在哪。"""
    return {
        "researching": "research",
        "research_ready": "research",
        "draft": "contract",
        "revising": "contract",
        "story_ready_for_visual_development": "contract",
        "style_ready_for_full_production": "canvas",
        "film_ready_for_human_review": "cut",
    }.get(status, "cut")
