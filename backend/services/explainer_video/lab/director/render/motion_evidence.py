"""Extra review frames rendered from an exact existing Canvas preview."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw

from .... import VideoError
from . import canvas


def focused_times(shot):
    """Sample a short closing action more densely while covering the earlier shot."""
    duration = shot["duration"]
    beats = shot.get("beats") or []
    boundaries = [action["at"] for action in shot.get("action_timeline") or []]
    if beats and beats[-1]["end"] == duration:
        boundaries.append(beats[-1]["start"])
    # A closing action shorter than one regular sample gap needs its own frames.
    closing = [at for at in boundaries if duration / 8 >= duration - at >= 0.75]
    if not closing:
        return ()
    start = min(closing)
    times = [start * (i + 0.5) / 5 for i in range(5)]
    times.extend(
        start + (duration - start) * fraction for fraction in (0.125, 0.5, 0.875)
    )
    return tuple(round(at, 3) for at in times)


def capture_focused_motion(preview, shot, source):
    """Return a time-labelled strip of actual frames for a current preview."""
    times = focused_times(shot)
    if not times:
        return None
    if preview.get("identity") != canvas.identity(shot, source):
        raise VideoError(
            "Focused motion evidence requires the current preview identity"
        )
    directory = Path(preview["directory"])
    cache_key = sha256(json.dumps(times).encode()).hexdigest()[:12]
    target = directory / f"motion-focused-{cache_key}.jpg"
    if target.is_file():
        return target

    canvas.validate_source(source)
    with TemporaryDirectory(prefix="motion-", dir=directory.parent) as temporary:
        frames = Path(temporary)
        request = {
            "payload": {
                "shot": shot,
                "source": source,
                "brand_sprite": canvas.brand_svg(),
                "aesthetic": canvas.themed(
                    shot.get("theme"), subject_required=shot.get("subject_required")
                ),
            },
            "directory": str(frames),
            "times": times,
            "video": False,
        }
        try:
            proc = subprocess.run(
                [sys.executable, str(canvas.HERE / "worker.py")],
                input=json.dumps(request, ensure_ascii=False),
                capture_output=True,
                text=True,
                timeout=90,
                env={
                    "PATH": "/usr/bin:/bin:/usr/local/bin",
                    "PYTHONIOENCODING": "utf-8",
                    "PYTHONDONTWRITEBYTECODE": "1",
                },
            )
        except subprocess.TimeoutExpired as error:
            raise VideoError(
                "Focused motion evidence timed out after 90 seconds"
            ) from error
        if proc.returncode:
            raise VideoError(
                "Focused motion capture failed: "
                + canvas.worker_error(proc.stderr, source)
            )
        result = json.loads(proc.stdout)
        if (
            not result["deterministic"]
            or result["errors"]
            or tuple(row["seconds"] for row in result["states"]) != times
        ):
            raise VideoError(
                "Focused motion capture did not produce the requested deterministic frames"
            )

        strip = Image.new("RGB", (2560, 780), "#07101b")
        labels = ImageDraw.Draw(strip)
        for index, at in enumerate(times):
            x, y = index % 4 * 640, index // 4 * 390
            with Image.open(frames / f"frame-{index:02}.jpg") as frame:
                strip.paste(frame.resize((640, 360)), (x, y + 30))
            labels.text((x + 8, y + 8), f"motion {at:.2f}s", fill="#c7d4de")
        staged = frames / target.name
        strip.save(staged, quality=92)
        staged.replace(target)
    return target
