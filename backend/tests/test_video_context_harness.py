import json

import pytest
from PIL import Image

from services.explainer_video.lab.director import context_replay
from services.explainer_video.lab.director.core import context
from services.explainer_video.lab.director.perceive.frames import (
    attach_frames,
    course_reference_message,
    frame_message,
)


def test_budget_accounts_for_images_and_bounds_output(tmp_path, monkeypatch):
    monkeypatch.setattr(context, "CONTEXT_WINDOW", 6000)
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "x" * 1000},
                {
                    "type": "image_url",
                    "image_url": {"url": "data:image/jpeg;base64,AAAA"},
                },
            ],
        }
    ]
    original = {"max_tokens": 4096}
    result, settings = context.prepare_request(
        tmp_path,
        "visual",
        "one",
        "shot",
        messages,
        original,
        dependencies={"story_key": "draft"},
    )
    assert result["estimated_image_tokens"] == 1024
    assert settings == original
    _, settings = context.prepare_request(
        tmp_path, "visual", "two", "shot", messages, {"max_tokens": 8000}
    )
    assert 4096 < settings["max_tokens"] < 6000
    messages[0]["content"].append(messages[0]["content"][1])
    with pytest.raises(context.ContextBudgetExceeded):
        context.prepare_request(tmp_path, "visual", "three", "shot", messages, original)
    summary = context_replay.replay(tmp_path)["shot"]
    assert summary["requests"] == 3 and summary["rejected"] == 1


def test_card_reference_can_accompany_current_preview(tmp_path):
    for name in ("relevant.jpg", "other.jpg", "preview.jpg"):
        Image.new("RGB", (16, 16)).save(tmp_path / name)
    task = {
        "cards": [
            {"title": "Relevant", "images": ["relevant.jpg"], "text": r"$v^2$"},
            {"title": "Other", "images": ["other.jpg"], "text": "source body"},
        ]
    }
    assert context.read_course_card(task, 1)["text"] == r"$v^2$"
    assert "text" not in context.course_material_index(task)["cards"][0]
    reference = course_reference_message(tmp_path, task, drawing=True, indices=[1])
    reference["keep_with_preview"] = True
    sent = attach_frames(
        [reference, frame_message("Latest preview", [tmp_path / "preview.jpg"])]
    )
    assert [len(row["content"]) for row in sent] == [2, 2]
    assert "Other" not in json.dumps(sent)
    assert all("reference_kind" not in row for row in sent)


def test_legacy_calculation_history_reopens_with_retrievable_evidence(tmp_path):
    result = {
        "ok": True,
        "source_digest": "old-source",
        "samples": [
            {
                "seconds": 0,
                "id": "motion",
                "values": {"array": list(range(2000))},
                "dependencies": {"array": []},
            }
        ],
    }
    messages = [
        {
            "role": "assistant",
            "tool_calls": [{"id": "legacy", "function": {"name": "write_calculation"}}],
        },
        {"role": "tool", "tool_call_id": "legacy", "content": json.dumps(result)},
    ]

    def save(row):
        return context.save_calculation_evidence(
            tmp_path,
            "s1",
            row["source_digest"],
            row["samples"],
            [],
        )

    projected = context.view_shot_history(messages, calculation_reference=save)
    summarized = json.loads(projected[1]["content"])
    assert summarized["samples"][0]["values"]["array"] == {
        "length": 2000,
        "head": [0, 1, 2, 3],
    }
    retrieved = context.read_calculation_evidence(
        tmp_path,
        "s1",
        summarized["evidence_id"],
        "array",
        element_offset=1996,
    )
    assert retrieved["samples"][0]["value"] == [1996, 1997, 1998, 1999]
    assert json.loads(messages[1]["content"]) == result
