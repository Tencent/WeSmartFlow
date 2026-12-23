"""The evidence pack: what a reviewer or helper that looks at the pictures also gets, so it can point at code.

Before (11-04): whoever saw the frames (correctness review, aesthetic review, the eyes) saw no code, and the
author who writes the code saw no frames. A reviewer could say "the parts do not touch" but not which line
draws them or where they are. The pack adds, for the version under review:
  - the shot source with line numbers;
  - the scene record at each review moment: each component call (source line, drawn box, returned points)
    and each group of raw drawing, plus the point/box relations derived from it (checks/relations.py).
It is evidence for locating problems; judgements stay with the pictures. Subject-free by construction.
"""

from __future__ import annotations

from ..checks.relations import objects, relations

SOURCE_LINES = 420
OBJECTS_PER_FRAME = 26
RELATIONS_PER_FRAME = 8


def numbered(source, limit=SOURCE_LINES):
    rows = (source or "").splitlines()
    width = len(str(min(len(rows), limit)))
    out = [f"{i:>{width}}| {line}" for i, line in enumerate(rows[:limit], 1)]
    if len(rows) > limit:
        out.append(f"… ({len(rows) - limit} more lines)")
    return "\n".join(out)


def _box(b):
    return f"[{b[0]},{b[1]}→{b[2]},{b[3]}]"


def _points(row):
    pts = row.get("points") or {}
    parts = []
    for key, value in pts.items():
        if key == "box":
            continue
        if value and isinstance(value[0], (int, float)):
            parts.append(f"{key}({value[0]},{value[1]})")
        elif value:
            parts.append(f"{key}[{len(value)}]")
    return " ".join(parts[:5])


def scene_text(
    states, source=None, *, per_frame=OBJECTS_PER_FRAME, with_relations=True
):
    """One block per review moment: the recorded objects (largest first) and their relations."""
    blocks = []
    for st in states or []:
        objs = objects(st, source)
        if not objs:
            continue
        head = f"t={st.get('seconds')}s" + (
            f"（关键帧：{st.get('key_frame')}）" if st.get("key_frame") else ""
        )
        ordered = sorted(
            objs,
            key=lambda o: -((o["box"][2] - o["box"][0]) * (o["box"][3] - o["box"][1])),
        )[:per_frame]
        ordered.sort(key=lambda o: o.get("line") or 0)
        lines = [head] + [
            f"  {o['name']} box{_box(o['box'])}"
            + (f" {_points(o)}" if o.get("points") else "")
            for o in ordered
        ]
        if len(objs) > per_frame:
            lines.append(f"  …另有 {len(objs) - per_frame} 个较小的对象")
        if with_relations:
            rel = [r["text"] for r in relations(objs) if r["kind"] == "point_at"][
                :RELATIONS_PER_FRAME
            ]
            if rel:
                lines.append("  关系：" + "；".join(rel))
        blocks.append("\n".join(lines))
    return "\n".join(blocks)


def pack(source, states, *, with_source=True, calculation_source=None):
    """The text appended to a reviewer's or helper's prompt (images stay the primary evidence)."""
    parts = [
        "【证据包：本版源码与画面记录】画布 1280×720，坐标单位为像素，原点在左上角。画面记录由渲染程序在每个关键帧测得："
        "每个组件调用来自哪一行（L 行号）、实际画出的外框 box[x0,y0→x1,y1]、它返回的点（如 tip、end、mid、joints）；"
        "“raw drawing L a–b” 是作者直接用 ctx 画的一组图形（括号里是作者在那段代码上方写的注释）。"
        "判断以图片为准；记录用来定位：指出问题时请写明对应的行号和像素位置，告诉作者改哪一行、改成什么。"
        "只有在图片上看得出来的问题才能作为 blocker：不能只凭记录里的数字判（例如两物相差几个像素、间隙或重叠小于约 12 px，成片里看不出来，不算问题）。"
    ]
    scene = scene_text(states, source)
    if scene:
        parts.append("画面记录：\n" + scene)
    arrows = []
    for frame in states or []:
        directions = []
        for name, entity in (frame.get("geometry") or {}).items():
            if entity.get("type") != "arrow" or entity.get("alpha", 0) < 0.95:
                continue
            start, tip = entity["points"]
            dx, dy = (tip[i] - start[i] for i in range(2))
            directions.append(f"{name}: Δx={dx:+.1f}px, Δy={dy:+.1f}px")
        if directions:
            arrows.append(f"{frame['seconds']:g}s " + "，".join(directions[:8]))
    if arrows:
        parts.append(
            "原点在左上，x 向右为正，y 向下为正。以下是实际箭头尖减起点的位移，"
            "方向判断以物理模型与约束轨迹为准。沿曲线返回时，切线方向和指向终点的直线方向可以不同。\n"
            + "\n".join(arrows)
        )
    models = [
        {
            "seconds": st.get("seconds"),
            "models": st.get("models"),
            "bindings": st.get("model_bindings"),
        }
        for st in states or []
        if st.get("models")
    ]
    if models:
        import json

        parts.append(
            "本版实际消耗的数据模型（数值与声明依赖，不是一般定理证明；注意科学定义和公式仍须核查）：\n"
            + json.dumps(models, ensure_ascii=False)[:12000]
        )
    if with_source and source:
        parts.append("本版源码（带行号）：\n" + numbered(source))
    if calculation_source:
        parts.append(
            "本版共同计算的实际源码（与预计算同一份；需核对定义、单位、条件与当前状态，数值一致不自动证明科学正确）：\n"
            + numbered(calculation_source)
        )
    return "\n\n".join(parts)


def aesthetic_evidence(source, states):
    """Frame-local positions and source line numbers for the visual checklist."""
    return scene_text(states, source, per_frame=10, with_relations=False)


def compact_scene(states, source=None, per_frame=14):
    """For the author's render_preview result: the same record, shorter (no relations list per frame)."""
    rows = []
    for st in states or []:
        objs = sorted(
            objects(st, source),
            key=lambda o: -((o["box"][2] - o["box"][0]) * (o["box"][3] - o["box"][1])),
        )[:per_frame]
        if objs:
            rows.append(
                {
                    "seconds": st.get("seconds"),
                    "objects": [
                        f"{o['name']} box{_box(o['box'])}"
                        + (f" {_points(o)}" if o.get("points") else "")
                        for o in objs
                    ],
                }
            )
    return rows
