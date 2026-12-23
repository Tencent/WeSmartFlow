"""Whole-film storyboard: the agent plans every shot in text, an independent editor
reviews the plan as one piece, and only then does the agent write drawing code.

Structural problems (what appears where and when, which formula links to which
object, whether a depicted motion is even possible) are cheapest to fix here,
before any source is written, rendered and reviewed. The agent owns the
storyboard: it writes, asks for review and revises it with its own tools.
"""

from __future__ import annotations

import json
import math
import re
from ..checks.scene_geometry import SCHEMA as GEOMETRY_SCHEMA
from ..checks.model_relations import SCHEMA as MODEL_SCHEMA

from .... import VideoError

ACTIONS = ("present", "introduce", "change", "emphasize", "hold", "exit")
PALETTE = ("ink", "muted", "blue", "coral", "teal", "sun")
REGIONS = ("stage", "side", "full")
MAX_FAILED_REVIEWS = 4
GAP = 1.0  # seconds between two new quantities ("one at a time")

THEMES = ("light", "dark")
LAYOUTS = (
    "hero",
    "hero-wide",
    "compare",
    "timeline",
    "inset",
    "quadrant",
    "cycle",
    "flow",
)  # A.layout archetypes

SCHEMA = {
    "type": "object",
    "properties": {
        "theme": {
            "type": "string",
            "enum": list(THEMES),
            "description": "全片主题：light 浅色纸面 / dark 深色背景；按题材与情绪自己选择，全片统一",
        },
        "theme_reason": {
            "type": "string",
            "description": "为什么这个题材适合这个主题（一两句）",
        },
        "shots": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "shot_id": {"type": "string"},
                    "heading": {
                        "type": "string",
                        "description": "本镜标题（A.heading）",
                    },
                    "layout": {
                        "type": "string",
                        "enum": list(LAYOUTS),
                        "description": "版式原型（A.layout）：hero 左右图文 / hero-wide 全宽主图，可在下方放短图注 / compare 2–4 路同尺度对比 / timeline 时间线 / inset 放大插图 / quadrant 象限 / cycle 循环环 / flow 流程",
                    },
                    "subject": {
                        "type": "string",
                        "description": "本镜的主物体（一个对象或一组紧凑的对象）：它要画大（占舞台 25% 以上，或宽 55%×高 35%，或高的物体宽 30%×高 70%），镜头源码用 A.subject 声明它",
                    },
                    "regions": {
                        "type": "object",
                        "description": '每个区域放什么：{"stage": [...], "side": [...]} 或 {"full": [...]}；上下布局用 full 说明主图与短注的上下位置。每项一句话描述一个元素及其位置',
                        "properties": {
                            r: {"type": "array", "items": {"type": "string"}}
                            for r in REGIONS
                        },
                    },
                    "formulas": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": 'A.math 的 TeX 源，例如 "N(\\\\varepsilon) \\\\approx \\\\varepsilon^{-d}"',
                    },
                    "reference_cards": {
                        "type": "array",
                        "uniqueItems": True,
                        "maxItems": 2,
                        "items": {"type": "integer", "minimum": 1},
                        "description": "每日课程中对本镜有直接帮助的卡片索引。最多选两张。",
                    },
                    "sequence": {
                        "type": "array",
                        "description": "按时间的出场顺序；present 仅在0秒声明开场已有的上下文对象（含承接上一镜），introduce 表示随后新引入的量，彼此至少相隔1秒。已有对象与新解释的焦点不是同一回事。",
                        "items": {
                            "type": "object",
                            "properties": {
                                "at": {"type": "number"},
                                "action": {"type": "string", "enum": list(ACTIONS)},
                                "element": {
                                    "type": "string",
                                    "description": "它在画面上的名字：标签文字或可一眼指认的对象名，20 字以内，不要写成一整句话（程序要用它核对字幕讲到时它是否已经出场）",
                                },
                                "aliases": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                    "description": "同一对象在字幕、关键帧中实际使用的短名；只列确实同指的名称。时间核对复用这些名字，不另写一套出场时间。",
                                },
                            },
                            "required": ["at", "action", "element"],
                        },
                    },
                    "color_links": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "term": {"type": "string"},
                                "object": {"type": "string"},
                                "color": {"type": "string", "enum": list(PALETTE)},
                            },
                            "required": ["term", "object", "color"],
                        },
                    },
                    "live_values": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string"},
                                "unit": {
                                    "type": "string",
                                    "description": "图形自身的单位（如“单位长度”“单位面积”），不能是像素",
                                },
                            },
                            "required": ["name", "unit"],
                        },
                    },
                    "key_frames": {
                        "type": "array",
                        "items": {"type": "array"},
                        "description": '[[秒, "这一刻完整呈现什么"], ...] 3–6 个',
                    },
                    "visual_states": {
                        "type": "array",
                        "description": "2–5 个连续画面状态覆盖整镜。visible 是同时可读的语义组（不是把全部文字算一组）；focus 是其中唯一主焦点；clear 列出从上一状态移除的组；complete_at 是本状态承诺的关系/结果完整可见的时刻，并安排关键帧取证，留至少 0.6 秒观看。此计划还须实际渲染和审片，声明不等于完成。",
                        "items": {
                            "type": "object",
                            "properties": {
                                "start": {
                                    "type": "number",
                                    "description": "首段从0开始，后段紧接前段end",
                                },
                                "end": {
                                    "type": "number",
                                    "description": "最后一段等于镜头时长",
                                },
                                "focus": {
                                    "type": "string",
                                    "description": "本段观众应观察的主要对象或关系，用自然语言说明",
                                },
                                "visible": {
                                    "type": "array",
                                    "minItems": 1,
                                    "items": {"type": "string"},
                                    "description": "本段主要可见内容；建议1–3个语义组，但数量不是画面质量证明，对象与自己的标签可归为一组",
                                },
                                "clear": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                    "description": "说明哪些旧内容退出；允许描述同一对象的变形/改名，不必重复填组名集合",
                                },
                                "complete_at": {
                                    "type": "number",
                                    "description": "关系完整可见时刻，须在本段内且距end至少0.6秒；本段key_frames里须有完成后、end前至少0.3秒的取证帧",
                                },
                            },
                            "required": [
                                "start",
                                "end",
                                "focus",
                                "visible",
                                "clear",
                                "complete_at",
                            ],
                        },
                    },
                    "geometry": GEOMETRY_SCHEMA,
                    "model_relations": MODEL_SCHEMA,
                    "data": {
                        "type": "object",
                        "description": (
                            "这一镜要画出的数据。声明后程序会在渲染前校验，和怎么画无关："
                            'kind="sudoku" 给 grid(9×9) 与 answer{row,col,value}（行列宫唯一、答案能填）；'
                            'kind="parts" 给 parts[数字] 与 total（默认 100，分项必须加得起来）；'
                            'kind="table" 给 rows（二维数组）与 total_row（true 时最后一行是合计）。'
                            "没有数据图形时不要写这个字段。"
                        ),
                        "properties": {
                            "kind": {
                                "type": "string",
                                "enum": ["sudoku", "parts", "table"],
                            }
                        },
                        "required": ["kind"],
                    },
                },
                "required": ["shot_id", "heading", "regions", "sequence", "key_frames"],
            },
        },
    },
    "required": ["theme", "theme_reason", "shots"],
}


def validate(story, board):
    """Report independent structural/plan problems together, avoiding one-error retries."""
    problems = []
    try:
        _validate_structure(story, board)
    except VideoError as error:
        problems.append(str(error))
    shots = {s["id"]: s for s in (story or {}).get("shots") or []}
    entries = board.get("shots") if isinstance(board, dict) else None
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict) or entry.get("shot_id") not in shots:
            continue
        if board.get("visual_plan_required") or "visual_states" in entry:
            try:
                validate_visual_states(
                    entry["shot_id"], shots[entry["shot_id"]]["duration"], entry
                )
            except VideoError as error:
                problems.append(str(error))
    if problems:
        raise VideoError("\n".join(problems))
    return True


def _validate_structure(story, board):
    """Program checks; each error names the shot and the fix."""
    if not isinstance(board, dict) or not isinstance(board.get("shots"), list):
        raise VideoError('storyboard must be {"shots": [one entry per shot]}')
    if board.get("theme") not in THEMES:
        raise VideoError(
            f"storyboard theme must be one of {list(THEMES)}: choose the film's background (light paper or dark) for this subject"
        )
    if (
        not isinstance(board.get("theme_reason"), str)
        or len(board["theme_reason"].strip()) < 6
    ):
        raise VideoError(
            "theme_reason must say in a sentence why this subject suits the chosen theme"
        )
    shots = {s["id"]: s for s in story["shots"]}
    if not all(isinstance(entry, dict) for entry in board["shots"]):
        raise VideoError("storyboard shots must be objects")
    seen = [e.get("shot_id") for e in board["shots"] if isinstance(e, dict)]
    missing = [sid for sid in shots if sid not in seen]
    extra = [sid for sid in seen if sid not in shots]
    dupes = sorted({sid for sid in seen if seen.count(sid) > 1})
    if missing or extra or dupes:
        raise VideoError(
            "storyboard needs exactly one entry per shot"
            + (f"; missing: {missing}" if missing else "")
            + (f"; unknown: {extra}" if extra else "")
            + (f"; repeated: {dupes}" if dupes else "")
        )
    problems = []
    for entry in board["shots"]:
        try:
            _validate_entry(shots[entry["shot_id"]], entry, board)
        except VideoError as error:
            problems.append(str(error))
    if problems:
        raise VideoError("\n".join(problems))
    return True


def _validate_entry(shot, entry, board):
    sid = entry["shot_id"]
    d = shot["duration"]
    if "geometry" in entry:
        from ..checks.scene_geometry import validate as validate_geometry

        validate_geometry(entry["geometry"], d)
    if "model_relations" in entry:
        from ..checks.model_relations import validate as validate_models

        validate_models(entry["model_relations"], d)
    relation_ids = [
        row["id"]
        for row in (entry.get("geometry") or []) + (entry.get("model_relations") or [])
    ]
    if len(relation_ids) != len(set(relation_ids)):
        raise VideoError(
            f"{sid}: geometry and model_relations must use distinct relation IDs"
        )
    if not isinstance(entry.get("heading"), str) or not entry["heading"].strip():
        raise VideoError(
            f"{sid}: heading is missing (the shot title shown with A.heading)"
        )
    if board.get("layout_required") or "layout" in entry:
        if entry.get("layout") not in LAYOUTS:
            raise VideoError(
                f"{sid}: layout must be one of {list(LAYOUTS)} (the A.layout archetype that fits this shot's content)"
            )
        if (
            not isinstance(entry.get("subject"), str)
            or len(entry["subject"].strip()) < 2
        ):
            raise VideoError(
                f"{sid}: subject must name the one main object (or tight group) this shot is about; it must be drawn large (see A.subject)"
            )
    regions = entry.get("regions")
    if not isinstance(regions, dict) or not any(
        isinstance(regions.get(r), list) and regions[r] for r in REGIONS
    ):
        raise VideoError(
            f'{sid}: regions must place the elements, e.g. {{"stage": ["…"], "side": ["…"]}} or {{"full": ["…"]}}'
        )
    if regions.get("full") and (regions.get("stage") or regions.get("side")):
        raise VideoError(f'{sid}: use either "full" or "stage"/"side", not both')
    seq = entry.get("sequence")
    if not isinstance(seq, list) or len(seq) < 2:
        raise VideoError(
            f"{sid}: sequence needs at least 2 timed events (what appears, changes or is emphasized, and when)"
        )
    last = -1.0
    for row in seq:
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("at"), (int, float))
            or row.get("action") not in ACTIONS
            or not str(row.get("element", "")).strip()
        ):
            raise VideoError(
                f'{sid}: each sequence event is {{"at": seconds, "action": one of {list(ACTIONS)}, "element": "…"}}'
            )
        if not 0 <= row["at"] <= d:
            raise VideoError(
                f'{sid}: event "{row["element"][:30]}" at {row["at"]}s is outside this {d}s shot'
            )
        if row["action"] == "present" and row["at"] != 0:
            raise VideoError(
                f"{sid}: present declares an object already visible at 0s; use introduce for a later entrance"
            )
        if row["at"] < last:
            raise VideoError(
                f"{sid}: sequence must be in time order ({row['at']}s comes after {last}s)"
            )
        last = row["at"]
        aliases = row.get("aliases", [])
        if not isinstance(aliases, list) or not all(
            isinstance(name, str) and name.strip() for name in aliases
        ):
            raise VideoError(
                f'{sid}: sequence aliases must be non-empty names of "{row["element"]}"'
            )
    intro = [r for r in seq if r["action"] == "introduce"]
    for a, b in zip(intro, intro[1:]):
        if b["at"] - a["at"] < GAP:
            raise VideoError(
                f'{sid}: "{a["element"][:30]}" ({a["at"]}s) and "{b["element"][:30]}" ({b["at"]}s) are introduced '
                f"{b['at'] - a['at']:.1f}s apart; introduce one new element at a time, at least {GAP:g}s apart"
            )
    keys = entry.get("key_frames")
    if (
        not isinstance(keys, list)
        or not 3 <= len(keys) <= 6
        or not all(
            isinstance(k, list)
            and len(k) == 2
            and isinstance(k[0], (int, float))
            and 0.3 <= k[0] <= d - 0.3
            and isinstance(k[1], str)
            for k in keys
        )
    ):
        raise VideoError(
            f'{sid}: key_frames must be 3–6 [seconds, "what is fully shown"] inside 0.3–{d - 0.3:.1f}s'
        )
    for link in entry.get("color_links") or []:
        if not isinstance(link, dict) or link.get("color") not in PALETTE:
            raise VideoError(f"{sid}: color_links use palette names {list(PALETTE)}")
    for value in entry.get("live_values") or []:
        if (
            not isinstance(value, dict)
            or not str(value.get("unit", "")).strip()
            or "px" in str(value["unit"]).lower()
            or "像素" in str(value["unit"])
        ):
            raise VideoError(
                f"{sid}: live value {value.get('name') if isinstance(value, dict) else value!r} needs a unit of the figure itself (unit length, unit area…), never pixels"
            )
    return True


def validate_visual_states(sid, duration, entry):
    """Check planned attention, cleanup and observable completion, never infer rendered quality."""
    states = entry.get("visual_states")
    if not isinstance(states, list) or not 2 <= len(states) <= 5:
        raise VideoError(f"{sid}: visual_states needs 2–5 timed picture states")
    last, previous, errors = 0.0, set(), []
    for i, state in enumerate(states):
        if not isinstance(state, dict):
            raise VideoError(f"{sid}: visual_states[{i}] must be an object")
        nums = [state.get(k) for k in ("start", "end", "complete_at")]
        if not all(
            isinstance(x, (float, int)) and not isinstance(x, bool) and math.isfinite(x)
            for x in nums
        ):
            raise VideoError(
                f"{sid}: visual_states[{i}] start/end/complete_at must be finite seconds"
            )
        start, end, complete = nums
        if abs(start - last) > 0.001 or not start < end <= duration:
            errors.append(
                f"{sid}: visual_states must cover 0–{duration}s continuously; state {i} has a gap/overlap"
            )
        visible, clear = state.get("visible"), state.get("clear")
        if (
            not isinstance(visible, list)
            or not visible
            or not all(isinstance(x, str) and x.strip() for x in visible)
        ):
            errors.append(
                f"{sid}: visual_states[{i}].visible needs non-empty group descriptions"
            )
            if not isinstance(visible, list) or not all(
                isinstance(x, str) for x in visible
            ):
                continue
        if not isinstance(state.get("focus"), str) or not state["focus"].strip():
            errors.append(
                f"{sid}: visual_states[{i}].focus must describe the main relationship to watch"
            )
        current = set(visible)
        if not isinstance(clear, list) or not all(isinstance(x, str) for x in clear):
            errors.append(
                f"{sid}: visual_states[{i}].clear must list what leaves the picture"
            )
        if not start <= complete <= end - 0.6 + 0.001:
            errors.append(
                f"{sid}: visual_states[{i}] complete_at={complete:g}s must leave at least 0.6s "
                f"to observe the completed relation; choose complete_at inside [{start:g}, {end - 0.6:g}]s"
            )
        keys = [
            k[0]
            for k in entry.get("key_frames") or []
            if isinstance(k, list) and k and isinstance(k[0], (int, float))
        ]
        if not any(complete <= t <= end - 0.3 + 0.001 for t in keys):
            errors.append(
                f"{sid}: a key frame must show state {i} after complete_at={complete:g}s, "
                f"before it exits at {end:g}s; key_frames currently {keys}. "
                f"Place an evidence frame in [{complete:g}, {end - 0.3:g}]s and describe "
                f"the completed relationship: {state.get('focus', '')}"
            )
        previous, last = current, end  # noqa: F841
    if abs(last - duration) > 0.001:
        errors.append(f"{sid}: visual_states must cover the full {duration}s shot")
    if errors:
        raise VideoError("\n".join(errors))


def planning_notes(board):
    """Send potential timing and design conflicts to the board editor."""
    notes = []
    for entry in (board or {}).get("shots") or []:
        sid, previous = entry.get("shot_id"), set()
        for row in entry.get("sequence") or []:
            if len(str(row.get("element") or "")) > 24:
                notes.append(
                    {
                        "shot_id": sid,
                        "kind": "long_element_name",
                        "at": row.get("at"),
                        "evidence": "出场名较长，时间核对可能匹配不到；建议用可指认短名，不以字符数判断画面好坏。",
                    }
                )
        states = entry.get("visual_states") or []
        for row in states:
            current = set(row.get("visible") or [])
            if len(current) > 3:
                notes.append(
                    {
                        "shot_id": sid,
                        "kind": "many_groups",
                        "at": row.get("start"),
                        "evidence": "计划列出超过三项，请按实际关系判断是否过载；对象与自己的标签不必当成独立焦点，也不能把多图硬合成一项逃避审查。",
                    }
                )
            if previous - current - set(row.get("clear") or []):
                notes.append(
                    {
                        "shot_id": sid,
                        "kind": "cleanup_unspecified",
                        "at": row.get("start"),
                        "evidence": "前段有组名未保留也未列入clear；核对是改名、同一对象的变形，还是确实缺少退场，真实帧须无残留堆积。",
                    }
                )
            previous = current
        for relation in entry.get("geometry") or []:
            object_field = {"length_ratio": "segments", "arc_length_ratio": "arcs"}.get(
                relation.get("relation")
            )
            if object_field is None:
                continue
            start, end = relation["when"]
            if relation["relation"] == "arc_length_ratio":
                contacts = [
                    r
                    for r in entry["geometry"]
                    if r["relation"] == "coincident"
                    and any(a["object"] in relation["arcs"] for a in r["anchors"])
                ]
                notes.append(
                    {
                        "shot_id": sid,
                        "kind": "arc_attachment_review",
                        "ratio_id": relation["id"],
                        "arcs": relation["arcs"],
                        "when": [start, end],
                        "declared_contacts": contacts,
                        "evidence": "逐条对照分镜：若弧线描的是某个实际物体端点的运动，列入 physical_traces。独立长度比较或另设坐标的示意图无需相接。",
                    }
                )
            state = next(
                (row for row in states if row["start"] <= start < row["end"]), None
            )
            if state and start < state["complete_at"]:
                notes.append(
                    {
                        "shot_id": sid,
                        "kind": "ratio_before_state_complete",
                        "requirement_id": relation["id"],
                        "at": start,
                        "evidence": f"{relation['id']} 在 {start:g}–{end:g}s 测定值，当前状态到 "
                        f"{state['complete_at']:g}s 才完成。若尺寸仍在移动或淡入，"
                        "从实际尺寸稳定、完整可见时开始验收；若相关尺寸全程不变，保留原区间并说明。",
                    }
                )
            object_ids = set(relation.get(object_field) or [])
            for state in states:
                if not object_ids or not state["complete_at"] <= end < state["end"]:
                    continue
                visible_ids = set(
                    re.findall(r"[A-Za-z0-9-]+", " ".join(state.get("visible") or []))
                )
                if start < end and object_ids <= visible_ids:
                    notes.append(
                        {
                            "shot_id": sid,
                            "kind": "ratio_ends_before_state",
                            "requirement_id": relation["id"],
                            "at": end,
                            "evidence": f"{relation['id']} 在 {end:g}s 截止，但计划仍将两个测量对象列在 "
                            f"持续到 {state['end']:g}s 的可见状态中。请核对同一比例是否持续，"
                            "若持续则延长验收；若比例发生变化，明确变换时刻和后续关系。",
                        }
                    )
    return notes


def completion_evidence_issues(entry, states):
    """A plan is not evidence: every completed state needs an actual sampled frame."""
    keys = [
        s.get("seconds")
        for s in states or []
        if s.get("key_frame") and isinstance(s.get("seconds"), (int, float))
    ]
    return [
        {
            "kind": "visual_completion_unobserved",
            "seconds": row["complete_at"],
            "evidence": f"{row['focus']}：计划 {row['complete_at']:g}s 完成，但实际关键帧没有落在完成后、{row['end']:g}s 退出前。按已审分镜设置 KEY_FRAMES 后重渲染；没有帧证据不能审为完成。",
        }
        for row in (entry or {}).get("visual_states") or []
        if not any(
            row["complete_at"] - 0.001 <= t <= row["end"] - 0.3 + 0.001 for t in keys
        )
    ]


def formula_evidence_issues(entry, states):
    """Verify the planned TeX is actually typeset and visible in a sampled frame."""

    def normalize(tex):
        return re.sub(r"\s+|\\(?:left|right|displaystyle)\b", "", tex)

    rendered = {
        normalize(label["tex"])
        for state in states or []
        for label in state.get("labels") or []
        if label.get("role") == "math"
        and label.get("alpha", 0) >= 0.95
        and label.get("bounds")
        and not label.get("unknown")
        and isinstance(label.get("tex"), str)
    }
    return [
        {
            "kind": "storyboard_formula_unobserved",
            "severity": "blocker",
            "text": tex,
            "evidence": f"分镜已安排公式 {tex}，但关键帧没有通过 A.math 完整呈现该式。"
            "复用分镜中的 TeX，并在公式完全出现时取关键帧。",
        }
        for tex in (entry or {}).get("formulas") or []
        if isinstance(tex, str) and tex.strip() and normalize(tex) not in rendered
    ]


def validate_source_frame_plan(sid, duration, entry, keys):
    """Reject a contradictory sampling plan before rendering; this does not approve pixels."""
    if not (entry or {}).get("visual_states"):
        return
    if (
        not isinstance(keys, list)
        or not 3 <= len(keys) <= 6
        or not all(
            isinstance(row, list)
            and len(row) == 2
            and isinstance(row[0], (int, float))
            and not isinstance(row[0], bool)
            and math.isfinite(row[0])
            and 0.3 <= row[0] <= duration - 0.3
            and isinstance(row[1], str)
            and len(row[1].strip()) >= 4
            for row in keys
        )
    ):
        raise VideoError(
            f'{sid}: planned shots need literal KEY_FRAMES = [[seconds, "completed relationship"], ...]; '
            f"3–6 frames inside [0.3, {duration - 0.3:g}]s. This is checked before rendering, not a picture verdict."
        )
    times = sorted(row[0] for row in keys)
    if any(b - a < 0.5 for a, b in zip(times, times[1:])):
        raise VideoError(f"{sid}: KEY_FRAMES {times} must be at least 0.5s apart")
    issues = []
    for state in entry["visual_states"]:
        complete, end = state["complete_at"], state["end"]
        if not any(complete - 0.001 <= t <= end - 0.3 + 0.001 for t in times):
            issues.append(
                f'{sid}: KEY_FRAMES {times} miss completion evidence for "{state["focus"]}"; '
                f"place a frame in [{complete:g}, {end - 0.3:g}]s, after completion and before exit. "
                "Changing the description alone does not change the time."
            )
    if issues:
        raise VideoError(
            "Source frame plan rejected before rendering:\n" + "\n".join(issues)
        )


def timeline_report(story, board):
    """Program-side animatic: where a subtitle or a key frame names something the storyboard shows later, or never.

    Uses only the board's own timed sequence and its term→object links (color_links); nothing here knows the subject.
    This is an advisory, not a gate: a sentence may legitimately mention something before it appears ("we will see…"),
    so the reviewer reads this table and the author sees it after writing — instead of both finding out after a render.
    """
    shots = {
        s["id"]: s for s in (story or {}).get("shots") or [] if isinstance(s, dict)
    }
    rows = []
    for entry in (board or {}).get("shots") or []:
        if not isinstance(entry, dict):
            continue
        sid = entry.get("shot_id")
        shot = shots.get(sid)
        if not shot:
            continue
        first = {}
        for ev in entry.get("sequence") or []:
            if not isinstance(ev, dict) or ev.get("action") in ("exit", "hold"):
                continue
            element, at = str(ev.get("element") or "").strip(), ev.get("at")
            if not element or not isinstance(at, (int, float)):
                continue
            # Only the author's explicit aliases count, never guessed synonyms.
            for name in [element, *(ev.get("aliases") or [])]:
                if isinstance(name, str) and name.strip():
                    name = name.strip()
                    if name not in first or at < first[name]:
                        first[name] = at
        notes, seen = [], set()

        def add(note):
            if note not in seen:
                seen.add(note)
                notes.append(note)

        def same(a, b):
            """Two labels name the same thing only when they match outright or one contains the other. Anything
            looser (word overlap, synonyms) would be guessing: the board writes objects and elements in自由 phrases
            (「波前圆环（波峰）」vs「波峰」), so a fuzzy match reports a missing element that is actually there."""
            return a == b or (len(a) >= 2 and a in b) or (len(b) >= 2 and b in a)

        def first_at(label):
            hits = [at for element, at in first.items() if same(label, element)]
            return min(hits) if hits else None

        # Compare each subtitle / key frame against the board's own element names. A name counts only if it appears in
        # the sentence outright and is long enough to be specific; the timed sequence is the ground truth here.
        names = sorted((e for e in first if len(e) >= 2), key=len, reverse=True)
        for cap in shot.get("captions") or []:
            start, text = cap.get("start"), str(cap.get("zh") or "")
            if not isinstance(start, (int, float)) or not text:
                continue
            for name in names:
                if name not in text:
                    continue
                at = first_at(name)
                if at is not None and at - start >= 1.0:
                    end = cap.get("end")
                    if (
                        isinstance(end, (int, float))
                        and math.isfinite(end)
                        and end > start
                    ):
                        # A caption interval is not word-level speech alignment. Do not
                        # force every object in a sentence onto the screen at its start.
                        if at <= end - 0.6:
                            continue
                        interval = f"–{end:g}s，出场后本句仅剩 {max(0, end - at):g}s"
                    else:
                        interval = ""
                    add(
                        f"字幕 {start:g}s{interval} 提到「{name}」，而它在出场表里 {at:g}s 才出场（晚 {at - start:.1f}s）；核对关系能否在本句/节拍内完成并留观察时间"
                    )
        for pair in entry.get("key_frames") or []:
            if not (
                isinstance(pair, list)
                and len(pair) == 2
                and isinstance(pair[0], (int, float))
            ):
                continue
            at_key, what = pair[0], str(pair[1] or "")
            for name in names:
                if name not in what:
                    continue
                at = first_at(name)
                if at is not None and at > at_key + 0.1:
                    add(
                        f"关键帧 {at_key:g}s 要求完整呈现「{name}」，它在出场表里 {at:g}s 才出场"
                    )
        if notes:
            rows.append({"shot_id": sid, "notes": notes})
    return rows


def previous_findings(previous):
    """Address the last review's blocking findings without turning minor advice into gates."""
    out = []
    for field, owner in (("blockers", "board"), ("contract_followups", "contract")):
        for index, issue in enumerate((previous or {}).get(field) or []):
            if not isinstance(issue, dict) or (
                owner == "contract" and issue.get("severity") != "blocker"
            ):
                continue
            out.append({**issue, "id": f"{owner}:{index + 1}", "owner": owner})
    return out


def prompt(story, board, facts, standard, previous=None):
    shots = [
        {
            "shot_id": s["id"],
            "duration": s["duration"],
            "must_see": s.get("must_see"),
            "action_timeline": s.get("action_timeline"),
            "captions": [
                {"start": c["start"], "end": c["end"], "zh": c.get("zh")}
                for c in s.get("captions", [])
            ],
            "fact_ids": s.get("fact_ids"),
        }
        for s in story["shots"]
    ]
    messages = [
        {
            "role": "system",
            "content": "你是独立的分镜编辑：一位懂数学与科学的视觉设计师。你在任何绘图之前审查整片分镜，目标是质量与效率：在这里改一句话，比画完再改便宜得多。",
        },
        {
            "role": "user",
            "content": "\n".join(
                [
                    "已审定剧本（每镜字幕与 must_see）："
                    + json.dumps(shots, ensure_ascii=False),
                    "已核实事实："
                    + json.dumps(
                        {
                            k: {
                                "claim": v.get("claim"),
                                "limitations": v.get("limitations"),
                            }
                            for k, v in (facts or {}).items()
                        },
                        ensure_ascii=False,
                    ),
                    "美学标准（调色板与硬性失败）："
                    + json.dumps(
                        {
                            "palette": standard["palette"],
                            "hard_failures": standard["hard_failures"],
                        },
                        ensure_ascii=False,
                    ),
                    "分镜：" + json.dumps(board, ensure_ascii=False),
                    "逐镜检查，只有会让成片出错或讲不清的问题才是 blocker：",
                    "1) 可行性：画面描绘的运动、构造、几何或物理关系必须真的能实现（例如长为 1 的针不能在直径 1 的圆环里转向；比例、方向、位置要与数学/物理一致）。",
                    "2) 科学：画面标签与公式必须与字幕和已核实事实一致，不能写出字幕已改正的旧说法，不能把声称写成定论。",
                    "审查控制变量时，先写清比较的自变量、共同的独立输入、由它们决定的量。提出 blocker 前，用合同或可复算的关系核对建议的条件能否同时成立。"
                    "当派生量会随自变量改变，不应再要求派生量相同。若两条已审要求本身互斥，引用原文并交回合同；若冲突来自上一轮审查新增的条件，用 misread 更正，并保留其余有证据的意见。",
                    "3) 覆盖与时序：每个 must_see 都在相应节拍的关键帧里完整出现，并留观察时间。字幕 start/end 是整句话的展示区间，不是句中各词的精确口播时刻；没有逐词音频对齐时，不能仅因对象晚于字幕 start 出场就判 blocker。句内依解释顺序逐个出场是正常的。对象直到相关字幕/节拍结束后才出现、关键帧声称已呈现尚未出场的对象、完成后没有观察时间，才是具体的时序矛盾。",
                    "present 是0秒已有的上下文对象，introduce 是随后新引入的量；已有对象可以同时在场，但不等于同时解释多个焦点。不要要求把一句话里的全部图形、条件和公式都提前堆到0秒。",
                    "若节拍有 invariant，教学验收以带时段的 invariant/must_see 为准；see 是可调整的初步画法。只要不改变教学关系、数量、方向、接触和必要条件，可移动图形、替换围圈或连线等造型，不得仅因从右侧换到上方判 coverage blocker。反过来，不能以调整布局为由删掉教学对象、数值或条件。",
                    "字幕可以交代适用条件、边界情形或未发生时的推论。单凭条件句不得新增必画动作。若字幕明确描述当前正在发生的动作，或 must_see、invariant、已审动作要求实际演示该情形，则须核对画面。指出缺失演示时引用对应的画面承诺和时段，建议的动作也须保留其他已审终态与数值关系。",
                    "4) 讲解节奏：新量逐个引入；推导逐步展开。只有确实帮助理解过程的变量才显示 live_values，并有真实单位；不要为了填侧栏制造读数。",
                    "5) 公式与图形：需要公式时，其量与可见对象有明确对应；无需公式的镜头允许 formulas/color_links 为空，禁止为凑字段堆字。",
                    "6) 版面：按解释选择整幅主体、分步替换或必要的对照；侧栏不是必需。主物体足够大、焦点明确；留白服务分组与阅读，不能靠添加边框、说明和读数填满。"
                    "若分镜写了 layout（版式原型）与 subject（主物体）：layout 要与内容相称（对比用 compare、演进用 timeline、细节用 inset、循环用 cycle），全片不要每镜同一种版式；subject 要是一个能画大的具体对象，而不是一句话或一组散落的小标签。",
                    "7) 跨镜一致：同一对象在各镜同色、同形、同位置习惯；标题风格一致。全片主题（"
                    + str(board.get("theme"))
                    + "）与题材相称；理由："
                    + str(board.get("theme_reason"))
                    + "——不相称时作为 minor 提出。",
                    "8) 若有 visual_states，逐状态核对同时阅读的信息是否有明确主次和标签归属；不按固定组数直接判质量，也不能把复杂流程伪装成一组。clear是否交代旧阶段退出，complete_at后关键帧能否呈现承诺的完成态并留观察时间。布局与阅读舒适需在真实帧验证；条件与对象关系须先在计划中明确。",
                    "9) 若承诺点在某个可辨闭合区域内，分镜geometry须声明inside关系、区域/点稳定ID和对象完整可见的验收区间；凸域是必要条件时设convex=true。图形、标签和输出应由同一数据/函数模型派生，不能分别猜坐标。缺少对应声明是board责任，后续由A.point/A.region真实绘制记录校验。没有此类包含主张时不强加区域。",
                    "10) 若量的相等/大小或函数图像、插值连线、读数是本镜的证据，使用共同模型的派生节点绑定实际绘图，model_relations可核验相关采样数值。声明引用实际对象ID与时段，不强加与解释无关的读数或关系；程序数值成立不等于一般主张已证明。核对画面计划是否真正承担本镜承诺的推理。",
                    "分镜是待实施的计划：可要求明确量、单位、共同尺度和要验证的关系，但不能要求尚不存在的实际像素/源码绑定证明。布局、可读性、代码绑定需在prototype实际预演检验；缺少详细实现不等于科学合同错误。科学矛盾、不可实现的机制和字幕错误仍应在所属镜头阻塞，不能靠试画掩盖。",
                    "内部加总/归一化等数值关系可用model_relations的node选择器引用共同计算节点，不要求把内部校验量画成额外读数；实际柱高/位置等图形关系仍用object引用。两类证据不可互相冒充。优先保持观众需要的信息和清晰度。",
                    "若长度、距离或位置变化是推理依据，核对比较起点、共同尺度与实际端点的数据来源。精确比例承担推理时，请分镜用 geometry 的 length_ratio 引用两条已有尺寸线或模型线段，写出预期比例与可见时段。内部数值关系和文字读数不足以证明画面的比例。比例不承担推理的明确示意图允许不按比例。分镜只需可执行的计划，不要求提前交渲染帧或多画标记。",
                    "按画面承诺选择测量对象。length_ratio 比较直线的端点距离。圆弧比用 arc_length_ratio，arcs 填两条实际 A.ring 的 id，ratio 填第一条弧长除以第二条的预期值。圆弧长由屏幕半径和各自扫过的角度决定，两弧采用同尺度。自由曲线另行描述可观察证据。旧分镜若把弧线列为 segments，将该意见交给分镜作者改用正确类型，并独立复核。",
                    "对于 arc_attachment_review 提示，先按分镜的 sequence、visual_states 与科学合同判明每条弧代表什么。"
                    "若代表物体在同一坐标系中的实际运动路径，在该镜 shots 条目内返回 physical_traces 数组，每条实际轨迹一项："
                    '{"ratio_id":"当前弧长比的ID","anchors":[{"object":"弧ID","at":"end"},{"object":"物体ID","at":"point"}],"seconds":完整可见的秒数,"evidence":"引用要求跟随的物体与时刻"}。'
                    "A.point 用 point，A.segment 与 A.ring 用 start/end。两端各走一条弧时分别列出。"
                    "沿用分镜现有 ID；尚未给运动物体命名时，为其建议稳定绘图 ID。程序将比对当前分镜的 coincident 声明。"
                    "单纯比较长度或独立示意图可省略该数组。",
                    "带object的关系只声明该图元已经完整可见、数值已达到所比较结果的时段。渐变过程也需核验时，用随时间变化的模型节点描述过程；终点值等式用完成态时段。",
                    "区分教学节拍、关键帧和关系验收区间。must_see 的节拍允许对象先建立、后完整呈现并停留，除非合同明确要求全程可见。geometry.when 是半开区间 [start,end)，覆盖固定比例实际完整可见的保持段。明确要求持续到镜头结束时，when 的结束值填写镜头全长，关键帧仍留在片尾之前。逐条复核旧意见时，引用要求持续的原文、当前缺失的时段与关系 ID。",
                    "核对已显示的数值是否等于合同给定数，用一侧object/node、另一侧{value:预期数}；不要要求第二个同值常量图元或标签。缺少重复常量对象本身不构成画面错误。精确计算可比较node与value，实际文字/几何仍需object及图审；近似结论按真实精度核对，大小关系不冒充比值正确。",
                    "阶段职责：calculation_evidence是原作者共同计算的真实求值证据。核对其定义、输入、依赖与当前主张；"
                    "如果同一个内部关系已经能由该证据复算且结论相符，不因未另写重复的内部等式或每个常量的model_relations就判coverage失败。"
                    "必要条件应在观众可见内容中成立，但不要求重复常量图元或为每个固定输入增加读数；"
                    "计划里定义清楚的实际图形/读数绑定留到渲染验收，不能把尚未实现的像素证明前置到规划。"
                    "实际数值错误、来源不支持、图形编码会误导、必要条件缺失和不可能完成的时序仍应阻塞，并引用具体冲突。",
                    "若镜头继承编剧拥有的 calculation_source，核对模型输入、派生节点和剧情要求的时间区间。"
                    "若剧情明确要求共享量从一个状态变到另一状态，但当前模型把这个量固定，引用模型 ID、节点、要求的两个状态和时段，按 owner=contract 回交。"
                    "若只有静态公式已算好，但真实点需要从已有标量组成二维节点，说明要补的派生节点及其依赖。"
                    "绘制端不能另造同名模型来覆盖编剧的共同计算。没有计算源码的镜头可由绘图按分镜实现模型。",
                    "**这条意见该谁改（owner）**：分镜只能决定画面——版式、主物体、出场顺序、配色、图元、画面标签、关键帧。"
                    "它**不能改字幕，也不能改 must_see**（两者都已审定，改字幕要走字幕更正流程）。所以每条意见都要标 owner：",
                    '- owner="board"：改分镜就能解决（画面可行性、版面、出场时序、公式与图形对应、画面标签写错、画面设计与 must_see 不符）。这类会让这一轮不通过。',
                    '分镜文字内部自相矛盾的出场时序用 rule="plan_timing"，引用当前 sequence、visual_states 或 key_frames 里的两处来源和秒数。例如同一对象 2s 才出场，1.5s 的关键帧已经声称它可见。'
                    "只在明确矛盾时使用。需要看实帧才知道能否读懂的节奏问题仍用 pacing；尚无可见证据的覆盖问题仍用 coverage。把同一时序问题合成一条意见。先修正纸面时序才能派试画，画面不能证明两个不同的计划同时成立。",
                    '- owner="contract"：问题在字幕原文或 must_see 本身（措辞不准、数字算错、把"没有已知算法"说成"不存在"、与已核实事实的 limitations 冲突）。'
                    "标 contract，分镜设计本身可以通过，但整条制作必须先退回合同更正；**不能把它留给画图来解决**。",
                    '只返回 JSON：{"shots":[{"shot_id":"…","issues":[{"severity":"blocker|minor","owner":"board|contract","rule":"feasibility|science|plan_timing|coverage|pacing|link|layout|consistency","evidence":"具体问题与改法"}]}],'
                    '"cross_shot":[{"severity":"blocker|minor","owner":"board|contract","rule":"consistency","evidence":"…"}]}。每个镜头都要出现在 shots 里（没有问题就给空 issues）。',
                ]
            ),
        },
    ]
    findings = previous_findings(previous)
    if findings:
        messages[-1]["content"] += (
            "\n\n上轮阻塞项（旧版本的问题，不能直接当作当前版本仍有问题）："
            + json.dumps(
                {"board_key": previous.get("key"), "findings": findings},
                ensure_ascii=False,
            )
            + '\n先逐项核对当前分镜，额外返回 "previous_findings":[{"id":"board:1",'
            '"status":"fixed|still_present|misread","evidence":"当前分镜中的具体时刻、对象或关系"}]。'
            "必须回答每一项且不能重复；fixed 表示本版已修复，still_present 表示仍存在，"
            "misread 表示上轮判断有误并须解释当前证据。没有说明去向不能算修复。"
            "随后仍要审查全部镜头是否引入新错误；新增 blocker 必须引用当前分镜的具体矛盾，"
            "不要仅因措辞或风格偏好变化提出新门槛。保持没有问题的设计，不要求重做整片。"
        )
    return messages


def _trace_gaps(nominations, entry):
    """Check geometry declarations only for physical paths identified by the editor."""
    from ..checks.scene_geometry import ID, number

    geometry = entry.get("geometry") or []
    ratios = {r["id"]: r for r in geometry if r["relation"] == "arc_length_ratio"}
    contacts = [r for r in geometry if r["relation"] == "coincident"]
    if not isinstance(nominations, list):
        raise VideoError("physical_traces must be a list of physical endpoint claims")
    gaps = []
    for item in nominations:
        if not isinstance(item, dict):
            raise VideoError("physical_traces entries must be objects")
        anchors = item.get("anchors")
        if (
            not isinstance(anchors, list)
            or len(anchors) != 2
            or not all(
                isinstance(a, dict)
                and isinstance(a.get("object"), str)
                and ID.fullmatch(a["object"])
                and a.get("at") in ("point", "start", "end")
                for a in anchors
            )
        ):
            raise VideoError(
                "physical_traces needs two stable object IDs and their point/start/end selectors"
            )
        ratio = next(
            (r for key, r in ratios.items() if key == item.get("ratio_id")), None
        )
        arc, target = anchors
        at, reason = item.get("seconds"), item.get("evidence")
        if (
            not ratio
            or arc["object"] not in ratio["arcs"]
            or arc["at"] == "point"
            or target["object"] == arc["object"]
            or not number(at)
            or not ratio["when"][0] <= at < ratio["when"][1]
            or not isinstance(reason, str)
            or not reason.strip()
        ):
            raise VideoError(
                "physical_traces must cite an arc from this ratio, its distinct target, an in-window time and storyboard evidence"
            )
        if not any(
            r["when"][0] <= at < r["when"][1]
            and (r["anchors"] == anchors or r["anchors"] == anchors[::-1])
            for r in contacts
        ):
            gaps.append(
                {
                    "shot_id": entry["shot_id"],
                    "rule": "coverage",
                    "severity": "blocker",
                    "evidence": f"{at:g}s：{reason[:180]}。为 {arc['object']}.{arc['at']} 与 "
                    f"{target['object']}.{target['at']} 在该可见时段声明 coincident；"
                    f"{ratio['id']} 只测弧长比。",
                }
            )
    return gaps


def verdict(raw, story, previous=None, *, board=None):
    """Program-derived pass: no blocker anywhere. Every shot must be answered."""
    if not isinstance(raw, dict) or not isinstance(raw.get("shots"), list):
        raise VideoError("storyboard review must return shots")
    rows = {r.get("shot_id"): r for r in raw["shots"] if isinstance(r, dict)}
    missing = [s["id"] for s in story["shots"] if s["id"] not in rows]
    if missing:
        raise VideoError(
            "storyboard review must answer every shot; missing: " + ", ".join(missing)
        )
    blockers, minor, followups = [], [], []
    entries = {entry["shot_id"]: entry for entry in (board or {}).get("shots", [])}
    for sid, row in rows.items():
        if sid in entries and "physical_traces" in row:
            blockers.extend(_trace_gaps(row["physical_traces"], entries[sid]))
        if not isinstance(row.get("issues"), list):
            raise VideoError(
                f"storyboard review must explicitly answer {sid}.issues (use [] when no issue)"
            )
        for issue in row.get("issues") or []:
            if (
                not isinstance(issue, dict)
                or not str(issue.get("evidence", "")).strip()
            ):
                raise VideoError(
                    f"storyboard review {sid}: each issue needs concrete evidence"
                )
            if issue.get("severity") not in ("blocker", "minor"):
                raise VideoError(
                    f"storyboard review {sid}: issue severity must be blocker or minor"
                )
            item = {
                "shot_id": sid,
                "severity": issue.get("severity", "minor"),
                "rule": issue.get("rule"),
                "evidence": str(issue["evidence"]).strip()[:500],
            }
            # 分镜改不了字幕与 must_see：这类意见转给字幕更正流程，不能让它挡在分镜这一轮。
            # 11-12 四场分镜审查全部"4 轮用尽"，pnp2 的 7 条与 amgm 的 1 条里绝大多数是这类。
            if issue.get("owner") == "contract":
                item["why_here"] = "contract"
                followups.append(item)
            else:
                (blockers if issue.get("severity") == "blocker" else minor).append(item)
    for issue in raw.get("cross_shot") or []:
        if isinstance(issue, dict) and str(issue.get("evidence", "")).strip():
            item = {
                "shot_id": None,
                "severity": issue.get("severity", "minor"),
                "rule": issue.get("rule", "consistency"),
                "evidence": str(issue["evidence"]).strip()[:500],
            }
            if issue.get("owner") == "contract":
                item["why_here"] = "contract"
                followups.append(item)
            else:
                (blockers if issue.get("severity") == "blocker" else minor).append(item)
    findings = {issue["id"]: issue for issue in previous_findings(previous)}
    rechecks = []
    if findings:
        answers = raw.get("previous_findings")
        if not isinstance(answers, list):
            raise VideoError(
                "storyboard review must recheck previous_findings: "
                + ", ".join(findings)
            )
        seen = set()
        for answer in answers:
            if not isinstance(answer, dict):
                raise VideoError("each previous_findings answer must be an object")
            finding_id = answer.get("id")
            if (
                not isinstance(finding_id, str)
                or finding_id not in findings
                or finding_id in seen
            ):
                raise VideoError(
                    "previous_findings must answer each known id exactly once"
                )
            if (
                answer.get("status") not in ("fixed", "still_present", "misread")
                or not str(answer.get("evidence") or "").strip()
            ):
                raise VideoError(
                    f"previous_findings {finding_id} needs a valid status and current evidence"
                )
            seen.add(finding_id)
            old = findings[finding_id]
            evidence = str(answer["evidence"]).strip()[:500]
            rechecks.append(
                {"id": finding_id, "status": answer["status"], "evidence": evidence}
            )
            if answer["status"] == "still_present":
                target = followups if old["owner"] == "contract" else blockers
                # Keep the finding open with the evidence for this board.
                # The historical wording remains in the previous review.
                carried = {
                    k: v
                    for k, v in old.items()
                    if k not in ("id", "owner", "recheck_evidence")
                }
                carried["evidence"] = evidence
                if not any(
                    row.get("shot_id") == carried.get("shot_id")
                    and row.get("rule") == carried.get("rule")
                    and row.get("evidence") == evidence
                    for row in target
                ):
                    target.append(carried)
        if seen != findings.keys():
            raise VideoError(
                "storyboard review missing previous_findings: "
                + ", ".join(sorted(findings.keys() - seen))
            )
    return {
        "pass": not blockers,
        "blockers": blockers,
        "minor": minor,
        "contract_followups": followups,
        "previous_findings": rechecks,
    }
