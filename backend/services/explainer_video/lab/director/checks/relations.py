"""Spatial relations between the objects in a scene record, and relations lost between two versions.

Input: the `scene` the host records at each review moment (render/canvas_host.js): one row per component
call (component, source line, label, drawn box, returned points) and per group of raw drawing.
Nothing here knows any subject. Relations are stated with objects, points, boxes and pixels:
  - "point `tip` of robotArm L56 is inside raw L55–109"      (a returned point lies in / near another box)
  - "card L127 overlaps container L114 by 40%"                 (boxes overlap)
A relation that held in an earlier version and no longer holds is a regression; the stage reports it to
the author with both versions' source lines (it is advice, not a gate: see README rule 4).

No relative imports: the render worker imports checks.* with the director root on sys.path.
"""

from __future__ import annotations

import difflib
import math

NEAR = 14  # px: a point this close to a box counts as touching it
LOST = (
    40  # px: a point that was at a box and is now this far away has lost the relation
)
TEXTLIKE = {"text", "label", "heading", "readout", "math", "hairline"}
MAX_RELATIONS = 24
SOLID_AREA, SOLID_SIDE = (
    900,
    20,
)  # thin strokes (a tail line, a leader) touch things by accident
STABLE = (
    0.5  # a relation must hold at this share of the review moments to count as intended
)


def objects(state, source=None):
    """The recorded objects at one moment, each with a stable-ish name and key for matching across versions."""
    scene = (state or {}).get("scene") or {}
    lines = source.splitlines() if isinstance(source, str) else []
    out, seen = [], {}
    for row in scene.get("objects") or []:
        if not row.get("box"):
            continue
        kind = row.get("component")
        label = row.get("label")
        if kind == "raw":
            label = label or _comment_above(
                lines, (row.get("lines") or [row.get("line")])[0]
            )
            span = row.get("lines") or [row.get("line"), row.get("line")]
            where = f"L{span[0]}" + (
                f"–{span[1]}" if span and span[1] != span[0] else ""
            )
            name = f"raw drawing {where}" + (f" ({label})" if label else "")
        else:
            where = f"L{row.get('line')}"
            name = f"{kind} {where}" + (f' "{label}"' if label else "")
        base = (kind, label) if label else (kind, None)
        seen[base] = seen.get(base, 0) + 1
        out.append(
            {
                **row,
                "name": name,
                "key": (*base, seen[base]),
                "where": where,
                "label": label,
            }
        )
    return out


def _comment_above(lines, line):
    """The nearest // comment at or above a raw drawing's first line (the author's own name for it)."""
    if not lines or not isinstance(line, int):
        return None
    for i in range(min(line, len(lines)) - 1, max(-1, line - 14), -1):
        text = lines[i].strip()
        if text.startswith("//"):
            return text.lstrip("/ ").strip()[:30] or None
    return None


def _distance(point, box):
    x, y = point
    dx = max(box[0] - x, 0, x - box[2])
    dy = max(box[1] - y, 0, y - box[3])
    return math.hypot(dx, dy)


def _area(b):
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


def _overlap(a, b):
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return max(0, w) * max(0, h)


def _points(row):
    for key, value in (row.get("points") or {}).items():
        if key == "box":
            continue
        if value and isinstance(value[0], (int, float)):
            yield key, value
        else:
            for i, p in enumerate(value or []):
                yield f"{key}[{i}]", p


def relations(objs):
    """Point-at-box relations and box overlaps among solid objects (text is left to the layout checks)."""
    rows = []
    solid = [
        o
        for o in objs
        if o.get("component") not in TEXTLIKE
        and _area(o["box"]) >= SOLID_AREA
        and min(o["box"][2] - o["box"][0], o["box"][3] - o["box"][1]) >= SOLID_SIDE
    ]
    for a in objs:
        for pname, point in _points(a):
            best = None
            for b in solid:
                if b is a:
                    continue
                d = _distance(point, b["box"])
                if d <= NEAR and (best is None or d < best[0]):
                    best = (d, b)
            if best:
                rows.append(
                    {
                        "kind": "point_at",
                        "a": a["key"],
                        "point": pname,
                        "b": best[1]["key"],
                        "distance": round(best[0]),
                        "text": f"point {pname} {tuple(point)} of {a['name']} is {'inside' if best[0] == 0 else 'touching'} {best[1]['name']}",
                    }
                )
    for i, a in enumerate(solid):
        for b in solid[i + 1 :]:
            ov = _overlap(a["box"], b["box"])
            small = min(_area(a["box"]), _area(b["box"])) or 1
            if ov / small >= 0.15:
                rows.append(
                    {
                        "kind": "overlap",
                        "a": a["key"],
                        "b": b["key"],
                        "fraction": round(ov / small, 2),
                        "text": f"{a['name']} overlaps {b['name']} ({ov / small:.0%} of the smaller box)",
                    }
                )
    return rows[:MAX_RELATIONS]


def _by_key(objs):
    return {o["key"]: o for o in objs}


def lost_relations(before_state, after_state, before_source=None, after_source=None):
    """Point-at-box relations that held before and do not hold now (both objects still drawn)."""
    old = objects(before_state, before_source)
    new = objects(after_state, after_source)
    old_by, new_by = _by_key(old), _by_key(new)
    out = []
    for rel in relations(old):
        if rel["kind"] != "point_at":
            continue
        a, b = new_by.get(rel["a"]), new_by.get(rel["b"])
        if not a or not b:
            continue
        point = dict(_points(a)).get(rel["point"])
        if point is None:
            continue
        d = _distance(point, b["box"])
        if d >= LOST:
            out.append(
                {
                    "kind": "relation_lost",
                    "_key": (rel["a"], rel["point"], rel["b"]),
                    "seconds": after_state.get("seconds"),
                    "point": rel["point"],
                    "a": a["name"],
                    "b": b["name"],
                    "a_before": old_by[rel["a"]]["name"],
                    "b_before": old_by[rel["b"]]["name"],
                    "was": rel["distance"],
                    "now": round(d),
                    "before_where": (
                        old_by[rel["a"]]["where"],
                        old_by[rel["b"]]["where"],
                    ),
                    "after_where": (a["where"], b["where"]),
                    "evidence": (
                        f"at {after_state.get('seconds')}s: in the earlier version point {rel['point']} of {old_by[rel['a']]['name']} was "
                        f"{'inside' if rel['distance'] == 0 else 'touching'} {old_by[rel['b']]['name']}; now it is {round(d)} px away "
                        f"from {b['name']}"
                    ),
                }
            )
    return out


def compare_versions(
    before_states, after_states, before_source=None, after_source=None
):
    """Lost relations across matching review moments (same index when the counts match, else nearest time).

    Only relations that held at >= STABLE of the earlier version's moments count (intended, not incidental);
    each lost relation is reported once with the moments where it is lost.
    """
    before_states, after_states = list(before_states or []), list(after_states or [])
    if not before_states or not after_states:
        return []
    held = {}
    for state in before_states:
        for rel in relations(objects(state, before_source)):
            if rel["kind"] == "point_at":
                key = (rel["a"], rel["point"], rel["b"])
                held[key] = held.get(key, 0) + 1
    stable = {k for k, n in held.items() if n / len(before_states) >= STABLE}
    merged = {}
    for i, after in enumerate(after_states):
        if len(before_states) == len(after_states):
            before = before_states[i]
        else:
            before = min(
                before_states,
                key=lambda s: abs(
                    (s.get("seconds") or 0) - (after.get("seconds") or 0)
                ),
            )
            if abs((before.get("seconds") or 0) - (after.get("seconds") or 0)) > 0.6:
                continue
        for row in lost_relations(before, after, before_source, after_source):
            key = row.pop("_key")
            if key not in stable:
                continue
            item = merged.setdefault(key, {**row, "seconds": []})
            item["seconds"].append(after.get("seconds"))
            item["now"] = max(item["now"], row["now"])
    out = []
    for item in merged.values():
        item["evidence"] = (
            f"at {', '.join(f'{t}s' for t in item['seconds'])}: in the earlier version point {item['point']} of {item['a_before']} was "
            f"{'inside' if item['was'] == 0 else 'touching'} {item['b_before']}; now it is up to {item['now']} px away from {item['b']}"
        )
        out.append(item)
    return out


def source_diff(before, after, limit=40):
    """A short unified diff of two versions of a shot source."""
    rows = list(
        difflib.unified_diff(
            (before or "").splitlines(),
            (after or "").splitlines(),
            "earlier",
            "current",
            n=1,
            lineterm="",
        )
    )
    return "\n".join(rows[2 : limit + 2]) + ("\n…" if len(rows) > limit + 2 else "")
