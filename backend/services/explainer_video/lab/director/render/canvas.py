"""Topic-neutral registration, isolated execution and visual evidence."""

import atexit
from collections import OrderedDict
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from PIL import Image, ImageDraw
from .... import VideoError, ffmpeg as ff
from ....common import digest, file_digest, rule_digest, _save
from ....common import brand_svg
from ..paths import DOCS
from .sandbox import run_isolated, sandbox_mode

_REAL_RUN_ISOLATED = run_isolated
_POOL_LOCK = threading.Lock()
_VALIDATOR_DAEMON = None
_RENDER_POOL = None
_RENDER_POOL_HOST_MTIME: int = 0
_VALIDATE_CACHE_LOCK = threading.Lock()
_VALIDATE_CACHE: OrderedDict[str, dict] = OrderedDict()
_VALIDATE_CACHE_MAX = 256


def _warm_pool_enabled() -> bool:
    return os.getenv("EXPLAINER_DISABLE_WARM_POOL", "").strip().lower() not in {
        "1",
        "true",
        "yes",
    }


def _get_validator_daemon():
    global _VALIDATOR_DAEMON
    if _VALIDATOR_DAEMON is not None:
        return _VALIDATOR_DAEMON
    with _POOL_LOCK:
        if _VALIDATOR_DAEMON is None:
            from .verify_pool import _SourceValidatorDaemon

            _VALIDATOR_DAEMON = _SourceValidatorDaemon()
        return _VALIDATOR_DAEMON


def _get_render_pool():
    global _RENDER_POOL, _RENDER_POOL_HOST_MTIME
    try:
        host_mtime = (HERE / "canvas_host.js").stat().st_mtime_ns
    except OSError:
        host_mtime = 0
    with _POOL_LOCK:
        if _RENDER_POOL is not None and host_mtime == _RENDER_POOL_HOST_MTIME:
            return _RENDER_POOL
        if _RENDER_POOL is not None:
            try:
                _RENDER_POOL.close()
            except Exception:
                pass
            _RENDER_POOL = None
        from .verify_pool import CanvasVerifyPool

        pool_size = max(1, min(8, int(os.getenv("EXPLAINER_RENDER_POOL_SIZE", "4"))))
        _RENDER_POOL = CanvasVerifyPool(
            num_workers=pool_size,
            default_timeout=90.0,
            eager_start=False,
        )
        _RENDER_POOL_HOST_MTIME = host_mtime
        return _RENDER_POOL


def close_production_pools() -> None:
    """Shut down lazy production Node/Chromium daemons (safe to call on shutdown)."""
    global _VALIDATOR_DAEMON, _RENDER_POOL
    with _POOL_LOCK:
        v = _VALIDATOR_DAEMON
        p = _RENDER_POOL
        _VALIDATOR_DAEMON = None
        _RENDER_POOL = None
    if v is not None:
        try:
            v.close()
        except Exception:
            pass
    if p is not None:
        try:
            p.close()
        except Exception:
            pass


atexit.register(close_production_pools)

HERE = Path(__file__).resolve().parent
REPO_ROOT = Path(__file__).resolve().parents[6]
ACORN = REPO_ROOT / "frontend/node_modules/acorn/dist/acorn.js"
PORTABLE_NODE = REPO_ROOT / ".cache/node/bin/node"


def find_node() -> str | None:
    found = shutil.which("node")
    if found:
        return found
    if PORTABLE_NODE.is_file():
        return str(PORTABLE_NODE)
    return None


def _validate_source_cold(source):
    if not isinstance(source, str) or not 80 <= len(source) <= 60000:
        raise VideoError(
            f"source is {len(source) if isinstance(source, str) else 0} characters; it must be 80–60000"
        )
    node = find_node()
    if not node:
        raise VideoError("node is required for the source parser")
    check = subprocess.run(
        [node, str(HERE / "source_check.cjs"), str(ACORN)],
        input=source,
        capture_output=True,
        text=True,
        timeout=10,
        env={"PATH": "/usr/bin:/bin:/usr/local/bin"},
    )
    if check.returncode:
        raise VideoError("component source rejected: " + check.stderr[-400:])
    return json.loads(check.stdout)


def validate_source(source):
    if not isinstance(source, str) or not 80 <= len(source) <= 60000:
        raise VideoError(
            f"source is {len(source) if isinstance(source, str) else 0} characters; it must be 80–60000"
        )
    src_hash = hashlib.sha256(source.encode("utf-8", errors="ignore")).hexdigest()
    with _VALIDATE_CACHE_LOCK:
        cached = _VALIDATE_CACHE.get(src_hash)
        if cached is not None:
            _VALIDATE_CACHE.move_to_end(src_hash)
            return dict(cached)
    if _warm_pool_enabled():
        try:
            result = _get_validator_daemon().validate(source)
        except VideoError:
            raise
        except Exception:
            result = _validate_source_cold(source)
    else:
        result = _validate_source_cold(source)
    with _VALIDATE_CACHE_LOCK:
        _VALIDATE_CACHE[src_hash] = dict(result)
        while len(_VALIDATE_CACHE) > _VALIDATE_CACHE_MAX:
            _VALIDATE_CACHE.popitem(last=False)
    return result


def identity(shot, source):
    """A rendered preview is valid while the shot, its source and the render-identity files are unchanged (plugins.py)."""
    from ..plugins import identity_files

    legacy = {
        "worker.py": "worker",
        "canvas_host.js": "host",
        "canvas.py": "validation",
        "source_check.cjs": "source_check",
        "layout.py": "layout",
        "aesthetic.json": "aesthetic",
    }
    files = {
        legacy.get(k, k): (rule_digest(p) if p.suffix == ".py" else file_digest(p))
        for k, p in identity_files("render").items()
    }
    return digest({"shot": shot, "source": source, **files})


# The host builds the component with new Function('"use strict";'+source+...);
# V8 reports lines of that body two lines below the author's own source.
FUNCTION_LINE_OFFSET = 2


def worker_error(stderr, source):
    """Agent-actionable summary: the error and where it is in the author's source.

    Browser-automation and host frames are not the author's code and are kept
    only in worker-error.txt beside the shot.
    """
    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    message = next(
        (
            line
            for line in lines
            if not line.startswith("at ")
            and not line.startswith("Traceback")
            and not line.startswith("File ")
        ),
        lines[-1] if lines else "unknown worker error",
    )
    message = re.sub(r"^(?:[\w.]*Error: )?Page\.evaluate: ", "", message)[:300]
    source_lines = source.splitlines()
    frames = []
    references = []
    for name, line, column in re.findall(
        r"at (\S+) \(eval at setup[^)]*\), <anonymous>:(\d+):(\d+)\)", stderr
    ):
        number = int(line) - FUNCTION_LINE_OFFSET
        text = (
            source_lines[number - 1].strip()[:160]
            if 0 < number <= len(source_lines)
            else ""
        )
        frames.append(f"{name} line {number}:{column} `{text}`")
        if text:
            references.append((number, text))
    context = referenced_declarations(source, references)
    return (
        message
        + ("; in your source: " + " <- ".join(frames[:4]) if frames else "")
        + (
            "; referenced declarations (check model shape and indexing): " + context
            if context
            else ""
        )
    )


def referenced_declarations(source, references):
    """Bounded source locations for values used on the failing line.

    This is a lexical aid, not execution/type analysis or an automatic repair.
    Shadowed names use the nearest preceding declaration in the source.
    """
    declarations = {}
    for match in re.finditer(
        r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*([^;\n]{1,400})", source
    ):
        line = source.count("\n", 0, match.start()) + 1
        declarations.setdefault(match[1], []).append((line, match[0]))

    def names(text):
        without_strings = re.sub(r"([\"\'`])(?:\\.|(?!\1).)*?\1", "", text)
        return list(dict.fromkeys(re.findall(r"\b[A-Za-z_$][\w$]*\b", without_strings)))

    pending = [
        (number, name, 0) for number, text in references[:2] for name in names(text)
    ]
    found = []
    seen = set()
    for number, name, depth in pending:
        matches = [row for row in declarations.get(name, []) if row[0] < number]
        if not matches:
            continue
        line, text = matches[-1]
        if (name, line) in seen:
            continue
        seen.add((name, line))
        found.append(f"line {line}: `{text[:220]}`")
        if len(found) >= 6:
            break
        if depth < 1:
            pending.extend((line, n, depth + 1) for n in names(text.partition("=")[2]))
    return " | ".join(found)[:1400]


def themed(theme=None, *, subject_required=False):
    """The aesthetic with the film's chosen theme resolved into its palette (light when none was chosen)."""
    a = json.loads((DOCS / "aesthetic.json").read_text())
    themes = a.get("themes") or {}
    name = theme if theme in themes else ("light" if "light" in themes else None)
    if name:
        a = {**a, "palette": themes[name], "theme": name}
    # A.subject is required only in runs started with the component library (the flag travels in the shot, so it is part of its identity).
    a["composition"] = {**a["composition"], "subject_required": bool(subject_required)}
    return a


def capture(folder, shot, source, *, video=False, skip_checks=False):
    validate_source(source)
    if shot.get("calculation_source"):
        from .calculation import evaluate

        evaluate(shot["calculation_source"], shot["duration"])
    if shot.get("geometry"):
        from ..checks.scene_geometry import validate as validate_geometry

        validate_geometry(shot["geometry"], shot["duration"])
    if shot.get("model_relations"):
        from ..checks.model_relations import validate as validate_models

        validate_models(shot["model_relations"], shot["duration"])
    key = identity(shot, source)
    directory = Path(folder) / "shots" / shot["id"] / key[:16]
    directory.mkdir(parents=True, exist_ok=True)
    _save(directory / "shot.json", shot)
    (directory / "component.js").write_text(source)
    default_pixel_mode = (
        "all"
        if shot.get("strict_regions")
        else os.getenv("EXPLAINER_PIXEL_MODE", "sampled").strip() or "sampled"
    )
    request = {
        "payload": {
            "shot": shot,
            "source": source,
            "brand_sprite": brand_svg(),
            "aesthetic": themed(
                shot.get("theme"), subject_required=shot.get("subject_required")
            ),
        },
        "directory": str(directory),
        "video": video,
        "skip_checks": bool(skip_checks and video),
        "pixel_mode": default_pixel_mode,
        "fps": 24,
        "ffmpeg": ff.ffmpeg_exe(),
    }
    # The full-rate region scan adds work proportional to the number of frames.
    # A valid 30-second shot can exceed the legacy 50-second preview budget.
    # Full encoding includes the region scan and a second, frame-by-frame draw pass.
    timeout = 300 if video else 90
    if not video and shot.get("strict_regions"):
        timeout = max(timeout, 30 + 3 * shot["duration"])
    use_warm = (
        _warm_pool_enabled()
        and sandbox_mode() == "process"
        and run_isolated is _REAL_RUN_ISOLATED
    )
    if use_warm:
        try:
            data = _get_render_pool().run_request(request, timeout=timeout)
        except VideoError as exc:
            (directory / "worker-error.txt").write_text(str(exc))
            raise
        except TimeoutError as exc:
            (directory / "worker-error.txt").write_text(str(exc))
            raise VideoError(str(exc)) from exc
    else:
        worker_env = {
            "PATH": "/usr/bin:/bin:/usr/local/bin",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        if os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
            worker_env["PLAYWRIGHT_BROWSERS_PATH"] = os.environ[
                "PLAYWRIGHT_BROWSERS_PATH"
            ]
        proc = run_isolated(
            [sys.executable, str(HERE / "worker.py")],
            input_text=json.dumps(request, ensure_ascii=False),
            timeout=timeout,
            env=worker_env,
            cwd=directory,
            ro_mounts=(HERE.parent,),
            rw_mounts=(directory,),
            memory="2g",
            cpus="2",
            pids_limit=128,
        )
        if proc.returncode:
            (directory / "worker-error.txt").write_text(proc.stderr)
            raise VideoError(
                "Canvas worker failed: " + worker_error(proc.stderr, source)
            )
        data = json.loads(proc.stdout)
    if skip_checks and video:
        return {
            "directory": str(directory),
            "identity": key,
            "worker": data,
            "layout_issues": data.get("layout_issues") or [],
            "motion": {"pass": True, "skipped": True},
            "video": str(directory / "picture.mp4"),
        }
    import numpy as np

    images = [
        np.asarray(
            Image.open(directory / f"visual-{i:02}.jpg").convert("RGB"), dtype=float
        )[:575]
        for i in range(len(data["states"]))
    ]
    deltas = [float(np.mean(abs(a - b))) for a, b in zip(images, images[1:])]
    # Mechanical evidence only. Narrative movement and taste require image review.
    distinct = len(
        {hashlib.sha256(im.astype("uint8").tobytes()).hexdigest() for im in images}
    )
    motion = {
        "adjacent_rgb_deltas": deltas,
        "largest_delta": max(deltas, default=0),
        "distinct_visuals": distinct,
        "pass": distinct > 1 and max(deltas, default=0) > 0.05,
        "scope": "detect blank/static output only; semantic action requires actual image review",
    }
    sheet = Image.new("RGB", (1280, 3 * 390), "#07101b")
    draw = ImageDraw.Draw(sheet)
    for i in range(len(data["states"])):
        x = i % 2 * 640
        y = i // 2 * 390
        im = Image.open(directory / f"frame-{i:02}.jpg").resize((640, 360))
        sheet.paste(im, (x, y + 30))
        draw.text(
            (x + 12, y + 8),
            f"{shot['id']} / {data['states'][i]['seconds']:.2f}s",
            fill="#c7d4de",
        )
    sheet.save(directory / "contact.jpg", quality=94)
    strip = None
    if data.get("motion_times"):
        strip = Image.new("RGB", (2560, 2 * 390), "#07101b")
        sd = ImageDraw.Draw(strip)
        for i, t in enumerate(data["motion_times"]):
            x = i % 4 * 640
            y = i // 4 * 390
            im = Image.open(directory / f"motion-{i:02}.jpg").resize((640, 360))
            strip.paste(im, (x, y + 30))
            sd.text((x + 8, y + 8), f"motion {t:.2f}s", fill="#c7d4de")
        strip.save(directory / "motion.jpg", quality=92)
    overflow = []
    for state in data["states"]:
        for label in state["labels"]:
            if label.get("bounds") and all(
                isinstance(v, (int, float)) for v in label["bounds"]
            ):
                # measured device box (after the canvas transform): local x/width are wrong inside scaled groups (v4 audit)
                left, top, right, bottom = label["bounds"]
                bottom = bottom - label.get("size", 0) * 0.1
            else:
                align = label.get("align", "center")
                left = label["x"] - (
                    label["width"] / 2
                    if align == "center"
                    else label["width"]
                    if align in ("right", "end")
                    else 0
                )
                right = left + label["width"]
                bottom = label["y"] + label.get("size", 0) / 2
            if (
                label["y"] < 8
                or bottom > 714
                or left < 8
                or right > 1272
                or (label.get("role") != "caption" and bottom > 555)
            ):
                overflow.append(
                    {
                        "time": state["seconds"],
                        "text": label["text"],
                        "reason": "text leaves its scene/caption region",
                    }
                )
    caption_issues = [
        {"time": s["seconds"], "layout": s["caption_layout"]}
        for s in data["states"]
        if s.get("caption_layout")
        and (s["caption_layout"]["overflow"] or s["caption_layout"]["overlap"])
    ]
    caption_checks = data.get("caption_checks", [])
    caption_issues.extend(
        {"time": r["seconds"], "layout": r["caption_layout"]}
        for r in caption_checks
        if r.get("caption_layout")
        and (r["caption_layout"]["overflow"] or r["caption_layout"]["overlap"])
    )
    layout_issues = data.get("layout_issues", [])
    result = {
        "identity": key,
        "shot_id": shot["id"],
        "directory": str(directory),
        "contact": str(directory / "contact.jpg"),
        "motion_strip": str(directory / "motion.jpg") if strip else None,
        "worker": data,
        "motion": motion,
        "overflow": overflow,
        "caption_issues": caption_issues,
        "layout_issues": layout_issues,
        "technical_pass": data["deterministic"]
        and not data["errors"]
        and (shot.get("strict_regions") or motion["pass"])
        and not overflow
        and not caption_issues
        and not layout_issues,
        "visual_review": "pending",
    }
    from ..checks.readability import report

    result["readability"] = report(result)
    _save(directory / "preview.json", result)
    return result
