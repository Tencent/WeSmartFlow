"""Evidence-only label collision checks; no topic geometry or creative repair."""

from __future__ import annotations
import math
import re


def box(label):
    if label.get("alpha", 1) < 0.15 or not label.get("text"):
        return None
    raw = label.get("bounds")
    if (
        isinstance(raw, list)
        and len(raw) == 4
        and all(isinstance(x, (float, int)) and math.isfinite(x) for x in raw)
    ):
        return raw
    size = label.get("size", 0)
    if size <= 0:
        return None
    width = label.get("width", 0)
    align = label.get("align", "center")
    if not all(
        isinstance(label.get(k), (int, float)) and math.isfinite(label[k])
        for k in ("x", "y")
    ) or not isinstance(width, (int, float)):
        return (
            None  # non-numeric position: the host reports it as an error to the author
        )
    left = label["x"] - (
        width / 2 if align == "center" else width if align in ("right", "end") else 0
    )
    return [left, label["y"] - size * 0.42, left + width, label["y"] + size * 0.42]


def collisions(labels, *, seconds):
    issues = []
    rows = [(row, box(row)) for row in labels]
    for i, (a, aa) in enumerate(rows):
        if aa is None:
            continue
        for b, bb in rows[i + 1 :]:
            if bb is None:
                continue
            # A cross-fade (old label fading out while the new one fades in, opacities adding up to about 1)
            # is a transition, not a collision.
            fa, fb = a.get("alpha", 1), b.get("alpha", 1)
            if fa < 0.97 and fb < 0.97 and fa + fb <= 1.15:
                continue
            x = min(aa[2], bb[2]) - max(aa[0], bb[0])
            y = min(aa[3], bb[3]) - max(aa[1], bb[1])
            if x > 2 and y > 2:
                sources = [a.get("source_line"), b.get("source_line")]
                sites = " and ".join(f"L{line}" for line in sources if line)
                evidence = f"Visible text ink bounds intersect by {x:.0f}×{y:.0f}px"
                if sites:
                    evidence += f" at {sites}"
                evidence += (
                    f" ({fa:.0%} and {fb:.0%} opacity). If these are successive values in one readout, "
                    "use one shared clock and retire the old value before showing the new one. "
                    "If both belong in the same beat, give them separate space."
                )
                issues.append(
                    {
                        "kind": "text_collision",
                        "seconds": seconds,
                        "texts": [a["text"], b["text"]],
                        "bounds": [aa, bb],
                        "source_lines": sources,
                        "object_ids": [a.get("object_id"), b.get("object_id")],
                        "opacities": [fa, fb],
                        "intersection": [x, y],
                        "evidence": evidence,
                    }
                )
    return issues


SIDES = (("left", 0, -1), ("top", 1, -1), ("right", 2, 1), ("bottom", 3, 1))


def outside(bounds, safe, role):
    """Say which edges of the measured ink box cross the safe area, and by how much."""
    over = [
        f"{name} by {round((bounds[i] - safe[i]) * sign)}px"
        for name, i, sign in SIDES
        if (bounds[i] - safe[i]) * sign > 0
    ]
    room = f"{round(safe[2] - safe[0])}x{round(safe[3] - safe[1])}px"
    return (
        f"Measured ink box {[round(v) for v in bounds]} of this {role} label crosses the {role} safe area {safe} on the "
        + ", ".join(over)
        + f". Move it inward by at least that much, or shorten/wrap it; the whole box must fit inside {room}. "
        "Text drawn with right/end alignment extends left of x; centered text extends half its width each way."
    )


def cut_by_heading(labels, *, seconds, band=(124, 132)):
    """Text that straddles the stage top while a title is drawn: the title-band guard repaints everything above the
    stage before the frame is saved, so the film shows only the lower half of that text (11-10 daily course s5:
    the 「污染」「难度」 tokens; replay of 391 kept shots: 20 hits, all visibly cut). graphics_in_heading_band is soft
    because a figure cut at the stage edge can still read; cut text cannot, so this one blocks."""

    def heading(row):
        if row.get("isHeading"):
            return True
        b = row.get("bounds") or [0, 0, 0, 0]
        return row.get("role") == "eyebrow" or (
            b[0] <= 86 and b[3] <= band[0] and (row.get("size") or 0) >= 26
        )

    if not any(heading(row) for row in labels):
        return []
    out = []
    for row in labels:
        b = row.get("bounds")
        if (
            not b
            or heading(row)
            or row.get("role") == "caption"
            or row.get("alpha", 1) < 0.3
        ):
            continue
        if b[1] < band[1]:
            out.append(
                {
                    "kind": "text_cut_by_heading_band",
                    "seconds": seconds,
                    "text": row.get("text"),
                    "bounds": b,
                    "evidence": f'"{str(row.get("text"))[:30]}" spans y {b[1]:.0f}–{b[3]:.0f}; everything above y {band[1]} is repainted '
                    f"with the title band, so the film hides or slices it. Move it down into the stage (top y 132) "
                    f"or shrink the figure it belongs to.",
                }
            )
    return out


def inspect_layout(labels, *, seconds, standard, include_collisions=True):
    """Check actual transformed ink at every sampled clock, including fades."""
    issues = collisions(labels, seconds=seconds) if include_collisions else []
    issues.extend(cut_by_heading(labels, seconds=seconds))
    for label in labels:
        # Formulas written as program text (ε^(-d), x_1, \frac) look unfinished: typeset them with A.math.
        if (
            label.get("role") not in ("caption", "math")
            and label.get("alpha", 1) >= 0.15
            and re.search(
                r"\^|_\{|_[0-9A-Za-z]\b|\\[a-zA-Z]+", str(label.get("text", ""))
            )
        ):
            issues.append(
                {
                    "kind": "math_as_plain_text",
                    "seconds": seconds,
                    "text": label["text"],
                    "evidence": "This label writes a formula as program text (^, _ or a backslash command), so exponents and indexes float or show as symbols. "
                    'Typeset it with A.math(ctx, "N(\\varepsilon) \\approx \\varepsilon^{-d}", x, y, size, color, align).',
                }
            )
    for label in labels:
        bounds = box(label)
        if bounds is None:
            continue
        role = "caption" if label.get("role") == "caption" else "scene"
        safe = standard["composition"][role + "_bounds"]
        if any(
            (
                bounds[0] < safe[0],
                bounds[1] < safe[1],
                bounds[2] > safe[2],
                bounds[3] > safe[3],
            )
        ):
            issues.append(
                {
                    "kind": "text_out_of_bounds",
                    "seconds": seconds,
                    "text": label["text"],
                    "bounds": bounds,
                    "safe_bounds": safe,
                    "role": role,
                    "evidence": outside(bounds, safe, role),
                }
            )
        # A label's declared font size cannot prove on-screen legibility after a
        # Canvas scale. The host also records the actual transform scale.
        size = label.get("size", 0) * label.get("scale", 1)
        minimum = (
            standard["type"].get(
                "caption_" + label.get("language", ""), standard["type"]["note_min"]
            )
            if role == "caption"
            # Small-caps eyebrows and readout labels are deliberately small, set in wide tracking.
            else standard["type"].get(
                "min_" + str(label.get("role")), standard["type"]["note_min"]
            )
        )
        if label.get("role") == "math" and label.get("unknown"):
            issues.append(
                {
                    "kind": "math_unknown_command",
                    "seconds": seconds,
                    "text": label["text"],
                    "commands": label["unknown"],
                    "evidence": "A.math does not know "
                    + ", ".join("\\" + c for c in label["unknown"])
                    + "; it would print the name as text. Use a supported command or type the symbol itself (e.g. ≫, x̄).",
                }
            )
        if size < minimum - 0.01:
            issues.append(
                {
                    "kind": "text_too_small",
                    "seconds": seconds,
                    "text": label["text"],
                    "effective_size": size,
                    "minimum": minimum,
                }
            )
    return issues


UNDERLAY_FRACTION = 0.015
UNDERLAY_PIXELS = 24
FAINT_ALPHA = (0.05, 0.6)
FAINT_SECONDS = 1.0


def summarize(rows, kind, evidence):
    """One issue per label drawing site and text, with the worst sampled frame."""
    grouped = {}
    for row in rows:
        source_line = row.get("source_line")
        object_id = row.get("object_id")
        item = grouped.setdefault(
            (row["text"], source_line, object_id),
            {
                "kind": kind,
                "text": row["text"],
                "first_seconds": row["seconds"],
                "last_seconds": row["seconds"],
                "samples": 0,
                "worst": 0,
                "worst_seconds": row["seconds"],
                "bounds": row.get("bounds"),
                **({"source_line": source_line} if source_line is not None else {}),
                **({"object_id": object_id} if object_id else {}),
            },
        )
        item["first_seconds"] = min(item["first_seconds"], row["seconds"])
        item["last_seconds"] = max(item["last_seconds"], row["seconds"])
        item["samples"] += 1
        if row["value"] > item["worst"]:
            item.update(
                worst=row["value"],
                worst_seconds=row["seconds"],
                bounds=row.get("bounds"),
            )
    return [
        {**item, "worst": round(item["worst"], 3), "evidence": evidence}
        for item in grouped.values()
    ]


def text_over_graphics(samples):
    """samples: [(seconds,[underlay rows])]. Drawn edges crossing visible label ink."""
    hits = [
        {
            "text": row["text"],
            "seconds": seconds,
            "value": row["edge_fraction"],
            "bounds": row["bounds"],
            "source_line": row.get("source_line"),
            "object_id": row.get("object_id"),
        }
        for seconds, rows in samples
        for row in rows
        if row["edge_fraction"] >= UNDERLAY_FRACTION
        and row["edge_pixels"] >= UNDERLAY_PIXELS
    ]
    return summarize(
        hits,
        "text_over_graphics",
        "Drawn lines/outlines cross this label's ink box (worst = fraction of edge pixels). Move the label to clear space or use a leader line.",
    )


def text_masks_graphics(samples):
    """samples: [(seconds,[underlay rows])]. A line stops at both sides of a label: it was painted over."""
    hits = [
        {
            "text": row["text"],
            "seconds": seconds,
            "value": 1.0,
            "bounds": row["bounds"],
            "source_line": row.get("source_line"),
            "object_id": row.get("object_id"),
        }
        for seconds, rows in samples
        for row in rows
        if row.get("masks_graphics")
    ]
    return summarize(
        hits,
        "text_masks_graphics",
        "A drawn line runs into this label from both sides and stops at its edges: a backing box or halo behind the text is covering the drawing. "
        "Do not paint boxes or halos under labels; place the label in clear space next to the object (or use a short leader line).",
    )


def attribute_label_ink(issue, primitives, *, limit=3):
    """Locate candidate drawing lines for a pixel-confirmed underlay finding."""
    label = issue.get("bounds")
    if not label:
        return
    candidates = {}
    left, top, right, bottom = label
    for primitive in primitives:
        bounds = primitive.get("box")
        line = primitive.get("line")
        if not bounds or not line or primitive.get("alpha", 1) < 0.15:
            continue
        x0, y0, x1, y1 = bounds
        pad = max(1, primitive.get("width", 0) / 2)
        w = min(right, x1 + pad) - max(left, x0 - pad)
        h = min(bottom, y1 + pad) - max(top, y0 - pad)
        if w <= 0 or h <= 0:
            continue
        op = primitive["op"]
        # A rectangle whose interior contains the entire label contributes no edge there.
        if (
            op == "rect"
            and x0 + pad < left
            and y0 + pad < top
            and x1 - pad > right
            and y1 - pad > bottom
        ):
            continue
        prior = candidates.get(line)
        if prior is None or w * h > prior[0]:
            candidates[line] = (
                w * h,
                {"line": line, "primitive": op, "bounds": [round(v) for v in bounds]},
            )
    if issue.get("source_line"):
        issue["evidence"] += f" Label source L{issue['source_line']}."
    if candidates:
        ranked = sorted(candidates.values(), key=lambda row: -row[0])
        issue["source_candidates"] = [row for _, row in ranked[:limit]]
        named = ", ".join(
            f"L{row['line']} {row['primitive']}" for row in issue["source_candidates"]
        )
        issue["evidence"] += (
            f" At {issue['worst_seconds']:g}s, nearby drawing candidates: {named}."
        )


def faint_text(samples):
    """samples: [(seconds,[labels])]. Scene text held at low opacity, not a short fade."""
    spans = {}
    for seconds, labels in samples:
        seen = set()
        for label in labels:
            if label.get("role") == "caption" or not label.get("text"):
                continue
            alpha = label.get("alpha", 1)
            if FAINT_ALPHA[0] <= alpha < FAINT_ALPHA[1]:
                seen.add(label["text"])
                span = spans.setdefault(label["text"], [])
                if not span or span[-1]["open"] is False:
                    span.append(
                        {"start": seconds, "end": seconds, "open": True, "alpha": alpha}
                    )
                span[-1].update(end=seconds, alpha=min(span[-1]["alpha"], alpha))
        for text, span in spans.items():
            if text not in seen and span and span[-1]["open"]:
                span[-1]["open"] = False
    issues = []
    for text, rows in spans.items():
        for row in rows:
            if row["end"] - row["start"] >= FAINT_SECONDS:
                issues.append(
                    {
                        "kind": "text_faint",
                        "text": text,
                        "first_seconds": row["start"],
                        "last_seconds": row["end"],
                        "worst": round(row["alpha"], 3),
                        "evidence": "Scene text stays at low opacity for over a second; it is visible but hard to read. Show it fully or remove it.",
                    }
                )
    return issues


CONTRAST_MIN = 3.0


def _channel(v):
    v /= 255
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def color_luminance(value):
    """Relative luminance and own alpha of a Canvas fillStyle string, or None."""
    if not isinstance(value, str):
        return None
    value = value.strip().lower()
    try:
        if value.startswith("#"):
            h = value[1:]
            if len(h) in (3, 4):
                h = "".join(ch * 2 for ch in h)
            if len(h) not in (6, 8):
                return None
            r, g, b = (int(h[i : i + 2], 16) for i in (0, 2, 4))
            a = int(h[6:8], 16) / 255 if len(h) == 8 else 1
        elif value.startswith("rgb"):
            parts = [
                x.strip()
                for x in value[value.index("(") + 1 : value.rindex(")")]
                .replace("/", ",")
                .split(",")
                if x.strip()
            ]
            r, g, b = (float(x) for x in parts[:3])
            a = float(parts[3]) if len(parts) > 3 else 1
        else:
            return None
    except (ValueError, IndexError):
        return None
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b), a


def contrast(a, b):
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


def low_contrast(samples):
    """samples: [(seconds,[underlay rows])]. Opaque-enough scene text whose colour
    is too close to what is drawn behind it (e.g. light blue on blue sky). Text
    held at low opacity is reported by faint_text instead."""
    hits = {}
    for seconds, rows in samples:
        for row in rows:
            parsed = color_luminance(row.get("color"))
            background = row.get("background_luminance")
            if parsed is None or background is None:
                continue
            ink, own = parsed
            alpha = row.get("alpha", 1) * own
            if alpha < FAINT_ALPHA[1]:
                continue
            ratio = contrast(alpha * ink + (1 - alpha) * background, background)
            if ratio < CONTRAST_MIN:
                item = hits.setdefault(
                    row["text"],
                    {
                        "kind": "text_low_contrast",
                        "text": row["text"],
                        "first_seconds": seconds,
                        "last_seconds": seconds,
                        "samples": 0,
                        "worst": ratio,
                        "bounds": row.get("bounds"),
                        "color": row.get("color"),
                    },
                )
                item["first_seconds"] = min(item["first_seconds"], seconds)
                item["last_seconds"] = max(item["last_seconds"], seconds)
                item["samples"] += 1
                if ratio <= item["worst"]:
                    item.update(worst=ratio, bounds=row.get("bounds"))
    return [
        {
            **item,
            "worst": round(item["worst"], 2),
            "evidence": f"Text colour {item['color']} against what is drawn behind it has contrast {round(item['worst'], 2)}:1 "
            f"(minimum {CONTRAST_MIN}:1) for {item['last_seconds'] - item['first_seconds']:.2f}s. It is hard to read. "
            "Use a colour much lighter or darker than the background there, or move the label onto calmer ground.",
        }
        for item in hits.values()
        if item["last_seconds"] - item["first_seconds"] >= FAINT_SECONDS
    ]


def heading_band(rows, threshold=40):
    """Graphics drawn into the title band (the probe draws without text, so the title itself is not counted)."""
    hits = [(t, r) for t, r in rows if r and r.get("edges", 0) > threshold]
    if not hits:
        return []
    t, r = hits[0]
    return [
        {
            "kind": "graphics_in_heading_band",
            "seconds": t,
            "text": "(graphics)",
            "probe_bounds": [r["span"][0], 40, r["span"][1] + 1, 124],
            "times": [round(x, 2) for x, _ in hits[:8]],
            "evidence": f"Drawn shapes enter the title band (y 40–124, x {r['span'][0]}–{r['span'][1]}) at {len(hits)} sampled times from {t}s; "
            "the title area belongs to A.heading; in the film the figure is cut off at the stage top (y 128). Keep figures inside A.REGION.stage / side / full (top y 132): move or scale the figure down (A.robotArm / A.figure: use {fit: region} instead of scale). A curve or shape drawn in plane coordinates is clipped to the plane when drawn with pl.curve(f) or inside pl.clip(() => { ... }) (A.vector / A.polygon / A.segment with {plane} and A.plot are clipped already).",
        }
    ]


def caption_band(rows, threshold=60):
    """Graphics drawn below the stage into the subtitle band (the probe draws without text or subtitles)."""
    hits = [(t, r) for t, r in rows if r and r.get("edges", 0) > threshold]
    if not hits:
        return []
    t, r = hits[0]
    return [
        {
            "kind": "graphics_in_caption_band",
            "seconds": t,
            "text": "(graphics)",
            "probe_bounds": [r["span"][0], r["top"], r["span"][1] + 1, 700],
            "times": [round(x, 2) for x, _ in hits[:8]],
            "evidence": f"Drawn shapes run below the stage into the subtitle band (from y {r.get('top')}, x {r['span'][0]}–{r['span'][1]}) at {len(hits)} sampled times from {t}s; "
            "the band fades them out and the subtitles sit on top. Keep figures above y 544 (A.REGION.stage / side / full bottom): "
            "shrink or move the figure up, or use {fit: region}. A curve or shape drawn in plane coordinates is clipped to the plane when drawn with pl.curve(f) or inside pl.clip(() => { ... }) (A.vector / A.polygon / A.segment with {plane} and A.plot are clipped already).",
        }
    ]


def attribute_band_ink(issue, scene, *, limit=3):
    """Locate source candidates for a pixel-confirmed intrusion."""
    x0, y0, x1, y1 = issue["probe_bounds"]
    candidates = []
    for obj in (scene or {}).get("objects", []):
        bounds = obj.get("box")
        line = obj.get("line")
        if (
            not bounds
            or not line
            or not (
                bounds[0] < x1 and bounds[2] > x0 and bounds[1] < y1 and bounds[3] > y0
            )
        ):
            continue
        endpoint = (obj.get("points") or {}).get("end")
        tip_in_band = bool(
            endpoint and x0 - 2 <= endpoint[0] <= x1 + 2 and y0 <= endpoint[1] <= y1
        )
        candidates.append(
            (
                not tip_in_band,
                {
                    "line": line,
                    "component": obj["component"],
                    "bounds": bounds,
                    **({"endpoint": endpoint} if tip_in_band else {}),
                },
            )
        )
    if candidates:
        candidates.sort(key=lambda item: item[0])
        issue["source_candidates"] = [obj for _, obj in candidates[:limit]]
        named = ", ".join(
            f"L{obj['line']} {obj['component']} box={obj['bounds']}"
            + (f" endpoint={obj['endpoint']}" if "endpoint" in obj else "")
            for obj in issue["source_candidates"]
        )
        issue["evidence"] += (
            f" At {issue['seconds']:g}s, check the drawing sites that intersect the detected ink: {named}."
        )


def not_within(rows, tolerance=2):
    """A.within assertions: an item that must sit inside its container at that moment."""
    issues = []
    seen = set()
    for t, checks in rows:
        for c in checks:
            if c.get("kind") != "within":
                continue
            i, k = c["item"], c["container"]
            over = [
                f"{n} by {round(v)}px"
                for n, v in (
                    ("left", k[0] - i[0]),
                    ("top", k[1] - i[1]),
                    ("right", i[2] - k[2]),
                    ("bottom", i[3] - k[3]),
                )
                if v > tolerance
            ]
            if over and c["name"] not in seen:
                seen.add(c["name"])
                issues.append(
                    {
                        "kind": "not_within",
                        "seconds": t,
                        "text": c["name"],
                        "item": [round(v) for v in i],
                        "container": [round(v) for v in k],
                        "evidence": f'"{c["name"]}" must be inside its container at {t}s but sticks out on the '
                        + ", ".join(over)
                        + ". Make the container larger or the item smaller, or move the item fully inside.",
                    }
                )
    return issues
