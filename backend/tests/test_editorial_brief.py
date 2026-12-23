"""Brief stage: core focus before any script, reviewed; coverage enforced."""

import asyncio
import json

import pytest

from services.explainer_video import VideoError
from services.explainer_video.lab.director.stages.editorial import (
    EditorialSession,
    playbook,
    registry,
)
from test_editorial_agent import seed, story


def brief(**changes):
    data = {
        "genre": "history",
        "audience": "adult learners, no background",
        "core_question": "What were the voyages and why did they matter?",
        "must_cover": [
            {
                "id": f"p{i}",
                "point": f"Point {i}",
                "why": f"Shown step by step from fact {i}: object and symbol linked",
                "fact_ids": [f"f{i}"],
            }
            for i in range(3)
        ],
        "out_of_scope": ["ship-size dispute details"],
        "depth": "overview with one cause and one consequence",
        "status_as_of": {
            "date": __import__("time").strftime("%Y-%m-%d"),
            "latest": "No new finding changes the basic account (checked today).",
            "source_ids": ["s0"],
        },
    }
    data.update(changes)
    return data


def session_with_brief(tmp_path, monkeypatch):
    monkeypatch.setenv("EXPLAINER_REQUIRE_BRIEF", "1")
    session = EditorialSession(tmp_path, "A question")
    seed(session)
    return session


def test_brief_validation_names_what_is_missing(tmp_path, monkeypatch):
    session = session_with_brief(tmp_path, monkeypatch)
    with pytest.raises(VideoError, match="genre must be one of"):
        session.set_brief(brief(genre="poetry"))
    with pytest.raises(VideoError, match="3–6 knowledge points"):
        session.set_brief(brief(must_cover=[]))
    with pytest.raises(VideoError, match="unknown: \\['nope'\\]"):
        session.set_brief(
            brief(must_cover=[{"id": "p", "point": "x", "fact_ids": ["nope"]}] * 3)
        )
    assert session.set_brief(brief())["next"] == "review_brief"


def test_no_script_before_an_approved_brief_and_every_point_must_be_taught(
    tmp_path, monkeypatch
):
    session = session_with_brief(tmp_path, monkeypatch)
    with pytest.raises(VideoError, match="set_brief"):
        session.set_story(story())

    class Reviewer:
        def __init__(self):
            self.prompts = []
            self.passes = [False, True]

        async def review(self, messages):
            self.prompts.append(messages[1]["content"])
            ok = self.passes.pop(0)
            return {
                "pass": ok,
                "observations": ["Checked the focus."],
                "issues": []
                if ok
                else [{"evidence": "Core question is a side detail."}],
            }

    reviewer = Reviewer()
    tools = registry(session, reviewer)

    async def call(name, **kwargs):
        return [
            json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    assert (await_(call("set_brief", brief=brief())))["ok"]
    first = await_(call("review_brief"))
    assert not first["pass"] and "side detail" in first["issues"][0]["evidence"]
    assert "already reviewed" in await_(call("review_brief"))["error"]
    await_(
        call(
            "set_brief",
            brief=brief(
                core_question="What happened on the voyages, and why did they stop?"
            ),
        )
    )
    second = await_(call("review_brief"))
    assert second["pass"] and second["next"] == "write_story"
    assert "上一轮提出的问题" in reviewer.prompts[1] and "偏题" in reviewer.prompts[0]
    data = story()
    data["coverage"] = {"p0": [data["shots"][0]["id"]], "p1": [data["shots"][1]["id"]]}
    with pytest.raises(VideoError, match=r"not taught by any shot: \['p2'\]"):
        session.set_story(data)
    data["coverage"]["p2"] = [data["shots"][2]["id"]]
    session.set_story(data)
    assert session.state["story"]["coverage"]["p2"] == [data["shots"][2]["id"]]


def await_(coroutine):
    return asyncio.run(coroutine)


def test_playbook_returns_the_chosen_genre_with_shared_density_rules():
    math = playbook("math")
    assert (
        "单位时间新增的理解与使用能力" in math
        and "## math" in math
        and "## history" not in math
    )
    assert "## physics" in playbook("chemistry")
    assert "## history" in playbook(None) and "## math" in playbook(None)


def test_a_run_with_a_brief_can_go_all_the_way_to_submit(tmp_path, monkeypatch):
    from test_editorial_agent import verdict

    session = session_with_brief(tmp_path, monkeypatch)

    class Reviewer:
        async def review(self, messages):
            if "课程编辑" in messages[0]["content"]:
                return {"pass": True, "observations": ["On the core."], "issues": []}
            return verdict()

    tools = registry(session, Reviewer())

    async def call(name, **kwargs):
        return [
            json.loads(x) async for x in tools.get(name).async_stream_run(**kwargs)
        ][-1]

    assert (
        await_(call("set_brief", brief=brief()))["ok"]
        and await_(call("review_brief"))["pass"]
    )
    data = story()
    data["coverage"] = {f"p{i}": [data["shots"][i]["id"]] for i in range(3)}
    assert await_(call("write_story", story=data))["ok"]
    reviewed = await_(call("review_story"))
    assert reviewed["science"]["pass"] and reviewed["story"]["pass"]
    submitted = await_(call("submit_story"))
    assert (
        submitted["ok"]
        and session.state["status"] == "story_ready_for_visual_development"
    )


def test_reading_many_sources_without_recording_a_fact_is_paused():
    from services.explainer_video.lab.director.stages import editorial as ed

    assert ed.MAX_UNRECORDED_READS == 6


def test_passages_read_without_recording_are_paused_and_re_reads_are_flagged(tmp_path):
    # Bench kakeya v6 11-06: 298 calls, 4 facts; the same passage read 25 times because unrecorded text left the memory.
    import asyncio
    import json
    import inspect
    from services.explainer_video.lab.director.stages import editorial as ed
    from services.explainer_video.lab.director.stages.editorial import (
        EditorialSession,
        registry,
    )

    session = EditorialSession(tmp_path, "A question")
    for i in range(3):
        session.state["sources"][f"s{i}"] = {
            "id": f"s{i}",
            "url": f"https://example.org/{i}",
            "title": "t",
            "status": "read",
            "text": "x" * 30000,
        }
    tools = registry(session, None, None, None)

    async def read(sid, offset=0):
        return [
            json.loads(x)
            async for x in tools.get("read_source").async_stream_run(
                source_id=sid, offset=offset
            )
        ][-1]

    assert "reread" not in asyncio.run(read("s0"))
    assert "reread" in asyncio.run(read("s0"))  # the same passage again: flagged
    for sid, off in (("s0", 14000), ("s1", 0), ("s2", 0)):
        assert asyncio.run(read(sid, off))["ok"]
    refused = asyncio.run(read("s2", 14000))  # a 5th passage with nothing recorded
    assert not refused["ok"] and "record_fact now" in refused["error"]
    assert asyncio.run(read("s1", 0))[
        "ok"
    ]  # re-reading one of them to quote it is allowed
    session.state[
        "passages_since_record"
    ] = []  # what record_fact does (EditorialSession.add_fact)
    assert asyncio.run(read("s2", 14000))["ok"]
    assert "limit=36,keep=14" in "".join(
        inspect.getsource(ed).split()
    )  # 不受格式化换行影响
