import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from services.explainer_video import VideoError
from services.explainer_video.lab.director.render import motion_evidence


def test_motion_sampler_covers_early_shot_and_short_closing_action():
    shot = {
        "duration": 30,
        "beats": [{"start": 0, "end": 24}, {"start": 24, "end": 30}],
        "action_timeline": [{"at": sec} for sec in (0, 12, 24, 26, 28, 30)],
    }
    assert motion_evidence.focused_times(shot) == (
        2.8,
        8.4,
        14,
        19.6,
        25.2,
        28.25,
        29,
        29.75,
    )
    assert motion_evidence.focused_times({"duration": 30}) == ()
    assert motion_evidence.focused_times(
        {
            "duration": 18,
            "beats": [{"start": 0, "end": 16}, {"start": 16, "end": 18}],
        }
    )[-3:] == (16.25, 17, 17.75)


def test_focused_strip_is_bound_to_the_current_preview_and_keeps_eight_frames(
    tmp_path, monkeypatch
):
    shot = {"duration": 20, "action_timeline": [{"at": 18}]}
    source = "a current source"
    preview = {"identity": "current", "directory": str(tmp_path)}
    times = motion_evidence.focused_times(shot)
    calls = []
    monkeypatch.setattr(motion_evidence.canvas, "identity", lambda *args: "current")
    monkeypatch.setattr(motion_evidence.canvas, "validate_source", lambda source: None)

    def capture(command, **options):
        request = json.loads(options["input"])
        calls.append(request)
        assert request["payload"]["source"] == source
        assert request["payload"]["shot"] == shot
        assert request["times"] == list(times)
        assert request["video"] is False
        assert options["timeout"] == 90
        for index in range(8):
            color = (10, 20 + 25 * index, 30)
            Image.new("RGB", (32, 18), color).save(
                Path(request["directory"]) / f"frame-{index:02}.jpg"
            )
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps(
                {
                    "deterministic": True,
                    "errors": [],
                    "states": [{"seconds": at} for at in times],
                }
            ),
        )

    monkeypatch.setattr(motion_evidence.subprocess, "run", capture)
    path = motion_evidence.capture_focused_motion(preview, shot, source)
    with Image.open(path) as strip:
        assert strip.size == (2560, 780)
        for index in range(8):
            pixel = strip.getpixel((index % 4 * 640 + 320, index // 4 * 390 + 200))
            assert abs(pixel[1] - (20 + 25 * index)) <= 2
    assert motion_evidence.capture_focused_motion(preview, shot, source) == path
    assert len(calls) == 1
    with pytest.raises(VideoError, match="current preview identity"):
        motion_evidence.capture_focused_motion(
            {**preview, "identity": "stale"}, shot, source
        )
