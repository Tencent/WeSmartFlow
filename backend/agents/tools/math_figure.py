"""Exact figures for knowledge cards: function graphs, geometry and data charts drawn by the program.

Why this exists (11-10, measured on gpt-image-2): an image model draws a parabola that *looks* right while the point it
labels (2, 4) sits at x≈1.5 and the vertex drifts off the origin. A card that teaches with such a picture teaches the
wrong thing. Here the agent describes the figure (functions, points, segments, bars …) and every coordinate is
computed — a point may be given as "on" a function so its y comes from the function, and a tangent's slope is
differentiated numerically, so labels can quote the computed values ({x}, {y}, {slope}).

Rendering: the figure is built as SVG in pure Python, then a separate process screenshots it with headless Chromium
(the same browser the cards and the video agent already depend on) into a PNG, because the mini-program's rich-text
does not display remote SVG reliably.
"""

from __future__ import annotations

import ast
import hashlib
import html
import json
import math
import subprocess
import sys
from pathlib import Path

W, H = 960, 640
PAD_L, PAD_R, PAD_T, PAD_B = 78, 40, 56, 64
FONT = "'PingFang SC','Hiragino Sans GB','Noto Sans CJK SC','Noto Sans SC','Microsoft YaHei','WenQuanYi Micro Hei',sans-serif"
COLORS = {
    "blue": "#2563eb",
    "red": "#dc2626",
    "green": "#16a34a",
    "orange": "#ea580c",
    "purple": "#7c3aed",
    "teal": "#0d9488",
    "gray": "#6b7280",
    "black": "#111827",
}
ORDER = ["blue", "red", "green", "orange", "purple", "teal"]

_FUNCS = {
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "asin": math.asin,
    "acos": math.acos,
    "atan": math.atan,
    "sinh": math.sinh,
    "cosh": math.cosh,
    "tanh": math.tanh,
    "exp": math.exp,
    "log": math.log,
    "ln": math.log,
    "log10": math.log10,
    "log2": math.log2,
    "sqrt": math.sqrt,
    "abs": abs,
    "floor": math.floor,
    "ceil": math.ceil,
}
_CONSTS = {"pi": math.pi, "e": math.e}
_OPS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.Mod, ast.UAdd, ast.USub)


class FigureError(ValueError):
    """The figure description is invalid; the message says what to change."""


def compile_expr(text: str):
    """A safe f(x) from an expression such as "x^2 - 1" or "y = sin(x)/x". Only arithmetic, x, pi, e and math functions."""
    src = str(text or "").strip()
    if "=" in src:
        src = src.split("=", 1)[1]
    src = (
        src.replace("^", "**")
        .replace("×", "*")
        .replace("·", "*")
        .replace("−", "-")
        .strip()
    )
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError as error:
        raise FigureError(
            f'函数表达式写不对："{text}"（{error.msg}）。用 x 作自变量，例如 "x^2 - 1"、"sin(x)/x"、"2*x + 1"。'
        ) from None
    for node in ast.walk(tree):
        if isinstance(
            node, (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Load)
        ) or isinstance(node, _OPS):
            continue
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            continue
        if isinstance(node, ast.Name) and (
            node.id == "x" or node.id in _CONSTS or node.id in _FUNCS
        ):
            continue
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in _FUNCS
            and not node.keywords
        ):
            continue
        raise FigureError(
            f'函数表达式 "{text}" 里有不支持的写法；只能用 x、数字、+ - * / ^、pi、e 和 '
            + "、".join(sorted(_FUNCS))
            + "。"
        )
    code = compile(tree, "<expr>", "eval")

    def f(x: float):
        try:
            y = eval(code, {"__builtins__": {}}, {**_FUNCS, **_CONSTS, "x": x})  # noqa: S307 - AST checked above
            y = float(y)
            return y if math.isfinite(y) else None
        except (ValueError, ZeroDivisionError, OverflowError, TypeError):
            return None

    return f


def _nice(step: float) -> float:
    if step <= 0 or not math.isfinite(step):
        return 1.0
    base = 10 ** math.floor(math.log10(step))
    for m in (1, 2, 2.5, 5, 10):
        if step <= m * base:
            return m * base
    return 10 * base


def _ticks(lo: float, hi: float, target: int = 8) -> list[float]:
    step = _nice((hi - lo) / target)
    start = math.ceil(lo / step - 1e-9) * step
    out, v = [], start
    while v <= hi + 1e-9 and len(out) < 40:
        out.append(round(v, 10))
        v += step
    return out


def _fmt(v: float) -> str:
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v))).replace("-", "−")
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return s.replace("-", "−")


def _num(value, what: str) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise FigureError(f"{what} 必须是数字，收到 {value!r}") from None
    if not math.isfinite(v):
        raise FigureError(f"{what} 必须是有限数字")
    return v


def _pair(value, what: str) -> tuple[float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise FigureError(f"{what} 要写成 [x, y]")
    return _num(value[0], what + "[0]"), _num(value[1], what + "[1]")


class _Plot:
    def __init__(self, x_range, y_range, equal):
        self.x0, self.x1 = x_range
        self.y0, self.y1 = y_range
        self.left, self.right, self.top, self.bottom = (
            PAD_L,
            W - PAD_R,
            PAD_T,
            H - PAD_B,
        )
        if equal:
            # Same scale on both axes: geometry keeps its angles and circles stay round.
            sx = (self.right - self.left) / (self.x1 - self.x0)
            sy = (self.bottom - self.top) / (self.y1 - self.y0)
            s = min(sx, sy)
            cx, cy = (self.left + self.right) / 2, (self.top + self.bottom) / 2
            wpx, hpx = (self.x1 - self.x0) * s, (self.y1 - self.y0) * s
            self.left, self.right, self.top, self.bottom = (
                cx - wpx / 2,
                cx + wpx / 2,
                cy - hpx / 2,
                cy + hpx / 2,
            )

    def px(self, x: float) -> float:
        return self.left + (x - self.x0) / (self.x1 - self.x0) * (
            self.right - self.left
        )

    def py(self, y: float) -> float:
        return self.bottom - (y - self.y0) / (self.y1 - self.y0) * (
            self.bottom - self.top
        )


def _width(s: str, size: float) -> float:
    """Rough rendered width: CJK and full-width glyphs ≈ 1 em, the rest ≈ 0.58 em."""
    return sum(size if ord(ch) > 0x2E7F else size * 0.58 for ch in str(s))


def _text(x, y, s, *, size=20, color="#111827", anchor="start", weight=400, halo=True):
    # Keep every label inside the canvas: a label anchored near an edge is slid inward instead of cut off.
    w = _width(s, size)
    left = x - (w if anchor == "end" else w / 2 if anchor == "middle" else 0)
    shift = max(0.0, 10 - left) - max(0.0, left + w - (W - 10))
    x += shift
    y = min(max(y, size + 4), H - 8)
    s = html.escape(str(s))
    stroke = (
        'stroke="#ffffff" stroke-width="5" stroke-linejoin="round" paint-order="stroke"'
        if halo
        else ""
    )
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{color}" text-anchor="{anchor}" '
        f'font-weight="{weight}" font-family="{FONT}" {stroke}>{s}</text>'
    )


def _place(x, y, position):
    """Label offset from an anchor, in pixels, by side."""
    return {
        "above": (x, y - 14, "middle"),
        "below": (x, y + 28, "middle"),
        "left": (x - 12, y + 6, "end"),
        "right": (x + 12, y + 6, "start"),
        "above-left": (x - 10, y - 12, "end"),
        "above-right": (x + 10, y - 12, "start"),
        "below-left": (x - 10, y + 24, "end"),
        "below-right": (x + 10, y + 24, "start"),
    }.get(position or "below-right", (x + 10, y + 24, "start"))


def _color(value, i=0):
    return COLORS.get(str(value or ""), COLORS[ORDER[i % len(ORDER)]])


def build_svg(spec: dict) -> tuple[str, list[str]]:
    """The figure as an SVG document, and the values the program computed (for the card text to quote)."""
    if not isinstance(spec, dict):
        raise FigureError("图形描述必须是一个对象")
    if spec.get("bars"):
        return _bars(spec)
    notes: list[str] = []
    funcs = []
    for i, row in enumerate(spec.get("functions") or []):
        if not isinstance(row, dict) or not row.get("expr"):
            raise FigureError(
                f'functions[{i}] 需要 expr，例如 {{"expr": "x^2", "label": "y = x²"}}'
            )
        funcs.append((compile_expr(row["expr"]), row))

    def func(index, what):
        try:
            return funcs[int(index)][0]
        except (ValueError, TypeError, IndexError):
            raise FigureError(
                f"{what} 引用的函数序号 {index!r} 不存在（functions 从 0 开始编号）"
            ) from None

    xr = spec.get("x_range")
    if xr is None:
        raise FigureError("请给出 x_range，例如 [-1, 3]")
    x0, x1 = _pair(xr, "x_range")
    if x1 <= x0:
        raise FigureError("x_range 的第二个数要大于第一个")

    # Points: y may be computed from a function, so a point drawn "on the curve" is exactly on it.
    points = []
    for i, row in enumerate(spec.get("points") or []):
        if not isinstance(row, dict):
            raise FigureError(
                f'points[{i}] 要写成 {{"x": 1, "on": 0, "label": "({{x}}, {{y}})"}}'
            )
        x = _num(row.get("x"), f"points[{i}].x")
        if row.get("on") is not None:
            y = func(row["on"], f"points[{i}].on")(x)
            if y is None:
                raise FigureError(f"points[{i}]：函数在 x={_fmt(x)} 处没有定义")
        else:
            y = _num(row.get("y"), f"points[{i}].y（或用 on 指定它在哪个函数上）")
        points.append((x, y, row))

    tangents = []
    for i, row in enumerate(spec.get("tangents") or []):
        f = func(row.get("function", 0), f"tangents[{i}].function")
        x = _num(row.get("x"), f"tangents[{i}].x")
        y = f(x)
        h = 1e-5 * max(1.0, abs(x))
        ya, yb = f(x - h), f(x + h)
        if y is None or ya is None or yb is None:
            raise FigureError(
                f"tangents[{i}]：函数在 x={_fmt(x)} 附近没有定义，画不出切线"
            )
        slope = (yb - ya) / (2 * h)
        if abs(slope - round(slope)) < 1e-6:
            slope = float(round(slope))
        tangents.append((x, y, slope, row))
        notes.append(
            f"切线 x={_fmt(x)}：切点 ({_fmt(x)}, {_fmt(y)})，斜率 {_fmt(slope)}"
        )

    yr = spec.get("y_range")
    if yr is not None:
        y0, y1 = _pair(yr, "y_range")
        if y1 <= y0:
            raise FigureError("y_range 的第二个数要大于第一个")
    else:
        ys = [
            y
            for f, _ in funcs
            for k in range(201)
            if (y := f(x0 + (x1 - x0) * k / 200)) is not None
        ]
        ys += [p[1] for p in points]
        if not ys:
            ys = [0.0, 1.0]
        lo, hi = min(ys), max(ys)
        pad = (hi - lo) * 0.08 or 1.0
        y0, y1 = lo - pad, hi + pad
    plot = _Plot((x0, x1), (y0, y1), bool(spec.get("equal_aspect")))
    parts = [
        f'<rect x="0" y="0" width="{W}" height="{H}" fill="#ffffff"/>',
        f'<clipPath id="area"><rect x="{plot.left:.1f}" y="{plot.top:.1f}" width="{plot.right - plot.left:.1f}" '
        f'height="{plot.bottom - plot.top:.1f}"/></clipPath>',
    ]

    # Grid, axes and tick labels.
    xt, yt = _ticks(x0, x1), _ticks(y0, y1)
    if spec.get("grid", True):
        for v in xt:
            parts.append(
                f'<line x1="{plot.px(v):.1f}" y1="{plot.top:.1f}" x2="{plot.px(v):.1f}" y2="{plot.bottom:.1f}" stroke="#e5e7eb" stroke-width="1"/>'
            )
        for v in yt:
            parts.append(
                f'<line x1="{plot.left:.1f}" y1="{plot.py(v):.1f}" x2="{plot.right:.1f}" y2="{plot.py(v):.1f}" stroke="#e5e7eb" stroke-width="1"/>'
            )
    ax_y = plot.py(0) if y0 <= 0 <= y1 else plot.bottom
    ax_x = plot.px(0) if x0 <= 0 <= x1 else plot.left
    arrow = '<marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#374151"/></marker>'
    parts.append(f"<defs>{arrow}</defs>")
    if spec.get("axes", True):
        parts.append(
            f'<line x1="{plot.left:.1f}" y1="{ax_y:.1f}" x2="{plot.right + 14:.1f}" y2="{ax_y:.1f}" stroke="#374151" stroke-width="1.6" marker-end="url(#arr)"/>'
        )
        parts.append(
            f'<line x1="{ax_x:.1f}" y1="{plot.bottom:.1f}" x2="{ax_x:.1f}" y2="{plot.top - 14:.1f}" stroke="#374151" stroke-width="1.6" marker-end="url(#arr)"/>'
        )
        for v in xt:
            if abs(v) < 1e-12 and x0 < 0 < x1:
                continue
            parts.append(
                _text(
                    plot.px(v),
                    ax_y + 24,
                    _fmt(v),
                    size=16,
                    color="#4b5563",
                    anchor="middle",
                )
            )
        for v in yt:
            if abs(v) < 1e-12 and y0 < 0 < y1:
                continue
            parts.append(
                _text(
                    ax_x - 10,
                    plot.py(v) + 5,
                    _fmt(v),
                    size=16,
                    color="#4b5563",
                    anchor="end",
                )
            )
        if x0 < 0 < x1 and y0 < 0 < y1:
            parts.append(
                _text(ax_x - 10, ax_y + 22, "O", size=16, color="#4b5563", anchor="end")
            )
        parts.append(
            _text(
                plot.right + 16,
                ax_y + 6,
                spec.get("x_label") or "x",
                size=20,
                color="#374151",
                weight=500,
            )
        )
        parts.append(
            _text(
                ax_x + 10,
                plot.top - 16,
                spec.get("y_label") or "y",
                size=20,
                color="#374151",
                weight=500,
            )
        )

    body = []
    # Shaded areas under a curve or between two curves.
    for i, row in enumerate(spec.get("shade") or []):
        f = func(row.get("function", 0), f"shade[{i}].function")
        g = (
            func(row["to_function"], f"shade[{i}].to_function")
            if row.get("to_function") is not None
            else (lambda x: 0.0)
        )
        a, b = (
            _num(row.get("from"), f"shade[{i}].from"),
            _num(row.get("to"), f"shade[{i}].to"),
        )
        xs = [a + (b - a) * k / 200 for k in range(201)]
        top = [(x, f(x)) for x in xs]
        bot = [(x, g(x)) for x in reversed(xs)]
        if any(y is None for _, y in top + bot):
            raise FigureError(
                f"shade[{i}]：区间 [{_fmt(a)}, {_fmt(b)}] 内函数有无定义的点"
            )
        d = (
            "M"
            + " L".join(f"{plot.px(x):.1f},{plot.py(y):.1f}" for x, y in top + bot)
            + " Z"
        )
        c = _color(row.get("color"), i + 2)
        body.append(f'<path d="{d}" fill="{c}" fill-opacity="0.18" stroke="none"/>')
        if row.get("label"):
            mx = (a + b) / 2
            body.append(
                _text(
                    plot.px(mx),
                    plot.py(((f(mx) or 0) + (g(mx) or 0)) / 2) + 6,
                    row["label"],
                    size=18,
                    color=c,
                    anchor="middle",
                )
            )

    # Function curves, broken where undefined or where they jump off the plot.
    span = y1 - y0
    for i, (f, row) in enumerate(funcs):
        a, b = x0, x1
        if row.get("domain"):
            a, b = _pair(row["domain"], f"functions[{i}].domain")
        segs, cur, prev = [], [], None
        for k in range(801):
            x = a + (b - a) * k / 800
            y = f(x)
            if y is None or (prev is not None and abs(y - prev) > span * 3):
                if len(cur) > 1:
                    segs.append(cur)
                cur, prev = [], y
                if y is None:
                    continue
            cur.append((plot.px(x), plot.py(max(y0 - span * 2, min(y1 + span * 2, y)))))
            prev = y
        if len(cur) > 1:
            segs.append(cur)
        c = _color(row.get("color"), i)
        dash = ' stroke-dasharray="8 6"' if row.get("dashed") else ""
        for seg in segs:
            d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in seg)
            body.append(
                f'<path d="{d}" fill="none" stroke="{c}" stroke-width="3"{dash} stroke-linejoin="round" stroke-linecap="round"/>'
            )
        if row.get("label"):
            lx = _num(row.get("label_x", a + (b - a) * 0.82), f"functions[{i}].label_x")
            ly = f(lx)
            if ly is not None and y0 <= ly <= y1:
                tx, ty, anchor = _place(
                    plot.px(lx), plot.py(ly), row.get("label_position") or "above-left"
                )
                body.append(
                    _text(
                        tx,
                        ty,
                        row["label"],
                        size=20,
                        color=c,
                        anchor=anchor,
                        weight=500,
                    )
                )

    for i, (x, y, slope, row) in enumerate(tangents):
        reach = _num(row.get("span", (x1 - x0) * 0.35), f"tangents[{i}].span")
        xa, xb = x - reach, x + reach
        c = _color(row.get("color"), len(funcs) + i)
        body.append(
            f'<line x1="{plot.px(xa):.1f}" y1="{plot.py(y + slope * (xa - x)):.1f}" x2="{plot.px(xb):.1f}" '
            f'y2="{plot.py(y + slope * (xb - x)):.1f}" stroke="{c}" stroke-width="2.6"/>'
        )
        if row.get("label"):
            label = (
                str(row["label"])
                .replace("{slope}", _fmt(slope))
                .replace("{x}", _fmt(x))
                .replace("{y}", _fmt(y))
            )
            tx, ty, anchor = _place(
                plot.px(xb),
                plot.py(y + slope * (xb - x)),
                row.get("label_position") or "right",
            )
            body.append(
                _text(tx, ty, label, size=19, color=c, anchor=anchor, weight=500)
            )

    for i, row in enumerate(spec.get("segments") or []):
        (ax, ay), (bx, by) = (
            _pair(row.get("from"), f"segments[{i}].from"),
            _pair(row.get("to"), f"segments[{i}].to"),
        )
        c = _color(row.get("color") or "gray", i)
        dash = ' stroke-dasharray="7 6"' if row.get("dashed") else ""
        body.append(
            f'<line x1="{plot.px(ax):.1f}" y1="{plot.py(ay):.1f}" x2="{plot.px(bx):.1f}" y2="{plot.py(by):.1f}" stroke="{c}" stroke-width="2.4"{dash}/>'
        )
        if row.get("label"):
            # Off the line along its normal (label_side -1 flips it), so a length label never sits on the stroke.
            sx, sy = plot.px(bx) - plot.px(ax), plot.py(by) - plot.py(ay)
            n = math.hypot(sx, sy) or 1.0
            side = -1.0 if str(row.get("label_side")) == "-1" else 1.0
            nx, ny = -sy / n * 20 * side, sx / n * 20 * side
            body.append(
                _text(
                    (plot.px(ax) + plot.px(bx)) / 2 + nx,
                    (plot.py(ay) + plot.py(by)) / 2 + ny + 7,
                    row["label"],
                    size=18,
                    color=c,
                    anchor="middle",
                )
            )

    for i, row in enumerate(spec.get("polygons") or []):
        pts = [_pair(p, f"polygons[{i}].points") for p in row.get("points") or []]
        if len(pts) < 3:
            raise FigureError(f"polygons[{i}] 至少要 3 个顶点")
        c = _color(row.get("color"), i)
        d = "M" + " L".join(f"{plot.px(x):.1f},{plot.py(y):.1f}" for x, y in pts) + " Z"
        fill = (
            f' fill="{c}" fill-opacity="0.12"'
            if row.get("fill", True)
            else ' fill="none"'
        )
        body.append(
            f'<path d="{d}"{fill} stroke="{c}" stroke-width="2.6" stroke-linejoin="round"/>'
        )
        for j, name in enumerate(row.get("vertex_labels") or []):
            if j < len(pts) and name:
                cx = sum(p[0] for p in pts) / len(pts)
                cy = sum(p[1] for p in pts) / len(pts)
                x, y = pts[j]
                dx, dy = plot.px(x) - plot.px(cx), plot.py(y) - plot.py(cy)
                n = math.hypot(dx, dy) or 1
                body.append(
                    _text(
                        plot.px(x) + dx / n * 20,
                        plot.py(y) + dy / n * 20 + 7,
                        name,
                        size=20,
                        color="#111827",
                        anchor="middle",
                        weight=500,
                    )
                )
        if row.get("label"):
            cx = sum(p[0] for p in pts) / len(pts)
            cy = sum(p[1] for p in pts) / len(pts)
            body.append(
                _text(
                    plot.px(cx),
                    plot.py(cy) + 6,
                    row["label"],
                    size=18,
                    color=c,
                    anchor="middle",
                )
            )

    for i, row in enumerate(spec.get("circles") or []):
        cx, cy = _pair(row.get("center"), f"circles[{i}].center")
        r = _num(row.get("r"), f"circles[{i}].r")
        c = _color(row.get("color"), i)
        rx = abs(plot.px(cx + r) - plot.px(cx))
        ry = abs(plot.py(cy + r) - plot.py(cy))
        body.append(
            f'<ellipse cx="{plot.px(cx):.1f}" cy="{plot.py(cy):.1f}" rx="{rx:.1f}" ry="{ry:.1f}" fill="none" stroke="{c}" stroke-width="2.6"/>'
        )
        if row.get("label"):
            body.append(
                _text(
                    plot.px(cx),
                    plot.py(cy) - ry - 10,
                    row["label"],
                    size=18,
                    color=c,
                    anchor="middle",
                )
            )

    for i, (x, y, row) in enumerate(points):
        c = _color(row.get("color") or "black", i)
        if not (x0 <= x <= x1 and y0 <= y <= y1):
            raise FigureError(
                f"points[{i}] ({_fmt(x)}, {_fmt(y)}) 在画面范围外；放大 x_range / y_range"
            )
        body.append(
            f'<circle cx="{plot.px(x):.1f}" cy="{plot.py(y):.1f}" r="6" fill="{c}" stroke="#ffffff" stroke-width="2"/>'
        )
        if row.get("guides"):
            body.append(
                f'<line x1="{plot.px(x):.1f}" y1="{plot.py(y):.1f}" x2="{plot.px(x):.1f}" y2="{ax_y:.1f}" stroke="#9ca3af" stroke-width="1.4" stroke-dasharray="5 5"/>'
            )
            body.append(
                f'<line x1="{plot.px(x):.1f}" y1="{plot.py(y):.1f}" x2="{ax_x:.1f}" y2="{plot.py(y):.1f}" stroke="#9ca3af" stroke-width="1.4" stroke-dasharray="5 5"/>'
            )
        label = row.get("label")
        if label:
            label = str(label).replace("{x}", _fmt(x)).replace("{y}", _fmt(y))
            tx, ty, anchor = _place(plot.px(x), plot.py(y), row.get("label_position"))
            body.append(_text(tx, ty, label, size=19, color="#111827", anchor=anchor))
        notes.append(
            f"点 {('「' + label + '」') if label else ''} 位于 ({_fmt(x)}, {_fmt(y)})"
        )

    for i, row in enumerate(spec.get("texts") or []):
        x, y = _pair(row.get("at"), f"texts[{i}].at")
        body.append(
            _text(
                plot.px(x),
                plot.py(y),
                row.get("text") or "",
                size=int(row.get("size") or 19),
                color=_color(row.get("color") or "black"),
                anchor=row.get("anchor") or "middle",
            )
        )

    parts.append(
        '<g clip-path="url(#area)">'
        + "".join(b for b in body if "<text" not in b[:6])
        + "</g>"
    )
    parts.append("".join(b for b in body if b.startswith("<text")))
    if spec.get("title"):
        parts.append(
            _text(
                W / 2,
                34,
                spec["title"],
                size=24,
                color="#111827",
                anchor="middle",
                weight=600,
                halo=False,
            )
        )
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">'
        + "".join(parts)
        + "</svg>"
    )
    return svg, notes


def _bars(spec: dict) -> tuple[str, list[str]]:
    rows = spec.get("bars") or []
    if not isinstance(rows, list) or not rows or len(rows) > 12:
        raise FigureError('bars 需要 1–12 项，每项 {"label": "名称", "value": 数值}')
    data = [
        (str(r.get("label") or ""), _num(r.get("value"), f"bars[{i}].value"), r)
        for i, r in enumerate(rows)
    ]
    unit = str(spec.get("unit") or "")
    hi = max(0.0, max(v for _, v, _ in data))
    lo = min(0.0, min(v for _, v, _ in data))
    if spec.get("y_range"):
        lo, hi = _pair(spec["y_range"], "y_range")
    else:
        hi = hi + (hi - lo) * 0.12 or 1.0
    plot = _Plot((0, len(data)), (lo, hi), False)
    parts = [f'<rect x="0" y="0" width="{W}" height="{H}" fill="#ffffff"/>']
    for v in _ticks(lo, hi, 6):
        parts.append(
            f'<line x1="{plot.left:.1f}" y1="{plot.py(v):.1f}" x2="{plot.right:.1f}" y2="{plot.py(v):.1f}" stroke="#e5e7eb" stroke-width="1"/>'
        )
        parts.append(
            _text(
                plot.left - 10,
                plot.py(v) + 5,
                _fmt(v) + unit,
                size=16,
                color="#4b5563",
                anchor="end",
            )
        )
    parts.append(
        f'<line x1="{plot.left:.1f}" y1="{plot.py(0):.1f}" x2="{plot.right:.1f}" y2="{plot.py(0):.1f}" stroke="#374151" stroke-width="1.6"/>'
    )
    notes = []
    for i, (label, value, row) in enumerate(data):
        c = _color(row.get("color"), 0 if not spec.get("multicolor") else i)
        bw = (plot.right - plot.left) / len(data) * 0.56
        cx = plot.px(i + 0.5)
        ytop, ybase = plot.py(max(value, 0)), plot.py(min(value, 0))
        parts.append(
            f'<rect x="{cx - bw / 2:.1f}" y="{ytop:.1f}" width="{bw:.1f}" height="{max(1.0, ybase - ytop):.1f}" rx="4" fill="{c}"/>'
        )
        parts.append(
            _text(
                cx, plot.bottom + 28, label, size=17, color="#374151", anchor="middle"
            )
        )
        if spec.get("value_labels", True):
            parts.append(
                _text(
                    cx,
                    ytop - 10 if value >= 0 else ybase + 24,
                    _fmt(value) + unit,
                    size=18,
                    color="#111827",
                    anchor="middle",
                    weight=500,
                )
            )
        notes.append(f"{label}：{_fmt(value)}{unit}")
    if spec.get("title"):
        parts.append(
            _text(
                W / 2,
                34,
                spec["title"],
                size=24,
                color="#111827",
                anchor="middle",
                weight=600,
                halo=False,
            )
        )
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">'
        + "".join(parts)
        + "</svg>"
    )
    return svg, notes


def render_png(svg: str, out: Path, *, timeout: float = 60.0) -> Path:
    """Screenshot the SVG with headless Chromium in a child process (no event-loop or browser state in the caller)."""
    out = Path(out)
    proc = subprocess.run(
        [sys.executable, str(Path(__file__)), "--render"],
        input=json.dumps({"svg": svg, "out": str(out)}),
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if proc.returncode or not out.is_file():
        raise FigureError(
            "作图渲染失败："
            + (proc.stderr.strip().splitlines() or ["无输出"])[-1][:200]
        )
    return out


def draw(spec: dict, work_dir: Path) -> tuple[Path, list[str]]:
    svg, notes = build_svg(spec)
    name = hashlib.sha256(
        json.dumps(spec, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()[:16]
    out = Path(work_dir) / f"figure-{name}.png"
    if not out.is_file():
        render_png(svg, out)
    return out, notes


def _worker() -> None:
    job = json.loads(sys.stdin.read())
    from playwright.sync_api import sync_playwright

    page_html = (
        '<!doctype html><html><head><meta charset="utf-8"><style>html,body{margin:0;padding:0;background:#fff}'
        "svg{display:block}</style></head><body>" + job["svg"] + "</body></html>"
    )
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = browser.new_page(
                viewport={"width": W, "height": H}, device_scale_factor=2
            )
            page.set_content(page_html, wait_until="load")
            page.locator("svg").screenshot(path=job["out"], type="png")
        finally:
            browser.close()


if __name__ == "__main__" and "--render" in sys.argv:
    _worker()
