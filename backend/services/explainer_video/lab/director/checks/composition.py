"""Composition checks on key frames: main subject size, empty or sparse stage, hollow subject, stray symbols,
unknown components and repeated labels. Measured from what was actually drawn (the host's records and the
graphics-only ink map); no topic geometry. Runs inside the render worker, like checks/layout.py.
"""

from __future__ import annotations
import re


SUBJECT_AREA = 0.25  # share of the stage below the title (y 132–544, x 64–1216)
SUBJECT_SPANS = (
    (0.55, 0.35),
    (0.30, 0.70),
)  # or wide enough and tall enough (timelines, flows) / tall (a figure, an arm)


STAGE = (64, 132, 1216, 544)


def _outside_neighbours(state, drawn):
    """Large non-text objects in the scene record that overlap or touch the subject's drawn box but are not inside it."""
    if not drawn or not (state.get("scene") or {}).get("objects"):
        return [], None
    x0, y0, x1, y1 = drawn
    out = []
    u = list(drawn)
    for o in state["scene"]["objects"]:
        b = o.get("box")
        own = (o.get("points") or {}).get("box")
        if (
            b and own
        ):  # a component that returns its own frame (A.plane, …): ink of clipped grid lines can report the whole canvas
            b = [
                max(b[0], own[0]),
                max(b[1], own[1]),
                min(b[2], own[2]),
                min(b[3], own[3]),
            ]
        if (
            not b
            or b[2] <= b[0]
            or b[3] <= b[1]
            or o.get("component")
            in (
                "text",
                "label",
                "heading",
                "readout",
                "math",
                "hairline",
                "caption",
                "token",
                "tokens",
            )
        ):
            continue
        w, h = b[2] - b[0], b[3] - b[1]
        if w * h < 0.04 * (STAGE[2] - STAGE[0]) * (STAGE[3] - STAGE[1]):
            continue
        inside = b[0] >= x0 - 4 and b[1] >= y0 - 4 and b[2] <= x1 + 4 and b[3] <= y1 + 4
        near = b[0] < x1 + 24 and b[2] > x0 - 24 and b[1] < y1 + 24 and b[3] > y0 - 24
        if inside or not near:
            continue
        name = (
            "A." + o["component"]
            if o.get("component") != "raw"
            else "raw drawing" + (f" ({o['via']})" if o.get("via") else "")
        )
        out.append(f"{name} at line {o.get('line')} (box {[round(v) for v in b]})")
        u = [min(u[0], b[0]), min(u[1], b[1]), max(u[2], b[2]), max(u[3], b[3])]
    if not out:
        return [], None
    cx0, cy0, cx1, cy1 = (
        max(u[0], STAGE[0]),
        max(u[1], STAGE[1]),
        min(u[2], STAGE[2]),
        min(u[3], STAGE[3]),
    )
    frac = (
        max(0, cx1 - cx0)
        * max(0, cy1 - cy0)
        / ((STAGE[2] - STAGE[0]) * (STAGE[3] - STAGE[1]))
    )
    return out[:4], frac


def subject_size(states, *, required):
    """Key-frame states. The declared main subject (A.subject), measured from what was drawn, must be large
    on at least half of the key frames."""
    rows = [
        (
            st.get("seconds"),
            [c for c in st.get("checks") or [] if c.get("kind") == "subject"],
        )
        for st in states or []
    ]
    if not rows:
        return []
    if not any(cs for _, cs in rows):
        if not required:
            return []
        return [
            {
                "kind": "subject_missing",
                "text": "(subject)",
                "seconds": rows[0][0],
                "evidence": 'No main subject declared. At each key frame call A.subject(ctx, "name", [x0, y0, x1, y1]) around the one object '
                "(or tight group) the shot is about; the host measures how much of the stage the drawing inside it really fills.",
            }
        ]
    good, worst = 0, None
    for t, cs in rows:
        best = max(cs, key=lambda c: c.get("stage_fraction") or 0) if cs else None
        span = (best or {}).get("span") or [0, 0]
        ok = bool(best) and (
            (best.get("stage_fraction") or 0) >= SUBJECT_AREA
            or any(span[0] >= w and span[1] >= h for w, h in SUBJECT_SPANS)
        )
        good += ok
        if not ok and (
            worst is None
            or (best or {}).get("stage_fraction", 0)
            < (worst[1] or {}).get("stage_fraction", 0)
        ):
            worst = (t, best)
    if good * 2 >= len(rows) or worst is None:
        return []
    t, best = worst
    state = next((st for st in states if st.get("seconds") == t), {})
    neighbours, together = _outside_neighbours(state, (best or {}).get("drawn"))
    hint = (
        f" These large objects touch the subject but are drawn outside A.subject: {'; '.join(neighbours)}. If they are part of the main figure "
        f"(its axes, grid, frame, container, the thing being held), draw them inside the A.subject callback; together they would fill about {together:.0%} of the stage."
        if neighbours
        else ""
    )
    measured = (
        (
            f'"{best["name"]}" fills {best.get("stage_fraction", 0):.0%} of the stage (drawn box {best.get("drawn")}, '
            f"{(best.get('span') or [0, 0])[0]:.0%} of its width × {(best.get('span') or [0, 0])[1]:.0%} of its height)"
        )
        if best
        else "no subject declared at that moment"
    )
    return [
        {
            "kind": "subject_too_small",
            "text": best["name"] if best else "(subject)",
            "seconds": t,
            "stage_fraction": (best or {}).get("stage_fraction"),
            "evidence": f"The main subject is small on {len(rows) - good} of {len(rows)} key frames; at {t}s {measured}. "
            f"Make the drawing itself larger: at least {SUBJECT_AREA:.0%} of the stage below the title, or at least 55% of its width and 35% of its height, "
            "or (a tall object) 30% wide and 70% tall. Scale the object up, use A.layout regions, move notes to the side column. "
            "Enlarging only the A.subject box does not help: the size is measured from what is drawn inside it. "
            "For A.robotArm / A.figure use {fit: [x0, y0, x1, y1]} with a stage region (it scales and keeps the object inside); a guessed scale overshoots into the title band."
            + hint,
            **({"outside_subject": neighbours} if neighbours else {}),
        }
    ]


def orphan_symbols(states):
    """Short symbols ("?", "×") at key frames with no drawing or text near them read as stray marks."""
    seen = set()
    issues = []
    for st in states or []:
        for o in st.get("orphans") or []:
            if o["text"] in seen:
                continue
            seen.add(o["text"])
            issues.append(
                {
                    "kind": "orphan_symbol",
                    "text": o["text"],
                    "seconds": st.get("seconds"),
                    "bounds": o.get("bounds"),
                    "evidence": f'"{o["text"]}" at {o.get("bounds")} is a lone symbol with nothing drawn within 36 px. Attach it to the object '
                    "it belongs to (A.label with an anchor on that object) or remove it.",
                }
            )
    return issues


def unknown_components(states):
    seen = set()
    issues = []
    for st in states or []:
        for c in st.get("checks") or []:
            if (
                c.get("kind") in ("unknown_icon", "unknown_layout")
                and (c["kind"], c["name"]) not in seen
            ):
                seen.add((c["kind"], c["name"]))
                issues.append(
                    {
                        "kind": c["kind"],
                        "text": c["name"],
                        "seconds": st.get("seconds"),
                        "evidence": f"{c['name']!r} is not a known "
                        + (
                            "icon (see A.ICON_NAMES)"
                            if c["kind"] == "unknown_icon"
                            else "layout (see A.LAYOUTS)"
                        )
                        + ".",
                    }
                )
    return issues


# ---- v3.1 composition: measured from the graphics-only ink map (window.__directorInk) -----------------

STAGE_PX = (64, 136, 1216, 544)  # below the title band, above the subtitle band
EMPTY_LIMIT = 0.30  # largest empty rectangle, as a share of the stage (good reference frames: ≤ .17)
SPARSE_LIMIT = 0.06  # graphics cover less than this share of the stage (good reference frames: ≥ .09)
HOLLOW_LIMIT = 0.04  # share of the inner 70% of a large subject that has drawn detail (empty box: 0; bar chart: .07)
BOX_LIMIT = (
    0.65  # a declared subject box larger than this share of the stage is not a subject
)


def _grid(ink, key="bits"):
    cols, rows, bits = ink["cols"], ink["rows"], ink.get(key) or ink["bits"]
    return [[bits[r * cols + q] == "1" for q in range(cols)] for r in range(rows)], ink[
        "cell"
    ]


def _text_cells(labels, cell, cols, rows):
    occupied = set()
    for lx in labels or []:
        b = lx.get("bounds")
        if not b or lx.get("role") == "caption" or (lx.get("alpha") or 0) < 0.5:
            continue
        for r in range(max(0, int(b[1] // cell)), min(rows, int(b[3] // cell) + 1)):
            for q in range(max(0, int(b[0] // cell)), min(cols, int(b[2] // cell) + 1)):
                occupied.add((r, q))
    return occupied


def _largest_empty(free):
    """Largest all-True rectangle in a boolean matrix (histogram method): (area, r0, q0, r1, q1)."""
    best = (0, 0, 0, 0, 0)
    heights = [0] * (len(free[0]) if free else 0)
    for r, row in enumerate(free):
        heights = [h + 1 if f else 0 for h, f in zip(heights, row)]
        stack = []
        for q in range(len(heights) + 1):
            h = heights[q] if q < len(heights) else 0
            start = q
            while stack and stack[-1][1] >= h:
                start, hh = stack.pop()
                area = hh * (q - start)
                if area > best[0]:
                    best = (area, r - hh + 1, start, r, q - 1)
            stack.append((start, h))
    return best


def composition(state):
    """Measured composition of one key frame: a 16×9 picture of where things are, how much of the
    stage is drawn, the largest empty area, and how filled each declared subject is."""
    ink = state.get("ink")
    if not ink:
        return None
    grid, cell = _grid(ink)
    rows, cols = len(grid), len(grid[0])
    detail, _ = _grid(ink, "edges")
    text = _text_cells(state.get("labels"), cell, cols, rows)
    r0, r1 = STAGE_PX[1] // cell, STAGE_PX[3] // cell
    q0, q1 = STAGE_PX[0] // cell, STAGE_PX[2] // cell
    stage = [[grid[r][q] for q in range(q0, q1)] for r in range(r0, r1)]
    stage_cells = (r1 - r0) * (q1 - q0)
    drawn = sum(map(sum, stage))
    free = [
        [not grid[r][q] and (r, q) not in text for q in range(q0, q1)]
        for r in range(r0, r1)
    ]
    area, er0, eq0, er1, eq1 = _largest_empty(free)
    picture = []
    for R in range(9):
        line = ""
        for Q in range(16):
            ys, xs = (
                range(R * rows // 9, (R + 1) * rows // 9),
                range(Q * cols // 16, (Q + 1) * cols // 16),
            )
            n = sum(grid[y][x] for y in ys for x in xs)
            t = sum((y, x) in text for y in ys for x in xs)
            line += (
                "█"
                if n >= 0.12 * len(ys) * len(xs)
                else ("▒" if n or t >= 0.25 * len(ys) * len(xs) else "·")
            )
        picture.append(line)
    subjects = []
    for c in state.get("checks") or []:
        if c.get("kind") != "subject":
            continue
        box = c.get("drawn") or c.get("own")
        row = {
            "name": c.get("name"),
            "mode": c.get("mode", "box"),
            "stage_fraction": c.get("stage_fraction"),
        }
        if c.get("mode", "box") == "box" and c.get("declared"):
            d = c["declared"]
            dx = max(0, min(d[2], STAGE_PX[2]) - max(d[0], STAGE_PX[0]))
            dy = max(0, min(d[3], STAGE_PX[3]) - max(d[1], STAGE_PX[1]))
            row["declared_fraction"] = round(
                dx * dy / ((STAGE_PX[2] - STAGE_PX[0]) * (STAGE_PX[3] - STAGE_PX[1])), 3
            )
        if box:
            b0, b1 = max(0, int(box[1] // cell)), min(rows, int(box[3] // cell) + 1)
            a0, a1 = max(0, int(box[0] // cell)), min(cols, int(box[2] // cell) + 1)
            n = max(1, (b1 - b0) * (a1 - a0))
            row["density"] = round(
                sum(detail[y][x] for y in range(b0, b1) for x in range(a0, a1)) / n, 3
            )
            # Interior: the middle 70% of the subject's box, so a frame or outline around nothing does not count.
            h, w = b1 - b0, a1 - a0
            i0, i1, j0, j1 = (
                b0 + int(h * 0.15),
                b1 - int(h * 0.15),
                a0 + int(w * 0.15),
                a1 - int(w * 0.15),
            )
            m = max(1, (i1 - i0) * (j1 - j0))
            row["interior"] = round(
                sum(detail[y][x] for y in range(i0, i1) for x in range(j0, j1)) / m, 3
            )
        subjects.append(row)
    return {
        "picture": picture,
        "stage_drawn": round(drawn / stage_cells, 3),
        "largest_empty": {
            "fraction": round(area / stage_cells, 3),
            "box": [
                (q0 + eq0) * cell,
                (r0 + er0) * cell,
                (q0 + eq1 + 1) * cell,
                (r0 + er1 + 1) * cell,
            ]
            if area
            else None,
        },
        "subjects": subjects,
    }


def composition_issues(states):
    """Stage mostly empty, a hollow subject (a big box with little drawn inside), a subject box that is the whole stage."""
    rows = [
        (st.get("seconds"), st.get("composition"))
        for st in states or []
        if st.get("composition")
    ]
    if not rows:
        return []
    issues = []
    half = len(rows) / 2
    empty = [
        (t, c)
        for t, c in rows
        if c.get("largest_empty", {}).get("fraction", 0) > EMPTY_LIMIT
    ]
    if len(empty) > half:
        t, c = max(empty, key=lambda x: x[1]["largest_empty"]["fraction"])
        issues.append(
            {
                "kind": "stage_mostly_empty",
                "text": "(stage)",
                "seconds": t,
                "fraction": c["largest_empty"]["fraction"],
                "evidence": f"On {len(empty)} of {len(rows)} key frames a single empty area covers more than {EMPTY_LIMIT:.0%} of the stage; "
                f"at {t}s the measured empty box is {c['largest_empty'].get('box')} ({c['largest_empty']['fraction']:.0%} of the stage). "
                "Draw the main subject larger (A.layout regions, {fit: region} on components) or move content into that area. "
                "Picture of the frame (█ drawn, ▒ text or light drawing, · empty):\n"
                + "\n".join(c.get("picture") or []),
            }
        )
    sparse = [
        (t, c)
        for t, c in rows
        if c.get("stage_drawn") is not None and c["stage_drawn"] < SPARSE_LIMIT
    ]
    if len(sparse) > half:
        t, c = min(sparse, key=lambda x: x[1]["stage_drawn"])
        issues.append(
            {
                "kind": "stage_sparse",
                "text": "(stage)",
                "seconds": t,
                "stage_drawn": c["stage_drawn"],
                "evidence": f"On {len(sparse)} of {len(rows)} key frames the graphics cover less than {SPARSE_LIMIT:.0%} of the stage (at {t}s: {c['stage_drawn']:.0%}): "
                "This measures ink coverage, not teaching quality or whether the figure is an empty container. "
                "Judge the actual relationship and readability in the images; do not add fill, grid lines or text merely to increase coverage. "
                "Picture (█ drawn, ▒ text or light drawing, · empty):\n"
                + "\n".join(c.get("picture") or []),
            }
        )
    hollow = [
        (t, s)
        for t, c in rows
        for s in c.get("subjects") or []
        if (s.get("stage_fraction") or 0) >= 0.15
        and s.get("interior") is not None
        and s["interior"] < HOLLOW_LIMIT
    ]
    if len(hollow) > half:
        t, s = min(hollow, key=lambda x: x[1]["interior"])
        issues.append(
            {
                "kind": "subject_hollow",
                "text": s.get("name", "(subject)"),
                "seconds": t,
                "density": s.get("density"),
                "evidence": f'"{s.get("name", "(subject)")}" spans {s["stage_fraction"]:.0%} of the stage but only {s["interior"]:.0%} of its inner area has any drawn detail: '
                "This is a sparse-interior measurement, not proof that the subject is an empty container. "
                "The image reviewer must identify a visible teaching/readability defect before requiring a fix.",
            }
        )
    big = [
        (t, s)
        for t, c in rows
        for s in c.get("subjects") or []
        if s.get("mode") == "box" and (s.get("declared_fraction") or 0) > BOX_LIMIT
    ]
    if big:
        t, s = big[0]
        issues.append(
            {
                "kind": "subject_box_too_large",
                "text": s["name"],
                "seconds": t,
                "declared_fraction": s["declared_fraction"],
                "evidence": f'The A.subject box for "{s["name"]}" covers {s["declared_fraction"]:.0%} of the stage, so everything on screen counts as the subject. '
                'Declare only the main object: A.subject(ctx, "name", () => { draw it here }) measures exactly what that function draws.',
            }
        )
    from .findings import normalize

    return normalize(issues)


def composition_summary(states):
    """For render_preview: what the frame looks like, in numbers and a 16×9 picture, per key frame."""
    out = []
    for st in states or []:
        c = st.get("composition")
        if not c:
            continue
        out.append(
            {
                "seconds": st.get("seconds"),
                "picture": c["picture"],
                "stage_drawn": c["stage_drawn"],
                "largest_empty": c["largest_empty"],
                "subjects": [
                    {k: v for k, v in s.items() if v is not None} for s in c["subjects"]
                ],
            }
        )
    return out


def duplicate_labels(states):
    """The same word or token visible two or more times on one key frame (stale copies, a row drawn twice).

    Copies are counted per style (role, size, alignment): a stale copy or a twice-drawn row comes from the same
    code and looks the same, while a legend or side panel that names the same thing (a point labelled
    "dsh" on a chart and "dsh" heading its note on the right) is styled differently and is intended.
    Admin review 11-05: the style-blind version flagged exactly that legend case.
    """
    issues = []
    seen = set()
    for st in states or []:
        counts = {}
        for lx in st.get("labels") or []:
            t = str(lx.get("text") or "").strip()
            if (
                lx.get("role")
                in ("caption", "readout", "readout_label", "tick", "eyebrow", "math")
                or (lx.get("alpha") or 0) < 0.5
            ):
                continue
            if len(t) < 2 or re.fullmatch(r"[\d.,%+\-−×/ ]+", t):
                continue  # numbers and ticks repeat legitimately
            style = (
                lx.get("role") or "text",
                round(float(lx.get("size") or 0)),
                lx.get("align") or "left",
            )
            counts[(t, style)] = counts.get((t, style), 0) + 1
        dup = sorted({t for (t, _), n in counts.items() if n >= 2})
        if len(dup) >= 2 and tuple(dup) not in seen:
            seen.add(tuple(dup))
            issues.append(
                {
                    "kind": "duplicate_labels",
                    "text": " / ".join(dup[:6]),
                    "seconds": st.get("seconds"),
                    "evidence": f"At {st.get('seconds')}s these labels are on screen more than once in the same style: {', '.join(dup[:8])}. "
                    "An earlier stage was left behind or a row was drawn twice. Fade out the old copy (or move the same element) "
                    "instead of drawing a new one next to it.",
                }
            )
    return issues
