"""Evidence for readable layouts and non-regressing repairs.

Hard visibility defects come from existing measured checks. Close text groups
are advisory evidence: a dense table or formula may be intentional. This does
not assign taste from an arbitrary word-count threshold or certify content.
"""

from __future__ import annotations

import math

BLOCKING = frozenset(
    {
        "text_collision",
        "text_masks_graphics",
        "text_low_contrast",
        "text_out_of_bounds",
        "text_too_small",
        "text_faint",
        "text_cut_by_heading_band",
        "graphics_in_heading_band",
        "graphics_in_caption_band",
        "key_frame_in_transition",
        "math_as_plain_text",
        "math_unknown_command",
    }
)


def _key(row):
    names = row.get("texts") or [row.get("text") or row.get("evidence") or ""]
    return (row.get("kind"), tuple(sorted(str(n) for n in names)))


def _crowded(states):
    found = {}
    for state in states:
        rows = []
        for label in state.get("labels") or []:
            text = str(label.get("text") or "").strip()
            box = label.get("bounds")
            if (
                label.get("role") in {"caption", "math", "eyebrow"}
                or label.get("alpha", 1) < 0.85
                or len(text) < 4
                or not box
                or len(box) != 4
                or not all(
                    isinstance(v, (int, float)) and math.isfinite(v) for v in box
                )
                or box[1] < 132
            ):
                continue
            rows.append(label)
        neighbours = {i: set() for i in range(len(rows))}
        for i, a in enumerate(rows):
            aa = a["bounds"]
            for j in range(i):
                b, bb = rows[j], rows[j]["bounds"]
                if a.get("block_id") and a.get("block_id") == b.get("block_id"):
                    continue  # measured multiline block owns its own spacing
                xover = min(aa[2], bb[2]) - max(aa[0], bb[0])
                yover = min(aa[3], bb[3]) - max(aa[1], bb[1])
                xgap = max(0, aa[0] - bb[2], bb[0] - aa[2])
                ygap = max(0, aa[1] - bb[3], bb[1] - aa[3])
                clearance = max(6, 0.35 * min(a.get("size", 20), b.get("size", 20)))
                if (xover > 8 and ygap < clearance) or (yover > 6 and xgap < clearance):
                    neighbours[i].add(j)
                    neighbours[j].add(i)
        visited = set()
        for i in range(len(rows)):
            if i in visited:
                continue
            todo, cluster = [i], set()
            while todo:
                k = todo.pop()
                if k in cluster:
                    continue
                cluster.add(k)
                todo.extend(neighbours[k] - cluster)
            visited |= cluster
            if len(cluster) < 3:
                continue
            labels = [rows[k] for k in sorted(cluster)]
            names = tuple(sorted({str(l["text"]) for l in labels}))  # noqa: E741
            if len(names) < 3:
                continue
            found.setdefault(
                names,
                {
                    "texts": list(names),
                    "seconds": state.get("seconds"),
                    "bounds": [
                        min(l["bounds"][0] for l in labels),  # noqa: E741
                        min(l["bounds"][1] for l in labels),  # noqa: E741
                        max(l["bounds"][2] for l in labels),  # noqa: E741
                        max(l["bounds"][3] for l in labels),  # noqa: E741
                    ],
                    "evidence": "至少三组说明文字近距离相邻，缺少阅读间隔。先检查归组与出场顺序；表格/公式请结合图片判断。",
                },
            )
    return list(found.values())[:6]


def report(preview):
    groups = {}
    for row in preview.get("layout_issues") or []:
        key = _key(row)
        if key not in groups:
            groups[key] = {
                "kind": key[0],
                "texts": list(key[1]),
                "evidence": str(row.get("evidence") or "")[:350],
            }
    blockers = [row for row in groups.values() if row["kind"] in BLOCKING]
    line_hits = [row for row in groups.values() if row["kind"] == "text_over_graphics"]
    crowded = _crowded((preview.get("worker") or {}).get("states") or [])
    return {
        "blocking_issues": blockers,
        "line_through_text": line_hits,
        "crowded_groups": crowded,
        "repair_strategy": "restructure"
        if crowded or len(blockers) + len(line_hits) >= 2
        else "local",
        "visibility_clean": not blockers,
        "quality_passed": False,
        "instruction": (
            "先按当前节拍确定一个视觉主角；旧阶段整组退出，标签紧邻所属对象，解释交给字幕。"
            "每块说明文字预留独立区域并按真实字体排版；不缩字、不长期变淡、不用底色遮住图形。"
            "无文字碰撞也可能拥挤，仍须看实际图和动作判断层级与阅读顺序。"
        ),
    }


def compare(before, after):
    old = {(x["kind"], tuple(x["texts"])) for x in before["blocking_issues"]}
    new = {(x["kind"], tuple(x["texts"])) for x in after["blocking_issues"]}
    added = new - old
    return {
        "new_blockers": [{"kind": k, "texts": list(t)} for k, t in sorted(added)],
        "resolved_blocker_groups": len(old - new),
        "accepted_improvement": not added
        and len(new) <= len(old)
        and len(after["line_through_text"]) <= len(before["line_through_text"])
        and len(after["crowded_groups"]) <= len(before["crowded_groups"])
        and (len(new), len(after["line_through_text"]), len(after["crowded_groups"]))
        < (len(old), len(before["line_through_text"]), len(before["crowded_groups"])),
        "content_and_taste_verified": False,
    }


def observe(state, shot_id, preview):
    """Keep a non-regressing measured reference; content/taste remain unverified."""
    current_report = report(preview)
    progress = state.setdefault("layout_progress", {}).setdefault(shot_id, {})
    best = progress.get("best")
    current = {
        "identity": preview["identity"],
        "contact": preview.get("contact"),
        "readability": current_report,
    }
    if best is None:
        progress.update(best=current, stalled=0)
    elif best["identity"] != preview["identity"]:
        delta = compare(best["readability"], current_report)
        progress["comparison_to_best"] = delta
        if delta["accepted_improvement"]:
            progress.update(best=current, stalled=0)
        elif progress.get("last_identity") != preview["identity"]:
            progress["stalled"] = progress.get("stalled", 0) + 1
    progress["last_identity"] = preview["identity"]
    if progress.get("stalled", 0) >= 2:
        current_report["repair_strategy"] = "restructure"
    return {
        **current_report,
        "best_observed_identity": progress["best"]["identity"],
        "comparison_to_best": progress.get("comparison_to_best"),
    }
