"""Real source contracts and fail-closed approvals; no paid model requests."""

import pytest

from services.explainer_video import VideoError
from services.explainer_video.lab.director.render.canvas import validate_source
from services.explainer_video.lab.director.stages.session import (
    DirectorSession,
    validate_story,
)
from services.explainer_video.lab.director.reviews.policy import (
    REVIEW_CHECKS,
    review_prompt,
)

SOURCE = 'const KEY_FRAMES = [[1.0, "dot starts"], [2.0, "dot moving"], [3.0, "dot further"]];\nfunction draw(ctx,t,d,A){ A.dot(ctx,100+t*50,250,35,"#53caff"); return {x:100+t*50}; }'


@pytest.mark.parametrize(
    ("video", "strict", "expected"),
    [(True, False, 300), (True, True, 300), (False, False, 50), (False, True, 120)],
)
def test_canvas_worker_timeout_keeps_preview_budget(video, strict, expected):
    from unittest.mock import patch

    from services.explainer_video.lab.director.render import canvas

    with (
        patch.object(canvas, "Path"),
        patch.object(canvas, "validate_source"),
        patch.object(canvas, "identity", return_value="test-identity"),
        patch.object(canvas, "_save"),
        patch.object(canvas, "brand_svg", return_value=""),
        patch.object(canvas, "themed", return_value={}),
        patch.object(canvas.ff, "ffmpeg_exe", return_value="ffmpeg"),
        patch.object(
            canvas.subprocess, "run", side_effect=VideoError("stop before rendering")
        ) as run,
    ):
        with pytest.raises(VideoError, match="stop before rendering"):
            canvas.capture(
                "unused",
                {"id": "s1", "duration": 30, "strict_regions": strict},
                SOURCE,
                video=video,
            )
    assert run.call_args.kwargs["timeout"] == expected


def test_canvas_video_timeout_does_not_invalidate_render_identity(tmp_path):
    from pathlib import Path

    from services.explainer_video.lab.director.render import canvas
    from services.explainer_video.common import (
        _python_rule_digest,
        rule_digest,
    )

    path = Path(canvas.__file__)
    current = path.read_text(encoding="utf-8")
    before = current.replace(
        "timeout = 300 if video else 50", "timeout = 180 if video else 50"
    )
    assert before != current
    assert rule_digest(path) == _python_rule_digest(before)

    canvas_copy = tmp_path / "lab" / "director" / "render" / "canvas.py"
    canvas_copy.parent.mkdir(parents=True)
    changed_fps = current.replace('"fps": 24', '"fps": 25')
    assert changed_fps != current
    canvas_copy.write_text(changed_fps, encoding="utf-8")
    assert rule_digest(canvas_copy) != rule_digest(path)


def story():
    shots = []
    for i in range(6):
        shots.append(
            {
                "id": f"beat-{i}",
                "duration": 22,
                "story_function": "Follow one question",
                "start_image": "A beam is approaching",
                "end_image": "A wave reaches the observer",
                "transition_to_next": "Follow the same wave",
                "must_see": "The wave reaches the eye",
                "scientific_boundary": "Diagram, not actual scale",
                "education": {
                    "goal_ids": ["direction"],
                    "explanation": "Air molecules redirect part of the light.",
                    "visual_evidence": "Incoming wave meets the molecule; outgoing wave reaches a receiver.",
                },
                "action_timeline": [
                    {"at": t, "action": "Move then reveal", "focus": "Light"}
                    for t in (0, 3, 8)
                ],
                "captions": [
                    {
                        "start": 1,
                        "end": 6,
                        "zh": "光改变方向",
                        "en": "Light changes direction",
                    }
                ],
            }
        )
    return {
        "title": "A question of light",
        "logline": "Trace a sideward ray",
        "audience_arc": "Question to discovery",
        "directions": [{"id": "trace"}, {"id": "compare"}],
        "selected_direction": "trace",
        "choice_reason": "An observable event",
        "learning_goals": [
            {
                "id": "direction",
                "question": "Why does light arrive from another direction?",
                "takeaway": "Molecules scatter part of the light.",
            }
        ],
        "sound_design": {"music": "none", "gain": 0, "bpm": 78},
        "shots": shots,
        "hero_shot_id": "beat-0",
    }


def review(**changes):
    result = {
        "pass": True,
        "observed": [
            "Incoming light and receiver are visible; text explains redirection."
        ],
        "problems": [],
        "checks": {key: True for key in REVIEW_CHECKS},
        "taste_score": 4,
        "explanation_score": 4,
    }
    result.update(changes)
    return result


def ready(tmp_path):
    session = DirectorSession(tmp_path)
    session.set_story(story())
    session.accept_story_review(review())
    return session


def test_story_structure_does_not_grant_aesthetic_approval(tmp_path):
    s = DirectorSession(tmp_path)
    s.set_story(story())
    assert s.state["story_review"] is None
    with pytest.raises(VideoError, match="reviewed|requirements changed"):
        s.write_component("beat-0", SOURCE)


@pytest.mark.parametrize(
    "bad",
    [
        'function draw(ctx,t,d,A){ fetch("https://example.com"); return {}; }',
        "function draw(ctx,t,d,A){ return window.location; }",
        "function draw(ctx,t,d,A){ while(true){} return {x:Math.random()}; }",
        'function draw(ctx,t,d,A){ return ctx["constructor"]("return 1"); }',
        'function draw(ctx,t,d,A){ ctx.fillText("Bypass",100,100); return {}; }',
        'function draw(ctx,t,d,A){ const f=ctx["strokeText"]; return {x:t}; }',
    ],
)
def test_io_dynamic_code_and_unbounded_loops_are_rejected(bad):
    with pytest.raises(VideoError):
        validate_source(bad.ljust(90))


def test_real_parser_accepts_deterministic_draw():
    assert validate_source(SOURCE)["valid"]


def test_edit_revokes_old_preview_and_review(tmp_path):
    s = ready(tmp_path)
    old = s.write_component("beat-0", SOURCE)
    s.state["previews"]["beat-0"] = {"identity": old, "technical_pass": True}
    s.accept_review("beat-0", review())
    assert "beat-0" not in s.missing()
    s.write_component("beat-0", SOURCE.replace("50", "70"))
    assert "beat-0" in s.missing()
    assert "beat-0" not in s.state["reviews"]
    with pytest.raises(VideoError, match="current actual preview"):
        s.accept_review("beat-0", review())


def test_stale_review_cannot_overwrite_current_identity(tmp_path):
    s = ready(tmp_path)
    key = s.write_component("beat-0", SOURCE)
    s.state["previews"]["beat-0"] = {"identity": key, "technical_pass": True}
    with pytest.raises(VideoError, match="identity is stale"):
        s.accept_review("beat-0", review(identity="old"))


def test_new_director_feedback_revokes_prior_shot_approval(tmp_path):
    s = ready(tmp_path)
    key = s.write_component("beat-0", SOURCE)
    s.state["previews"]["beat-0"] = {"identity": key, "technical_pass": True}
    s.accept_review("beat-0", review())
    assert "beat-0" not in s.missing()
    (tmp_path / "director-note-beat-0.md").write_text(
        "The actual incoming path misses the scattering point."
    )
    assert "beat-0" in s.missing()
    s.accept_review("beat-0", review())
    assert "beat-0" not in s.missing()


def test_motion_or_encoding_success_cannot_clear_visual_blocker(tmp_path):
    s = ready(tmp_path)
    key = s.write_component("beat-0", SOURCE)
    s.state["previews"]["beat-0"] = {
        "identity": key,
        "technical_pass": True,
        "motion": {"pass": True},
    }
    s.accept_review(
        "beat-0",
        review(
            **{
                "pass": False,
                "observed": ["Light misses the receiver"],
                "problems": ["Wrong geometry"],
            }
        ),
    )
    assert "beat-0" in s.missing()


def test_story_change_revokes_approvals(tmp_path):
    s = ready(tmp_path)
    new = story()
    new["logline"] = "A different dramatic question"
    s.set_story(new)
    assert s.state["story_review"] is None and not s.state["reviews"]


def test_subtitle_clock_and_reading_rate_are_enforced():
    bad = story()
    bad["shots"][0]["captions"][0]["end"] = 23
    with pytest.raises(VideoError, match="caption .* is invalid"):
        validate_story(bad)
    bad = story()
    bad["shots"][0]["captions"][0].update(
        start=1, end=1.1, en="Far too many words for the available reading interval"
    )
    with pytest.raises(VideoError, match="reads too fast"):
        validate_story(bad)


@pytest.mark.parametrize(
    "duration,accepted",
    [(119, False), (120, True), (150, True), (180, True), (181, False)],
)
def test_two_to_three_minute_contract(duration, accepted):
    data = story()
    for shot in data["shots"]:
        shot["duration"] = duration / 6
    if accepted:
        assert validate_story(data) is data
    else:
        with pytest.raises(VideoError, match="120–180|duration"):
            validate_story(data)


def test_missing_education_or_uncovered_learning_goal_is_rejected():
    data = story()
    data["shots"][0].pop("education")
    with pytest.raises(VideoError, match="education"):
        validate_story(data)
    data = story()
    data["learning_goals"].append(
        {"id": "more", "question": "Another question", "takeaway": "An explanation"}
    )
    with pytest.raises(VideoError, match="uncovered"):
        validate_story(data)


def test_opening_may_ask_question_without_claiming_goal_coverage():
    data = story()
    data["shots"][0]["education"]["goal_ids"] = []
    assert validate_story(data) is data
    for shot in data["shots"]:
        shot["education"]["goal_ids"] = []
    with pytest.raises(VideoError, match="uncovered"):
        validate_story(data)


def test_high_scores_cannot_excuse_uncanny_visuals_or_empty_explanations(tmp_path):
    session = ready(tmp_path)
    key = session.write_component("beat-0", SOURCE)
    session.state["previews"]["beat-0"] = {"identity": key, "technical_pass": True}
    for failed in (
        "visual_comfort",
        "explanation_sufficiency",
        "subtitle_contribution",
    ):
        checks = {name: True for name in REVIEW_CHECKS}
        checks[failed] = False
        with pytest.raises(VideoError, match="cannot pass"):
            session.accept_review(
                "beat-0", review(checks=checks, taste_score=5, explanation_score=5)
            )
    assert "beat-0" in session.missing()


def test_old_rubric_cannot_supply_new_approval(tmp_path):
    session = ready(tmp_path)
    key = session.write_component("beat-0", SOURCE)
    session.state["previews"]["beat-0"] = {"identity": key, "technical_pass": True}
    old = review()
    old.pop("checks")
    with pytest.raises(VideoError, match="explicit"):
        session.accept_review("beat-0", old)
    session.state["story_review"]["policy_key"] = "old-rule"
    with pytest.raises(VideoError, match="requirements changed"):
        session.assert_story_reviewed()


def test_rubric_explicitly_checks_education_and_visual_comfort():
    prompt = review_prompt(story()["shots"][0])
    for key in REVIEW_CHECKS:
        assert key in prompt
    assert "眼睛" in prompt and "剧情追踪不能替代机制" in prompt


def test_story_prompt_leaves_narrative_order_to_agent():
    import inspect
    from services.explainer_video.lab.director.stages import produce

    source = inspect.getsource(produce.make_story)
    assert "用户给的参考片值得学的原则" not in source
    assert "先建立阳光组成" not in source
    assert "不提供镜头清单或教学顺序" in source
    from services.explainer_video.lab.director.paths import DOCS

    brief = (DOCS / "brief.md").read_text()
    assert "不从这些材料提取或指定教学顺序" in brief
    assert "天空题例如应使观众理解阳光的颜色组成" not in brief


def test_story_feedback_collects_duration_and_all_dense_captions():
    from services.explainer_video.lab.director.stages.produce import story_feedback

    data = story()
    for shot in data["shots"]:
        shot["duration"] = 10
        shot["captions"][0].update(start=1, end=1.1)
    feedback = story_feedback(data)
    assert "60s" in feedback
    assert all(f"beat-{i} caption 0" in feedback for i in range(6))


def test_story_patch_targets_stable_id_and_rejects_null_arrays():
    from services.explainer_video.lab.director.stages.revise_story import (
        apply_story_patches,
    )

    data = story()
    replacement = [{"start": 1, "end": 6, "zh": "改变方向", "en": "A new direction"}]
    changed = apply_story_patches(
        data,
        [
            {
                "op": "replace",
                "shot_id": "beat-4",
                "path": "/captions",
                "value": replacement,
            }
        ],
    )
    assert changed["shots"][4]["captions"] == replacement
    assert changed["shots"][5]["captions"] == data["shots"][5]["captions"]
    with pytest.raises(VideoError, match="array/object"):
        apply_story_patches(
            data,
            [
                {
                    "op": "replace",
                    "shot_id": "beat-4",
                    "path": "/captions",
                    "value": None,
                }
            ],
        )
    assert data["shots"][4]["captions"] != replacement


def test_real_subtitle_layout_wraps_and_reports_excess_text(tmp_path):
    import os

    if os.getenv("RUN_VIZ_BROWSER_TESTS") != "1":
        pytest.skip("set RUN_VIZ_BROWSER_TESTS=1 for real browser subtitle layout")
    import json
    import subprocess
    import sys
    from services.explainer_video.lab.director.render.canvas import HERE
    from services.explainer_video.common import brand_svg

    shot = {
        "id": "subtitle-probe",
        "duration": 5,
        "captions": [
            {
                "start": 0,
                "end": 2,
                "zh": "空气中的小分子会把部分阳光散向不同方向，因此我们能够看到来自侧面的光。",
                "en": "Air molecules scatter part of the incoming sunlight in new directions, so an observer receives light even when looking away from the Sun.",
            },
            {
                "start": 2,
                "end": 5,
                "zh": "这是过长字幕需要被退回修改。" * 30,
                "en": "These explanatory words exceed the subtitle area and must be split into readable timed captions. "
                * 30,
            },
        ],
    }
    request = {
        "payload": {"shot": shot, "source": SOURCE, "brand_sprite": brand_svg()},
        "directory": str(tmp_path),
        "video": False,
    }
    process = subprocess.run(
        [sys.executable, str(HERE / "worker.py")],
        input=json.dumps(request),
        capture_output=True,
        text=True,
        timeout=50,
        env={"PATH": "/usr/bin:/bin:/usr/local/bin", "PYTHONIOENCODING": "utf-8"},
    )
    assert process.returncode == 0, process.stderr[-1000:]
    result = json.loads(process.stdout)
    first, second = result["caption_checks"]
    assert first["caption_layout"]["languages"] == ["zh", "en"]
    assert not first["caption_layout"]["overflow"]
    assert first["caption_layout"]["en_lines"] == 2
    assert first["caption_layout"]["en_width"] <= 1120
    assert first["caption_layout"]["en_size"] == 20
    assert first["caption_layout"]["standard_id"] == "editorial-instrument-v3.1"
    assert second["caption_layout"]["overflow"]
    assert all(
        not item["caption_layout"]["overlap"] for item in result["caption_checks"]
    )


def test_agent_sound_plan_is_obeyed_instead_of_automatic_music(tmp_path):
    import wave
    import numpy as np
    from services.explainer_video.lab.director.stages.export import score

    data = story()
    data["shots"] = data["shots"][:1]
    data["shots"][0]["duration"] = 0.5
    silent = tmp_path / "silent.wav"
    report = score(data, silent)
    with wave.open(str(silent)) as wav:
        pcm = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
    assert not pcm.any() and report["agent_sound_plan"]["music"] == "none"
    data["sound_design"].update(music="ambient", gain=0.1)
    sound = tmp_path / "music.wav"
    report = score(data, sound)
    assert report["peak"] > 0


WORKER_STDERR = """Traceback (most recent call last):
  File "worker.py", line 40, in <module>
playwright._impl._errors.Error: Page.evaluate: SyntaxError: Failed to execute 'addColorStop' on 'CanvasGradient': The value provided ('rgb(NaN,NaN,157)') could not be parsed as a color.
    at draw (eval at setup (:24:143), <anonymous>:4:5)
    at drawAt (<anonymous>:62:26)
    at window.__directorFrame (<anonymous>:67:105)
    at eval (eval at evaluate (:303:30), <anonymous>:1:11)
    at UtilityScript.evaluate (<anonymous>:310:18)
"""
BROKEN_SOURCE = 'function draw(ctx,t,d,A){\n  const g=ctx.createLinearGradient(0,0,0,10);\n  g.addColorStop(0,"rgb(NaN,NaN,157)");\n  return {};\n}'


def test_worker_error_points_to_author_source_without_host_frames():
    from services.explainer_video.lab.director.render.canvas import worker_error

    message = worker_error(WORKER_STDERR, BROKEN_SOURCE)
    assert message.startswith("SyntaxError: Failed to execute 'addColorStop'")
    assert "draw line 2:5" in message and "createLinearGradient" in message
    for internal in (
        "Page.evaluate",
        "UtilityScript",
        "eval at",
        "__directorFrame",
        "Traceback",
    ):
        assert internal not in message


def test_real_browser_error_reports_the_failing_author_line(tmp_path):
    import os

    if os.getenv("RUN_VIZ_BROWSER_TESTS") != "1":
        pytest.skip("set RUN_VIZ_BROWSER_TESTS=1 for real browser error mapping")
    import json
    import subprocess
    import sys
    from services.explainer_video.lab.director.render.canvas import HERE, worker_error
    from services.explainer_video.common import brand_svg

    request = {
        "payload": {
            "shot": {"id": "error-probe", "duration": 4, "captions": []},
            "source": BROKEN_SOURCE,
            "brand_sprite": brand_svg(),
        },
        "directory": str(tmp_path),
        "video": False,
    }
    process = subprocess.run(
        [sys.executable, str(HERE / "worker.py")],
        input=json.dumps(request),
        capture_output=True,
        text=True,
        timeout=50,
        env={"PATH": "/usr/bin:/bin:/usr/local/bin", "PYTHONIOENCODING": "utf-8"},
    )
    assert process.returncode != 0
    message = worker_error(process.stderr, BROKEN_SOURCE)
    assert "addColorStop" in message and "draw line 3:" in message, message
    assert "UtilityScript" not in message and "eval at" not in message


def test_global_names_are_allowed_as_plain_property_names_only():
    def pad(body):
        return ("function draw(ctx,t,d,A){" + body + "return {};}").ljust(90)

    assert validate_source(pad("const box={top:10,left:2};const y=box.top+1;"))["valid"]
    with pytest.raises(VideoError, match="rename it"):
        validate_source(pad("const top=10;"))
    with pytest.raises(VideoError, match="unsupported API top"):
        validate_source(pad("const y=top.location;"))
    with pytest.raises(VideoError, match="unsupported API constructor"):
        validate_source(pad("const f=ctx.constructor;"))
    with pytest.raises(VideoError, match="unsupported API fillText"):
        validate_source(pad('ctx.fillText("a",1,2);'))
    with pytest.raises(VideoError, match="unsupported"):
        validate_source(pad('const o={}; o["constructor"];'))


def test_a_draft_a_few_seconds_over_the_asked_length_is_accepted():
    """作者被告知 90–150 s，程序只在超过 180 s 时拒稿（管理员 11-11）：153 s 的稿子要能过。"""
    limits = {"film_seconds": [90, 150], "shots": [5, 24]}
    data = story()
    for shot in data["shots"]:
        shot["duration"] = 25.5  # 6 × 25.5 = 153
    assert validate_story(data, limits) is data
    long = story()
    long["shots"] = [dict(long["shots"][0]) for _ in range(7)]
    for i, shot in enumerate(long["shots"]):
        shot["id"] = f"beat-{i}"
        shot["duration"] = 26  # 7 × 26 = 182 > 180
    with pytest.raises(VideoError, match="90–180"):
        validate_story(long, limits)


def test_caption_speed_gate_uses_the_target_docs_give_the_author():
    """提示词说 4.5 字/秒，程序按 4.5×1.1=4.95 拦；20 字塞 3 秒要拒，14 字要过。"""
    limits = {"film_seconds": [90, 150], "shots": [5, 24]}
    slow = story()
    slow["shots"][0]["captions"][0].update(
        start=1, end=4, zh="一" * 20, en="short caption here"
    )
    with pytest.raises(VideoError, match="reads too fast"):
        validate_story(slow, limits)
    slow = story()
    slow["shots"][0]["captions"][0].update(
        start=1, end=4, zh="一" * 14, en="short caption here"
    )
    assert validate_story(slow, limits) is slow


def test_shape_issues_lists_every_problem_at_once():
    """一次列全：结构、片长、读速的问题不该一条一条抛（11-12 三场合同段首稿往返 15 次）。"""
    from services.explainer_video.lab.director.stages.session import story_shape_issues

    data = story()
    data["shots"][0]["action_timeline"] = data["shots"][0]["action_timeline"][:1]
    data["hero_shot_id"] = "no-such-shot"
    data["shots"][1]["captions"][0]["zh"] = "很长的字幕" * 12

    joined = "\n".join(story_shape_issues(data))
    assert "action_timeline has 1 actions" in joined
    assert "hero_shot_id" in joined
    assert "reads too fast" in joined


def test_validate_story_still_raises_only_the_first_problem():
    """工具层要一次看全，但 validate_story 的对外行为不变（其它调用方靠第一条定位）。"""
    data = story()
    data["shots"][0]["action_timeline"] = data["shots"][0]["action_timeline"][:1]
    data["hero_shot_id"] = "no-such-shot"
    with pytest.raises(VideoError, match="action_timeline") as caught:
        validate_story(data)
    assert "hero_shot_id" not in str(caught.value)
