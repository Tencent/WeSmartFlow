"""Declared geometry: the author says "a sits on b", the checker measures it.

Why declarative (11-16, admin): floating is often *intended* (space, water, magnetic fields, bubbles, map pins,
arrows, decorative dots), so a heuristic "this looks unsupported" would flag good pictures. Only what the author
declares is checked; everything undeclared is left to the visual reviewer.

Elements are named by source line, which is how reviews already refer to them ("L85–87 的令牌堆叠"):
    {"a": "L85", "relation": "on_top_of", "b": "L73", "tol_px": 8, "when": [0, 12]}
"""

from __future__ import annotations

import re

# v1 relation set — each one is a bug that actually happened in production.
RELATIONS = (
    "on_top_of",
    "inside",
    "above",
    "below",
    "left_of",
    "right_of",
    "not_overlapping",
    "larger_than",
    "points_to",
)


def elements_from_state(state):
    """{L<line>: [x0, y0, x1, y1]} from one rendered frame's scene objects."""
    out = {}
    for obj in ((state or {}).get("scene") or {}).get("objects") or []:
        line = obj.get("line")
        box = obj.get("box")
        if line and box and len(box) == 4:
            out[f"L{line}"] = [float(v) for v in box]
    return out


def _center(box):
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def _area(box):
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def _overlap(a, b):
    w = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    h = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    return w * h


def evaluate(decl, boxes):
    """One declaration against {name: box}. Returns None when it holds, else a measured violation dict."""
    rel = decl.get("relation")
    if rel not in RELATIONS:
        return {"ok": False, "relation": rel, "reason": f"unknown relation {rel!r}"}
    a_name, b_name = decl.get("a"), decl.get("b")
    a, b = boxes.get(a_name), boxes.get(b_name)
    if a is None or b is None:
        missing = a_name if a is None else b_name
        return {
            "ok": False,
            "relation": rel,
            "a": a_name,
            "b": b_name,
            "reason": f"element {missing} is not drawn in this frame",
        }
    tol = float(decl.get("tol_px", 8))
    ac, bc = _center(a), _center(b)
    ok, measured = True, ""
    if rel == "on_top_of":
        gap = a[3] - b[1]
        ok = abs(gap) <= tol
        measured = (
            f"a bottom {a[3]:.0f} vs b top {b[1]:.0f} (gap {gap:+.0f}px, tol {tol:g})"
        )
    elif rel == "inside":
        ok = (
            a[0] >= b[0] - tol
            and a[1] >= b[1] - tol
            and a[2] <= b[2] + tol
            and a[3] <= b[3] + tol
        )
        measured = f"a {a} inside b {b} (tol {tol:g})"
    elif rel in ("above", "below"):
        delta = bc[1] - ac[1]
        ok = delta > tol if rel == "above" else delta < -tol
        measured = f"a cy {ac[1]:.0f}, b cy {bc[1]:.0f} (delta {delta:+.0f}px)"
    elif rel in ("left_of", "right_of"):
        delta = bc[0] - ac[0]
        ok = delta > tol if rel == "left_of" else delta < -tol
        measured = f"a cx {ac[0]:.0f}, b cx {bc[0]:.0f} (delta {delta:+.0f}px)"
    elif rel == "not_overlapping":
        limit = float(decl.get("max_overlap", 0.02))
        share = _overlap(a, b) / max(1.0, min(_area(a), _area(b)))
        ok = share <= limit
        measured = f"overlap {share:.1%} of the smaller box (limit {limit:.0%})"
    elif rel == "larger_than":
        ratio = float(decl.get("ratio", 1.0))
        share = _area(a) / max(1.0, _area(b))
        ok = share >= ratio
        measured = f"area ratio {share:.2f} (need >= {ratio:g})"
    elif rel == "points_to":
        direction = decl.get("dir", "right")
        if direction == "right":
            ok = b[0] - tol <= a[2] <= b[2] + tol and b[1] - tol <= ac[1] <= b[3] + tol
        elif direction == "left":
            ok = b[0] - tol <= a[0] <= b[2] + tol and b[1] - tol <= ac[1] <= b[3] + tol
        elif direction == "down":
            ok = b[0] - tol <= ac[0] <= b[2] + tol and b[1] - tol <= a[3] <= b[3] + tol
        else:  # up
            ok = b[0] - tol <= ac[0] <= b[2] + tol and b[1] - tol <= a[1] <= b[3] + tol
        measured = f"a {a} should reach b {b} going {direction}"
    if ok:
        return None
    return {
        "ok": False,
        "relation": rel,
        "a": a_name,
        "b": b_name,
        "reason": f"{a_name} is not {rel} {b_name}: {measured}",
    }


def check(declarations, boxes, seconds=None):
    """All declarations that apply at this moment (``when`` = [start, end] seconds)."""
    violations = []
    for decl in declarations or []:
        when = decl.get("when")
        if when and seconds is not None and not (when[0] <= seconds <= when[1]):
            continue
        bad = evaluate(decl, boxes)
        if bad:
            bad["seconds"] = seconds
            violations.append(bad)
    return violations


def parse_declaration(text):
    """Compact form for the storyboard: `L85 on_top_of L73 tol=8`."""
    match = re.match(
        r"^\s*(\S+)\s+("
        + "|".join(RELATIONS)
        + r")\s+(\S+)(?:\s+tol=(\d+(?:\.\d+)?))?\s*$",
        text or "",
    )
    if not match:
        return None
    decl = {"a": match.group(1), "relation": match.group(2), "b": match.group(3)}
    if match.group(4):
        decl["tol_px"] = float(match.group(4))
    return decl


def _env_float(name, default):
    import os

    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def composition_issues(states, shot=None):
    """Compatibility view: composition belongs to checks.composition; geometry checks declared relations."""
    from .composition import composition_issues as measured_composition

    return measured_composition(states) + relation_issues(states, shot)


def relation_issues(states, shot=None):
    """Only explicit geometry relations; no second composition classifier."""
    worst = {}
    # 声明式几何（storyboard 里写了 physics 才检查，没写不判）
    declarations = ((shot or {}).get("physics") or []) if isinstance(shot, dict) else []
    for state in states or []:
        for violation in check(
            declarations, elements_from_state(state), seconds=state.get("seconds")
        ):
            key = f"physics:{violation['relation']}"
            worst[key] = {
                "kind": "physics",
                "seconds": state.get("seconds"),
                "evidence": violation["reason"],
            }
    return list(worst.values())
