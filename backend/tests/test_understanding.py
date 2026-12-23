"""Understanding checks: verdicts come from the learner's structured answer, not a pass flag."""

import pytest

from services.explainer_video import VideoError
from services.explainer_video.lab.director.stages import understanding

BRIEF = {
    "genre": "math",
    "audience": "students",
    "must_cover": [
        {"id": "mc-a", "point": "det is the area"},
        {"id": "mc-b", "point": "sign is orientation"},
    ],
}
STORY = {
    "shots": [
        {"id": "s1", "captions": [{"zh": "一"}], "coverage": "hidden"},
        {"id": "s2", "captions": [{"zh": "二"}]},
    ],
    "narrative_design": {"central_question": "hidden intent"},
}


def point(pid, kind="reasoned", steps=2, can=True):
    return {
        "id": pid,
        "answer": "because ...",
        "kind": kind,
        "gap": "",
        "steps": [
            {"shot_id": f"s{i % 2 + 1}", "seen": "caption"} for i in range(steps)
        ],
        "transfer": {"question": "new matrix", "answer": "...", "can_answer": can},
    }


def test_learner_sees_only_the_screen():
    text = understanding.learner_prompt(STORY, BRIEF)[1]["content"]
    assert "hidden intent" not in text and "mc-a" in text


def test_example_only_too_few_steps_or_no_transfer_block():
    issues, record = understanding.learner_issues(
        {"points": [point("mc-a", "example_only"), point("mc-b")]}, STORY, BRIEF
    )
    assert [i["target_id"] for i in issues] == ["mc-a"] and "例子验证" in issues[0][
        "evidence"
    ]
    issues, _ = understanding.learner_issues(
        {"points": [point("mc-a", steps=0), point("mc-b", can=False)]}, STORY, BRIEF
    )
    assert [i["target_id"] for i in issues] == ["mc-a", "mc-b"]
    defined = point("mc-a", "asserted", steps=0)
    defined["point_type"] = "definition"
    status = point("mc-b", "asserted", steps=0, can=False)
    status["point_type"] = "status"
    assert (
        understanding.learner_issues({"points": [defined, status]}, STORY, BRIEF)[0]
        == []
    )  # stated, not derived
    # Steps that cite shots which do not exist do not count.
    bad = point("mc-a")
    bad["steps"] = [{"shot_id": "nope", "seen": "x"}] * 3
    issues, _ = understanding.learner_issues(
        {"points": [bad, point("mc-b")]}, STORY, BRIEF
    )
    assert [i["target_id"] for i in issues] == ["mc-a"]
    with pytest.raises(VideoError, match="missing: mc-b"):
        understanding.learner_issues({"points": [point("mc-a")]}, STORY, BRIEF)


def test_brief_why_that_only_checks_an_example_is_an_issue_in_math_not_history():
    verdict = {
        "why_check": [
            {"id": "mc-a", "kind": "example_check", "evidence": "numbers compared"},
            {"id": "mc-b", "kind": "derivation"},
        ]
    }
    assert [i["target_id"] for i in understanding.brief_issues(verdict, BRIEF)] == [
        "mc-a"
    ]
    assert understanding.brief_issues({}, {**BRIEF, "genre": "history"}) == []
    with pytest.raises(VideoError, match="missing: mc-b"):
        understanding.brief_issues({"why_check": verdict["why_check"][:1]}, BRIEF)


def test_math_brief_and_script_go_through_the_learner_test_end_to_end(
    tmp_path, monkeypatch
):
    import asyncio
    import json
    from test_editorial_brief import brief, session_with_brief
    from test_editorial_agent import story, verdict
    from services.explainer_video.lab.director.stages.editorial import registry

    session = session_with_brief(tmp_path, monkeypatch)
    state = {"learner": "example_only", "why": "example_check", "learner_calls": 0}

    class Reviewer:
        async def review(self, messages):
            if "课程编辑" in messages[0]["content"]:
                return {
                    "pass": True,
                    "observations": ["On the core."],
                    "issues": [],
                    "why_check": [
                        {"id": f"p{i}", "kind": state["why"], "evidence": "e"}
                        for i in range(3)
                    ],
                }
            if "目标观众" in messages[0]["content"]:
                state["learner_calls"] += 1
                assert "hidden" not in messages[1]["content"]
                return {
                    "points": [
                        point(f"p{i}", state["learner"])
                        | {
                            "steps": [
                                {"shot_id": "beat-0", "seen": "x"},
                                {"shot_id": "beat-1", "seen": "y"},
                            ]
                        }
                        for i in range(3)
                    ]
                }
            return verdict()

    tools = registry(session, Reviewer())

    def call(name, **kwargs):
        async def go():
            return [
                json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
            ][-1]

        return asyncio.run(go())

    assert call("set_brief", brief=brief(genre="math"))["ok"]
    first = call("review_brief")
    assert not first["pass"] and all(
        "example_check" in i["evidence"] for i in first["issues"]
    )
    state["why"] = "derivation"
    assert (
        call("set_brief", brief=brief(genre="math", depth="derive it"))["ok"]
        and call("review_brief")["pass"]
    )
    data = story()
    data["coverage"] = {f"p{i}": [data["shots"][i]["id"]] for i in range(3)}
    data["narrative_design"]["omitted_and_why"] = "hidden intent"
    assert call("write_story", story=data)["ok"]
    reviewed = call("review_story")
    assert not reviewed["story"]["pass"] and {
        i["target_id"] for i in reviewed["story"]["issues"]
    } == {"p0", "p1", "p2"}
    state["learner"] = "reasoned"
    data["logline"] = data["logline"] + " (derived)"
    assert call("write_story", story=data)["ok"]
    reviewed = call("review_story")
    assert (
        reviewed["story"]["pass"]
        and reviewed["story"]["learner"]["points"][0]["kind"] == "reasoned"
    )
    assert call("submit_story")["ok"] and state["learner_calls"] == 2


def test_script_reading_speed_says_what_fits():
    from services.explainer_video.lab.director.stages.produce import story_feedback

    shot = {
        "id": "s5",
        "action_timeline": [{}, {}, {}],
        "captions": [
            {
                "start": 0,
                "end": 4,
                "zh": "维数d⟺体积按δ^(3-d)缩放；猜想d=3，二三四。",
                "en": "a b c d e f g h i",
            }
        ],
    }
    text = story_feedback(
        {"shots": [shot]}, {"film_seconds": [0, 999]}
    )  # 23 units in 4 s: over the 10% slack
    assert (
        "23 Chinese reading units" in text
        and "aim for at most 18 units" in text
        and "at least 5.2s" in text
    )


def test_numbers_in_a_chinese_subtitle_are_read_as_items_not_digit_by_digit():
    from services.explainer_video.lab.director.stages.session import reading_units

    assert reading_units("这是一条字幕。") == 7
    assert (
        reading_units("1995年下界2.5，1999年才到2.500000001，几十年只动了0.000000001。")
        == 28
    )  # 48 glyphs


def test_an_approved_brief_can_be_rescoped_with_a_fresh_review_budget(
    tmp_path, monkeypatch
):
    import asyncio
    import json
    from test_editorial_brief import brief, session_with_brief
    from services.explainer_video.lab.director.stages.editorial import (
        registry,
        MAX_BRIEF_REVIEWS,
    )

    session = session_with_brief(tmp_path, monkeypatch)
    passes = iter([True] * MAX_BRIEF_REVIEWS + [False] * MAX_BRIEF_REVIEWS + [True])

    class Reviewer:
        async def review(self, messages):
            ok = next(passes)
            return {
                "pass": ok,
                "observations": ["o"],
                "issues": [] if ok else [{"evidence": "off topic"}],
            }

    tools = registry(session, Reviewer())

    def call(name, **kwargs):
        async def go():
            return [
                json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
            ][-1]

        return asyncio.run(go())

    for i in range(MAX_BRIEF_REVIEWS):  # approved briefs, re-scoped each time
        assert (
            call("set_brief", brief=brief(depth=f"v{i}"))["ok"]
            and call("review_brief")["pass"]
        )
    for i in range(MAX_BRIEF_REVIEWS):  # failures in a row use up the budget
        assert (
            call("set_brief", brief=brief(depth=f"w{i}"))["ok"]
            and not call("review_brief")["pass"]
        )
    assert call("set_brief", brief=brief(depth="last"))["ok"]
    monkeypatch.setenv("EXPLAINER_ACCEPT_WITH_ISSUES", "0")
    assert "failed reviews in a row" in call("review_brief")["error"]
    # Unattended (default): one closing review (the reviewer passes it here), then the script can be written.
    monkeypatch.delenv("EXPLAINER_ACCEPT_WITH_ISSUES")
    assert call("review_brief")["pass"] and session.brief_approved()


def test_a_brief_that_never_passes_stops_after_the_closing_review(
    tmp_path, monkeypatch
):
    import asyncio
    import json
    from test_editorial_brief import brief, session_with_brief
    from services.explainer_video.lab.director.stages.editorial import (
        registry,
        MAX_BRIEF_REVIEWS,
    )

    session = session_with_brief(tmp_path, monkeypatch)

    class Reviewer:
        async def review(self, messages):
            return {
                "pass": False,
                "observations": ["o"],
                "issues": [{"evidence": "still thin"}],
            }

    tools = registry(session, Reviewer())

    def call(name, **kwargs):
        async def go():
            return [
                json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
            ][-1]

        return asyncio.run(go())

    for i in range(MAX_BRIEF_REVIEWS):
        assert (
            call("set_brief", brief=brief(depth=f"w{i}"))["ok"]
            and not call("review_brief")["pass"]
        )
    assert not call("review_brief")["pass"]  # the closing review (same brief allowed)
    last = call("review_brief")
    assert not last["ok"] and "no automatic pass" in last["error"]
    assert not session.brief_approved()
    assert session.state["status"] == "needs_human_editorial_judgement"


def test_suggested_caption_time_is_always_enough():
    from services.explainer_video.lab.director.stages.session import validate_story
    from test_director_film import story

    data = story()
    cap = data["shots"][0]["captions"][0]
    cap.update(
        start=5.2,
        end=8.3,
        zh="字" * 22,
        en="one two three four five six seven eight nine",
    )
    with pytest.raises(VideoError, match=r"at least (\d+\.\d)s") as error:
        validate_story(data)
    import re

    need = float(re.search(r"at least (\d+\.\d)s", str(error.value)).group(1))
    cap["end"] = round(5.2 + need, 2)
    validate_story(data)  # following the suggestion passes


def test_brief_needs_a_dated_latest_status_from_a_fresh_search(tmp_path, monkeypatch):
    from test_editorial_brief import brief, session_with_brief

    session = session_with_brief(tmp_path, monkeypatch)
    with pytest.raises(VideoError, match="status_as_of is missing"):
        session.set_brief(brief(status_as_of=None))
    session.state["searches"] = [
        q for q in session.state["searches"] if "latest" not in q["query"]
    ]
    with pytest.raises(VideoError, match="latest developments first"):
        session.set_brief(brief())


def test_shot_patch_error_names_the_known_shots():
    from services.explainer_video.lab.director.stages.revise_story import (
        apply_story_patches,
    )

    with pytest.raises(VideoError, match="known shot ids: a, b"):
        apply_story_patches(
            {"shots": [{"id": "a"}, {"id": "b"}]},
            [{"op": "replace", "shot_id": "zz", "path": "/captions", "value": []}],
        )


def test_brief_review_sees_what_the_latest_status_search_returned(
    tmp_path, monkeypatch
):
    import asyncio
    import json
    import time
    from test_editorial_brief import brief, session_with_brief
    from services.explainer_video.lab.director.stages.editorial import registry

    session = session_with_brief(tmp_path, monkeypatch)
    session.state["sources"]["s9"] = {
        "id": "s9",
        "url": "https://example.org/news",
        "title": "Working with academic communities",
        "snippet": "Our models produced a proof in every dimension (claimed).",
        "status": "search_hit",
    }
    session.state["searches"].append(
        {"query": "topic latest " + time.strftime("%Y"), "source_ids": ["s9"]}
    )
    seen = {}

    class Reviewer:
        async def review(self, messages):
            seen["prompt"] = messages[-1]["content"]
            return {"pass": True, "observations": ["ok"], "issues": []}

    tools = registry(session, Reviewer())

    async def call(name, **kwargs):
        return [
            json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    assert (
        asyncio.run(call("set_brief", brief=brief()))["ok"]
        and asyncio.run(call("review_brief"))["ok"]
    )
    assert (
        "every dimension (claimed)" in seen["prompt"]
        and "尚未独立验证" in seen["prompt"]
    )


def test_definition_and_status_points_are_not_weak():
    verdict = {
        "why_check": [
            {"id": "mc-a", "kind": "definition"},
            {"id": "mc-b", "kind": "status"},
        ]
    }
    assert understanding.brief_issues(verdict, BRIEF) == []


def test_admin_leads_reach_the_brief_editor(tmp_path, monkeypatch):
    import asyncio
    import json
    from test_editorial_brief import brief, session_with_brief
    from services.explainer_video.lab.director.stages.editorial import registry

    session = session_with_brief(tmp_path, monkeypatch)
    (session.folder / "admin-leads.json").write_text(
        json.dumps(
            [{"note": "A lab claims a proof in all dimensions; verify.", "by": "admin"}]
        )
    )
    seen = {}

    class Reviewer:
        async def review(self, messages):
            seen["prompt"] = messages[-1]["content"]
            return {"pass": True, "observations": ["ok"], "issues": []}

    tools = registry(session, Reviewer())

    async def call(name, **kwargs):
        return [
            json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    asyncio.run(call("set_brief", brief=brief()))
    asyncio.run(call("review_brief"))
    assert (
        "claims a proof in all dimensions" in seen["prompt"]
        and "审核员提供的研究线索" in seen["prompt"]
    )


def test_a_gateway_refusal_first_drops_the_agents_own_narration(tmp_path):
    import json
    from services.explainer_video.lab.director.robust import gateway

    (tmp_path / "editorial-session.json").write_text(
        json.dumps(
            {
                "sources": {},
                "facts": {},
                "provider_failure": {"category": "gateway_waf_response"},
            }
        )
    )
    history = [
        {"role": "user", "content": "go"},
        {
            "role": "assistant",
            "content": "long reasoning prose",
            "tool_calls": [
                {"id": "c1", "function": {"name": "read_source", "arguments": "{}"}}
            ],
        },
        {
            "role": "tool",
            "tool_call_id": "c1",
            "content": json.dumps({"ok": True, "source_id": "s1"}),
        },
    ]
    (tmp_path / "editorial-history.json").write_text(json.dumps(history))
    assert gateway.withdraw(tmp_path) == ["prose"]
    saved = json.loads((tmp_path / "editorial-history.json").read_text())
    assert (
        saved[1]["content"] == ""
        and saved[1]["tool_calls"]
        and saved[2]["content"] == history[2]["content"]
    )


def test_a_run_folder_cannot_be_produced_by_two_processes(tmp_path):
    import os
    import subprocess
    import sys
    from services.explainer_video.lab.director.develop import acquire

    sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        (tmp_path / "run.lock").write_text(f"{sleeper.pid}\n")
        with pytest.raises(SystemExit, match="already being produced"):
            acquire(tmp_path)
    finally:
        sleeper.kill()
        sleeper.wait()
    acquire(tmp_path)  # the holder is gone: the lock is taken over
    assert (tmp_path / "run.lock").read_text().split()[0] == str(os.getpid())


def test_setup_and_application_points_lean_on_a_derived_point():
    # determinant 11-05: a preview of the relation and an application of it were refused although mc-b derived it.
    ok = {
        "why_check": [
            {"id": "mc-a", "kind": "setup", "relies_on": "mc-b"},
            {"id": "mc-b", "kind": "derivation"},
        ]
    }
    assert understanding.brief_issues(ok, BRIEF) == []
    bad = {
        "why_check": [
            {"id": "mc-a", "kind": "application", "relies_on": "mc-b"},
            {"id": "mc-b", "kind": "example_check"},
        ]
    }
    assert {i["target_id"] for i in understanding.brief_issues(bad, BRIEF)} == {
        "mc-a",
        "mc-b",
    }
