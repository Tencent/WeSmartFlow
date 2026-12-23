"""Component library, main-subject size, stray symbols and cross-fades (real renders)."""

import pytest
from services.explainer_video.lab.director.render.canvas import capture
from services.explainer_video.lab.director.checks import layout

SHOT = {
    "id": "comp",
    "duration": 4,
    "theme": "light",
    "captions": [{"start": 0, "end": 4, "zh": "组件库。", "en": "Components."}],
}
HEAD = (
    'const KEY_FRAMES = [[1.6, "subject shown"], [2.5, "subject held"], [3.4, "subject final"]];\n'
    'function draw(ctx, t, d, A) {\n  A.backdrop(ctx, {grain: false});\n  A.heading(ctx, "组件", "Components · Test");\n'
)


@pytest.fixture
def subject_required():
    # Runs started with the component library carry the flag in every shot (DirectorSession.effective_story).
    SHOT["subject_required"] = True
    yield
    SHOT.pop("subject_required", None)


def test_components_render_cleanly_in_both_themes_and_a_large_subject_passes(
    tmp_path, subject_required
):
    body = (
        '  const L = A.layout("hero");\n'
        "  const arm = A.robotArm(ctx, 250.0, 535.0, {angles: [0.35 + 0.05 * t, 1.0, 0.6], scale: 1.55, grip: 0.5});\n"
        '  A.subject(ctx, "robot arm", arm.box);\n'
        '  const v = A.card(ctx, 790.0, 380.0, 300.0, 76.0, {title: "VLM", sub: "视觉-语言模型", icon: "chip", color: "blue"});\n'
        '  A.tokens(ctx, ["1", "128", "91"], 790.0, 250.0, {progress: A.reveal(t, 0.2, 1.0), color: "coral"});\n'
        '  A.connect(ctx, v, {cx: 880.0, cy: 268.0, w: 180.0, h: 30.0}, {color: "blue", progress: A.reveal(t, 0.5, 0.8)});\n'
        "  A.hairline(ctx, L.divider, 150.0, L.divider, 540.0);\n  return {t: t};\n}\n"
    )
    for theme in ("light", "dark"):
        result = capture(tmp_path / theme, {**SHOT, "theme": theme}, HEAD + body)
        assert result["technical_pass"], (theme, result["layout_issues"])
        subjects = [
            c
            for s in result["worker"]["states"]
            for c in s["checks"]
            if c["kind"] == "subject"
        ]
        assert subjects and min(c["stage_fraction"] for c in subjects) >= 0.25


def test_a_small_subject_is_measured_from_the_drawing_not_from_its_declared_box(
    tmp_path, subject_required
):
    small = (
        '  A.icon(ctx, "robot", 300.0, 340.0, 60.0);\n'
        '  A.subject(ctx, "robot", [80.0, 140.0, 1200.0, 540.0]);\n  return {};\n}\n'
    )
    result = capture(tmp_path / "small", SHOT, HEAD + small)
    issues = [i for i in result["layout_issues"] if i["kind"] == "subject_too_small"]
    assert (
        not result["technical_pass"]
        and issues
        and "measured from what is drawn" in issues[0]["evidence"]
    )
    missing = capture(
        tmp_path / "missing",
        SHOT,
        HEAD + '  A.icon(ctx, "robot", 300.0, 340.0, 60.0);\n  return {};\n}\n',
    )
    assert any(i["kind"] == "subject_missing" for i in missing["layout_issues"])


def test_orphan_check_distinguishes_an_equation_from_lone_symbols(tmp_path):
    body = (
        "  const ax = A.axes(ctx, [140.0, 170.0, 640.0, 500.0], {x: [0.0, 2.0], y: [0.0, 80.0], yTicks: [0.0, 40.0, 80.0], xTicks: 0});\n"
        '  A.bars(ctx, ax, [{label: "A", value: 32, color: "muted"}, {label: "B", value: 62, color: "blue"}]);\n'
        '  A.text(ctx, "2", 787.0, 228.0, 40.0, A.C.blue);\n'
        '  A.math(ctx, "+", 812.0, 238.0, 40.0, A.C.ink);\n'
        '  A.text(ctx, "3", 858.0, 228.0, 40.0, A.C.teal);\n'
        '  A.text(ctx, "7", 1000.0, 390.0, 28.0, A.C.coral);\n'
        '  A.text(ctx, "?", 1000.0, 300.0, 28.0, A.C.coral);\n  return {};\n}\n'
    )
    result = capture(tmp_path / "orphan", SHOT, HEAD + body)
    assert {
        i["text"] for i in result["layout_issues"] if i["kind"] == "orphan_symbol"
    } == {"?", "7"}


def test_unknown_icon_is_reported_instead_of_silently_drawing_a_box(tmp_path):
    body = '  A.icon(ctx, "unicorn", 400.0, 300.0, 60.0);\n  return {};\n}\n'
    result = capture(tmp_path / "icon", SHOT, HEAD + body)
    assert any(i["kind"] == "unknown_icon" for i in result["layout_issues"])


def test_a_cross_fade_between_two_labels_is_not_a_collision():
    a = {"text": "循环", "alpha": 0.55, "bounds": [100, 100, 160, 124]}
    b = {"text": "新循环", "alpha": 0.45, "bounds": [100, 100, 180, 124]}
    assert layout.collisions([a, b], seconds=1.0) == []
    assert layout.collisions([{**a, "alpha": 1}, b], seconds=1.0)


def test_a_finished_film_survives_a_visual_rules_change_but_an_unfinished_run_does_not(
    tmp_path, monkeypatch
):
    import sys
    import json as _json

    sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
    from test_visual_agent import film_ready
    from services.explainer_video import VideoError
    from services.explainer_video.lab.director.stages import visual

    session, reviewer, call = film_ready(tmp_path)
    folder, editorial = session.folder, session.state["editorial_folder"]
    assert session.state["binding_parts"]["implementation"] == visual.visual_identity()
    monkeypatch.setattr(visual, "visual_identity", lambda: "new-rules")
    with pytest.raises(VideoError, match="visual inputs changed"):
        visual.VisualSession(folder, editorial)  # still in the style phase
    state = _json.loads((folder / "visual-session.json").read_text())
    state.update(phase="film", status="film_ready_for_human_review")
    (folder / "visual-session.json").write_text(_json.dumps(state))
    reopened = visual.VisualSession(folder, editorial)
    assert reopened.state["binding_parts"]["implementation"] == "new-rules"
    assert reopened.state["identity_migrations"][-1]["reason"].startswith(
        "visual rules/docs changed"
    )


def test_an_accepted_story_keeps_the_style_it_was_accepted_under(tmp_path, monkeypatch):
    import sys

    sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
    from test_visual_agent import editorial_ready
    from services.explainer_video.lab.director.stages import editorial as ed

    session = editorial_ready(tmp_path / "editorial")
    assert session.state["accepted_style"]["id"] == ed.aesthetic()["id"]
    changed = {**ed.aesthetic(), "id": "editorial-instrument-next"}
    monkeypatch.setattr(ed, "aesthetic", lambda: changed)
    again = ed.EditorialSession(session.folder, session.state["topic"])
    again.assert_reviewed()  # no "style evidence changed"


def test_v31_plane_vectors_polygon_and_a_fitted_arm_render_and_measure_their_own_ink(
    tmp_path, subject_required
):
    body = (
        '  const L = A.layout("hero");\n'
        '  const pl = A.subject(ctx, "transformed plane", () => {\n'
        "    const p = A.plane(ctx, L.stage, {range: [-1.0, 4.0, -1.0, 3.0], matrix: [[2.0, 1.0], [0.5, 1.75]], progress: A.reveal(t, 0.2, 1.0)});\n"
        '    A.polygon(ctx, [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]], {plane: p, color: "blue", fill: 0.22});\n'
        '    A.vector(ctx, [0.0, 0.0], [1.0, 0.0], {plane: p, color: "coral", label: "i′"});\n'
        '    A.vector(ctx, [0.0, 0.0], [0.0, 1.0], {plane: p, color: "teal", label: "j′"});\n'
        "    return p;\n  });\n"
        "  A.robotArm(ctx, {fit: [L.side[0], 330.0, L.side[2], 540.0], angles: [0.3 + 0.05 * t, 1.0, 0.6]});\n"
        '  A.readout(ctx, "面积", "× " + pl.det.toFixed(2), L.side[0], 170.0);\n  return {det: pl.det};\n}\n'
    )
    result = capture(tmp_path / "v31", SHOT, HEAD + body)
    states = result["worker"]["states"]
    assert (
        not result["worker"]["errors"] and abs(states[-1]["state"]["det"] - 3.0) < 1e-6
    )
    subj = [c for s in states for c in s["checks"] if c["kind"] == "subject"]
    assert (
        subj
        and all(c["mode"] == "callback" for c in subj)
        and min(c["stage_fraction"] for c in subj) >= 0.25
    )
    comp = states[-1]["composition"]
    assert len(comp["picture"]) == 9 and comp["stage_drawn"] > 0.1
    kinds = {i["kind"] for i in result["layout_issues"]}
    assert not kinds & {
        "stage_mostly_empty",
        "stage_sparse",
        "subject_hollow",
        "subject_too_small",
        "subject_box_too_large",
    }, kinds


def test_v31_an_empty_container_and_a_mostly_empty_stage_are_reported(
    tmp_path, subject_required
):
    body = (
        '  ctx.save(); ctx.fillStyle = A.tint("sun", 0.1); ctx.strokeStyle = A.C.muted; ctx.lineWidth = 1.5;\n'
        "  ctx.beginPath(); ctx.roundRect(160.0, 170.0, 520.0, 340.0, 10.0); ctx.fill(); ctx.stroke(); ctx.restore();\n"
        '  A.subject(ctx, "model", [160.0, 170.0, 680.0, 510.0]);\n  return {};\n}\n'
    )
    kinds = {
        i["kind"]
        for i in capture(tmp_path / "hollow", SHOT, HEAD + body)["layout_issues"]
    }
    assert "subject_hollow" in kinds
    small = '  A.subject(ctx, "dot", () => { A.icon(ctx, "robot", 200.0, 220.0, 50.0); });\n  return {};\n}\n'
    kinds = {
        i["kind"]
        for i in capture(tmp_path / "empty", SHOT, HEAD + small)["layout_issues"]
    }
    assert {"stage_mostly_empty", "stage_sparse", "subject_too_small"} <= kinds


def test_v31_ring_segment_and_dimension_render_without_errors(
    tmp_path, subject_required
):
    body = (
        '  A.subject(ctx, "sweep", () => {\n'
        '    A.ring(ctx, 420.0, 350.0, 180.0, {from: Math.PI, to: 2.0 * Math.PI, sector: true, fill: 0.16, color: "blue", progress: A.reveal(t, 0.2, 1.0)});\n'
        '    A.segment(ctx, [420.0, 350.0], [600.0, 350.0], {color: "coral", width: 4.0, ends: true});\n'
        '    A.dimension(ctx, [240.0, 380.0], [600.0, 380.0], {label: "2", offset: 30.0});\n  });\n'
        '  A.readout(ctx, "扫过的面积", "示意", 820.0, 200.0);\n  return {};\n}\n'
    )
    result = capture(tmp_path / "ring", SHOT, HEAD + body)
    assert not result["worker"]["errors"]
    assert not {i["kind"] for i in result["layout_issues"]} & {
        "subject_too_small",
        "subject_hollow",
        "stage_sparse",
    }


def _look(**present):
    from services.explainer_video.lab.director.reviews import aesthetic_review as ar

    return {
        "findings": {
            k: {
                "present": present.get(k, False),
                "evidence": "左侧舞台大片空白，主物体只占一角",
            }
            for k in ar.CHECKS
        },
        "compare": present.pop("compare", "as_good")
        if "compare" in present
        else "as_good",
        "fixes": ["把主物体放大到舞台左侧 60%"],
    }


def test_aesthetic_gate_fails_on_one_severe_finding_or_two_minor_ones():
    from services.explainer_video.lab.director.reviews import aesthetic_review as ar

    assert ar.normalize(_look())["pass"]
    assert ar.normalize(_look(scattered=True))["pass"]
    v = ar.normalize(_look(hollow=True))
    assert (
        not v["pass"]
        and v["blockers"][0]["check"] == "hollow"
        and v["blockers"][-1]["check"] == "fixes"
    )
    assert not ar.normalize(_look(scattered=True, crude=True))["pass"]
    assert not ar.normalize({**_look(), "compare": "clearly_worse"})["pass"]
    with pytest.raises(Exception):
        ar.normalize({"findings": {"hollow": {"present": True}}})


def test_aesthetic_gate_runs_after_correctness_and_is_limited_per_shot(tmp_path):
    import asyncio
    import json as _json
    import sys

    sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
    from test_visual_agent import film_ready, make_preview, no_calibration, SOURCE
    from agent_core.llm.base import LLMResponse
    from services.explainer_video.lab.director.stages.visual import registry

    session, reviewer, call = film_ready(tmp_path)
    session.begin_film()
    session.director.state["subject_required"] = True
    session.director.persist()
    inner = reviewer.async_think

    async def think(messages, *a, **k):
        text = str(
            messages[0]["content"][0].get("text")
            if isinstance(messages[0]["content"], list)
            else messages[0]["content"]
        )
        if "你是讲解视频的美术指导" in text:
            reviewer.looks = getattr(reviewer, "looks", 0) + 1
            return LLMResponse(content=_json.dumps(_look(hollow=True)))
        return await inner(messages, *a, **k)

    reviewer.async_think = think
    tools = registry(
        session, reviewer, capture_fn=make_preview, calibrate_fn=no_calibration
    )
    sid = session.film_status()["remaining"][0]

    async def go():
        verdicts = []
        for i in range(4):
            assert (
                await call(
                    tools,
                    "write_canvas",
                    shot_id=sid,
                    source=SOURCE.replace("50", str(60 + i)),
                )
            )["ok"]
            assert (await call(tools, "render_preview", shot_id=sid))["ok"]
            verdicts.append(await call(tools, "review_preview", shot_id=sid))
        refused = await call(
            tools, "write_canvas", shot_id=sid, source=SOURCE.replace("50", "70")
        )
        assert not refused["ok"]
        return verdicts

    v = asyncio.run(go())
    # Two blocking rounds, then stop automatic polish. Rewritten pictures still
    # need their own judgement; only the exact handed-off identity can skip it.
    assert [x["pass"] for x in v] == [False] * 4 and reviewer.looks == 4
    assert v[2]["repair_stage"] == "restructure" and not v[2]["aesthetic"].get(
        "handed_to_admin"
    )
    assert v[3]["aesthetic"]["handed_to_admin"] and sid in session.state["handoff"]
    assert any(b["rule"] == "aesthetic" for b in v[0]["blockers"])
    assert sid in session.state["aesthetic_attention"]


def test_component_points_read_as_xy_and_a_bad_label_position_is_explained(tmp_path):
    body = (
        "  const arm = A.robotArm(ctx, {fit: [80.0, 150.0, 700.0, 540.0], angles: [0.3, 1.0, 0.6]});\n"
        '  A.subject(ctx, "arm", arm.box);\n'
        '  A.label(ctx, "夹爪", arm.tip.x, arm.tip.y, {side: "right"});\n  return {ok: arm.tip.x === arm.tip[0]};\n}\n'
    )
    result = capture(tmp_path / "xy", SHOT, HEAD + body)
    assert (
        not result["worker"]["errors"]
        and result["worker"]["states"][0]["state"]["ok"] is True
    )
    from services.explainer_video import VideoError

    with pytest.raises(VideoError, match="not a number"):
        capture(
            tmp_path / "nan",
            SHOT,
            HEAD + '  A.label(ctx, "石头", undefined, 300.0);\n  return {};\n}\n',
        )


def test_v31_duplicate_labels_and_the_new_severe_checks():
    from services.explainer_video.lab.director.checks import composition as layout
    from services.explainer_video.lab.director.reviews import aesthetic_review as ar

    st = {
        "seconds": 14.5,
        "labels": [
            {"text": t, "alpha": 1}
            for t in ["ACT_07", "GRIP_ON", "ACT_07", "GRIP_ON", "128", "128"]
        ],
    }
    issues = layout.duplicate_labels([st])
    assert issues and "ACT_07" in issues[0]["text"] and "128" not in issues[0]["text"]
    assert not layout.duplicate_labels(
        [
            {
                "seconds": 1,
                "labels": [{"text": "VLA", "alpha": 1}, {"text": "VLA", "alpha": 0.2}],
            }
        ]
    )
    assert (
        not ar.normalize(_look(contact_wrong=True))["pass"]
        and not ar.normalize(_look(duplicated=True))["pass"]
    )
    from services.explainer_video.lab.director.reviews import shot_review

    assert shot_review.STYLE_RULE.match("repetition")


def test_robot_arm_reach_puts_the_grip_centre_on_the_target(tmp_path):
    # vla 11-05: authors guessed joint angles for 30+ versions and the arm passed through the object it should hold.
    from services.explainer_video.lab.director.render.canvas import capture

    shot = {
        "id": "arm",
        "duration": 3,
        "theme": "light",
        "captions": [{"start": 0, "end": 3, "zh": "抓取。", "en": "Grasp."}],
    }
    source = (
        'const KEY_FRAMES = [[0.5, "reach"], [1.0, "grasp"], [2.0, "lift"]];\n'
        "function draw(ctx, t, d, A) {\n  A.backdrop(ctx, {grain: false});\n"
        "  const target = [700.0, 420.0 - 60.0 * A.clamp(t - 1.0, 0, 1)];\n"
        "  const r = A.robotArm(ctx, 520.0, 520.0, {reach: target, grip: 0.4});\n"
        '  const near = A.robotArm(ctx, 300.0, 520.0, {reach: [1250.0, 140.0], color: "blue"});\n'
        "  return {grip: r.grip_center, jaw: r.jaw, err: r.reach_error ?? null, far: near.reach_error ?? null};\n}\n"
    )
    states = capture(tmp_path / "arm", shot, source)["worker"]["states"]
    for st in states:
        g = st["state"]["grip"]
        assert (
            abs(g[0] - 700) < 1.5
            and st["state"]["err"] is None
            and st["state"]["far"] > 0
        )
    assert (
        abs(
            states[-1]["state"]["grip"][1]
            - (420 - 60 * min(1, max(0, states[-1]["seconds"] - 1)))
        )
        < 1.5
    )


def test_a_box_written_bottom_first_still_draws_the_chart_upright(tmp_path):
    from services.explainer_video.lab.director.render.canvas import capture

    shot = {
        "id": "ax",
        "duration": 3,
        "theme": "light",
        "captions": [{"start": 0, "end": 3, "zh": "图表。", "en": "Chart."}],
    }
    source = (
        'const KEY_FRAMES = [[0.5, "axes appear"], [1.0, "axes shown"], [2.0, "axes still"]];\n'
        "function draw(ctx, t, d, A) {\n  A.backdrop(ctx, {grain: false});\n"
        "  const ax = A.axes(ctx, [200.0, 520.0, 900.0, 190.0], {x: [0, 2], y: [0, 100]});\n"
        "  return {zero: ax.Y(0), top: ax.Y(100)};\n}\n"
    )
    st = capture(tmp_path / "ax", shot, source)["worker"]["states"][0]["state"]
    assert st["zero"] > st["top"] and abs(st["zero"] - 520) < 1


def test_layout_fields_are_strict_and_regions_read_as_boxes(tmp_path):
    # v4 audit T4: L.side on a layout without a side column, side.cx on a region array, NaN into a gradient.
    import pytest
    from services.explainer_video import VideoError
    from services.explainer_video.lab.director.render.canvas import capture

    shot = {
        "id": "lay",
        "duration": 3,
        "theme": "light",
        "captions": [{"start": 0, "end": 3, "zh": "版式。", "en": "Layout."}],
    }
    head = 'const KEY_FRAMES = [[0.5, "panels appear"], [1.0, "panels shown"], [2.0, "panels still"]];\nfunction draw(ctx, t, d, A) {\n  A.backdrop(ctx, {grain: false});\n'
    ok = (
        head
        + '  const L = A.layout("hero");\n  A.text(ctx, "主图", L.stage.cx, L.stage.cy, 28.0, A.C.ink, "center");\n  return {w: L.side.w};\n}\n'
    )
    st = capture(tmp_path / "ok", shot, ok)["worker"]["states"][0]["state"]
    assert st["w"] > 100
    missing = (
        head
        + '  const L = A.layout("compare", {n: 2.0});\n  A.text(ctx, "x", L.side[0], 300.0, 28.0, A.C.ink);\n  return {};\n}\n'
    )
    with pytest.raises(VideoError) as error:
        capture(tmp_path / "missing", shot, missing)
    assert 'has no field "side"' in str(error.value) and "panels" in str(error.value)
    glow = (
        head
        + "  const r = {};\n  A.glow(ctx, r.x, 300.0, 80.0, A.C.blue, 0.3);\n  return {};\n}\n"
    )
    with pytest.raises(VideoError) as error:
        capture(tmp_path / "glow", shot, glow)
    assert "createRadialGradient" in str(error.value) and "undefined or NaN" in str(
        error.value
    )
    nan_path = (
        head
        + "  ctx.beginPath(); ctx.moveTo(NaN, 10.0); ctx.lineTo(300.0, 300.0); ctx.stroke();\n  return {};\n}\n"
    )
    capture(
        tmp_path / "nanpath", shot, nan_path
    )  # NaN geometry draws nothing and no longer breaks the checks


def test_scene_text_that_crosses_the_safe_area_is_moved_inside(tmp_path):
    # v4 audit T5: text_out_of_bounds / overflow made authors re-render up to 7 times.
    from services.explainer_video.lab.director.render.canvas import capture

    shot = {
        "id": "fit",
        "duration": 3,
        "theme": "light",
        "captions": [{"start": 0, "end": 3, "zh": "收边。", "en": "Fit."}],
    }
    source = (
        'const KEY_FRAMES = [[0.5, "label appears"], [1.0, "label shown"], [2.0, "label still"]];\nfunction draw(ctx, t, d, A) {\n'
        '  A.backdrop(ctx, {grain: false});\n  A.text(ctx, "贴着右边缘的一段说明文字", 1240.0, 300.0, 28.0, A.C.ink, "left");\n  return {};\n}\n'
    )
    p = capture(tmp_path / "fit", shot, source)
    kinds = {i["kind"] for i in p["layout_issues"]}
    assert "text_out_of_bounds" not in kinds and not p.get("overflow")
    label = next(
        lx for lx in p["worker"]["states"][0]["labels"] if lx["text"].startswith("贴着")
    )
    assert label["fitted"]["moved"][0] < 0 and label["bounds"][2] <= 1216
