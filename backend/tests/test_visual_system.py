"""A.math typesetting, heading/regions, plain-text math detection, subtitle superscripts."""

import json
import os
import subprocess
import sys

import pytest

from services.explainer_video.lab.director.reviews import shot_review
from services.explainer_video.lab.director.stages.editorial import aesthetic
from services.explainer_video.common import pretty, export_subtitles


def test_subtitle_math_becomes_superscripts_and_subscripts(tmp_path):
    assert pretty("N(ε)≈ε^(-d)，球数乘2^d，x_1") == "N(ε)≈ε⁻ᵈ，球数乘2ᵈ，x₁"
    assert (
        pretty("cost^(total)") == "cost^(total)"
    )  # letters without a superscript form stay as written
    export_subtitles(
        {
            "shots": [
                {
                    "duration": 5,
                    "captions": [
                        {"start": 0, "end": 4, "zh": "2^d倍", "en": "grows by 2^d"}
                    ],
                }
            ]
        },
        tmp_path,
    )
    assert "2ᵈ倍" in (tmp_path / "subtitles.zh.srt").read_text()


def test_reviewer_knows_formula_and_composition_failures():
    shot = {"id": "s", "duration": 5, "must_see": "x", "captions": []}
    failures = shot_review.contract(
        shot, {"shots": [shot], "visual_bible": {}}, aesthetic()
    )["hard_failures"]
    assert any("公式排版错误" in f for f in failures)
    # Composition is scored by the aesthetic gate since 11-06, not a hard failure.
    assert not any("构图松散" in f or "主物体太小" in f for f in failures)


def test_formulas_are_typeset_as_one_label_and_plain_text_math_is_caught(tmp_path):
    if os.getenv("RUN_VIZ_BROWSER_TESTS") != "1":
        pytest.skip("set RUN_VIZ_BROWSER_TESTS=1")
    from services.explainer_video.lab.director.render.canvas import HERE
    from services.explainer_video.common import brand_svg

    shot = {
        "id": "math-probe",
        "duration": 5,
        "captions": [
            {"start": 0.5, "end": 4.5, "zh": "覆盖数N(ε)≈ε^(-d)", "en": "N(ε) ≈ ε^(-d)"}
        ],
    }
    source = (
        'const KEY_FRAMES = [[1.0, "formula"], [2.0, "formula"], [3.0, "formula"]];\n'
        'function draw(ctx,t,d,A){A.heading(ctx, "维数", "KAKEYA");'
        'const box=A.math(ctx, "N(\\\\varepsilon) \\\\approx \\\\varepsilon^{-d}", A.REGION.side[0], 220.0, 38.0, "#203247", "left");'
        'A.math(ctx, "\\\\frac{a}{b} + \\\\sqrt{x_1^2}", A.REGION.side[0], 320.0, 28.0, "#203247", "left");'
        'A.text(ctx, "ε^(-d)", 300.0, 400.0, 22.0, "#657789", "center");return {w: box.width};}'
    )
    request = {
        "payload": {"shot": shot, "source": source, "brand_sprite": brand_svg()},
        "directory": str(tmp_path),
        "video": False,
    }
    result = subprocess.run(
        [sys.executable, str(HERE / "worker.py")],
        input=json.dumps(request),
        capture_output=True,
        text=True,
        timeout=60,
        env={"PATH": "/usr/bin:/bin:/usr/local/bin", "PYTHONIOENCODING": "utf-8"},
    )
    assert result.returncode == 0, result.stderr[-1000:]
    data = json.loads(result.stdout)
    labels = data["states"][1]["labels"]
    math = [lx for lx in labels if lx.get("role") == "math"]
    assert [lx["text"] for lx in math] == [
        "N(ε) ≈ ε⁻ᵈ",
        "(a)/(b)+√(x₁²)",
    ]  # plain text from the parse tree (11-06)
    assert data["states"][1]["state"]["w"] > 100
    kinds = {(i["kind"], i.get("text")) for i in data["layout_issues"]}
    assert ("math_as_plain_text", "ε^(-d)") in kinds
    assert not any(
        k == "text_collision" for k, _ in kinds
    )  # a formula's own pieces never collide
    assert any(
        lx.get("role") == "caption" and lx["text"] == "覆盖数N(ε)≈ε⁻ᵈ" for lx in labels
    )
