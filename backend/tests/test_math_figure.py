"""Exact card figures (agents/tools/math_figure.py): the program computes every coordinate, not an image model."""

import re
import shutil
from pathlib import Path

import pytest

from agents.tools.math_figure import FigureError, build_svg, compile_expr, draw


def test_expressions_are_parsed_safely():
    assert compile_expr("x^2 - 1")(3) == 8
    assert abs(compile_expr("y = sin(x)/x")(1) - 0.841470984) < 1e-6
    assert compile_expr("1/x")(0) is None  # undefined, not a crash
    assert compile_expr("sqrt(x)")(-1) is None
    for bad in (
        "__import__('os').system('ls')",
        "x.real",
        "open('f')",
        "[1,2]",
        "lambda: 1",
    ):
        with pytest.raises(FigureError):
            compile_expr(bad)


def test_points_on_a_curve_and_tangent_slopes_are_computed():
    svg, notes = build_svg(
        {
            "x_range": [-1, 3],
            "functions": [{"expr": "x^2"}],
            "points": [{"x": 2, "on": 0, "label": "({x}, {y})"}],
            "tangents": [{"function": 0, "x": 1, "label": "斜率 = {slope}"}],
        }
    )
    assert "(2, 4)" in svg and "斜率 = 2" in svg
    assert any("斜率 2" in n for n in notes) and any("(2, 4)" in n for n in notes)


def test_bad_descriptions_say_what_to_change():
    with pytest.raises(FigureError, match="x_range"):
        build_svg({"functions": [{"expr": "x"}]})
    with pytest.raises(FigureError, match="范围外"):
        build_svg(
            {"x_range": [0, 1], "y_range": [0, 1], "points": [{"x": 0.5, "y": 5}]}
        )
    with pytest.raises(FigureError, match="函数序号"):
        build_svg({"x_range": [0, 1], "points": [{"x": 0.5, "on": 3}]})


def test_bar_chart_and_label_escaping():
    svg, notes = build_svg(
        {
            "bars": [{"label": "A<b>", "value": 90.04}, {"label": "B", "value": 83.7}],
            "unit": "%",
        }
    )
    assert "90.04%" in svg and "A&lt;b&gt;" in svg and "<b>" not in svg
    assert notes == ["A<b>：90.04%", "B：83.7%"]


def test_labels_stay_inside_the_canvas():
    svg, _ = build_svg(
        {
            "x_range": [0, 1],
            "y_range": [0, 1],
            "texts": [
                {
                    "at": [1, 0.5],
                    "text": "一段很长的中文标签贴着右边",
                    "anchor": "start",
                }
            ],
        }
    )
    x = float(re.search(r'<text x="([\d.]+)"[^>]*>一段很长', svg).group(1))
    assert x + 13 * 19 <= 960  # slid inward, not cut off


@pytest.mark.skipif(
    shutil.which("chromium") is None
    and not Path.home().joinpath(".cache/ms-playwright").exists()
    and not Path.home().joinpath("Library/Caches/ms-playwright").exists(),
    reason="no Chromium",
)
def test_draw_renders_a_png(tmp_path):
    path, _ = draw(
        {"x_range": [-1, 3], "functions": [{"expr": "x^2", "label": "y = x²"}]},
        tmp_path,
    )
    assert path.suffix == ".png" and path.stat().st_size > 5000
    assert (
        draw(
            {"x_range": [-1, 3], "functions": [{"expr": "x^2", "label": "y = x²"}]},
            tmp_path,
        )[0]
        == path
    )  # cached
