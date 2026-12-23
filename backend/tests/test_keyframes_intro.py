"""Key frames declared by the shot code, notation helpers, intro, and agent error fixes."""

import json
import os
import subprocess
import sys

import pytest

from services.explainer_video import VideoError
from services.explainer_video.lab.director.reviews import shot_review
from services.explainer_video.lab.director.stages.editorial import aesthetic


def worker_module():
    from services.explainer_video.lab.director.render.canvas import HERE

    sys.path.insert(0, str(HERE))
    import worker

    return worker


def test_key_frames_must_be_three_to_six_distinct_moments_inside_the_shot():
    worker = worker_module()
    assert worker.key_frames([[3, "c done"], [1.0, "a done"], [2.0, "b done"]], 5) == [
        (1.0, "a done"),
        (2.0, "b done"),
        (3, "c done"),
    ]
    for keys, says in (
        ([[1, "only one"]], "3–6"),
        ([[1, "aaaa"], [1.2, "bbbb"], [3, "cccc"]], "0.5s apart"),
        ([[0.1, "aaaa"], [2, "bbbb"], [3, "cccc"]], "outside"),
        ([[1, "a"], [2, "bbbb"], [3, "cccc"]], "at least 4"),
    ):
        with pytest.raises(RuntimeError, match=says):
            worker.key_frames(keys, 5)


def test_a_key_frame_that_catches_text_mid_fade_is_reported_with_the_fix():
    worker = worker_module()
    states = [
        {
            "labels": [
                {"role": "caption", "text": "只要满足那组规则。", "alpha": 0.1},
                {"role": "caption", "text": "As long as", "alpha": 0.1},
            ]
        },
        {"labels": [{"text": "向量", "alpha": 0.5}]},
        {
            "labels": [
                {"role": "caption", "text": "ok", "alpha": 1},
                {"text": "gone", "alpha": 0},
            ]
        },
    ]
    issues = worker.unsettled(
        [(5.22, "all four vectors"), (6.0, "labels"), (7.0, "end")],
        states,
        [{"start": 5.2, "end": 9, "zh": "只要满足那组规则。", "en": "As long as"}],
    )
    assert [i["seconds"] for i in issues] == [
        5.22,
        6.0,
    ]  # one per caption, settled frame is clean
    assert (
        "fully shown from 5.45s" in issues[0]["evidence"]
        and "50% opacity" in issues[1]["evidence"]
    )


def test_reviewer_sees_declared_key_frames_and_the_notation_and_empty_space_failures():
    shot = {"id": "beat-0", "duration": 10, "must_see": "Matrix", "captions": []}
    spec = shot_review.contract(
        shot, {"shots": [shot], "visual_bible": {}}, aesthetic()
    )
    assert (
        spec["hard_failures"][-len(shot_review.EXTRA_HARD_FAILURES) :]
        == shot_review.EXTRA_HARD_FAILURES
    )
    states = [{"seconds": 2.0, "labels": [], "key_frame": "matrix fully drawn"}]
    assert shot_review.text_by_frame(states)[0]["key_frame"] == "matrix fully drawn"
    assert "源码中声明的关键时刻" in shot_review.prompt(spec, [], states)
    assert "源码中声明的关键时刻" not in shot_review.prompt(
        spec, [], [{"seconds": 2.0, "labels": []}]
    )


def test_reading_speed_error_says_how_much_fits():
    from services.explainer_video.lab.director.stages.session import validate_story
    from test_director_film import story

    data = story()
    cap = data["shots"][0]["captions"][0]
    cap.update(
        start=0, end=2, zh="这是一条非常非常长的字幕，读不完的那种长度", en="short"
    )
    with pytest.raises(VideoError, match=r"at most 9 chars"):
        validate_story(data)


def test_pages_that_declare_gbk_only_in_meta_are_decoded():
    from services.smart_search.sources.web_fetch_source import _decode

    class Response:
        charset_encoding = None
        content = '<html><head><meta http-equiv="Content-Type" content="text/html; charset=gb2312"></head><body>郑和下西洋</body></html>'.encode(
            "gb2312"
        )

        @property
        def text(self):
            return self.content.decode("utf-8", errors="replace")

    assert "郑和下西洋" in _decode(Response())


def test_subtitles_and_package_times_shift_by_the_intro(tmp_path):
    from services.explainer_video.common import export_subtitles
    from services.explainer_video.lab.director.stages import intro

    export_subtitles(
        {
            "shots": [
                {
                    "duration": 5,
                    "captions": [{"start": 1, "end": 2, "zh": "一", "en": "one"}],
                }
            ]
        },
        tmp_path,
        offset=4.0,
    )
    assert (
        "00:00:05,000 --> 00:00:06,000" in (tmp_path / "subtitles.zh.srt").read_text()
    )
    assert intro.offset(tmp_path) == 0.0
    (tmp_path / "intro.json").write_text(json.dumps({"duration": 4.0}))
    assert intro.offset(tmp_path) == 4.0


def browser():
    if os.getenv("RUN_VIZ_BROWSER_TESTS") != "1":
        pytest.skip("set RUN_VIZ_BROWSER_TESTS=1")


def test_real_worker_samples_declared_key_frames_and_draws_matrices(tmp_path):
    browser()
    from services.explainer_video.lab.director.render.canvas import HERE
    from services.explainer_video.common import brand_svg

    shot = {
        "id": "matrix-probe",
        "duration": 5,
        "captions": [
            {
                "start": 1.0,
                "end": 4.5,
                "zh": "矩阵也是向量。",
                "en": "Matrices are vectors too.",
            }
        ],
    }
    source = (
        'const KEY_FRAMES = [[1.05, "matrix appears"], [2.0, "matrix with brackets"], [3.5, "column vector"]];\n'
        'function draw(ctx,t,d,A){const box=A.matrix(ctx,[["1","0"],["0","1"]],400.0,250.0,28.0,"#203247");'
        'A.matrix(ctx,[["x₁"],["x₂"]],800.0,250.0,28.0,"#203247","bracket","#2E78BB");return {left:box.left,right:box.right};}'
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
        timeout=50,
        env={"PATH": "/usr/bin:/bin:/usr/local/bin", "PYTHONIOENCODING": "utf-8"},
    )
    assert result.returncode == 0, result.stderr[-1000:]
    data = json.loads(result.stdout)
    assert [s["seconds"] for s in data["states"]] == [1.05, 2.0, 3.5]
    assert [s["key_frame"] for s in data["states"]] == [
        "matrix appears",
        "matrix with brackets",
        "column vector",
    ]
    assert {lx["text"] for lx in data["states"][1]["labels"]} >= {"1", "0", "x₁", "x₂"}
    assert (
        data["states"][1]["state"]["left"] < 400 < data["states"][1]["state"]["right"]
    )
    # 1.05s is 0.05s into the subtitle's fade-in: flagged with the moment it is fully shown.
    flagged = [
        i for i in data["layout_issues"] if i["kind"] == "key_frame_in_transition"
    ]
    assert [i["seconds"] for i in flagged] == [
        1.05
    ] and "fully shown from 1.25s" in flagged[0]["evidence"]


def test_outro_renders_with_sound(tmp_path):
    browser()
    from services.explainer_video.lab.director.stages import intro

    movie = intro.render(tmp_path, title="t", genre="math", question="q", mode="outro")
    assert movie.name == "outro.mp4" and (tmp_path / "outro-frame.jpg").exists()


def test_intro_is_four_seconds_with_sound(tmp_path):
    browser()
    import shutil
    from services.explainer_video.lab.director.stages import intro

    movie = intro.render(
        tmp_path,
        title="向量不是箭头：一套规则的名字",
        genre="math",
        question="为什么向量可以不是箭头？",
    )
    info = json.loads(
        subprocess.run(
            [
                shutil.which("ffprobe"),
                "-v",
                "error",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                str(movie),
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    )
    assert {s["codec_type"] for s in info["streams"]} == {"video", "audio"}
    assert abs(float(info["format"]["duration"]) - intro.DURATION) < 0.1
    assert (tmp_path / "intro-frame.jpg").exists()


def test_quotes_match_what_a_latex_page_shows():
    from services.explainer_video.lab.director.stages.quotes import found

    source = (
        r"Start with the unit square. Its area is \(1\). When a \(2\times 2\) matrix \(A\) acts on the plane. "
        r"On the other hand, if $\det(A)$ is negative, it reverses orientation; vectors $(a_1,a_2)$ and $x^2$."
    )
    assert found("Its area is 1. When a 2×2 matrix A acts on the plane", source)
    assert found("if det(A) is negative, it reverses orientation", source)
    assert found("vectors (a1,a2) and x²", source) and found("vectors (a₁,a₂)", source)
    assert not found("if det(A) is positive", source)


def test_a_must_cover_point_needs_the_reasoning_the_film_will_show(
    tmp_path, monkeypatch
):
    from test_editorial_brief import brief, session_with_brief

    session = session_with_brief(tmp_path, monkeypatch)
    points = brief()["must_cover"]
    points[0] = {**points[0], "why": "it is true"}
    with pytest.raises(VideoError, match="why is missing"):
        session.set_brief(brief(must_cover=points))


def test_viewer_who_cannot_say_why_blocks_a_core_shot_only():
    story = {
        "coverage": {"mc-a": ["s1"]},
        "shots": [{"id": "s1", "captions": []}, {"id": "s2", "captions": []}],
    }
    assert "why_shown" in shot_review.viewer_prompt(story, {})
    rows = [
        {
            "shot_id": sid,
            "belief": "det is the area factor",
            "correct": True,
            "reason": "无",
            "why_shown": False,
        }
        for sid in ("s1", "s2")
    ]
    verdict = shot_review.normalize_viewer(
        {"takeaways": rows}, ["s1", "s2"], shot_review.explained_shots(story)
    )
    assert [b["shot_id"] for b in verdict["blockers"]] == ["s1"] and verdict[
        "blockers"
    ][0]["rule"] == "why"


def test_a_label_that_masks_a_line_is_caught_but_a_label_beside_it_is_not(tmp_path):
    browser()
    from services.explainer_video.lab.director.render.canvas import HERE
    from services.explainer_video.common import brand_svg

    shot = {"id": "mask-probe", "duration": 4, "captions": []}
    source = (
        'const KEY_FRAMES = [[1.0, "lines and labels"], [2.0, "same"], [3.0, "same"]];\n'
        'function draw(ctx,t,d,A){A.line(ctx,100.0,200.0,700.0,200.0,"#203247",3.0);'
        'ctx.fillStyle="#F5F1E8";ctx.fillRect(360.0,186.0,80.0,28.0);A.text(ctx,"高",400.0,200.0,22.0,"#D66751");'
        'A.line(ctx,100.0,400.0,700.0,400.0,"#203247",3.0);A.text(ctx,"底",400.0,370.0,22.0,"#2E78BB");'
        # smoke v5 11-05: a steep vector on the left and a vertical line on the right are two different lines, not one masked line
        'A.line(ctx,860.0,540.0,960.0,300.0,"#C5543E",4.0);A.line(ctx,1080.0,300.0,1080.0,540.0,"#203247",2.0);'
        'A.text(ctx,"(1,2)",1010.0,430.0,22.0,"#C5543E");'
        # a grid line that fades under a translucent fill near a label is not masked by the label
        'A.line(ctx,620.0,250.0,620.0,540.0,"#203247",1.5);ctx.fillStyle="rgba(46,120,187,0.75)";ctx.fillRect(560.0,330.0,140.0,120.0);'
        'A.text(ctx,"(3,1)",620.0,390.0,22.0,"#FFFFFF");return {};}'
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
        timeout=50,
        env={"PATH": "/usr/bin:/bin:/usr/local/bin", "PYTHONIOENCODING": "utf-8"},
    )
    assert result.returncode == 0, result.stderr[-1000:]
    masked = [
        i
        for i in json.loads(result.stdout)["layout_issues"]
        if i["kind"] == "text_masks_graphics"
    ]
    assert [i["text"] for i in masked] == ["高"]


def test_math_left_right_delimiters_are_typeset_not_printed(tmp_path):
    # Smoke v5 11-05: "a\cdot\left(d-\frac{bc}{a}\right)" was printed as "a·left(d-…right)".
    browser()
    from services.explainer_video.lab.director.render.canvas import capture

    shot = {"id": "fence", "duration": 3, "captions": []}
    source = (
        'const KEY_FRAMES = [[1.0, "formulas shown"], [1.5, "formulas shown"], [2.0, "formulas shown"]];\n'
        "function draw(ctx,t,d,A){A.backdrop(ctx,{grain:false});"
        'A.math(ctx,"a\\\\cdot\\\\left(d-\\\\frac{bc}{a}\\\\right) = ad - bc",200.0,250.0,40.0,A.C.ink,"left");'
        'A.math(ctx,"\\\\left| \\\\det A \\\\right| = 5",200.0,400.0,40.0,A.C.ink,"left");return {};}'
    )
    p = capture(tmp_path, shot, source)
    math = [lx for lx in p["worker"]["states"][0]["labels"] if lx.get("role") == "math"]
    assert [lx["text"] for lx in math] == [
        "a·(d-(bc)/(a)) = ad-bc",
        "|det A| = 5",
    ]  # plain text from the parse tree (11-06)
    assert all(not lx.get("unknown") for lx in math) and "math_unknown_command" not in {
        i["kind"] for i in p["layout_issues"]
    }
    first = math[0]["bounds"]
    assert (
        first[3] - first[1] > 40
    )  # the fence grew with the fraction (taller than one 40 px line of text)


def test_a_formula_crossing_the_safe_area_is_moved_inside(tmp_path):
    # Smoke v5 11-05: s2 had 15 versions with "a·(d−bc/a) = ad−bc" crossing the bottom of the safe area.
    browser()
    from services.explainer_video.lab.director.render.canvas import capture

    shot = {"id": "fit", "duration": 3, "captions": []}
    source = (
        'const KEY_FRAMES = [[1.0, "formula shown"], [1.5, "formula shown"], [2.0, "formula shown"]];\n'
        "function draw(ctx,t,d,A){A.backdrop(ctx,{grain:false});"
        'A.math(ctx,"a\\\\cdot\\\\left(d-\\\\frac{bc}{a}\\\\right) = ad - bc",1000.0,560.0,32.0,A.C.ink,"left");return {};}'
    )
    p = capture(tmp_path, shot, source)
    label = next(
        lx for lx in p["worker"]["states"][0]["labels"] if lx.get("role") == "math"
    )
    assert label.get("fitted") and "text_out_of_bounds" not in {
        i["kind"] for i in p["layout_issues"]
    }


TEX = [
    r"\det\begin{bmatrix} 3 & 1 \\ 1 & 2 \end{bmatrix} = 5",
    r"f(x)=\begin{cases} x^2, & x\ge 0 \\ -x, & x<0 \end{cases}",
    r"\begin{aligned} (a+b)^2 &= a^2+2ab+b^2 \\ &\ge 4ab \end{aligned}",
    r"\sum_{i=1}^{n} i = \frac{n(n+1)}{2}",
    r"\binom{n}{k}",
    r"\sqrt[3]{27}",
    r"\underbrace{1+\cdots+1}_{n}",
    r"\mathbb{R}^n",
    r"\left\{ x \;\middle|\; x>0 \right\}",
    r"\hat{\theta} + \vec{AB}",
    r"\begin{array}{c|c} x & f(x) \\ \hline 0 & 1 \end{array}",
    r"a=1 \\ b=2",
    r"\lim\limits_{h\to 0}",
    r"\text{面积} = \left| ad - bc \right|",
    r"\operatorname{tr}(A) \pmod{n}",
    r"\boxed{E=mc^2}",
]


def test_math_supports_common_latex_environments_and_commands(tmp_path):
    # 11-06 (admin: support as much LaTeX as possible): agents wrote \begin{bmatrix} 300+ times in one smoke run.
    browser()
    from services.explainer_video.lab.director.render.canvas import capture

    shot = {"id": "tex", "duration": 3, "captions": []}
    body = "".join(
        f'A.math(ctx,{json.dumps(s)},80.0,{70.0 + 30.0 * k},14.0,A.C.ink,"left");'
        for k, s in enumerate(TEX)
    )
    source = (
        'const KEY_FRAMES = [[1.0, "formulas shown"], [1.5, "formulas shown"], [2.0, "formulas shown"]];\n'
        "function draw(ctx,t,d,A){A.backdrop(ctx,{grain:false});" + body + "return {};}"
    )
    p = capture(tmp_path, shot, source)
    math = [lx for lx in p["worker"]["states"][0]["labels"] if lx.get("role") == "math"]
    assert len(math) == len(TEX) and all(not lx.get("unknown") for lx in math)
    texts = [lx["text"] for lx in math]
    assert not any(
        w in t
        for t in texts
        for w in ("begin", "frac", "left", "right", "hline", "text{")
    )
    assert texts[0].startswith("det [3 1; 1 2]") and "面积" in texts[13]
    assert (
        math[0]["bounds"][3] - math[0]["bounds"][1] > 28
    )  # a two-row matrix is taller than one line


def test_timeline_line_reads_by_name_and_a_wrong_field_names_itself(tmp_path):
    # Bench kakeya v6 11-06: line.x0 / line.y were undefined on the [x0, x1, y] array; every render crashed on NaN.
    browser()
    from services.explainer_video.lab.director.render.canvas import capture
    from services.explainer_video import VideoError

    shot = {"id": "tl", "duration": 3, "captions": []}
    head = 'const KEY_FRAMES = [[1.0, "line shown"], [1.5, "line shown"], [2.0, "line shown"]];\nfunction draw(ctx,t,d,A){A.backdrop(ctx,{grain:false});const L=A.layout("timeline",{n:3.0});'
    ok = capture(
        tmp_path / "a",
        shot,
        head
        + 'A.line(ctx,L.line.x0,L.line.y,L.line.x1,L.line.y,A.C.ink,3.0);A.text(ctx,"1917",L.line[0],L.line[2]+34.0,18.0,A.C.muted,"center");return {};}',
    )
    assert not ok["worker"].get("errors")
    with pytest.raises(VideoError, match='has no field "x"'):
        capture(
            tmp_path / "b",
            shot,
            head
            + 'A.text(ctx,"1917",L.line.x,L.line.y,18.0,A.C.muted,"center");return {};}',
        )


def test_colliding_labels_are_moved_apart_and_unreadable_text_is_recoloured(tmp_path):
    # 11-07: v7 bench, 75% of renders failed the checks; the slowest shots failed on text_collision every time.
    browser()
    from services.explainer_video.lab.director.render.canvas import capture

    shot = {"id": "av", "duration": 3, "captions": []}
    src = (
        'const KEY_FRAMES = [[1.0, "labels"], [1.5, "labels"], [2.0, "labels"]];\n'
        "function draw(ctx,t,d,A){A.backdrop(ctx,{grain:false});"
        'A.text(ctx,"Read Write Edit",400.0,300.0,24.0,A.C.ink,"center");A.text(ctx,"Bash Grep Glob",430.0,305.0,24.0,A.C.blue,"center");'
        'A.math(ctx,"a^2+b^2",380.0,312.0,26.0,A.C.ink,"left");'
        'ctx.fillStyle="#2A6DAE";ctx.fillRect(700.0,380.0,300.0,90.0);A.text(ctx,"低对比文字",850.0,425.0,24.0,"#2E78BB","center");return {};}'
    )
    p = capture(tmp_path, shot, src)
    kinds = {i["kind"] for i in p["layout_issues"]}
    assert "text_collision" not in kinds and "text_low_contrast" not in kinds
    fitted = {
        lx["text"]: lx.get("fitted") or {} for lx in p["worker"]["states"][0]["labels"]
    }
    assert fitted["Bash Grep Glob"].get("avoided") == ["Read Write Edit"] and fitted[
        "a²+b²"
    ].get("avoided")
    assert fitted["低对比文字"].get("recolored")
    assert not fitted["Read Write Edit"]  # the first label stays where it was written


def test_subject_without_ctx_is_accepted_and_a_bad_call_says_how_to_write_it(tmp_path):
    # Maths batch 11-07: A.subject("name", fn) crashed with "box is not iterable" and the author rewrote the shot 6 times.
    browser()
    from services.explainer_video.lab.director.render.canvas import capture
    from services.explainer_video import VideoError

    shot = {"id": "sub", "duration": 3, "captions": []}
    head = 'const KEY_FRAMES = [[1.0, "ring"], [1.5, "ring"], [2.0, "ring"]];\nfunction draw(ctx,t,d,A){A.backdrop(ctx,{grain:false});'
    ok = capture(
        tmp_path / "a",
        shot,
        head
        + 'A.subject("ring", () => { A.ring(ctx,640.0,340.0,180.0,{color:"blue"}); });return {};}',
    )
    assert not ok["worker"].get("errors") and "subject_missing" not in {
        i["kind"] for i in ok["layout_issues"]
    }
    with pytest.raises(VideoError, match="A.subject takes"):
        capture(tmp_path / "b", shot, head + 'A.subject(ctx,"ring");return {};}')


def test_layout_boxes_read_the_usual_edge_names(tmp_path):
    # Maths batch 11-07: gr-fundamental s1 read panel.bottom and every render crashed on NaN.
    browser()
    from services.explainer_video.lab.director.render.canvas import capture

    shot = {"id": "box", "duration": 3, "captions": []}
    src = (
        'const KEY_FRAMES = [[1.0, "edge label"], [1.5, "edge label"], [2.0, "edge label"]];\nfunction draw(ctx,t,d,A){A.backdrop(ctx,{grain:false});const p=A.layout("compare",{n:2.0}).panels[0];'
        'A.text(ctx,"edge",p.left+p.width/2.0,p.bottom-p.height/2.0,20.0,A.C.ink,"center");return {};}'
    )
    assert not capture(tmp_path, shot, src)["worker"].get("errors")


def test_curves_in_a_plane_stay_inside_its_window(tmp_path):
    # Maths batch 11-07: a Taylor polynomial drawn through pl.P left the plane and entered the title band (77 of 115 renders).
    browser()
    from services.explainer_video.lab.director.render.canvas import capture

    shot = {"id": "pl", "duration": 3, "captions": []}
    head = (
        'const KEY_FRAMES = [[1.0, "taylor curves"], [1.5, "taylor curves"], [2.0, "taylor curves"]];\n'
        'function draw(ctx,t,d,A){A.backdrop(ctx,{grain:false});A.heading(ctx,"泰勒展开");'
        "const pl=A.plane(ctx,[200.0,180.0,1080.0,520.0],{range:[-4.0,4.0,-2.0,2.0]});"
    )
    raw = (
        "ctx.beginPath();for(let i=0;i<=80;i++){const x=-4.0+8.0*i/80,q=pl.P(x,x*x*x/6.0);if(i)ctx.lineTo(q[0],q[1]);else ctx.moveTo(q[0],q[1]);}"
        'ctx.strokeStyle="#C5543E";ctx.lineWidth=3.0;ctx.stroke();'
    )
    bad = capture(tmp_path / "a", shot, head + raw + "return {};}")
    assert "graphics_in_heading_band" in {i["kind"] for i in bad["layout_issues"]}
    assert (
        "pl.clip"
        in next(
            i for i in bad["layout_issues"] if i["kind"] == "graphics_in_heading_band"
        )["evidence"]
    )
    clipped = capture(
        tmp_path / "b",
        shot,
        head + "pl.clip(()=>{" + raw + '});pl.curve(x=>1.0/x,{color:"blue"});'
        "A.vector(ctx,[0,0],[3.0,9.0],{plane:pl});return {};}",
    )
    kinds = {i["kind"] for i in clipped["layout_issues"]}
    assert (
        "graphics_in_heading_band" not in kinds
        and "graphics_in_caption_band" not in kinds
        and not clipped["worker"].get("errors")
    )
