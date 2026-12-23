"""Parallel full-film phase: a plain-code coordinator and one worker agent per shot.

After the representative shots set the style, every remaining shot is made by
its own worker agent (own conversation, tools limited to its shot), up to
`concurrency` at a time. Workers reuse the same shot tools and reviews as the
serial phase, so approval rules are identical. The coordinator then runs the
whole-film review, sends flagged shots back to their workers (round-limited),
and exports. Admin frame notes reopen shots the same way.

No LLM coordinates: dispatch, waiting, retries and stopping are code.
"""

from __future__ import annotations
import asyncio
import json
import math
import os
import re
import time
import threading
from collections import defaultdict
from pathlib import Path

from agent_core.agent.events import AgentFinalEvent
from agent_core.agent.loop import tool_calling_loop
from agent_core.runtime import new_context

from .... import VideoError
from ....common import _save
from .editorial import EditorialTool, complete_turns, experiment_budget, explain_error
from .editorial import aesthetic
from . import visual
from .visual import (
    VisualLLM,
    SideLLM,
    VisualSession,
    MAX_FILM_REVIEWS,
    get_vision_llm,
    registry,
    compact_issues,
)
from ..paths import DOCS
from ..plugins import record_decision
from ..core import memory as conversation
from ..core.context import CONTEXT_WINDOW, save_calculation_evidence, view_shot_history
from ..core import versions
from .tools.common import MAX_TECHNICAL_FAILURES
from .tools.convergence import (
    checkpoint_shot,
    churn_reason,
    observe_tool_failure,
    production_limits,
    runnable_shots,
)
from ..perceive.frames import show_frames, REFERENCE_NOTE, frame_message
from ..perceive.eyes import describe_frames

HERE = Path(__file__).resolve().parent
DEFAULT_CONCURRENCY = 10  # shot agents at once (11-07: 5 made s7, s9 wait 8 min; 0 rate limits in v7); renders stay capped by DEFAULT_RENDERS
EARLY_POLL = 15  # seconds between checks for the early whole-film review
DEFAULT_RENDERS = 2  # headless-browser renders at once (CPU-bound 24fps strict_regions scans; 4 concurrent Chromium workers pushed 25s shots past the 75s timeout on 12-03; override with EXPLAINER_PARALLEL_RENDERS)
WORKER_NUDGES = 2  # extra turns for a worker that stopped before its shot passed
SHOT_TOOLS = (
    "write_calculation",
    "read_course_card",
    "read_calculation_evidence",
    "write_canvas",
    "patch_canvas",
    "render_preview",
    "review_preview",
    "correct_captions",
)


def render_setting():
    try:
        return max(1, int(os.getenv("EXPLAINER_PARALLEL_RENDERS", DEFAULT_RENDERS)))
    except ValueError:
        return DEFAULT_RENDERS


_render_gates = {}
_render_gates_lock = threading.Lock()


def throttled(capture, limit):
    """Parallel film runs sharing the configured limit also share browser slots."""
    with _render_gates_lock:
        gate = _render_gates.get(limit)
        if gate is None:
            gate = _render_gates[limit] = threading.BoundedSemaphore(limit)

    def capture_with_gate(*args, **kwargs):
        with gate:
            return capture(*args, **kwargs)

    return capture_with_gate


def concurrency_setting():
    try:
        return max(1, int(os.getenv("EXPLAINER_PARALLEL_SHOTS", DEFAULT_CONCURRENCY)))
    except ValueError:
        return DEFAULT_CONCURRENCY


class ShotTool(EditorialTool):
    """One shot's tool for one worker. No session-wide lock: shots run in
    parallel; state writes are synchronous within one event loop."""

    def __init__(self, base, session, shot_id):
        props = dict(base.parameters.get("properties", {}))
        # shot_id is filled in for the worker, so it is optional here: a call without it is not a schema error.
        super().__init__(
            base.name,
            f"[Only for shot {shot_id}] " + base.description,
            props,
            [r for r in base.parameters.get("required", []) if r != "shot_id"],
            base.fn,
            session,
        )
        self.shot_id = shot_id

    async def async_stream_run(self, **kwargs):
        if checkpoint_shot(self.session, self.shot_id):
            yield json.dumps(
                {
                    "ok": False,
                    "stop": True,
                    "error": "镜头已停止自动迭代，等待人工新意见",
                },
                ensure_ascii=False,
            )
            return
        if "shot_id" in self.parameters.get("properties", {}):
            if kwargs.get("shot_id") not in (None, self.shot_id):
                yield json.dumps(
                    {
                        "ok": False,
                        "error": f"you work only on {self.shot_id}; {kwargs.get('shot_id')} is handled by another worker",
                    },
                    ensure_ascii=False,
                )
                return
            kwargs["shot_id"] = self.shot_id
        self.session.state["tool_calls"] += 1
        try:
            result = self.fn(**kwargs)
            if asyncio.iscoroutine(result):
                result = await result
            if self.name == "render_preview":
                director = self.session.director
                preview = director.state["previews"].get(self.shot_id, {})
                if (
                    preview.get("identity")
                    and preview["identity"] == result.get("identity")
                    and not (
                        self.session.state.get("combined_film_review")
                        and preview.get("technical_pass")
                    )
                ):
                    feedback = geometry_repair_feedback(
                        director.shot(self.shot_id), preview
                    )
                    result = {**result, **feedback}
                    conflicts = feedback.get("planning_conflicts")
                    if conflicts:
                        from .tools.board import request_replan

                        result["planning_return"] = request_replan(
                            self.session,
                            self.shot_id,
                            [row["id"] for row in conflicts[:8]],
                            "实测线段已缩为一点，且同位置的可见端点通过模型相等校验。请复核退化状态的图形见证。",
                        )
            self.session.log(
                "tool_result", tool=self.name, shot=self.shot_id, result=result
            )
            yield json.dumps({"ok": True, **result}, ensure_ascii=False)
        except Exception as error:
            message = explain_error(self.name, error, kwargs)
            observe_tool_failure(self.session, self.shot_id, self.name, message)
            self.session.log(
                "tool_error", tool=self.name, shot=self.shot_id, error=message
            )
            yield json.dumps({"ok": False, "error": message}, ensure_ascii=False)
        finally:
            self.session.persist()


def length_ratio_feedback(shot, preview):
    """Explain how data-bound segments produced a failed length ratio."""
    from ..checks.scene_geometry import check, number, point

    worker = preview.get("worker") or {}
    failed_ids = {
        observation["id"]
        for observation in worker.get("relation_observations") or []
        if observation.get("status") == "failed"
    }

    feedback = []
    for relation in shot.get("geometry") or []:
        if (
            relation.get("relation") != "length_ratio"
            or relation["id"] not in failed_ids
        ):
            continue
        for frame in worker.get("states") or []:
            issue = next(
                (row for row in check([relation], frame) if "actual_ratio" in row), None
            )
            if not issue:
                continue
            segments = []
            for segment_id in relation["segments"]:
                segment = (frame.get("geometry") or {}).get(segment_id) or {}
                points = segment.get("points")
                if (
                    not isinstance(points, list)
                    or len(points) != 2
                    or not all(point(p) for p in points)
                ):
                    break
                row = {
                    "id": segment_id,
                    "drawn_length_px": round(math.dist(*points), 3),
                }
                encoding = segment.get("encoding") or {}
                endpoints = encoding.get("range")
                fraction = encoding.get("fraction")
                if (
                    isinstance(endpoints, list)
                    and len(endpoints) == 2
                    and all(point(p) for p in endpoints)
                    and number(fraction)
                ):
                    row.update(
                        reference_length_px=round(math.dist(*endpoints), 3),
                        fraction=round(fraction, 6),
                        domain=encoding.get("domain"),
                    )
                    binding = (frame.get("model_bindings") or {}).get(segment_id) or {}
                    row.update(
                        {
                            key: binding[key]
                            for key in ("node", "source_line")
                            if key in binding
                        }
                    )
                segments.append(row)
            if len(segments) != 2 or not any("fraction" in row for row in segments):
                continue
            guidance = (
                "A.segment 的 value 将模型值映射到 domain，并按 fraction 截取参考线段。"
                "若参考端点已经是同一模型投影出的实际端点，直接绘制该段。"
                "若用 value 编码长度，两条线段都需从共同尺度推导完整参考长度。"
            )
            reference = [
                row.get("reference_length_px", row["drawn_length_px"])
                for row in segments
            ]
            sample = {
                "requirement_id": relation["id"],
                "seconds": frame["seconds"],
                "expected_ratio": relation["ratio"],
                "actual_ratio": round(issue["actual_ratio"], 6),
                "segments": segments,
                "guidance": guidance,
            }
            if reference[1] > 0:
                reference_ratio = reference[0] / reference[1]
                sample["reference_ratio"] = round(reference_ratio, 6)
                if math.isclose(reference_ratio, relation["ratio"], rel_tol=0.02):
                    sample["guidance"] = (
                        "未截取的参考长度比已经满足分镜要求，渲染后比例被再次截取改变。"
                        + guidance
                    )
            feedback.append(sample)
            break
        if len(feedback) >= 3:
            break
    return feedback


def arc_phase_feedback(shot, preview):
    """Compare the rendered arc orientation with the declared anchor in device space."""
    from ..checks.scene_geometry import (
        COINCIDENCE_TOLERANCE_PX,
        anchor_position,
        number,
        point,
    )

    worker = preview.get("worker") or {}
    failed_ids = {
        row["id"]
        for row in worker.get("relation_observations") or []
        if row.get("status") in ("failed", "unobserved")
    }
    feedback = []
    for relation in shot.get("geometry") or []:
        if relation.get("relation") != "coincident" or relation["id"] not in failed_ids:
            continue
        start_time, end_time = relation["when"]
        for frame in worker.get("states") or []:
            if not start_time <= frame["seconds"] < end_time:
                continue
            objects = frame.get("geometry") or {}
            arcs = [
                anchor
                for anchor in relation["anchors"]
                if anchor["at"] in ("start", "end")
                and objects.get(anchor["object"], {}).get("type") == "arc"
            ]
            if len(arcs) != 1:
                continue
            (arc_anchor,) = arcs
            target = next(
                anchor for anchor in relation["anchors"] if anchor != arc_anchor
            )
            base = {"requirement_id": relation["id"], "seconds": frame["seconds"]}
            target_position, target_issue = anchor_position(
                objects.get(target["object"], {}),
                target["at"],
                target["object"],
                base,
            )
            arc = objects[arc_anchor["object"]]
            center = arc.get("center")
            radius, start, sweep = (
                arc.get(key) for key in ("radius", "start", "sweep")
            )
            if (
                target_issue
                or not point(center)
                or not all(number(v) for v in (radius, start, sweep))
                or radius <= 0
                or not 0 < abs(sweep) <= math.tau
            ):
                continue
            angle = start + (sweep if arc_anchor["at"] == "end" else 0)
            arc_position = [
                center[0] + radius * math.cos(angle),
                center[1] + radius * math.sin(angle),
            ]
            gap = math.dist(arc_position, target_position)
            if gap <= COINCIDENCE_TOLERANCE_PX:
                continue
            dx, dy = (v - origin for v, origin in zip(target_position, center))
            target_radius = math.hypot(dx, dy)
            if target_radius <= COINCIDENCE_TOLERANCE_PX:
                continue
            target_angle = math.atan2(dy, dx)
            angle_delta = math.remainder(target_angle - angle, math.tau)
            guidance = (
                "从同一圆心计算物体起始和当前锚点的向量。用 atan2(dy, dx) 取得对应屏幕角，"
                "依据实际运动方向处理跨越 ±π 的角度，复用同一动画进度。"
            )
            if abs(target_radius - radius) <= COINCIDENCE_TOLERANCE_PX:
                guidance = (
                    "当前半径与实际距离一致，角度差造成脱离。整体平移或缩放会保留这个角度差。"
                    + guidance
                )
            feedback.append(
                {
                    **base,
                    "arc": arc_anchor,
                    "target": target,
                    "center_px": center,
                    "arc_anchor_px": [round(v, 2) for v in arc_position],
                    "target_anchor_px": [round(v, 2) for v in target_position],
                    "gap_px": round(gap, 2),
                    "radius_px": round(radius, 2),
                    "target_radius_px": round(target_radius, 2),
                    "start_angle_rad": round(math.remainder(start, math.tau), 5),
                    "sweep_rad": round(sweep, 5),
                    "arc_anchor_angle_rad": round(math.remainder(angle, math.tau), 5),
                    "target_angle_rad": round(target_angle, 5),
                    "angle_delta_rad": round(angle_delta, 5),
                    "guidance": guidance,
                }
            )
            break
        if len(feedback) >= 3:
            break
    return feedback


def curve_projection_feedback(shot, preview):
    """Locate the closest drawn segment to a measured off-curve point."""
    from ..checks.scene_geometry import check

    worker = preview.get("worker") or {}
    failed_ids = {
        row["id"]
        for row in worker.get("relation_observations") or []
        if row.get("status") == "failed"
    }
    feedback = []
    for relation in shot.get("geometry") or []:
        if (
            relation.get("relation") != "point_on_curve"
            or relation["id"] not in failed_ids
        ):
            continue
        for frame in worker.get("states") or []:
            issue = next(
                (
                    row
                    for row in check([relation], frame)
                    if row.get("problem_code") == "point_off_curve"
                ),
                None,
            )
            if issue is None:
                continue
            marker = issue["point_px"]
            curve = frame["geometry"][relation["curve"]]["points"]

            def project(start, end):
                dx, dy = end[0] - start[0], end[1] - start[1]
                length_squared = dx * dx + dy * dy
                fraction = 0.0
                if length_squared:
                    offset = (marker[0] - start[0]) * dx + (marker[1] - start[1]) * dy
                    fraction = min(1.0, max(0.0, offset / length_squared))
                position = [start[0] + fraction * dx, start[1] + fraction * dy]
                return math.dist(marker, position), position, [start, end]

            gap, nearest, segment = min(
                (project(a, b) for a, b in zip(curve, curve[1:])),
                key=lambda row: row[0],
            )
            binding = (frame.get("model_bindings") or {}).get(relation["point"], {})
            feedback.append(
                {
                    "requirement_id": relation["id"],
                    "seconds": frame["seconds"],
                    "point_id": relation["point"],
                    "curve_id": relation["curve"],
                    "point_px": [round(v, 2) for v in marker],
                    "nearest_curve_point_px": [round(v, 2) for v in nearest],
                    "nearest_drawn_segment_px": [
                        [round(v, 2) for v in point] for point in segment
                    ],
                    "gap_px": round(gap, 2),
                    "point_binding": {
                        key: binding[key]
                        for key in (
                            "model",
                            "node",
                            "coordinate_nodes",
                            "value",
                            "source_line",
                        )
                        if key in binding
                    },
                    "guidance": "核对同一个数学点在两条绘制路径中如何转换为像素。点、曲线、标线共用同一个 plane.P；"
                    "若手写像素转换，让绑定点也使用同一变换。统一变换后，再核对采样点是否包含当前模型坐标。",
                }
            )
            break
        if len(feedback) >= 3:
            break
    return feedback


def relation_window_feedback(shot, preview):
    """Show which existing requirements first become true after their opening sample."""
    observations = defaultdict(list)
    for row in (preview.get("worker") or {}).get("relation_observations") or []:
        observations[row["id"]].append(row)

    feedback = []
    for requirement in [
        *(shot.get("geometry") or []),
        *(shot.get("model_relations") or []),
    ]:
        start, end = requirement["when"]
        samples = sorted(
            (
                row
                for row in observations[requirement["id"]]
                if start <= row["seconds"] < end
            ),
            key=lambda row: row["seconds"],
        )
        if (
            not samples
            or abs(samples[0]["seconds"] - start) > 0.001
            or samples[0]["status"] == "passed"
        ):
            continue
        first_pass = next(
            (index for index, row in enumerate(samples) if row["status"] == "passed"),
            None,
        )
        if first_pass is None or any(
            row["status"] != "passed" for row in samples[first_pass:]
        ):
            continue
        feedback.append(
            {
                "requirement_id": requirement["id"],
                "window_seconds": [start, end],
                "opening_status": samples[0]["status"],
                "opening_evidence": samples[0].get("evidence"),
                "last_opening_failure_seconds": samples[first_pass - 1]["seconds"],
                "first_passing_sample_seconds": samples[first_pass]["seconds"],
            }
        )
    if not feedback:
        return None
    return {
        "late_openings": sorted(
            feedback,
            key=lambda row: (
                row["first_passing_sample_seconds"] - row["window_seconds"][0]
            ),
            reverse=True,
        )[:6],
        "guidance": "这些关系从验收窗起点就应成立。若在起点才开始淡入或移动，把完成时刻提前到起点。"
        "沿用分镜时段与已通过关系，用实际画面再次取证。",
    }


def geometry_repair_feedback(shot, preview):
    from .tools.board import collapsed_segment_conflicts

    diagnostics = {
        "length_ratio_feedback": length_ratio_feedback(shot, preview),
        "segment_fit_feedback": segment_fit_feedback(shot, preview),
        "arc_phase_feedback": arc_phase_feedback(shot, preview),
        "curve_projection_feedback": curve_projection_feedback(shot, preview),
        "planning_conflicts": collapsed_segment_conflicts(shot, preview),
        "relation_window_feedback": relation_window_feedback(shot, preview),
    }
    return {key: value for key, value in diagnostics.items() if value}


def segment_fit_feedback(shot, preview):
    """Give both members of a ratio a common scale when their tips leave the stage."""
    from ..checks.scene_geometry import number, point

    worker = preview.get("worker") or {}
    unobserved = {
        row["id"]
        for row in worker.get("relation_observations") or []
        if row.get("status") == "unobserved"
    }
    feedback = []
    for relation in shot.get("geometry") or []:
        if relation["relation"] != "length_ratio" or relation["id"] not in unobserved:
            continue
        start, end = relation["when"]
        for frame in worker.get("states") or []:
            if not start <= frame["seconds"] < end:
                continue
            limits, segments = [1.0], []
            for object_id in relation["segments"]:
                entity = (frame.get("geometry") or {}).get(object_id) or {}
                points = entity.get("points")
                if (
                    entity.get("type") not in ("arrow", "segment")
                    or not number(entity.get("alpha"))
                    or entity["alpha"] < 0.95
                    or entity.get("clipped")
                    or not isinstance(points, list)
                    or len(points) != 2
                    or not all(point(p) for p in points)
                ):
                    break
                a, b = points
                if (
                    not (16 <= a[0] <= 1263 and 144 <= a[1] <= 544)
                    or math.dist(a, b) < 1
                ):
                    break
                for origin, tip, low, high in zip(a, b, (16, 144), (1263, 544)):
                    if tip < low or tip > high:
                        edge = low if tip < low else high
                        limits.append((edge - origin) / (tip - origin))
                segments.append({"id": object_id, "start": a, "tip": b})
            scale = math.floor(min(limits) * 1000) / 1000
            if len(segments) == 2 and 0 < scale < 1:
                feedback.append(
                    {
                        "requirement_id": relation["id"],
                        "seconds": frame["seconds"],
                        "segments": segments,
                        "common_scale_at_origins": scale,
                        "guidance": "两段以各自实际起点为锚，使用同一缩放因子，保留方向和比例。"
                        "这是当前帧的容纳上限，复测完整时段。若短段太小，先扩大留给图形的空间。",
                    }
                )
                break
        if len(feedback) >= 3:
            break
    return feedback


def continuity_reference(session, sid):
    """Return the reviewed neighbouring boundary frame for a whole-film continuity repair."""
    from ..reviews.policy import review_passed

    ledger = session.state.get("film_review_ledger") or []
    if not ledger or not any(
        row.get("shot_id") == sid and row.get("rule") == "consistency"
        for row in ledger[-1].get("blockers") or []
    ):
        return None
    story = session.director.effective_story()
    shot_ids = [shot["id"] for shot in story["shots"]]
    index = shot_ids.index(sid)

    def boundary(shot_id, edge):
        try:
            preview = session.current_preview(shot_id)
        except VideoError:
            return None
        worker = preview.get("worker") or {}
        frames = [
            (state["seconds"], Path(picture))
            for state, picture in zip(
                worker.get("states") or [], worker.get("pictures") or []
            )
            if isinstance(state.get("seconds"), (int, float))
            and isinstance(picture, str)
            and Path(picture).is_file()
        ]
        if not frames:
            return None
        seconds, path = (min if edge == "start" else max)(
            frames, key=lambda frame: frame[0]
        )
        return {
            "shot_id": shot_id,
            "seconds": seconds,
            "edge": edge,
            "identity": preview["identity"],
            "path": path,
        }

    for offset, edge in ((-1, "end"), (1, "start")):
        neighbour_index = index + offset
        if not 0 <= neighbour_index < len(shot_ids):
            continue
        neighbour = shot_ids[neighbour_index]
        review = (session.state.get("shot_reviews") or {}).get(neighbour) or {}
        if not review_passed(review):
            continue
        approved = boundary(neighbour, edge)
        if approved and approved["identity"] == review.get("identity"):
            return {
                "reference": approved,
                "current": boundary(sid, "start" if offset < 0 else "end"),
            }
    return None


def shot_brief(session, sid):
    """Everything one worker needs, and nothing about other shots' work."""
    director = session.director
    story = director.effective_story()
    ids = [row["id"] for row in story["shots"]]
    index = ids.index(sid)

    def neighbour(i):
        return (
            {
                k: story["shots"][i].get(k)
                for k in ("id", "end_image", "start_image", "transition_to_next")
            }
            if 0 <= i < len(ids)
            else None
        )

    # Style-shot sources are fetched on demand (read_style_source): repeating every one in every
    # brief made requests long and repeated the same code fragments, which the gateway's WAF penalises.
    styles = {
        s: len(director.state["components"].get(s, {}).get("source") or "")
        for s in session.state["selected"]
    }
    preview = director.state["previews"].get(sid, {})
    baseline = (session.state.get("repair_baseline") or {}).get(sid) or {}
    from ..checks.model_relations import CONSUMER_API
    from ..core.relation_progress import preservation

    shot = director.shot(sid)
    source = director.state["components"].get(sid, {}).get("source")
    continuity = continuity_reference(session, sid)
    return {
        "shot": shot,
        "prototype": session.state.get("prototype_scope"),
        "calculation": (director.state.get("calculation_contracts") or {}).get(sid),
        "model_consumers": CONSUMER_API,
        "preserve_relations": preservation(
            session.state,
            sid,
            list(shot.get("geometry") or []) + list(shot.get("model_relations") or []),
        ),
        "position": f"{index + 1} of {len(ids)}",
        "previous_shot": neighbour(index - 1),
        "next_shot": neighbour(index + 1),
        "title": story.get("title"),
        "visual_bible": story.get("visual_bible"),
        "art_direction": story.get("art_direction"),
        "verified_facts": {
            f: {
                "claim": session.facts.get(f, {}).get("claim"),
                "limitations": session.facts.get(f, {}).get("limitations"),
            }
            for f in director.shot(sid).get("fact_ids") or []
            if f in session.facts
        },
        "approved_style_shots": (
            {
                "source_chars": {k: v for k, v in styles.items() if v and k != sid},
                "how": "read_style_source(shot_id) returns one approved style shot's source when you want to reuse its helpers, colours or shapes",
            }
            if any(v and k != sid for k, v in styles.items())
            else {
                "note": "No style shot has a source yet (they are drawn in parallel with this one"
                + (", and this shot is one of them" if sid in styles else "")
                + "). Draw from the storyboard and visual bible."
            }
        ),
        "current_source": source,
        **(
            {
                "continuity_reference": {
                    name: {key: value for key, value in frame.items() if key != "path"}
                    for name, frame in continuity.items()
                    if frame
                }
            }
            if continuity
            else {}
        ),
        **(
            {
                "previous_source_to_revise": {
                    "source": baseline["reference_source"],
                    "error": baseline["error"],
                    "next": "Use write_canvas after adjusting the saved source to the current plan.",
                }
            }
            if baseline.get("reference_source")
            and sid not in director.state["components"]
            else {}
        ),
        # Grouped and capped: a failing preview can carry thousands of per-sample rows (once 200K tokens).
        "last_preview": (
            {k: preview.get(k) for k in ("identity", "technical_pass")}
            | {
                "layout_issues": compact_issues(preview.get("layout_issues") or [], 8),
                "binding_feedback": preview.get("binding_feedback"),
            }
            | geometry_repair_feedback(shot, preview)
        )
        if preview
        else None,
        # Each review says which source version it judged and how many versions came after it (core.versions).
        "review_ledger": [
            {
                **row,
                **versions.review_note(
                    session.state, sid, full_identity(session, sid, row.get("identity"))
                ),
            }
            for row in session.state.get("review_ledger", {}).get(sid, [])[-2:]
        ],
        "current_version": versions.current(session.state, sid),
        "layout_progress": (session.state.get("layout_progress") or {}).get(sid),
        "relation_progress": (session.state.get("relation_progress") or {}).get(sid),
        "layout_plan": (session.state.get("layout_plans") or {}).get(sid),
        "best_version": _best(session, sid),
        "escalation_level": (session.state.get("ladder") or {})
        .get(sid, {})
        .get("level", 1),
        "caption_correction": (director.state.get("caption_corrections") or {}).get(
            sid
        ),
        "storyboard": session.storyboard_entry(sid),
        # Cross-shot style findings on the pilot shots, shared with every shot while it is drawn.
        "style_notes": session.state.get("style_notes") or [],
        "aesthetic": aesthetic(),
    }


def _reviews_left(session, sid):
    from ..reviews import shot_review

    done = (session.state.get("review_ledger", {}).get(sid) or [{"version": 0}])[-1][
        "version"
    ]
    return max(
        0,
        shot_review.MAX_FRESH_REVIEWS
        + session.state.get("review_budget_extensions", {}).get(sid, {}).get("extra", 0)
        - done,
    )


def counted_rounds(ledger):
    """Whole-film rounds toward MAX_FILM_REVIEWS: the early round (run while one shot was still drawn) does not count."""
    return sum(1 for r in ledger or [] if not r.get("early"))


def _budget_used(session, sid):
    return _reviews_left(session, sid) == 0


def should_stop_for_handoff(remaining, visual_state):
    """所有还没过审的镜头都已转人工、且管理员尚未处置 → 不该再派 worker。

    11-18：`handoff_shot()` 只在工具层写会话并抛错给 agent，协调器仍把同一批
    remaining 镜头派回去，工具再拒绝，于是 10:53–12:16 空转了 1518 次模型调用。
    已 pass / 已被管理员接受的旧 handoff 不算未解决，不能让它们提前停机。
    """
    remaining = list(remaining or [])
    if not remaining:
        return False
    state = visual_state or {}
    reviews = state.get("shot_reviews") or {}
    from ..reviews.policy import review_passed

    open_handoffs = {
        sid
        for sid in (state.get("handoff") or {})
        if not review_passed(reviews.get(sid), allow_admin=True)
    }
    return bool(open_handoffs) and set(remaining) <= open_handoffs


def full_identity(session, sid, short):
    """The ledger keeps 16 characters of an identity; find the full one among the shot's versions."""
    for row in (session.state.get("versions") or {}).get(sid, []):
        if short and row["identity"].startswith(short):
            return row["identity"]
    return short or ""


def _best(session, sid):
    row = versions.best(session.state, sid)
    if not row:
        return None
    return {
        k: row.get(k)
        for k in (
            "n",
            "identity",
            "technical_pass",
            "kinds",
            "reviewed",
            "review_pass",
            "review_blockers",
        )
    } | {
        "note": "the best version so far (passed review > fewer review blockers > passed checks > fewer issue kinds); compare with it before large changes"
    }


def worker_tools(base, session, sid):
    from agent_core.tool.registry import ToolRegistry

    tools = ToolRegistry()
    for name in SHOT_TOOLS:
        if session.state.get("combined_film_review") and name == "review_preview":
            continue
        if base.get(name) is not None:
            tools.register(ShotTool(base.get(name), session, sid))

    def inspect(shot_id=None):
        # Workers often name their own shot; accept that instead of failing on the schema.
        if shot_id not in (None, sid):
            raise VideoError(
                f"you work only on {sid}; {shot_id} is handled by another worker"
            )
        return shot_brief(session, sid)

    tools.register(
        EditorialTool(
            "inspect_shot",
            f"Read everything for shot {sid}: its contract, neighbours, verified facts, "
            "which approved style shots exist, your current source, last preview and review history.",
            {"shot_id": {"type": "string", "description": f"optional; always {sid}"}},
            [],
            inspect,
            session,
        )
    )

    from .tools.board import request_replan

    def return_plan(requirement_ids, reason, shot_id=None):
        if shot_id not in (None, sid):
            raise VideoError(f"you work only on {sid}; cannot return {shot_id}")
        return request_replan(session, sid, requirement_ids, reason)

    tools.register(
        EditorialTool(
            "return_to_planning",
            f"Return a measured conflict for shot {sid}. Use requirement_ids from binding_feedback or planning_conflicts with repair_owner=planning.",
            {
                "shot_id": {"type": "string"},
                "requirement_ids": {"type": "array", "items": {"type": "string"}},
                "reason": {"type": "string"},
            },
            ["requirement_ids", "reason"],
            return_plan,
            session,
        )
    )

    def style_source(shot_id):
        if shot_id not in session.state["selected"]:
            raise VideoError(
                f"{shot_id} is not an approved style shot; style shots are {sorted(session.state['selected'])}"
            )
        source = session.director.state["components"].get(shot_id, {}).get("source")
        if not source:
            # Pilot-parallel: the style shots are drawn at the same time as this one (bench vla 11-06: three pilot workers
            # read each other's empty sources 944 times, 0 renders in 35 min). Nothing to wait for.
            ready = [
                s
                for s in session.state["selected"]
                if (session.director.state["components"].get(s) or {}).get("source")
            ]
            if shot_id == sid:
                raise VideoError(
                    f"{sid} is your own shot and a pilot: there is no approved source to copy. Do not wait for one; "
                    "write_canvas now from the storyboard in inspect_shot and the visual bible."
                )
            raise VideoError(
                f"{shot_id} is being drawn right now by another worker and has no source yet"
                + (
                    f"; style shots with a source: {ready}"
                    if ready
                    else "; no style shot has a source yet"
                )
                + ". Do not wait for it: write_canvas now from the storyboard in inspect_shot and the visual bible."
            )
        return {"shot_id": shot_id, "source": source}

    tools.register(
        EditorialTool(
            "read_style_source",
            "Read the source of one approved style shot (to reuse its helpers, colours and shapes). "
            "Read only the one you need.",
            {"shot_id": {"type": "string"}},
            ["shot_id"],
            style_source,
            session,
        )
    )
    _, reference = canvas_reference()

    def read_reference(section):
        if section not in reference:
            raise VideoError(f"unknown Canvas reference; choose {', '.join(reference)}")
        return {"section": section, "reference": reference[section]}

    tools.register(
        EditorialTool(
            "read_canvas_reference",
            "Read exact Canvas API signatures. components covers layouts, geometry, and figures. "
            "science covers physical motion, anchors, and shared calculation bindings.",
            {"section": {"type": "string", "enum": list(reference)}},
            ["section"],
            read_reference,
            session,
        )
    )
    return tools


def canvas_reference():
    """Keep common renderer rules in the prompt and load detailed signatures as needed."""
    text = (DOCS / "component_api.md").read_text()
    prefixes = {"## 组件库与版式原型": "components", "## 科学动作": "science"}
    core = []
    reference = {}
    for section in re.split(r"(?m)(?=^## )", text):
        key = next(
            (name for heading, name in prefixes.items() if section.startswith(heading)),
            None,
        )
        if key:
            reference[key] = section
        else:
            core.append(section)
    return "".join(core), reference


def worker_system(sid, combined=False):
    core, _ = canvas_reference()
    if combined:
        return (
            f"你只负责镜头 {sid}。先 inspect_shot，按已定分镜和科学证据写 Canvas。"
            "底图用 A.backdrop，标题用 A.heading，公式用 A.math，说明文字用 A.text。"
            "先用 A.REGION.stage、side 或 full 规划主体。标题区在主体上方，普通图形留在 y=132–544，底部留给双语字幕。"
            "按已定分镜使用上下或左右布局。上下结构可用 hero-wide 的 stage 和 strip，把短注放到主图下方、双语字幕上方。"
            "左右结构按图注的实际宽度分配侧栏。按动画全程的最大外接矩形预留空间，把描边、箭头和标注算进去。直方图和柱状图用全程同一尺度，"
            "让最高一帧的柱顶和标签之间也有空隙。角度从明确的基准线量起，刻度只画讲解用到的。"
            "给文字留可读空白。卡片内文字、图表标注和相接零件可以共用画面。"
            "相接零件画成一组。需要分开的图、文字或卡片，分别声明 A.graphic 的 separate；卡片内部的小字声明 parent。"
            "用 A.placeBox 为不动的说明避开运动范围，整拍复用同一个位置。间距不足时拉开空间或分拍。"
            "程序逐帧检查大面积文字重叠、穿过文字的笔画和被图形盖住的文字。"
            "如果文字太挤，先减少同屏字数或分拍出现。把线条移到字外，给标题和双语字幕留空间。"
            "保留分镜关键动作和共同模型，使用 A.calculation().ref(node) 实际驱动可测组件。"
            "write_canvas 或 patch_canvas 后立刻 render_preview；程序通过后立即结束。"
            "\n" + core
        )
    return (
        (DOCS / "film_commission.md").read_text()
        + "\n"
        + core
        + "\n组件签名和返回值见 read_canvas_reference：版式、几何、人物与图表用 components；"
        "科学动作、实际接触和共同计算绑定用 science。使用尚不确定的接口前先读取对应章节。"
        + f"\n\n# 你的分工\n你只负责镜头 {sid}。其余镜头由其他 agent 同时制作，整片审查由协调程序负责，你看不到也不能改别的镜头。"
        "先 inspect_shot；按其中已审定的分镜（storyboard）实现本镜；沿用已通过代表镜头的风格（需要时用 read_style_source 读一个代表镜头的源码，复用其中的辅助函数、配色与造型）。"
        "长度、距离担当推理时，先用共同计算与统一尺度生成实际端点，再复用端点放标线、箭头和标签。首次预演就核对大小方向与单位，别只对照侧栏算式。"
        "画有方向的量用带稳定 ID 的 A.arrow。按同一尺度缩放可比向量以留出空间，保留有序端点、箭头方向和支撑点之间的几何关系。"
        "当观众需要看见周期、速度或前后状态的差别，读数应和同一模型驱动的可见运动同步，给变化留出可比较的观察时段。"
        f"写入后 render_preview → review_preview → 按 blocker 修订，直到 {sid} 的 review_preview 通过。"
        "画面拥挤或readability要求restructure时，先在write_canvas.layout_plan简述每拍主角、信息组、标签归属、旧阶段退出；"
        "再按独立文字区域/图表面板重排源码。计划不算成功，必须看预演验证。"
        "binding_feedback或planning_conflicts出现repair_owner=planning的实测冲突且需改已定声明时，调用return_to_planning(requirement_ids,reason)并停止本镜；不要补隐藏点或反复重画来迁就错误声明。"
        "通过后立即停止，用一句话说明完成；不要调用 review_film 或 submit_film。"
        # v5 determinant: one reply wrote 10k characters of reasoning prose before its tool call, past the call deadline.
        "每次回复先直接调用工具，说明最多两三句；不要在回复里逐条分析问题或复述源码（这些文字之后不会再发给你）。"
    )


def diagnose_twice():
    """Escalation diagnoses ask two model families (eyes model + image reviewer); EXPLAINER_DUAL_DIAGNOSIS=0 asks one."""
    return os.getenv("EXPLAINER_DUAL_DIAGNOSIS", "1") != "0"


# A reply longer than this is cut and the loop asks for a shorter one (agent_core loop). With 120000 one s2 reply ran
# past the 540 s call deadline four times in a row (v5 determinant 11-05, ~36 min lost): the same request was retried
# and grew just as long each time: it was reasoning prose (10k characters per 3000 tokens) before the tool call.
# 16000 tokens is ~4 min at the measured 64 tokens/s and still far above any real shot source.
WORKER_MAX_TOKENS = 16000

MEMORY_LIMIT, MEMORY_KEEP, MEMORY_LIVE_TOKENS = (
    24,
    10,
    40000,
)  # chosen by replay, see .runtime/memory/replay3.py


def shot_memory(session, sid, path, messages):
    """A shot conversation: append-only between compactions (prefix cache); a compaction carries the current source."""

    def snapshot():
        component = (session.director.state.get("components") or {}).get(sid) or {}
        source = component.get("source")
        if not source:
            return ""
        return (
            f"压缩时本镜的当前源码（identity {str(component.get('identity'))[:12]}，{len(source.splitlines())} 行；"
            f"之后若再改过，以 inspect_shot 为准）：\n```js\n{source}\n```"
        )

    def compacted(event):
        session.log("memory_compacted", shot_id=sid, **event)
        record_decision(
            session.folder,
            "core.memory",
            shot_id=sid,
            decision="compact",
            conversation=path.name,
            **event,
        )

    def calculation_reference(result):
        return save_calculation_evidence(
            session.folder,
            sid,
            result.get("source_digest"),
            result["samples"],
            result.get("internal_checks") or [],
        )

    return conversation.load(
        path,
        messages,
        limit=MEMORY_LIMIT,
        keep=MEMORY_KEEP,
        max_live_tokens=MEMORY_LIVE_TOKENS,
        snapshot=snapshot,
        on_compact=compacted,
        projection=lambda rows: view_shot_history(
            rows, calculation_reference=calculation_reference
        ),
    )


async def run_film(
    folder,
    editorial_folder,
    *,
    raw=None,
    review_raw=None,
    raw_factory=None,
    capture_fn=None,
    calibrate_fn=None,
    export_fn=None,
    concurrency=None,
    representatives_only=False,
    **limits,
):
    from services.pricing import calc_llm_credits

    review_raw = review_raw or raw or get_vision_llm()
    session = VisualSession(
        folder, editorial_folder, reviewer_model=review_raw.model_name
    )
    # A caller explicitly starts a new run after restoring the execution host.
    # Within this run, every worker shares the same fail-fast environment flag.
    session.state.pop("environment_failure", None)
    is_prototype = bool(session.state.get("prototype_scope"))
    combined = bool(session.state.get("combined_film_review")) and not is_prototype
    selected_scope = (
        set(session.state.get("selected") or {}) if representatives_only else None
    )
    if representatives_only and not selected_scope:
        raise VideoError(
            "select representative shots before parallel canvas production"
        )
    if is_prototype:
        if not representatives_only:
            raise VideoError("prototype scope requires a trial-only worker pool")
        if any(
            not session.drawing_allowed(sid)
            for sid in session.state["prototype_scope"]["shot_ids"]
        ):
            raise VideoError("prototype inputs or eligibility changed")
    elif representatives_only:
        if not session.storyboard_ready():
            raise VideoError("the storyboard must pass review_storyboard first")
        session.state.update(phase="canvas", status="crafting_style_shots")
        session.persist()
    else:
        session.begin_film()
    if (
        session.state["status"] == "film_ready_for_human_review"
        and not session.open_feedback()
    ):
        return {
            "status": session.state["status"],
            "review_package": str(session.folder / "candidate" / "review-package.json"),
        }
    concurrency = concurrency or concurrency_setting()
    # 11-18：并行路径才是生产默认路径，之前只在串行 visual.run 里接线会漏掉它。
    # 用同一套默认上限 + 续跑抬升，并把本次实际生效的上限落盘，供 churn_reason 判定。
    effective_limits = production_limits(session.state, limits)
    budget = experiment_budget(credits_fn=calc_llm_credits, **effective_limits)
    for key, value in session.state["budget"].items():
        if key in ("steps", "tool_calls", "tokens", "credits"):
            setattr(budget, key, value)
    session.state["budget_limits"] = {
        key: getattr(budget, key)
        for key in (
            "max_steps",
            "max_tool_calls",
            "max_tokens",
            "max_credits",
            "deadline",
        )
    }
    ctx = new_context(scope="explainer_visual_parallel", budget=budget)
    session.state.pop("provider_failure", None)
    session.failed_response = None
    reviewer = VisualLLM(
        review_raw, session, ctx, stage="film_review" if combined else "visual_review"
    )
    from ..render.canvas import capture as real_capture

    renders = render_setting()
    second = None
    if not combined and raw is None and raw_factory is None and diagnose_twice():
        # The second judge at key gates (aesthetic gate), on its own model where one is configured: two votes from
        # the same model share the same blind spot, which is the whole reason for a second vote.
        from ..robust.models import second_llm as _second

        second_raw = _second()
        second = SideLLM(second_raw, session, ctx) if second_raw is not None else None
    session.state["second_judge_model"] = getattr(second, "model_name", None)
    render_fn = throttled(capture_fn or real_capture, renders)
    base = registry(
        session,
        reviewer,
        capture_fn=render_fn,
        calibrate_fn=calibrate_fn,
        export_fn=export_fn,
        second_llm=second,
        sound_llm=visual.composer_llm()
        if raw is None and raw_factory is None
        else None,
    )
    from ..robust.models import shot_llm, shot_sees_frames

    make_raw = raw_factory or ((lambda: raw) if raw is not None else shot_llm)
    sees = (
        shot_sees_frames(getattr(raw, "model_name", None))
        if raw_factory is None
        else False
    )
    session.state["shot_sees_frames"] = bool(sees)
    from ..robust.models import eyes_llm

    eyes = (
        None
        if combined or sees or raw_factory is not None or raw is not None
        else eyes_llm()
    )
    session.state["shot_eyes_model"] = getattr(eyes, "model_name", None)
    session.state["agent_model"] = getattr(make_raw(), "model_name", None)
    session.state["parallel"] = {
        "concurrency": concurrency,
        "renders": renders,
        "started_at": time.time(),
        "scope": "representative_canvas" if representatives_only else "film",
    }
    session.persist()
    gate = asyncio.Semaphore(concurrency)
    report = {"workers": []}
    progress_changed = asyncio.Event()

    def row(sid):
        return next(r for r in session.film_status()["shots"] if r["shot_id"] == sid)

    from ..core.progress import emit_progress, report_parallel_shots_progress

    scope_shot_ids = (
        sorted(selected_scope)
        if selected_scope
        else [r["shot_id"] for r in session.film_status()["shots"]]
    )
    progress_stage = "agent_style" if representatives_only else "agent_film"
    progress_span = (0.52, 0.98) if representatives_only else (0.02, 0.78)
    active_shot_actions: dict[str, str] = {}

    def _emit_shot_progress(active_sid="", active_act=""):
        if active_sid and active_act:
            active_shot_actions[active_sid] = active_act
        report_parallel_shots_progress(
            session,
            scope_shot_ids,
            stage=progress_stage,
            start=progress_span[0],
            end=progress_span[1],
            active_shot=active_sid,
            active_action=active_act,
            active_map=active_shot_actions,
        )

    async def work(sid, instruction):
        async with gate:
            started = time.time()
            entry_identity = (session.director.state["components"].get(sid) or {}).get(
                "identity"
            )
            entry_preview = (session.director.state["previews"].get(sid) or {}).get(
                "identity"
            )
            style_repair = sid in flagged and (representatives_only or combined)

            def finished_shot():
                if (
                    style_repair
                    and (session.director.state["components"].get(sid) or {}).get(
                        "identity"
                    )
                    == entry_identity
                ):
                    if combined:
                        return (
                            row(sid)["passed"]
                            and session.current_preview(sid)["identity"]
                            != entry_preview
                        )
                    return False
                return row(sid)["passed"]

            if checkpoint_shot(session, sid, budget):
                return {"shot_id": sid, "passed": False, "final": {"reason": "handoff"}}
            if (
                _budget_used(session, sid)
                and not combined
                and os.getenv("EXPLAINER_ACCEPT_WITH_ISSUES", "1") != "0"
            ):
                # The author cannot review any more (and remembers being refused): finish the shot here, with the passing
                # or the least-bad reviewed version (stages/tools/review.py), instead of starting a conversation that only stops.
                try:
                    out = [
                        json.loads(x)
                        async for x in base.get("review_preview").async_stream_run(
                            shot_id=sid
                        )
                    ]
                    session.log(
                        "worker_finished_by_coordinator",
                        shot_id=sid,
                        result={
                            k: (out[-1] if out else {}).get(k)
                            for k in (
                                "ok",
                                "pass",
                                "restored_version",
                                "accepted_version",
                                "error",
                            )
                        },
                    )
                except Exception as error:  # noqa: BLE001 - recorded; the normal worker below still runs
                    session.log(
                        "worker_finish_error",
                        shot_id=sid,
                        error=f"{type(error).__name__}: {error}"[:300],
                    )
                if finished_shot():
                    result = {
                        "shot_id": sid,
                        "passed": True,
                        "final": {"reason": "finished_by_coordinator", "detail": ""},
                        "seconds": round(time.time() - started, 1),
                    }
                    report["workers"].append(result)
                    session.log("worker_done", **result)
                    return result
            path = session.folder / f"film-shot-{sid}-history.json"
            memory = shot_memory(
                session,
                sid,
                path,
                complete_turns(json.loads(path.read_text() or "[]"))
                if path.exists()
                else [],
            )
            memory.append({"role": "user", "content": instruction})
            card_indices = (session.storyboard_entry(sid) or {}).get("reference_cards")
            if sees:
                show_frames(memory, sid, session)
            if sees and not card_indices and not path.exists():
                if session.course_drawing_reference:
                    memory.append(session.course_drawing_reference)
                else:
                    ref = DOCS / "reference"
                    memory.append(
                        frame_message(
                            REFERENCE_NOTE,
                            [ref / "good-frames.jpg", ref / "bad-frames.jpg"],
                        )
                    )
            if sees and (continuity := continuity_reference(session, sid)):
                reference, current = continuity["reference"], continuity["current"]
                message = f"[跨镜返修参照] 首张是相邻镜头 {reference['shot_id']} 的实际通过帧，{reference['seconds']:g} 秒。"
                paths = [reference["path"]]
                if current:
                    message += f"第二张是本镜靠近衔接处的实际采样帧，{current['seconds']:g} 秒。"
                    paths.append(current["path"])
                message += "在本镜中选相同姿势核对共同物体的尺寸、轮廓、支撑和位置，并保留分镜要求的运动。"
                memory.append(
                    {**frame_message(message, paths), "reference_kind": "continuity"}
                )
            llm = VisualLLM(make_raw(), session, ctx, stage="shot", shot_id=sid)
            from agent_core.runtime.budget import CancelledByCaller

            def before_author_call():
                if checkpoint_shot(session, sid, budget):
                    raise CancelledByCaller(f"{sid}: stopped for human review")

            llm.before_stream = before_author_call
            llm.history = path
            llm.sanitize_options = {
                "keep_prose": 0,
                "keep_results": 0,
            }  # stable view: core.memory compacts instead
            # Until the shot passes, every reply must be a tool call (v5 determinant 11-05: replies of 10k+ tokens of
            # reasoning prose before the tool call ran past the 540 s deadline again and again; measured with
            # tool_choice=required the same request answered with a patch in 9–17 s, 3 of 3). After the pass the
            # worker may reply in words, which ends its loop.
            if os.getenv("EXPLAINER_FORCE_TOOLS", "1") != "0":
                llm.tool_choice = lambda sid=sid: (
                    None
                    if finished_shot()
                    or _budget_used(session, sid)
                    or (session.state.get("stuck_shots") or {}).get(sid)
                    or (session.state.get("technical_failures") or {})
                    .get(sid, {})
                    .get("count", 0)
                    >= MAX_TECHNICAL_FAILURES
                    else "required"
                )
            tools = worker_tools(base, session, sid)

            async def system(_):
                return worker_system(sid, combined=combined)

            async def assess_last_version():
                # The version cap stops authoring, but the last saved source
                # still needs its first preview and independent review.
                try:
                    preview = session.current_preview(sid)
                except VideoError:
                    ctx.next_tool_indices(1)
                    ctx.checkpoint()
                    await base.get("render_preview").fn(shot_id=sid)
                    preview = session.current_preview(sid)
                review = (session.state.get("shot_reviews") or {}).get(sid) or {}
                if (
                    not combined
                    and preview.get("technical_pass")
                    and _reviews_left(session, sid) > 0
                    and review.get("identity") != preview.get("identity")
                ):
                    ctx.next_tool_indices(1)
                    ctx.checkpoint()
                    await base.get("review_preview").fn(shot_id=sid)

            async def save(name=None, *_):
                # Tool results are already paired in memory by the common loop.
                # Check before spending another author/eyes call.
                if (
                    name
                    in (
                        "write_canvas",
                        "patch_canvas",
                        "write_calculation",
                        "render_preview",
                    )
                    and runnable_shots([sid], session.state)
                    and churn_reason(session.state, sid) == "version_cap"
                ):
                    try:
                        await assess_last_version()
                    except VideoError as error:
                        session.log(
                            "final_version_assessment_error",
                            shot_id=sid,
                            error=str(error)[:300],
                        )
                stopped = checkpoint_shot(session, sid, budget)
                # These layout measurements require an independent judgement.
                # Send the current preview directly, before the author can redraw it.
                if not combined and not stopped and name == "render_preview":
                    try:
                        preview = session.current_preview(sid)
                    except VideoError:
                        preview = {}
                    review = (session.state.get("shot_reviews") or {}).get(sid) or {}
                    if (
                        preview.get("check_status") == "review_required"
                        and review.get("identity") != preview.get("identity")
                        and _reviews_left(session, sid) > 0
                        and not session.open_feedback(sid)
                    ):
                        ctx.next_tool_indices(1)
                        ctx.checkpoint()
                        async for output in tools.get(
                            "review_preview"
                        ).async_stream_run():
                            memory.append(
                                {
                                    "role": "user",
                                    "content": "协调器已对本镜当前预演送审。"
                                    "以以下独立审查记录为准。\n" + output,
                                }
                            )
                        stopped = checkpoint_shot(session, sid, budget)
                if sees and name == "render_preview":
                    show_frames(memory, sid, session)
                elif not stopped and eyes is not None and name == "render_preview":
                    await describe_frames(
                        memory,
                        sid,
                        session,
                        eyes,
                        second=review_raw if diagnose_twice() else None,
                    )
                _save(path, memory.all_messages())
                _save(conversation.state_path(path), memory.state())
                session.state["budget"] = budget.snapshot()
                session.persist()
                _emit_shot_progress(sid, name or "")
                progress_changed.set()
                if combined and name == "render_preview" and finished_shot():
                    raise CancelledByCaller(
                        f"{sid}: current preview passed program checks"
                    )
                if stopped and name is not None:
                    raise CancelledByCaller(f"{sid}: stopped for human review")

            final = None
            for attempt in range(WORKER_NUDGES + 1):
                async for event in tool_calling_loop(
                    llm=llm,
                    tools=tools,
                    ctx=ctx,
                    memory=memory,
                    system_prompt=system,
                    llm_config={
                        "max_tokens": WORKER_MAX_TOKENS,
                        "temperature": 0.45,
                        "reasoning_effort": "none",
                    },
                    on_tool_result=save,
                    context_window=CONTEXT_WINDOW,
                ):
                    if event.__class__.__name__ == "AgentToolCallEvent":
                        print(f"shot {sid}:", event.tool_name, flush=True)
                        _emit_shot_progress(sid, event.tool_name)
                    if isinstance(event, AgentFinalEvent):
                        final = {
                            "reason": event.finish_reason.value,
                            "detail": event.detail,
                        }
                await save()
                state = row(sid)
                overflow = bool(
                    final
                    and final["reason"] == "budget"
                    and "窗口" in str(final.get("detail") or "")
                )
                if overflow and not state["passed"] and attempt < WORKER_NUDGES:
                    # The conversation outgrew the context window: our tool output, not the shot's fault.
                    # Archive it and continue in a fresh conversation from the saved files.
                    from ..robust.fsutil import move

                    stamp = int(time.time())
                    if path.exists():
                        move(
                            path,
                            session.folder
                            / f"film-shot-{sid}-history.overflow-{stamp}.json",
                            empty=b"[]",
                        )
                    if conversation.state_path(path).exists():
                        move(
                            conversation.state_path(path),
                            session.folder
                            / f"film-shot-{sid}-history.overflow-{stamp}-memory.json",
                            empty=b"{}",
                        )
                    session.log(
                        "worker_context_reset", shot_id=sid, detail=final.get("detail")
                    )
                    memory = shot_memory(session, sid, path, [])
                    memory.append(
                        {
                            "role": "user",
                            "content": instruction
                            + " [Coordinator] 之前的对话超出了上下文窗口，已存档；"
                            "你的当前源码和最近预演都保存在 inspect_shot 里，从那里继续，不要凭记忆重写。",
                        }
                    )
                    final = None
                    continue
                if (
                    finished_shot()
                    or session.failed_response is not None
                    or final
                    and final["reason"] in ("stuck", "budget", "cancelled")
                ):
                    break
                if session.state.get(
                    "status"
                ) == "needs_human_visual_judgement" and _budget_used(session, sid):
                    break  # review budget used up and nothing to restore: nudging only repeats the refusal
                if (session.state.get("stuck_shots") or {}).get(sid):
                    break  # render budget used up (bench determinant v6 11-06: "the budget is current" contradicted render_preview)
                if combined:
                    memory.append(
                        {
                            "role": "user",
                            "content": "继续本镜：检查当前版本的 render_preview 程序结果并修复；通过后结束。",
                        }
                    )
                    continue
                left = _reviews_left(session, sid)
                # State the current budget: an author that was refused earlier believes the refusal still holds (smoke 11-05).
                memory.append(
                    {
                        "role": "user",
                        "content": f"[Coordinator] {sid} has not passed yet "
                        f"(previewed={state['previewed']}, blockers={state['blockers'][:3]}, fresh reviews left now: {left}). "
                        + (
                            "Earlier refusals no longer apply: the budget is current. Call review_preview now if the preview passes the checks."
                            if left > 0
                            else "Continue until review_preview passes."
                        ),
                    }
                )
            result = {
                "shot_id": sid,
                "passed": finished_shot(),
                "final": final,
                "seconds": round(time.time() - started, 1),
            }
            report["workers"].append(result)
            session.log("worker_done", **result)
            active_shot_actions.pop(sid, None)
            _emit_shot_progress()
            if result["passed"]:
                preencode(sid)
            return result

    def instruction_for(sid, film_blockers=(), style=()):
        notes = [f"{f['seconds']}s: {f['note']}" for f in session.open_feedback(sid)]
        parts = [
            f"做镜头 {sid}。先 inspect_shot。本镜当前还剩 {_reviews_left(session, sid)} 次新的审片（review_preview）机会。"
        ]
        if combined:
            parts = [f"制作 {sid}。先 inspect_shot；按已定分镜完成程序预演。"]
            shot = session.director.shot(sid)
            if shot.get("board_key_frames"):
                parts.append(
                    " 默认沿用分镜关键帧，源码可省略 KEY_FRAMES。仅当实际画面时序需要调整时再显式覆盖。"
                )
            if shot.get("board_formulas"):
                parts.append(
                    " 用 A.formula(ctx, index, x, y, size, color, align) 按从 0 开始的索引绘制 shot.board_formulas。"
                    "在对应关键帧完整显示公式，并给它和图形各自留出净空。"
                )
        repair = (session.state.get("repair_cycles") or {}).get(sid) or {}
        if repair.get("reason"):
            parts.append(f"本轮返修依据：{repair['reason']}")
        if is_prototype:
            parts.append(
                "本轮是隔离试画，原分镜未获整片批准。inspect_shot中的prototype.open_findings是必须在实际帧上回答的问题，"
                "可自行重排布局、选择共同尺度，但保留已审教学合同/科学条件。需要计算时先write_calculation再写绘图；"
                "通过单镜也只表示本候选可复核，不能提交整片。"
            )
            if session.state["prototype_scope"].get("repair_from"):
                parts.append(
                    "本轮从原作者的画面续修。先核对最新预演中的实测问题与分镜要求。"
                    "若只是已有图元的ID未对上，先核对语义、量纲和时段，吻合时调整现有图元的绑定。"
                    "若object_not_visible只出现在验收窗口开头或结尾，先查图元外层的globalAlpha和淡入淡出，"
                    "再对照失败秒数修正时序。只要数值正确，替换节点或重复绑定也不会改变透明度。"
                    "用patch_canvas做局部修订，保留已经成立的关系、版式和教学内容。"
                )
        if notes:
            parts.append("人工审核员对本镜的意见（必须改正）：" + " / ".join(notes))
        if film_blockers:
            parts.append(
                "整片审查指出本镜的问题（按点名内容局部修改并重新预演）："
                + " / ".join(film_blockers)
            )
            if (session.state.get("reopened") or {}).get(sid):
                from .tools.preview import REOPEN_RENDERS

                parts.append(
                    f"本镜之前已经通过审查，这次只做最小改动：问题在字幕措辞（观众结论缺条件、说法过度）时只用 correct_captions 改字幕，不要重画画面；"
                    f"确实要改画面时只改被指出的那一处。本次返工最多渲染 {REOPEN_RENDERS} 次，用完会自动换回之前通过的版本。"
                )
        if style:
            parts.append(
                "跨镜风格审查指出本镜（先行镜头）的问题，其余镜头会以本镜为准（必须修改，然后重新预演和审片）："
                + " / ".join(style)
            )
        return "".join(parts)

    pilots = list(session.state.get("selected") or {})
    gate_lock = asyncio.Lock()

    async def style_gate():
        """Pilot-parallel runs: once every pilot shot has passed, review cross-shot style on the
        pilots while the other shots are still being drawn. One gate round; afterwards the
        whole-film review keeps checking consistency."""
        if (
            combined
            or not session.state.get("pilot_parallel")
            or session.state.get("style_gate") != "pending"
            or not pilots
        ):
            return []
        async with gate_lock:
            if session.state.get("style_gate") != "pending" or not all(
                row(p)["passed"] for p in pilots
            ):
                return []
            print("coordinator: style gate on pilots", pilots, flush=True)
            try:
                verdict = await base.get("review_style").fn()
            except VideoError as error:
                session.state["style_gate"] = "skipped"
                session.log("style_gate_error", error=str(error))
                session.persist()
                return []
            if verdict.get("pass"):
                session.state.update(style_gate="passed", style_notes=[])
                session.persist()
                return []
            notes = [b["evidence"][:300] for b in verdict.get("blockers", [])]
            session.state.update(style_gate="revised", style_notes=notes)
            session.persist()
            by_shot = {}
            for b in verdict.get("blockers", []):
                if b.get("shot_id") in pilots:
                    by_shot.setdefault(b["shot_id"], []).append(b["evidence"][:400])
            return [
                (sid, instruction_for(sid, style=items))
                for sid, items in by_shot.items()
            ]

    async def dispatch(jobs):
        # A pool of shot agents; pilots first. The style gate can add pilot revisions to the queue.
        queue = asyncio.Queue()
        for sid in sorted(jobs, key=lambda x: (x not in pilots,)):
            queue.put_nowait((sid, jobs[sid]))

        async def runner():
            while not queue.empty():
                sid, text = queue.get_nowait()
                result = None
                active.add(sid)
                try:
                    result = await work(sid, text)
                except Exception as error:
                    session.log(
                        "worker_error",
                        shot_id=sid,
                        error=f"{type(error).__name__}: {error}",
                    )
                    report["workers"].append(
                        {"shot_id": sid, "passed": False, "error": str(error)}
                    )
                if session.failed_response is not None:
                    return
                if ((session.state.get("focused_fix") or {}).get(sid) or {}).get(
                    "active"
                ):
                    await settle_focused(sid)
                    if result:
                        result["passed"] = next(
                            r
                            for r in session.film_status()["shots"]
                            if r["shot_id"] == sid
                        )["passed"]
                if (session.state.get("reopened") or {}).get(sid):
                    await settle_reopened(sid)
                    if result:
                        result["passed"] = next(
                            r
                            for r in session.film_status()["shots"]
                            if r["shot_id"] == sid
                        )["passed"]
                if (
                    not combined
                    and result
                    and not result["passed"]
                    and sid in session.film_status()["remaining"]
                    and restart_simplified(sid)
                ):
                    # Requeue at once (v4 audit T1: harness s3 waited 21 min for the rest of the round before its restart).
                    queue.put_nowait((sid, instruction_for(sid, flagged.get(sid, ()))))
                    record_decision(
                        session.folder,
                        "stages.parallel",
                        shot_id=sid,
                        decision="restart_now",
                        reason=(result.get("final") or {}).get("reason"),
                    )
                active.discard(sid)
                progress_changed.set()
                if not representatives_only:
                    # Canvas owns one explicit cross-shot review after the
                    # pool settles. Do not also run the full-film pilot gate
                    # here and enqueue the same style repair twice.
                    for item in await style_gate():
                        queue.put_nowait(item)

        async def early_review():
            """11-07 (admin: shorten the film phase): v7 waited for the slowest shot before the whole-film review, then
            reopened shots for one more round (determinant 21 -> 25 min, harness 34 -> 47 min). When one shot is still
            being drawn and every other shot has passed, review the whole film once with the straggler's current preview;
            shots it flags are reworked while the straggler finishes. This round does not count toward MAX_FILM_REVIEWS; the
            final review re-checks its findings (film_review carries the previous round's blockers)."""
            if (
                combined
                or representatives_only
                or os.getenv("EXPLAINER_EARLY_FILM_REVIEW", "1") == "0"
                or session.state.get("early_film_review")
            ):
                return
            while any(not r.done() for r in runners):
                try:
                    await asyncio.wait_for(progress_changed.wait(), timeout=EARLY_POLL)
                except asyncio.TimeoutError:
                    pass
                progress_changed.clear()
                remaining = session.film_status()["remaining"]
                if (
                    len(remaining) != 1
                    or not queue.empty()
                    or set(active) - set(remaining)
                ):
                    continue
                try:
                    for row in session.director.effective_story()["shots"]:
                        session.current_preview(row["id"])
                except VideoError:
                    continue  # the straggler is between a write and its render
                reviewing.set()
                session.state["early_film_review"] = {
                    "at": time.time(),
                    "straggler": remaining[0],
                }
                print(
                    "coordinator: early whole-film review while",
                    remaining[0],
                    "is still being drawn",
                    flush=True,
                )
                try:
                    verdict = await film_review(early=True)
                except Exception as error:  # noqa: BLE001 - the normal review runs at the end anyway
                    session.log(
                        "early_film_review_error",
                        error=f"{type(error).__name__}: {error}"[:300],
                    )
                    session.persist()
                    return
                ledger = session.state.get("film_review_ledger") or []
                if ledger:
                    ledger[-1]["early"] = True
                found = {}
                for b in verdict.get("blockers") or []:
                    if (
                        b.get("shot_id")
                        and b["shot_id"] not in remaining
                        and not _budget_used(session, b["shot_id"])
                        and b["shot_id"]
                        not in (session.state.get("reopen_spent") or [])
                    ):
                        found.setdefault(b["shot_id"], []).append(b["evidence"][:400])
                record_decision(
                    session.folder,
                    "stages.parallel",
                    decision="early_film_review",
                    straggler=remaining[0],
                    passed=bool(verdict.get("pass")),
                    reopened=sorted(found),
                )
                session.persist()
                reopen(found)
                for sid, items in found.items():
                    queue.put_nowait((sid, instruction_for(sid, items)))
                    runners.append(asyncio.ensure_future(runner()))
                return

        active = set()
        reviewing = asyncio.Event()
        runners = [
            asyncio.ensure_future(runner())
            for _ in range(max(1, min(concurrency, len(jobs))))
        ]
        watcher = asyncio.ensure_future(early_review())
        try:
            while True:
                while any(not r.done() for r in runners):
                    await asyncio.wait([r for r in runners if not r.done()])
                if reviewing.is_set() and not watcher.done():
                    await (
                        watcher
                    )  # a started early review finishes and may queue more work
                    continue
                break
            for r in runners:
                r.result()
        finally:
            watcher.cancel()
            try:
                await watcher
            except BaseException:  # noqa: BLE001 - cancelled or finished
                pass

    def finish(status, **extra):
        if session.state.get("environment_failure"):
            status = "environment_interrupted"
            extra["environment_failure"] = session.state["environment_failure"]
        session.state["status"] = status
        session.state["parallel"].update(
            finished_at=time.time(), workers=report["workers"], **extra
        )
        session.state["budget"] = budget.snapshot()
        session.persist()
        return {"status": status, "budget": budget.snapshot(), **extra}

    encodes = {}

    def preencode(sid):
        """Encode a passed shot's video now, in the background (v4 audit T7: export encoded every shot one after another
        at the end, 4–6 min). Export reuses it when the identity still matches (stages/export.py encoded-source.json)."""
        if (
            representatives_only
            or capture_fn is not None
            or os.getenv("EXPLAINER_PREENCODE", "1") == "0"
        ):
            return  # fixtures and tests: no real encoding
        component = (session.director.state.get("components") or {}).get(sid) or {}
        shot = next(
            (x for x in session.director.effective_story()["shots"] if x["id"] == sid),
            None,
        )
        if (
            not shot
            or not component.get("source")
            or encodes.get(sid, (None,))[0] == component.get("source")
        ):
            return
        from ..render.canvas import identity as render_identity

        # The key is computed from the source, as export does: components[sid]['identity'] can be stale after a version
        # was restored (smoke v5 11-05: s3 stored 1d86… while its source was 3a84…, so the pre-encode never matched).
        def job(
            shot=shot,
            source=component["source"],
            key=render_identity(shot, component["source"]),
        ):
            from ....common import file_digest

            try:
                p = render_fn(
                    session.folder, shot, source, video=True
                )  # the folder and shot dict export uses
                movie = Path(p["directory"]) / "picture.mp4"
                if p["identity"] == key and movie.exists():
                    _save(
                        movie.with_name("encoded-source.json"),
                        {
                            "identity": key,
                            "sha256": file_digest(movie),
                            "frames": round(shot["duration"] * 24),
                        },
                    )
                return True
            except Exception as error:  # noqa: BLE001 - export encodes it again if this failed
                session.log(
                    "preencode_error",
                    shot_id=sid,
                    error=f"{type(error).__name__}: {error}"[:300],
                )
                return False

        encodes[sid] = (
            component.get("source"),
            asyncio.ensure_future(asyncio.to_thread(job)),
        )

    async def encodes_done():
        if encodes:
            await asyncio.gather(
                *(t for _, t in encodes.values()), return_exceptions=True
            )

    def reopen(sids):
        """Passed shots sent back by a whole-film review: remember them (short rework budget, restore on failure)."""
        status = {r["shot_id"]: r["passed"] for r in session.film_status()["shots"]}
        for sid in sids:
            if status.get(sid) and sid not in (session.state.get("reopen_spent") or []):
                session.state.setdefault("reopened", {})[sid] = {
                    "renders": 0,
                    "at": time.time(),
                }
        session.persist()

    async def settle_reopened(sid):
        """Restore only an eligible version; stop if all previous passes were rejected."""
        row = (session.state.get("reopened") or {}).pop(sid, None)
        if row is None:
            return
        session.persist()
        if not next(r for r in session.film_status()["shots"] if r["shot_id"] == sid)[
            "passed"
        ]:
            try:
                kept = await base.get("restore_passed_shot").fn(shot_id=sid)
            except Exception as error:  # noqa: BLE001 - recorded; the normal flow handles a shot that is still open
                kept = None
                session.log(
                    "restore_error",
                    shot_id=sid,
                    error=f"{type(error).__name__}: {error}"[:300],
                )
            if kept:
                # Restored to the version the review already saw: sending it back again would repeat the same verdict.
                session.state.setdefault("reopen_spent", []).append(sid)
                session.persist()
            else:
                # The old shot-level pass cannot overrule a film rejection.
                # No eligible restore means a concrete human disposition, not
                # another worker restart until it hits the 15-version limit.
                findings = [
                    b
                    for b in (session.state.get("film_review_ledger") or [{}])[-1].get(
                        "blockers", []
                    )
                    if b.get("shot_id") == sid
                ]
                previous = session.state.get("shot_reviews", {}).get(sid) or {}
                session.state["shot_reviews"][sid] = {
                    **previous,
                    "pass": False,
                    "rework_unresolved": True,
                }
                from .tools.convergence import mark_churn_handoff

                mark_churn_handoff(session, sid, "reopened_review_unresolved")
                handoff = session.state["handoff"][sid]
                if findings:
                    handoff["blockers"] = [
                        {
                            "rule": b.get("rule"),
                            "evidence": str(b.get("evidence") or "")[:400],
                        }
                        for b in findings
                    ]
                    handoff["suggestion"] = [b["evidence"] for b in handoff["blockers"]]
                session.state.setdefault("reopen_spent", []).append(sid)
                session.persist()
            record_decision(
                session.folder,
                "stages.parallel",
                shot_id=sid,
                decision="reopen_restored" if kept else "reopen_unresolved",
            )
            print(
                "coordinator:",
                sid,
                "rework did not pass; restored the passed version"
                if kept
                else "rework did not pass; nothing to restore",
                flush=True,
            )

    def content_errors(sid):
        review = session.state["shot_reviews"].get(sid) or {}
        if not review.get("accepted_with_issues"):
            return []
        from .review_package import content_blocker

        return [
            b for b in review.get("unresolved_blockers") or [] if content_blocker(b)
        ]

    def focused_fix(sid):
        """11-08 (admin): a shot kept with content errors (maths batch: hs-derivative s6 labels a valley 极大值) gets one
        fresh, short conversation that fixes only those errors: FOCUSED_RENDERS renders and one extra review. If it does
        not pass, the version with the fewest blockers is kept again (settle_focused). Once per shot."""
        errors = content_errors(sid)
        if (
            not errors
            or (session.state.get("focused_fix") or {}).get(sid)
            or os.getenv("EXPLAINER_FOCUSED_FIX", "1") == "0"
        ):
            return None
        from .tools.preview import FOCUSED_RENDERS

        history = session.folder / f"film-shot-{sid}-history.json"
        if history.exists():
            from ..robust.fsutil import move

            move(
                history,
                session.folder
                / f"film-shot-{sid}-history.before-fix-{int(time.time())}.json",
                empty=b"[]",
            )
        session.state.setdefault("focused_fix", {})[sid] = {
            "active": True,
            "renders": 0,
            "at": time.time(),
            "kept": (session.state["shot_reviews"].get(sid) or {}).get("identity"),
        }
        ext = session.state.setdefault("review_budget_extensions", {}).setdefault(
            sid, {"extra": 0, "grants": []}
        )
        ext["extra"] += 1
        ext["grants"].append(
            {
                "extra": 1,
                "reviewer": "focused_fix",
                "reason": "kept with content errors",
                "at": time.time(),
            }
        )
        session.persist()
        record_decision(
            session.folder,
            "stages.parallel",
            shot_id=sid,
            decision="focused_fix",
            errors=len(errors),
        )
        listed = " / ".join(
            f"[{b.get('rule')}] {str(b.get('evidence'))[:300]}" for b in errors
        )
        return (
            f"做镜头 {sid} 的定点修正。本镜已经用完审查次数并带问题保留，但审查员确认下面这些是内容错误，进成片会误导观众：{listed}。"
            f"只改这些错误：先 inspect_shot 读当前源码，找到对应的那几行（常见：标签或颜色放反、数值前后不一致、字幕说法与画面不符），"
            f"用 patch_canvas 或 correct_captions 做最小修改，不要重新设计画面。最多渲染 {FOCUSED_RENDERS} 次，有 1 次审片（review_preview）机会；"
            "改完先 render_preview 确认画面，再审片。修不好会自动保留原来问题最少的版本。"
        )

    async def settle_focused(sid):
        row = session.state["focused_fix"][sid]
        row["active"] = False
        passed = next(r for r in session.film_status()["shots"] if r["shot_id"] == sid)[
            "passed"
        ]
        fixed = passed and not (session.state["shot_reviews"].get(sid) or {}).get(
            "accepted_with_issues"
        )
        if not fixed:
            try:
                await base.get("keep_least_bad_shot").fn(shot_id=sid)
            except Exception as error:  # noqa: BLE001 - recorded; a shot left open is handled by the normal flow
                session.log(
                    "focused_fix_error",
                    shot_id=sid,
                    error=f"{type(error).__name__}: {error}"[:300],
                )
        row["fixed"] = fixed
        session.persist()
        record_decision(
            session.folder,
            "stages.parallel",
            shot_id=sid,
            decision="focused_fix_passed" if fixed else "focused_fix_kept_least_bad",
        )
        print(
            "coordinator: focused fix of",
            sid,
            "passed"
            if fixed
            else "did not pass; kept the version with the fewest blockers",
            flush=True,
        )

    def restart_simplified(sid):
        """Autonomy: a shot that used up its budgets is started over once, from a simpler design. False if already done."""
        if (
            is_prototype
            or not runnable_shots([sid], session.state)
            or session.state.setdefault("simplified_restarts", {}).get(sid)
        ):
            return False
        history = session.folder / f"film-shot-{sid}-history.json"
        if history.exists():
            from ..robust.fsutil import move

            move(
                history,
                session.folder
                / f"film-shot-{sid}-history.restarted-{int(time.time())}.json",
                empty=b"[]",
            )
        session.state["simplified_restarts"][sid] = time.time()
        session.state.get("technical_failures", {}).pop(sid, None)
        session.state.get("stuck_shots", {}).pop(sid, None)
        flagged.setdefault(sid, []).append(
            "本镜之前的设计反复无法通过检查，现从头简化重做：减少同时出现的元素和标签，加大间距，所有标签用 A.label，"
            "淡出完成后再淡入；仍须完整满足分镜与 must_see。"
        )
        session.persist()
        return True

    film_review = base.get("review_film").fn if not representatives_only else None
    submit_film = base.get("submit_film").fn if not representatives_only else None
    flagged = {}
    canvas_style_rounds = 0
    canvas_style_blockers = []

    def pending_plan_returns():
        return {
            sid: row
            for sid, row in session.state.get("drawing_plan_returns", {}).items()
            if row.get("status") == "pending"
            and row.get("identity")
            == (session.director.state["components"].get(sid) or {}).get("identity")
            and row.get("identity")
            == (session.director.state["previews"].get(sid) or {}).get("identity")
            and row.get("board_key") == session.storyboard_key()
        }

    if combined:
        from . import combined_review

        async def make_cut(jobs):
            if jobs:
                await dispatch(
                    {sid: instruction_for(sid, notes) for sid, notes in jobs.items()}
                )
            return session.film_status()["remaining"]

        if representatives_only:
            missing = await make_cut(
                {
                    sid: []
                    for sid in session.film_status()["remaining"]
                    if sid in selected_scope
                }
            )
            waiting = [sid for sid in missing if sid in selected_scope]
            if waiting:
                return finish("needs_agent_work", stuck_shots=waiting)
            session.state.pop("phase", None)
            return finish("canvas_ready", selected=sorted(selected_scope))

        ledger = session.state.get("film_review_ledger") or []
        if not ledger and not combined_review.baseline_path(session).exists():
            remaining = session.film_status()["remaining"]
            pilots_first = dict.fromkeys(
                [sid for sid in pilots if sid in remaining] + remaining, []
            )
            missing = await make_cut(pilots_first)
            if missing:
                return finish(
                    "provider_unavailable"
                    if session.failed_response is not None
                    else "needs_agent_work",
                    stuck_shots=missing,
                )
            baseline = combined_review.save_baseline(session)
        else:
            baseline = combined_review.save_baseline(session)
        try:
            reviews = session.state.get("film_reviews") or {}
            first = reviews.get(baseline["key"])
            if first is None:
                emit_progress("agent_film", 0.82, "整片连贯性与美学联合复审中")
                first = await film_review()
            selected = baseline["key"]
            if not first["pass"]:
                if (
                    len(session.state["film_review_ledger"])
                    < combined_review.MAX_ROUNDS
                ):
                    for issue in first["blockers"]:
                        flagged.setdefault(issue["shot_id"], []).append(
                            issue["evidence"]
                        )
                    # Continue an interrupted repair without drawing a third complete candidate.
                    if not session.state.get("combined_repair_complete"):
                        missing = await make_cut(flagged)
                        if session.failed_response is not None:
                            return finish("provider_unavailable")
                        combined_review.restore(session, baseline, missing)
                        for sid in missing:
                            session.state.get("handoff", {}).pop(sid, None)
                        session.state["combined_repair_complete"] = True
                        session.persist()
                    if session.film_key() != selected:
                        emit_progress(
                            "agent_film", 0.86, "整片联合复审（复核修改后成片）"
                        )
                        await film_review()
                second_key = next(
                    (
                        row["key"]
                        for row in session.state["film_review_ledger"]
                        if row["key"] != selected
                    ),
                    None,
                )
                if second_key and combined_review.rank(
                    session.state["film_reviews"][second_key]
                ) < combined_review.rank(first):
                    selected = second_key
            if selected == baseline["key"]:
                combined_review.restore(session, baseline)
            if session.film_key() != selected:
                raise VideoError(
                    "the selected cut no longer matches its reviewed sources"
                )
            combined_review.record_selection(session, selected)
        except VideoError as error:
            return finish("needs_agent_work", error=str(error))
        await encodes_done()
        try:
            result = await submit_film()
        except VideoError as error:
            return finish("needs_agent_work", error=str(error))
        return finish(
            result["status"],
            video=result.get("video"),
            review_package=result.get("review_package"),
            film_review_rounds=len(session.state["film_review_ledger"]),
        )

    while True:
        if session.state.get("environment_failure"):
            return finish("environment_interrupted")
        returns = pending_plan_returns()
        if returns:
            return finish(
                "needs_planning_revision",
                planning_returns=returns,
                folder=str(session.folder),
                production_approved=False,
                full_film_generated=False,
            )
        remaining = session.film_status()["remaining"]
        if representatives_only:
            remaining = [sid for sid in remaining if sid in selected_scope]
        # 批 A：同主题连败 / 预算到点 / 技术反复失败 / 15 版止损，先确定性转人工，
        # 再由下面的既有闸门收尾。ladder 原本只把提示升级到 level 2，循环照跑，
        # 于是 s1 同一条「色带穿过权重分区」被改了 4 轮、s5「穿透桶壁」3 轮。
        for sid in list(remaining):
            checkpoint_shot(session, sid, budget)
        # 11-18：所有剩余镜头都已交给管理员时立即确定性收尾，不再派 worker、
        # 不再整片复审。此前只有单镜工具会拒绝，协调器会一直把同一批镜头派回去。
        if should_stop_for_handoff(remaining, session.state):
            return finish(
                "needs_human_visual_judgement",
                handed_over=sorted(remaining),
            )
        if not representatives_only:
            reopen(flagged)
        jobs = {
            sid: instruction_for(sid, style=flagged.get(sid, ()))
            if representatives_only
            else instruction_for(sid, flagged.get(sid, ()))
            for sid in runnable_shots(remaining + list(flagged), session.state)
        }
        if (
            session.state.get("pilot_parallel")
            and session.state.get("style_gate") == "pending"
        ):
            # Validate an executable visual baseline before duplicating its
            # assumptions across every shot. Failed pilots stay available to
            # the human; non-pilots are not used to hide that failure.
            jobs = {sid: text for sid, text in jobs.items() if sid in pilots}

        # A shot counts as changed if its source or its subtitles (correct_captions) changed.
        def snapshot(sid):
            return (
                session.director.state["components"].get(sid, {}).get("identity"),
                json.dumps(
                    (session.director.state.get("caption_corrections") or {}).get(sid),
                    sort_keys=True,
                    default=str,
                ),
            )

        before = {sid: snapshot(sid) for sid in jobs}
        if jobs:
            print(
                "coordinator: dispatching",
                list(jobs),
                f"(up to {concurrency} at a time)",
                flush=True,
            )
            await dispatch(jobs)
        if session.state.get("environment_failure"):
            return finish("environment_interrupted")
        returns = pending_plan_returns()
        if returns:
            return finish(
                "needs_planning_revision",
                planning_returns=returns,
                folder=str(session.folder),
                production_approved=False,
                full_film_generated=False,
            )
        if session.failed_response is not None:
            return finish("provider_unavailable")
        stuck = session.film_status()["remaining"]
        if representatives_only:
            stuck = [sid for sid in stuck if sid in selected_scope]
            if is_prototype:
                return finish(
                    "prototype_needs_work" if stuck else "prototype_reviewed",
                    scope="prototype",
                    selected=list(selected_scope),
                    stuck_shots=stuck,
                    production_approved=False,
                    full_film_generated=False,
                )
            if canvas_style_blockers and not any(
                before[sid] != snapshot(sid) for sid in flagged if sid in before
            ):
                return finish(
                    "needs_human_visual_judgement",
                    scope="representative_canvas",
                    style_blockers=canvas_style_blockers,
                    full_film_generated=False,
                )
            if stuck:
                held = [sid for sid in stuck if sid in session.state.get("handoff", {})]
                return finish(
                    "needs_human_visual_judgement" if held else "needs_agent_work",
                    stuck_shots=stuck,
                    handed_over=held,
                    scope="representative_canvas",
                )
            canvas_style_rounds += 1
            try:
                style_result = await base.get("review_style").fn()
            except VideoError as error:
                return finish(
                    "needs_agent_work", error=str(error), scope="representative_canvas"
                )
            if style_result.get("pass"):
                session.state.pop("phase", None)
                session.state["pilot_parallel"] = False
                session.submit()
                return finish(
                    "canvas_ready",
                    scope="representative_canvas",
                    accepted_style_key=session.state.get("accepted_style_key"),
                    selected=list(selected_scope),
                    full_film_generated=False,
                )
            if canvas_style_rounds >= MAX_FILM_REVIEWS:
                return finish(
                    "needs_human_visual_judgement",
                    scope="representative_canvas",
                    style_blockers=style_result.get("blockers"),
                    full_film_generated=False,
                )
            flagged = {}
            canvas_style_blockers = style_result.get("blockers") or []
            for issue in canvas_style_blockers:
                sid = issue.get("shot_id")
                if sid in selected_scope:
                    flagged.setdefault(sid, []).append(str(issue.get("evidence") or ""))
            if not flagged:
                return finish(
                    "needs_human_visual_judgement",
                    scope="representative_canvas",
                    style_blockers=style_result.get("blockers"),
                )
            continue
        if (
            session.state.get("pilot_parallel")
            and session.state.get("style_gate") == "pending"
        ):
            pending_pilots = [sid for sid in pilots if sid in stuck]
            if pending_pilots and not runnable_shots(pending_pilots, session.state):
                return finish(
                    "needs_human_visual_judgement", handed_over=pending_pilots
                )
            if not pending_pilots:
                repairs = await style_gate()
                if repairs:
                    await dispatch(dict(repairs))
            if session.state.get("style_gate") == "pending":
                continue
            # Next dispatch can now use actually reviewed pilot sources.
            if any(sid not in pilots for sid in stuck):
                continue
        if should_stop_for_handoff(stuck, session.state):
            return finish("needs_human_visual_judgement", handed_over=sorted(stuck))
        restartable = [sid for sid in stuck if restart_simplified(sid)]
        if restartable and session.failed_response is None:
            print(
                "coordinator: restarting stuck shots from a simpler design",
                restartable,
                flush=True,
            )
            continue
        if (
            stuck
            and session.failed_response is None
            and os.getenv("EXPLAINER_ACCEPT_WITH_ISSUES", "1") != "0"
        ):
            # Budgets and the simplified restart are used up: keep the least-bad version for the admin instead of
            # stopping the whole film (bench determinant v6 11-06: one shot stopped a film whose other 8 shots had passed).
            for sid in runnable_shots(stuck, session.state):
                try:
                    kept = await base.get("handoff_shot").fn(shot_id=sid)
                except Exception as error:  # noqa: BLE001 - recorded; the film stops below if the shot is still open
                    kept = None
                    session.log(
                        "handoff_error",
                        shot_id=sid,
                        error=f"{type(error).__name__}: {error}"[:300],
                    )
                print(
                    "coordinator: handed",
                    sid,
                    "to the admin" if kept else "could not be handed over",
                    kept or "",
                    flush=True,
                )
            stuck = session.film_status()["remaining"]
            # Nothing to hand over: no version of the shot ever rendered (bench kakeya v6 11-06: s7 crashed on the same
            # NaN in every version, in both conversations). One more fresh conversation that starts from the crash.
            crashed = [
                sid
                for sid in stuck
                if not any(
                    r.get("previewed")
                    for r in (session.state.get("versions") or {}).get(sid) or []
                )
                and not session.state.setdefault("crash_restarts", {}).get(sid)
            ]
            for sid in crashed:
                history = session.folder / f"film-shot-{sid}-history.json"
                if history.exists():
                    from ..robust.fsutil import move

                    move(
                        history,
                        session.folder
                        / f"film-shot-{sid}-history.crashed-{int(time.time())}.json",
                        empty=b"[]",
                    )
                session.state["crash_restarts"][sid] = time.time()
                session.state.get("technical_failures", {}).pop(sid, None)
                session.state.get("stuck_shots", {}).pop(sid, None)
                error = (session.state.get("last_render_error") or {}).get(
                    sid
                ) or "unknown"
                flagged.setdefault(sid, []).append(
                    "本镜之前的每一版都在渲染时崩溃，没有一版画出来。最后的报错："
                    + error
                    + "。先读懂这条报错，写一个最简单、能渲染出来的版本，再逐步加内容。"
                )
                record_decision(
                    session.folder,
                    "stages.parallel",
                    shot_id=sid,
                    decision="crash_restart",
                    error=error[:300],
                )
            if crashed:
                session.persist()
                print(
                    "coordinator: restarting shots that never rendered",
                    crashed,
                    flush=True,
                )
                continue
        if stuck:
            return finish("needs_agent_work", stuck_shots=stuck)
        fixes = {
            sid: text
            for sid in session.film_status()["remaining"]
            + [r["shot_id"] for r in session.film_status()["shots"]]
            for text in [focused_fix(sid)]
            if text
        }
        if fixes and session.failed_response is None:
            print(
                "coordinator: focused fix of shots kept with content errors",
                list(fixes),
                flush=True,
            )
            await dispatch(fixes)
            if session.failed_response is not None:
                return finish("provider_unavailable")
        if flagged and all(snapshot(s) == before.get(s) for s in flagged):
            # Workers changed nothing: count the round so the limit still applies.
            session.state.setdefault("film_review_ledger", []).append(
                {
                    "round": len(session.state.get("film_review_ledger", [])) + 1,
                    "key": None,
                    "pass": False,
                    # No new source is not a new clean verdict. Retain the
                    # latest findings so review_package does not drop them
                    # merely because this budget/accounting row is last.
                    "blockers": (session.state.get("film_review_ledger") or [{}])[
                        -1
                    ].get("blockers")
                    or [],
                    "note": "flagged shots unchanged by workers",
                    "at": time.time(),
                }
            )
        print("coordinator: whole-film review", flush=True)
        emit_progress("agent_film", 0.82, "整片连贯性与美学联合复审中")
        try:
            verdict = await film_review()
        except VideoError as error:
            return finish("needs_agent_work", error=str(error))
        rounds = counted_rounds(session.state.get("film_review_ledger", []))
        if verdict.get("pass") or rounds >= MAX_FILM_REVIEWS:
            await (
                encodes_done()
            )  # export must not encode a shot that is being encoded in the background
            result = await submit_film()
            return finish(
                session.state["status"],
                video=result.get("video"),
                review_package=result.get("review_package"),
                film_review_rounds=rounds,
            )
        flagged = {}
        for blocker in verdict.get("blockers", []):
            sid = blocker.get("shot_id")
            if sid:
                flagged.setdefault(sid, []).append(blocker["evidence"][:400])
        # A flagged shot with no review left cannot change (smoke v6 11-06: s2 was flagged in 3 rounds and each round only
        # re-kept the same version, ~13 min). Its findings go to the admin; the film is submitted if nothing else is open.
        spent = [
            sid
            for sid in flagged
            if _budget_used(session, sid)
            or sid in (session.state.get("reopen_spent") or [])
        ]
        if spent:
            record_decision(
                session.folder,
                "stages.parallel",
                decision="film_findings_to_admin",
                shots=spent,
                reason="flagged by the whole-film review but the shot has no review left",
            )
            for sid in spent:
                flagged.pop(sid)
            if not flagged:
                session.state["film_review_waived"] = session.film_key()
                session.persist()
                await encodes_done()
                result = await submit_film()
                return finish(
                    session.state["status"],
                    video=result.get("video"),
                    review_package=result.get("review_package"),
                    film_review_rounds=rounds,
                    film_findings_to_admin=spent,
                )
        if not flagged:
            await encodes_done()
            result = await submit_film() if rounds >= MAX_FILM_REVIEWS else None
            if result:
                return finish(session.state["status"], video=result.get("video"))
            return finish(
                "needs_agent_work",
                error="whole-film review failed without naming a shot",
            )


async def finalize_if_ready(folder, editorial_folder, result, **kwargs):
    """确定性收尾：全部镜头过审后，直接整片审查 + 提交，不等模型自己想起来。

    11-16（每日课程《大模型限流》）：8/8 镜全过，`film_review_ledger` 是空的，模型写完总结就结束回合，
    `produce()` 把整部视频判失败。收尾是记账动作，不是创作决定，所以放在编排层而不是提示词里。
    只在"确实可以收尾"时介入：还有镜头没过、或还有未决管理员意见，一律原样返回。
    """
    if result.get("status") == "film_ready_for_human_review":
        return result
    session = VisualSession(folder, editorial_folder, reviewer_model=None)
    if session.film_status()["remaining"] or session.open_feedback():
        return result
    review_raw = kwargs.get("review_raw") or get_vision_llm()
    session.state["reviewer_model"] = review_raw.model_name
    ctx = new_context(scope="explainer_visual_finalize")
    reviewer = VisualLLM(review_raw, session, ctx)
    from ..render.canvas import capture as real_capture

    base = registry(
        session,
        reviewer,
        capture_fn=real_capture,
        calibrate_fn=kwargs.get("calibrate_fn"),
        export_fn=kwargs.get("export_fn"),
    )
    try:
        verdict = await base.get("review_film").fn()
    except VideoError as error:
        return {**result, "status": "needs_agent_work", "error": str(error)}
    rounds = counted_rounds(session.state.get("film_review_ledger") or [])
    if verdict.get("pass") or rounds >= MAX_FILM_REVIEWS:
        out = await base.get("submit_film").fn()
        return {
            **result,
            "status": session.state["status"],
            "video": out.get("video"),
            "review_package": out.get("review_package"),
            "film_review_rounds": rounds,
            "finished_by": "deterministic_finalizer",
        }
    # 整片审查没过：把阻塞**回指到具体镜头**（管理员意见通道），否则下一轮只知道"整片没过"，
    # 不知道改哪一镜——那正是《气象灾害防御》s5/s7 需要的东西（viewer 口径越界）。
    blockers = verdict.get("blockers") or []
    routed = []
    for blocker in blockers:
        sid = blocker.get("shot_id")
        if not sid:
            continue
        seconds = blocker.get("seconds")
        if not isinstance(seconds, (int, float)):
            seconds = 0.0
        session.add_feedback(
            [
                {
                    "shot_id": sid,
                    "seconds": seconds,
                    "note": str(blocker.get("evidence") or "")[:400],
                }
            ],
            reviewer="film_review",
        )
        routed.append(sid)
    if routed:
        session.persist()
    return {
        **result,
        "status": "needs_agent_work",
        "film_blockers": blockers,
        "routed_to_shots": sorted(set(routed)),
    }


class RunLock:
    """跨进程互斥：同一部片同一时刻只能有一个进程在推进。

    11-16：我手动跑的一轮和后端队列的自动续跑同时写 visual-session.json，
    一边把另一边的 .tmp 覆盖掉，persist 直接 FileNotFoundError。
    锁用 O_EXCL 创建，拿到才算数；进程结束（或被杀）由调用方清理。
    11-17：后端被 SIGTERM 后留下一个死进程 pid 的锁，管理员手动渲染被挡住。
    现在能识别 stale 锁并自动清理；锁里带 token，退出时只删自己那一把，
    不会误删被别的进程接管后的锁。读不出内容的锁一律保守挡住，不静默删。
    """

    def __init__(self, folder):
        self.path = Path(folder) / ".run.lock"
        self.token = ""

    def _stale(self) -> bool:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        pid = data.get("pid") if isinstance(data, dict) else None
        if not isinstance(pid, int) or pid <= 0:
            return False
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except OSError:  # 活着但不属于当前用户等：宁可挡住
            return False
        return False

    def __enter__(self):
        import uuid

        for attempt in (0, 1):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                if attempt == 0 and self._stale():
                    try:
                        self.path.unlink()
                    except OSError:
                        pass
                    continue
                raise VideoError(
                    f"这部片已经有进程在跑（{self.path}）。先停掉那一轮，或确认后删掉这个锁文件再跑。"
                )
            self.token = uuid.uuid4().hex
            os.write(
                fd,
                json.dumps(
                    {"pid": os.getpid(), "at": time.time(), "token": self.token}
                ).encode(),
            )
            os.close(fd)
            return self
        raise VideoError(f"无法取得运行锁（{self.path}）")

    def __exit__(self, *exc):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("token") == self.token:
                self.path.unlink()
        except (OSError, ValueError):
            pass
        return False


def check_budget_headroom(session, limits):
    """上限必须大于已消耗，否则每个 worker 一启动就 BudgetExceeded（今晚我自己踩的坑）。

    11-16：给续跑传 max_steps=400，而该片已累计 728 步，于是所有镜头当场失败，
    看起来像"卡住"，其实是上限比历史消耗还低。
    """
    used = session.state.get("budget") or {}
    for key, cap in (("steps", "max_steps"), ("tokens", "max_tokens")):
        limit = limits.get(cap)
        if limit and (used.get(key) or 0) >= limit:
            raise VideoError(
                f"{cap}={limit} 小于或等于这部片已消耗的 {key}={used.get(key)}。"
                f"续跑请把上限设在已消耗之上（比如 {int((used.get(key) or 0) * 1.5)}），"
                "否则每个 worker 第一步就会超预算。"
            )


async def canvas(folder, editorial_folder, **kwargs):
    """The native shot worker pool, scoped strictly to reviewed pilot IDs, without full-film export."""
    with RunLock(folder):
        session = VisualSession(folder, editorial_folder)
        if session.state.get("prototype_scope"):
            return await run_film(
                folder, editorial_folder, representatives_only=True, **kwargs
            )
        if not session.storyboard_ready():
            from .prototype import run

            return await run(
                folder, editorial_folder, focus_open_findings=True, **kwargs
            )
        if (
            session.state.get("status") == "canvas_ready"
            and session.state.get("accepted_style_key") == session.style_key()
        ):
            return {
                "status": "canvas_ready",
                "selected": list(session.state["selected"]),
                "full_film_generated": False,
            }
        return await run_film(
            folder, editorial_folder, representatives_only=True, **kwargs
        )


async def film(folder, editorial_folder, **kwargs):
    """Full-film phase: parallel workers by default; EXPLAINER_PARALLEL_SHOTS=1 uses the serial agent."""
    session = VisualSession(folder, editorial_folder, reviewer_model=None)
    check_budget_headroom(session, kwargs)
    remaining = session.film_status()["remaining"]
    if not session.state.get("combined_film_review") and should_stop_for_handoff(
        remaining, session.state
    ):
        # 续跑一部已经全部转人工的片子：直接收尾，连 worker 和模型都不要拉起。
        session.state["status"] = "needs_human_visual_judgement"
        session.persist()
        return {
            "status": "needs_human_visual_judgement",
            "handed_over": sorted(remaining),
        }
    with RunLock(folder):
        if (
            not session.state.get("combined_film_review")
            and concurrency_setting() <= 1
            and not kwargs.get("concurrency")
        ):
            result = await visual.run(
                folder, editorial_folder, phase="film", _lock_held=True, **kwargs
            )
            return await finalize_if_ready(folder, editorial_folder, result, **kwargs)
        return await run_film(folder, editorial_folder, **kwargs)
