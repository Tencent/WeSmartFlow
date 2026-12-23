"""Versioned, explicit spatial requirements checked against actual drawing components.

The host owns geometry records; artist-returned state is never used as proof.
Checks containment, convexity, rendered length ratios, coincidence and incidence.
"""

import math
import re

try:
    from .... import VideoError
except ImportError:  # isolated renderer imports checks as a top-level package

    class VideoError(ValueError):
        pass


ID = re.compile(r"^[a-z][a-z0-9-]{0,47}$")
ANCHOR_POSITIONS = ("point", "start", "end")
COINCIDENCE_TOLERANCE_PX = 2.0

SCHEMA = {
    "type": "array",
    "description": "画面承诺的可测几何关系。inside核对包含，length_ratio核对直线长度比，arc_length_ratio核对实际圆弧的弧长比，coincident核对锚点重合，point_on_segment和point_on_curve核对点是否落在实际画出的直线段或模型曲线上。引用绘图对象的稳定ID。",
    "items": {
        "type": "object",
        "properties": {
            "id": {"type": "string", "description": "本镜稳定的教学关系ID"},
            "relation": {
                "type": "string",
                "enum": [
                    "inside",
                    "length_ratio",
                    "arc_length_ratio",
                    "coincident",
                    "point_on_segment",
                    "point_on_curve",
                ],
            },
            "region": {"type": "string", "description": "A.region绘制的区域ID"},
            "points": {
                "type": "array",
                "items": {"type": "string"},
                "description": "A.point实际绘制的点ID，逐个测量",
            },
            "point": {
                "type": "string",
                "description": "point_on_segment 或 point_on_curve 中由 A.point 实际绘制的点 ID",
            },
            "segment": {
                "type": "string",
                "description": "point_on_segment 中由 A.segment 实际绘制的直线段 ID",
            },
            "curve": {
                "type": "string",
                "description": "point_on_curve 中由 A.modelCurve 或带 id 的 A.path 实际绘制的曲线 ID",
            },
            "segments": {
                "type": "array",
                "minItems": 2,
                "maxItems": 2,
                "items": {"type": "string"},
                "description": "按分子、分母顺序引用两个实际绘制的对象 ID。可用带 id 的 A.dimension、A.segment、直 A.arrow，或只有两个模型点的 A.modelCurve。",
            },
            "arcs": {
                "type": "array",
                "minItems": 2,
                "maxItems": 2,
                "items": {"type": "string"},
                "description": "按分子、分母顺序引用两条实际圆弧，用 A.ring 的 id 标识。",
            },
            "anchors": {
                "type": "array",
                "minItems": 2,
                "maxItems": 2,
                "description": "coincident 专用。两个不同实际对象的锚点。A.point 用 point，A.segment 和 A.ring 用 start 或 end。",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["object", "at"],
                    "properties": {
                        "object": {"type": "string"},
                        "at": {"type": "string", "enum": list(ANCHOR_POSITIONS)},
                    },
                },
            },
            "ratio": {
                "type": "number",
                "exclusiveMinimum": 0,
                "description": "第一个对象长度除以第二个对象长度的预期值",
            },
            "when": {
                "type": "array",
                "items": {"type": "number"},
                "description": "[开始秒,结束秒]；对象全部可见后的验收时段，不以淡入过程代替完整证据",
            },
            "convex": {
                "type": "boolean",
                "description": "教学条件要求区域为凸集时设true，程序同时测凸性",
            },
        },
        "required": ["id", "relation", "when"],
    },
}


def number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def point(value):
    return (
        isinstance(value, (list, tuple))
        and len(value) == 2
        and all(number(v) for v in value)
    )


def validate(requirements, duration):
    if not isinstance(requirements, list) or len(requirements) > 16:
        raise VideoError("geometry needs at most 16 explicit relations")
    seen = set()
    for row in requirements:
        if (
            not isinstance(row, dict)
            or row.get("relation")
            not in SCHEMA["items"]["properties"]["relation"]["enum"]
        ):
            raise VideoError(
                "geometry supports inside, length_ratio, arc_length_ratio, coincident, point_on_segment and point_on_curve relations"
            )
        if not isinstance(row.get("id"), str) or not ID.fullmatch(row["id"]):
            raise VideoError("geometry.id needs a stable lowercase ID")
        if row["id"] in seen:
            raise VideoError("geometry relation IDs must be unique")
        seen.add(row["id"])
        when = row.get("when")
        if (
            not isinstance(when, list)
            or len(when) != 2
            or not all(number(v) for v in when)
            or not 0 <= when[0] < when[1] <= duration
        ):
            raise VideoError(
                f"geometry.when must be a visible interval inside 0–{duration:g}s"
            )
        if row["relation"] == "coincident":
            anchors = row.get("anchors")
            if (
                set(row) != {"id", "relation", "anchors", "when"}
                or not isinstance(anchors, list)
                or len(anchors) != 2
                or any(
                    not isinstance(anchor, dict)
                    or set(anchor) != {"object", "at"}
                    or anchor["at"] not in ANCHOR_POSITIONS
                    for anchor in anchors
                )
                or not object_ids([anchor["object"] for anchor in anchors], 2, 2)
            ):
                raise VideoError(
                    "geometry.coincident needs exactly two anchors on distinct stable object IDs, each with point, start or end"
                )
        elif row["relation"] in ("point_on_segment", "point_on_curve"):
            target = "segment" if row["relation"] == "point_on_segment" else "curve"
            if set(row) != {
                "id",
                "relation",
                "point",
                target,
                "when",
            } or not object_ids([row.get("point"), row.get(target)], 2, 2):
                raise VideoError(
                    f"geometry.{row['relation']} needs distinct stable point and {target} IDs"
                )
        elif any(key in row for key in ("anchors", "point", "segment", "curve")):
            raise VideoError(
                "geometry anchor, point, segment and curve selectors require their matching relation"
            )
        elif row["relation"] in ("length_ratio", "arc_length_ratio"):
            field = "segments" if row["relation"] == "length_ratio" else "arcs"
            if (
                not object_ids(row.get(field), 2, 2)
                or not number(row.get("ratio"))
                or row["ratio"] <= 0
            ):
                raise VideoError(
                    f"geometry.{row['relation']} needs two distinct {field} IDs and a positive finite ratio"
                )
        else:
            if not isinstance(row.get("region"), str) or not ID.fullmatch(
                row["region"]
            ):
                raise VideoError("geometry.region needs a stable lowercase object ID")
            if not object_ids(row.get("points"), 1, 32):
                raise VideoError("geometry.points needs 1–32 unique actual point IDs")
            if "convex" in row and not isinstance(row["convex"], bool):
                raise VideoError("geometry.convex must be boolean")


def object_ids(ids, minimum, maximum):
    return (
        isinstance(ids, list)
        and minimum <= len(ids) <= maximum
        and all(isinstance(i, str) and ID.fullmatch(i) for i in ids)
        and len(set(ids)) == len(ids)
    )


def arc_bounds(center, radius, start, sweep):
    # A sweep can leave the stage between two visible endpoints. Its only
    # interior extrema in screen space are the four cardinal directions.
    angles = [start, start + sweep]
    direction = 1 if sweep > 0 else -1
    for i in range(4):
        cardinal = i * math.pi / 2
        if ((cardinal - start) * direction) % math.tau <= abs(sweep):
            angles.append(cardinal)
    xs = [center[0] + radius * math.cos(angle) for angle in angles]
    ys = [center[1] + radius * math.sin(angle) for angle in angles]
    return [min(xs), min(ys), max(xs), max(ys)]


def measure_arc(arc, object_id, base):
    def unobserved(code, message, **details):
        return None, {
            **base,
            "kind": "geometry_unobserved",
            "object_id": object_id,
            "problem_code": code,
            **details,
            "evidence": f"{base['requirement_id']}, {base['seconds']:g}s, {object_id}：{message}",
        }

    if not arc:
        return unobserved(
            "arc_missing", "这一帧没有该 ID 的绘制记录；核对 A.ring 的 id 与出场时刻。"
        )
    if arc.get("type") != "arc":
        return unobserved(
            "arc_wrong_type", f"实际类型是 {arc.get('type')}；使用等比坐标绘制圆弧。"
        )
    if arc.get("clipped"):
        return unobserved(
            "arc_clipped",
            "绘制时存在裁切路径，无法确定保留了多少弧长；核对 clip 的作用范围。",
        )
    if arc.get("solid") is not True:
        return unobserved(
            "arc_stroke_unsupported",
            "核对描边是否为可见实线，以及合成模式是否为 source-over。",
        )
    if not number(arc.get("alpha")) or arc["alpha"] < 0.95:
        return unobserved(
            "arc_faded",
            f"当前描边透明度为 {arc.get('alpha')}；请在完整显现后核对比例。",
        )
    center = arc.get("center")
    radius, start, sweep = (arc.get(key) for key in ("radius", "start", "sweep"))
    if (
        not point(center)
        or not all(number(x) for x in (radius, start, sweep))
        or radius <= 0
        or not 0 < abs(sweep) <= math.tau
    ):
        return unobserved("arc_invalid", "圆弧缺少有效的圆心、半径或扫角。")
    bounds = arc_bounds(center, radius, start, sweep)
    xmin, ymin, xmax, ymax = bounds
    overflow = {}
    if xmin < 0:
        overflow["left"] = -xmin
    if ymin < 128:
        overflow["top"] = 128 - ymin
    if xmax >= 1280:
        overflow["right"] = xmax - 1280
    if ymax >= 560:
        overflow["bottom"] = ymax - 560
    if overflow:
        edges = {"left": "左", "top": "上", "right": "右", "bottom": "下"}
        crossed = "、".join(
            f"{edges[edge]}界 {amount:.1f}px" for edge, amount in overflow.items()
        )
        message = (
            f"实测圆弧范围 x=[{xmin:.1f},{xmax:.1f}], y=[{ymin:.1f},{ymax:.1f}]，"
            f"超出舞台 x=[0,1280), y=[128,560) 的{crossed}。"
            "请平移装置或整体等比缩放，让两条弧及其锚点都在舞台内。"
        )
        return unobserved(
            "arc_outside_stage",
            message,
            drawn_bounds=bounds,
            stage_bounds=[0, 128, 1280, 560],
            overflow_px=overflow,
        )
    return radius * abs(sweep), None


def arc_pair_fit(ids, entities, base):
    """Frame-local, shared transforms that fit both centerlines and their anchors."""
    arcs = [entities.get(key) or {} for key in ids]
    # Only propose transforms when placement is the sole measurement problem.
    bounds = []
    for key, arc in zip(ids, arcs):
        _, issue = measure_arc(arc, key, base)
        if issue and issue["problem_code"] != "arc_outside_stage":
            return None
        x, y = arc["center"]
        x0, y0, x1, y1 = arc_bounds(
            arc["center"], arc["radius"], arc["start"], arc["sweep"]
        )
        bounds.append((min(x, x0), min(y, y0), max(x, x1), max(y, y1)))

    # Keep the current stroke widths when scaling the geometric coordinates.
    # Archived records lack width: reserve two pixels for the stroke and one for rasterization.
    widths = [arc.get("stroke_width_px", 4) for arc in arcs]
    if not all(number(width) and width > 0 for width in widths):
        return None
    inset = 1 + max(widths) / 2
    left, top, right, bottom = inset, 128 + inset, 1280 - inset, 560 - inset
    if left >= right or top >= bottom:
        return None
    xmin = min(row[0] for row in bounds)
    ymin = min(row[1] for row in bounds)
    xmax = max(row[2] for row in bounds)
    ymax = max(row[3] for row in bounds)
    cx, cy = arcs[0]["center"]
    translation = None
    if xmax - xmin <= right - left and ymax - ymin <= bottom - top:
        translation = [
            min(max(0, left - xmin), right - xmax),
            min(max(0, top - ymin), bottom - ymax),
        ]

    scale = None
    if left < cx < right and top < cy < bottom:
        limits = [
            (cx - left, cx - xmin),
            (right - cx, xmax - cx),
            (cy - top, cy - ymin),
            (bottom - cy, ymax - cy),
        ]
        maximum = min(
            [1.0] + [space / extent for space, extent in limits if extent > 0]
        )
        candidate = math.floor(maximum * 1000) / 1000
        if all(candidate * arc["radius"] * abs(arc["sweep"]) >= 1 for arc in arcs):
            scale = candidate
    if scale is None and translation is None:
        return None
    return {
        "object_ids": list(ids),
        "anchor_px": [cx, cy],
        "scale_at_anchor": scale,
        "translation_px": translation,
        "inset_px": inset,
    }


def length_ratio_issues(requirement, entities, base):
    lengths = []
    arc_ratio = requirement["relation"] == "arc_length_ratio"
    object_ids = requirement["arcs" if arc_ratio else "segments"]
    for object_id in object_ids:
        segment = entities.get(object_id) or {}
        if arc_ratio:
            length, issue = measure_arc(segment, object_id, base)
            if issue:
                if issue["problem_code"] == "arc_outside_stage":
                    fit = arc_pair_fit(object_ids, entities, base)
                    if fit:
                        issue["arc_pair_fit"] = fit
                        if fit["scale_at_anchor"] is not None:
                            cx, cy = fit["anchor_px"]
                            issue["evidence"] += (
                                f" 本帧以 ({cx:g},{cy:g}) 为中心，两弧及圆心整体等比缩至 "
                                f"{fit['scale_at_anchor']:g} 倍可容纳。"
                            )
                        if fit["translation_px"] is not None:
                            dx, dy = fit["translation_px"]
                            issue["evidence"] += (
                                f" 本帧原尺度可一同平移 ({dx:.1f},{dy:.1f})px。"
                            )
                        issue["evidence"] += (
                            " 同步变换关联装置的锚点，复测整个时段的运动起止位置与标签。"
                        )
                return [issue]
        else:
            endpoints = segment.get("points")
            if (
                segment.get("type") not in ("segment", "curve", "dimension", "arrow")
                or segment.get("alpha", 0) < 0.95
                or segment.get("clipped")
                or not isinstance(endpoints, list)
                or len(endpoints) != 2
                or not all(
                    point(p) and 0 <= p[0] < 1280 and 128 <= p[1] < 560
                    for p in endpoints
                )
            ):
                return [
                    {
                        **base,
                        "kind": "geometry_unobserved",
                        "evidence": f"{requirement['id']}: 缺少完整可见的直线段 {object_id}。用带 id 的 A.dimension、A.segment、直 A.arrow 或两点 A.modelCurve，并核对 ID 与验收时段。",
                    }
                ]
            length = math.dist(*endpoints)
        if length < 1:
            return [
                {
                    **base,
                    "kind": "geometry_unobserved",
                    "evidence": f"{requirement['id']}: {object_id} 的实际长度小于 1 像素。",
                }
            ]
        lengths.append(length)
    expected = requirement["ratio"]
    actual = lengths[0] / lengths[1]
    if not math.isclose(actual, expected, rel_tol=0.02):
        first, second = object_ids
        repair = (
            "按共同模型生成半径和扫过的角度"
            if arc_ratio
            else "用同一尺度生成并复用实际端点"
        )
        return [
            {
                **base,
                "kind": "geometry_violation",
                "actual_ratio": actual,
                "expected_ratio": expected,
                "evidence": f"{requirement['id']}: 实际 {first}={lengths[0]:.1f}px、{second}={lengths[1]:.1f}px，长度比为 {actual:.4g}，应为 {expected:g}。{repair}。",
            }
        ]
    return []


def anchor_position(entity, selector, object_id, base):
    if entity.get("type") == "arc" and selector in ("start", "end"):
        length, issue = measure_arc(entity, object_id, base)
        if issue:
            return None, issue
        if length >= 1:
            x, y = entity["center"]
            angle = entity["start"] + (entity["sweep"] if selector == "end" else 0)
            return [
                x + entity["radius"] * math.cos(angle),
                y + entity["radius"] * math.sin(angle),
            ], None
    elif (
        number(entity.get("alpha"))
        and entity["alpha"] >= 0.95
        and not entity.get("clipped")
        and entity.get("anchor_visible", True)
    ):
        target = None
        if entity.get("type") == "point" and selector == "point":
            target = entity.get("point")
        elif (
            entity.get("type") == "segment"
            or (entity.get("type") == "curve" and entity.get("stroke_visible") is True)
        ) and selector in ("start", "end"):
            endpoints = entity.get("points")
            if (
                isinstance(endpoints, list)
                and len(endpoints) == 2
                and all(point(p) for p in endpoints)
                and math.dist(*endpoints) >= 1
            ):
                target = endpoints[0 if selector == "start" else 1]
        if visible_stage_point(target):
            return target, None

    return None, {
        **base,
        "kind": "geometry_unobserved",
        "object_id": object_id,
        "problem_code": "anchor_unobserved",
        "anchor_at": selector,
        "evidence": f"{base['requirement_id']}, {base['seconds']:g}s, {object_id}.{selector} 缺少可见锚点。"
        "核对实际绘制的 ID、选择的端点及其完整可见时刻。",
    }


def coincidence_issues(requirement, entities, base):
    positions = []
    anchors = requirement["anchors"]
    for anchor in anchors:
        object_id = anchor["object"]
        position, issue = anchor_position(
            entities.get(object_id) or {}, anchor["at"], object_id, base
        )
        if issue:
            return [issue]
        positions.append(position)

    gap = math.dist(*positions)
    if gap <= COINCIDENCE_TOLERANCE_PX:
        return []
    left, right = (f"{anchor['object']}.{anchor['at']}" for anchor in anchors)
    return [
        {
            **base,
            "kind": "geometry_violation",
            "problem_code": "anchors_apart",
            "anchors": anchors,
            "positions_px": positions,
            "gap_px": gap,
            "tolerance_px": COINCIDENCE_TOLERANCE_PX,
            "evidence": f"{requirement['id']}, {base['seconds']:g}s：{left} 与 {right} 的实际坐标相距 "
            f"{gap:.1f}px，应在 {COINCIDENCE_TOLERANCE_PX:g}px 内。"
            "用共同的坐标和动画进度生成两处锚点，并复测整个验收时段。",
        }
    ]


def cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def on_segment(p, a, b, tolerance):
    return segment_distance(p, a, b) <= tolerance


def segment_distance(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    k = (
        max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length))
        if length
        else 0
    )
    return math.hypot(p[0] - a[0] - k * dx, p[1] - a[1] - k * dy)


def point_on_segment_issues(requirement, entities, base):
    point_id, segment_id = requirement["point"], requirement["segment"]
    segment = entities.get(segment_id) or {}
    if segment.get("type") not in ("segment", "curve"):
        segment = {}
    positions = []
    for entity, role, object_id in (
        (entities.get(point_id) or {}, "point", point_id),
        (segment, "start", segment_id),
        (segment, "end", segment_id),
    ):
        position, issue = anchor_position(entity, role, object_id, base)
        if issue:
            return [issue]
        positions.append(position)
    gap = segment_distance(*positions)
    if gap <= COINCIDENCE_TOLERANCE_PX:
        return []
    return [
        {
            **base,
            "kind": "geometry_violation",
            "problem_code": "point_off_segment",
            "point_id": point_id,
            "segment_id": segment_id,
            "point_px": positions[0],
            "segment_px": positions[1:],
            "gap_px": gap,
            "tolerance_px": COINCIDENCE_TOLERANCE_PX,
            "evidence": f"{requirement['id']}, {base['seconds']:g}s：{point_id} 距实际线段 {segment_id} "
            f"{gap:.1f}px，应在 {COINCIDENCE_TOLERANCE_PX:g}px 内。"
            "用同一组端点和坐标变换生成点与线段，并核对线段实际绘制的进度。",
        }
    ]


def visible_stage_point(target):
    return point(target) and 0 <= target[0] < 1280 and 128 <= target[1] < 560


def point_on_curve_issues(requirement, entities, base):
    point_id, curve_id = requirement["point"], requirement["curve"]
    marker, issue = anchor_position(
        entities.get(point_id) or {}, "point", point_id, base
    )
    if issue:
        return [issue]
    curve = entities.get(curve_id) or {}
    points = curve.get("points")
    if (
        curve.get("type") != "curve"
        or curve.get("stroke_visible") is not True
        or not isinstance(points, list)
        or not 2 <= len(points) <= 1024
        or not all(visible_stage_point(p) for p in points)
        or not any(a != b for a, b in zip(points, points[1:]))
    ):
        return [
            {
                **base,
                "kind": "geometry_unobserved",
                "object_id": curve_id,
                "problem_code": "curve_unobserved",
                "evidence": f"{requirement['id']}, {base['seconds']:g}s：{curve_id} 缺少完整可见的曲线记录。"
                "请用 A.modelCurve 或带 ID 的 A.path 绘制不透明实线，保持在舞台内并避开图形裁切。",
            }
        ]
    gap = min(segment_distance(marker, a, b) for a, b in zip(points, points[1:]))
    if gap <= COINCIDENCE_TOLERANCE_PX:
        return []
    return [
        {
            **base,
            "kind": "geometry_violation",
            "problem_code": "point_off_curve",
            "point_id": point_id,
            "curve_id": curve_id,
            "point_px": marker,
            "gap_px": gap,
            "tolerance_px": COINCIDENCE_TOLERANCE_PX,
            "evidence": f"{requirement['id']}, {base['seconds']:g}s：{point_id} 距实际曲线 {curve_id} "
            f"{gap:.1f}px，应在 {COINCIDENCE_TOLERANCE_PX:g}px 内。"
            "用同一数学模型和坐标变换计算点与曲线，并让曲线采样经过标记点。",
        }
    ]


def contains(p, vertices, tolerance=1e-7):
    inside = False
    for a, b in zip(vertices, vertices[1:] + vertices[:1]):
        if on_segment(p, a, b, tolerance):
            return True
        if (a[1] > p[1]) != (b[1] > p[1]) and p[0] < (b[0] - a[0]) * (p[1] - a[1]) / (
            b[1] - a[1]
        ) + a[0]:
            inside = not inside
    return inside


def convex(vertices):
    signs = [
        cross(a, b, c)
        for a, b, c in zip(
            vertices, vertices[1:] + vertices[:1], vertices[2:] + vertices[:2]
        )
    ]
    if not any(abs(v) > 1e-7 for v in signs) or not (
        all(v >= -1e-7 for v in signs) or all(v <= 1e-7 for v in signs)
    ):
        return False
    # Equal-turn star polygons are not convex domains: exclude edge crossings.
    edges = list(zip(vertices, vertices[1:] + vertices[:1]))
    for i, (a, b) in enumerate(edges):
        for j, (c, d) in enumerate(edges[i + 1 :], i + 1):
            if j == i + 1 or (i == 0 and j == len(edges) - 1):
                continue
            if (
                cross(a, b, c) * cross(a, b, d) < -1e-7
                and cross(c, d, a) * cross(c, d, b) < -1e-7
            ):
                return False
    return True


def simple_polygon(vertices):
    area = sum(
        a[0] * b[1] - b[0] * a[1] for a, b in zip(vertices, vertices[1:] + vertices[:1])
    )
    if abs(area) < 1e-7 or any(
        math.dist(a, b) < 1e-7 for a, b in zip(vertices, vertices[1:] + vertices[:1])
    ):
        return False
    edges = list(zip(vertices, vertices[1:] + vertices[:1]))
    for i, (a, b) in enumerate(edges):
        for j, (c, d) in enumerate(edges[i + 1 :], i + 1):
            if j == i + 1 or (i == 0 and j == len(edges) - 1):
                continue
            if (
                cross(a, b, c) * cross(a, b, d) < 0
                and cross(c, d, a) * cross(c, d, b) < 0
            ) or any(
                on_segment(p, u, v, 1e-7)
                for p, u, v in ((a, c, d), (b, c, d), (c, a, b), (d, a, b))
            ):
                return False
    return True


def check(requirements, state):
    issues = []
    entities = state.get("geometry") or {}
    seconds = state.get("seconds", 0)
    for row in requirements or []:
        start, end = row["when"]
        if not start <= seconds < end:
            continue
        base = {"requirement_id": row["id"], "seconds": seconds, "severity": "blocker"}
        if row["relation"] in ("arc_length_ratio", "length_ratio"):
            issues.extend(length_ratio_issues(row, entities, base))
            continue
        if row["relation"] == "coincident":
            issues.extend(coincidence_issues(row, entities, base))
            continue
        if row["relation"] == "point_on_segment":
            issues.extend(point_on_segment_issues(row, entities, base))
            continue
        if row["relation"] == "point_on_curve":
            issues.extend(point_on_curve_issues(row, entities, base))
            continue
        region = entities.get(row["region"]) or {}
        vertices = region.get("vertices")
        if (
            region.get("type") != "region"
            or region.get("alpha", 0) < 0.95
            or not isinstance(vertices, list)
            or not 3 <= len(vertices) <= 256
            or not all(point(v) for v in vertices)
        ):
            issues.append(
                {
                    **base,
                    "kind": "geometry_unobserved",
                    "evidence": f"{row['id']}: {seconds:g}s 缺少可见区域 {row['region']} 的实际绘制记录；使用 A.region 绘制该区域，不能只在返回state声称它存在。",
                }
            )
            continue
        if not simple_polygon(vertices):
            issues.append(
                {
                    **base,
                    "kind": "geometry_violation",
                    "evidence": f"{row['id']}: 区域 {row['region']} 的边界退化、自交或顶点重复，不能当成有效包含域。",
                }
            )
            continue
        if row.get("convex") and not convex(vertices):
            issues.append(
                {
                    **base,
                    "kind": "geometry_violation",
                    "evidence": f"{row['id']}: 区域 {row['region']} 的实际多边形不是凸域；从同一模型修正区域或输入，不能仅改标签。",
                }
            )
        for ident in row["points"]:
            item = entities.get(ident) or {}
            actual = item.get("point")
            if (
                item.get("type") != "point"
                or item.get("alpha", 0) < 0.95
                or not point(actual)
            ):
                issues.append(
                    {
                        **base,
                        "kind": "geometry_unobserved",
                        "evidence": f"{row['id']}: {seconds:g}s 缺少可见点 {ident} 的实际记录；用 A.point 绘制并复用返回坐标放标签。",
                    }
                )
            elif not contains(actual, vertices, 0.5):
                issues.append(
                    {
                        **base,
                        "kind": "geometry_violation",
                        "point_id": ident,
                        "region_id": row["region"],
                        "actual_point": actual,
                        "evidence": f"{row['id']}: 点 {ident} 实际坐标 {actual} 不在区域 {row['region']} 的绘制边界内。共 {len(vertices)} 个边界顶点；位置/边界须从同一模型生成并保证条件，不要移动标签或返回inside:true替代修复。",
                    }
                )
    return issues
