"""core.memory.CompactingMemory: append-only views between compactions (prefix cache), frozen summaries,
persisted compaction point, trailing live state, and a request view that stays stable after sanitize."""

import asyncio
import json

from services.explainer_video.lab.director.core.memory import (
    CompactingMemory,
    digest,
    load,
    state_path,
)
from services.explainer_video.lab.director.robust.waf import sanitize


def turn(i, result="ok"):
    call = {
        "id": f"c{i}",
        "type": "function",
        "function": {
            "name": "render_preview",
            "arguments": json.dumps({"shot_id": "s1"}),
        },
    }
    return [
        {"role": "assistant", "content": f"thinking {i} " * 20, "tool_calls": [call]},
        {
            "role": "tool",
            "tool_call_id": f"c{i}",
            "content": json.dumps(
                {
                    "technical_pass": False,
                    "issues": ["text_collision"],
                    "n": i,
                    "body": result * 50,
                }
            ),
        },
    ]


def views(memory, turns, **kw):
    out = []
    for i in range(turns):
        out.append(asyncio.run(memory.render(None, kw.get("budget"))))
        for m in turn(i):
            memory.append(m)
    return out


def is_prefix(a, b):
    return len(a) <= len(b) and b[: len(a)] == a


def test_views_only_grow_between_compactions_and_compact_rarely():
    memory = CompactingMemory(
        limit=12, keep=4, messages=[{"role": "user", "content": "task"}]
    )
    seq = views(memory, 30)
    breaks = [i for i in range(1, len(seq)) if not is_prefix(seq[i - 1], seq[i])]
    assert len(breaks) == len(memory.compactions) and 3 <= len(breaks) <= 6
    for v in seq:
        assert v[0] == {"role": "user", "content": "task"}  # the task is never dropped
        live = [
            m for m in v[1:] if not str(m.get("content", "")).startswith("[Memory]")
        ]
        assert (
            not live or live[0]["role"] != "tool"
        )  # never starts on an orphan tool result
    assert (
        memory.all_messages()[0]["content"] == "task"
        and len(memory.all_messages()) == 61
    )  # history untouched


def test_summary_is_frozen_until_the_next_compaction_and_carries_the_snapshot():
    calls = []
    memory = CompactingMemory(
        limit=8,
        keep=4,
        messages=[{"role": "user", "content": "task"}],
        snapshot=lambda: calls.append(1) or f"source v{len(calls)}",
    )
    seq = views(memory, 12)
    summaries = [
        next(
            (
                m["content"]
                for m in v
                if str(m.get("content", "")).startswith("[Memory]")
            ),
            None,
        )
        for v in seq
    ]
    assert (
        len(calls) == len(memory.compactions) >= 1
    )  # snapshot taken only when compacting
    first = next(s for s in summaries if s)
    assert (
        "render_preview(shot_id=s1) → technical_pass=False" in first
        and "source v1" in first
    )
    run = [s for s in summaries if s == first]
    assert len(run) >= 2  # unchanged across the following turns


def test_trailer_is_sent_last_and_never_stored():
    state = {"n": 0}
    memory = CompactingMemory(
        limit=10,
        keep=4,
        messages=[{"role": "user", "content": "task"}],
        trailer=lambda: f"[State] {state['n']}",
    )
    v1 = asyncio.run(memory.render(None))
    for m in turn(0):
        memory.append(m)
    state["n"] = 1
    v2 = asyncio.run(memory.render(None))
    assert v1[-1]["content"] == "[State] 0" and v2[-1]["content"] == "[State] 1"
    assert is_prefix(
        v1[:-1], v2[:-1]
    )  # only the trailer differs from the cached prefix
    assert not any("[State]" in str(m.get("content")) for m in memory.all_messages())


def test_token_budget_compacts_instead_of_sliding():
    memory = CompactingMemory(
        limit=100,
        keep=6,
        messages=[{"role": "user", "content": "task"}],
        max_live_tokens=3000,
    )
    seq = views(memory, 20)
    assert memory.compactions and all(
        c["reason"] == "tokens" for c in memory.compactions
    )
    assert sum(not is_prefix(a, b) for a, b in zip(seq, seq[1:])) == len(
        memory.compactions
    )


def test_state_round_trip_and_mismatch(tmp_path):
    history = tmp_path / "film-shot-s1-history.json"
    memory = CompactingMemory(
        limit=8,
        keep=4,
        messages=[{"role": "user", "content": "task"}],
        snapshot=lambda: "src",
    )
    views(memory, 10)
    history.write_text(json.dumps(memory.all_messages()))
    state_path(history).write_text(json.dumps(memory.state()))
    again = load(history, json.loads(history.read_text()), limit=8, keep=4)
    assert again.base == memory.base and again.view() == memory.view()
    changed = json.loads(history.read_text())
    changed[memory.base] = {"role": "user", "content": "withdrawn by WAF recovery"}
    reset = load(history, changed, limit=8, keep=4)
    assert reset.base == 0 and reset.compactions[-1]["reason"] == "state_mismatch"


def test_stable_sanitize_keeps_views_prefix_stable_while_default_does_not():
    memory = CompactingMemory(
        limit=40, keep=10, messages=[{"role": "user", "content": "task"}]
    )
    seq = views(memory, 8)
    stable = [sanitize(v, keep_prose=0, keep_results=0) for v in seq]
    assert all(is_prefix(a, b) for a, b in zip(stable, stable[1:]))
    default = [sanitize(v) for v in seq]
    assert not all(is_prefix(a, b) for a, b in zip(default, default[1:]))
    assert all(
        m.get("content") == "" for v in stable for m in v if m["role"] == "assistant"
    )  # no narration sent


def test_digest_is_subject_free():
    lines = digest(turn(3, result="xy"))  # long text fields are left out
    assert lines == [
        "- render_preview(shot_id=s1) → technical_pass=False, issues=[text_collision], n=3"
    ]


def test_timing_problems_name_the_patch_path_not_only_the_shot_id():
    # vla 11-05: "s3 caption 3" was patched at /shots/3 (which is s4) six times.
    from services.explainer_video.lab.director.stages.produce import timing_plan

    story = {
        "shots": [
            {
                "id": "s1",
                "duration": 10,
                "captions": [{"start": 0, "end": 10, "zh": "好", "en": "ok"}],
            },
            {
                "id": "s3",
                "duration": 4,
                "captions": [
                    {
                        "start": 0,
                        "end": 1,
                        "zh": "这是一个非常非常长的字幕句子",
                        "en": "a b c d e f g",
                    }
                ],
            },
        ]
    }
    text = timing_plan(story, {"film_seconds": [10, 30]})
    # 路径必须写成 patch_story 真正接受的形状：shot_id 单独放 + 相对 path。
    # 旧文案写的是绝对路径 /shots/1/captions/0，模型照抄后又被"path must be relative"拒绝（11-12 三场 7 次）。
    assert 's3 caption 0 (patch: shot_id "s3", path "/captions/0"' in text
    assert "/shots/1/captions/0" not in text


def test_a_caption_a_little_over_the_target_pace_is_not_refused():
    from services.explainer_video.lab.director.stages.produce import timing_plan

    ok = {
        "shots": [
            {
                "id": "s1",
                "duration": 20,
                "captions": [
                    {
                        "start": 0,
                        "end": 6,
                        "zh": "证" * 28,
                        "en": "a b c d e f g h i j k l m",
                    }
                ],
            }
        ]
    }
    assert (
        timing_plan(ok, {"film_seconds": [10, 30]}) == ""
    )  # 28 units in 6 s: 4.7/s, within 10% of 4.5
    bad = {
        "shots": [
            {
                "id": "s1",
                "duration": 20,
                "captions": [{"start": 0, "end": 6, "zh": "证" * 34, "en": "a b"}],
            }
        ]
    }
    assert "caption 0" in timing_plan(bad, {"film_seconds": [10, 30]})


def test_request_projection_keeps_raw_history_and_latest_preview():
    from agent_core.memory.base import estimate_tokens
    from services.explainer_video.lab.director.core.context import view_shot_history

    messages = turn(1) + turn(2) + turn(3)
    for index in (1, 3, 5):
        preview = {
            "ok": True,
            "identity": str(index),
            "technical_pass": False,
            "layout_issues": [{"kind": "text_collision", "evidence": "x" * 12000}],
        }
        if index == 3:
            preview["planning_return"] = {"key": "review-this-contract"}
        messages[index]["content"] = json.dumps(preview)

    memory = CompactingMemory(messages=messages, projection=view_shot_history)
    projected = memory.view()
    assert estimate_tokens(projected) < estimate_tokens(messages)
    assert json.loads(projected[1]["content"])["finding_types"] == ["text_collision"]
    assert projected[3:] == messages[3:]
    assert memory.all_messages() == messages


def test_script_context_archives_only_older_passages_with_recorded_facts():
    from services.explainer_video.lab.director.core.context import (
        view_editorial_history,
    )

    messages = turn(1) + turn(2) + turn(3) + turn(4)
    for index, source in enumerate(["s1", "s2", "s3", "s1"]):
        assistant, result = messages[2 * index : 2 * index + 2]
        assistant["tool_calls"][0]["function"]["name"] = "read_source"
        result["content"] = json.dumps(
            {"ok": True, "source_id": source, "offset": index, "text": "x" * 3000}
        )
    projected = view_editorial_history(
        messages,
        {
            "f1": {"source_id": "s1", "quote": "xxx"},
            "f2": {"source_id": "s2", "quote": "xxx"},
        },
        ["s2"],
    )
    assert json.loads(projected[1]["content"])["recorded_facts"] == ["f1"]
    assert "text" not in json.loads(projected[1]["content"])
    assert projected[2:] == messages[2:]
