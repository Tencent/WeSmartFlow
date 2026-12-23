"""Encode the exact reviewed shot sources at 24 fps and verify the real movie."""

from __future__ import annotations
import argparse
import json
import subprocess
from pathlib import Path
import numpy as np
from PIL import Image
from .... import VideoError, ffmpeg as ff
from ....common import _save, file_digest
from ....common import export_subtitles
from .session import DirectorSession
from ..render.canvas import capture, identity


class ShotExportError(VideoError):
    """A shot could not produce a complete encoded segment."""

    def __init__(self, shot_id, error):
        self.shot_id = shot_id
        detail = (
            f"渲染超时（{error.timeout:g} 秒）"
            if isinstance(error, subprocess.TimeoutExpired)
            else str(error)[:240]
        )
        super().__init__(f"镜头 {shot_id} 导出失败：{detail}")


def _check_segment(probe, shot, segment):
    try:
        encoded = subprocess.run(
            [probe, "-v", "error", "-show_streams", "-of", "json", str(segment)],
            capture_output=True,
            text=True,
            check=True,
            timeout=20,
        )
        info = json.loads(encoded.stdout)["streams"][0]
        duration = float(info["duration"])
        frames = int(info["nb_frames"])
    except (KeyError, IndexError, TypeError, ValueError) as error:
        raise VideoError("无法读取镜头编码帧数和时长：" + shot["id"]) from error
    if abs(duration - shot["duration"]) > 1 / 24 + 0.005 or frames != round(
        shot["duration"] * 24
    ):
        raise VideoError("encoded shot duration/frame count mismatch: " + shot["id"])


def _inspection_segment(snapshot, shot, source, key, probe):
    """Recover a previously encoded segment of this same source and render contract."""
    roots = [snapshot]
    if snapshot.parent.name == "review-drafts":
        roots.append(snapshot.parent.parent)
        roots.extend(
            path
            for path in sorted(snapshot.parent.iterdir())
            if path.is_dir() and path != snapshot
        )
    for root in roots:
        directory = root / "shots" / shot["id"] / key[:16]
        movie = directory / "picture.mp4"
        try:
            encoded = json.loads((directory / "encoded-source.json").read_text())
            preview = json.loads((directory / "preview.json").read_text())
            worker = preview.get("worker") or {}
            if (
                encoded.get("identity") != key
                or preview.get("identity") != key
                or preview.get("shot_id") != shot["id"]
                or Path(preview["directory"]).resolve() != directory.resolve()
                or not worker.get("states")
                or worker.get("deterministic") is not True
                or worker.get("errors")
                or (directory / "component.js").read_text() != source
                or json.loads((directory / "shot.json").read_text()) != shot
                or file_digest(movie) != encoded.get("sha256")
            ):
                continue
            _check_segment(probe, shot, movie)
        except (
            OSError,
            KeyError,
            TypeError,
            ValueError,
            VideoError,
            subprocess.SubprocessError,
        ):
            continue
        return preview
    return None


def score(story, path, chosen=None):
    """The body soundtrack: the composer's score if there is one (sound/compose.py), else the fallback derived
    from the script's sound_design. Rendered by sound/synth.py (original local instruments, no voice)."""
    from ..sound.compose import soundtrack

    return soundtrack(story, path, chosen)


def verify_encoding(movie, story, shot_outputs):
    result = subprocess.run(
        [
            ff.ffprobe_exe(),
            "-v",
            "error",
            "-show_format",
            "-show_streams",
            "-of",
            "json",
            str(movie),
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    info = json.loads(result.stdout)
    streams = {s["codec_type"]: s for s in info["streams"]}
    picture = streams.get("video")
    duration = sum(s["duration"] for s in story["shots"])
    if not picture or "audio" not in streams:
        raise VideoError("encoded movie must have picture and soundtrack")
    fps = float(__import__("fractions").Fraction(picture["r_frame_rate"]))
    if (
        fps != 24
        or [picture["width"], picture["height"]] != [1280, 720]
        or abs(float(picture["duration"]) - duration) > 1 / 24 + 0.005
    ):
        raise VideoError("encoded picture clock/dimensions differ from story")
    checks = []
    offset = 0
    folder = movie.parent / "encoded-checks"
    ensure_dir(folder)
    for shot, p in zip(story["shots"], shot_outputs):
        # These worker frames are from the same source used to encode the movie.
        i = min(2, len(p["worker"]["states"]) - 1)
        t = p["worker"]["states"][i]["seconds"]
        actual_at = round(t * 24) / 24
        raw = subprocess.run(
            [
                ff.ffmpeg_exe(),
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                str(offset + actual_at),
                "-i",
                str(movie),
                "-frames:v",
                "1",
                "-f",
                "image2pipe",
                "-vcodec",
                "mjpeg",
                "-",
            ],
            capture_output=True,
            check=True,
            timeout=30,
        ).stdout
        path = folder / f"{shot['id']}.jpg"
        path.write_bytes(raw)
        # Compare same-clock decoded frame with same-clock source segment.
        ref = subprocess.run(
            [
                ff.ffmpeg_exe(),
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                str(actual_at),
                "-i",
                str(Path(p["directory"]) / "picture.mp4"),
                "-frames:v",
                "1",
                "-f",
                "image2pipe",
                "-vcodec",
                "mjpeg",
                "-",
            ],
            capture_output=True,
            check=True,
            timeout=30,
        ).stdout
        import io

        a = np.asarray(Image.open(io.BytesIO(raw)).convert("RGB"), dtype=float)
        b = np.asarray(Image.open(io.BytesIO(ref)).convert("RGB"), dtype=float)
        error = float(np.mean(abs(a - b)))
        checks.append(
            {
                "shot_id": shot["id"],
                "seconds": offset + actual_at,
                "mean_rgb_error": error,
                "pass": error < 2,
            }
        )
        offset += shot["duration"]
    ff.run(["-i", str(movie), "-f", "null", "-"])
    report = {
        "technical_pass": all(c["pass"] for c in checks),
        "duration": duration,
        "fps": fps,
        "frames": round(duration * fps),
        "dimensions": [1280, 720],
        "video_sha256": file_digest(movie),
        "source_frame_checks": checks,
        "audio_channels": streams["audio"].get("channels"),
        "full_decode": "passed",
        "visual_quality": "separate image review; subject to human viewing",
    }
    _save(movie.parent / "encoded-verification.json", report)
    if not report["technical_pass"]:
        raise VideoError("encoded frames differ from reviewed source segments")
    return report


def passes(p, prior, key):
    """The fresh video render passes like the reviewed preview did. A preview the ladder passed to the image reviewers
    (level 3, waived_issues) fails the raw check again here; it still counts when every remaining issue is a kind that was
    waived on that same version (smoke v5 11-05: s3 passed review and then failed export on its waived text_over_graphics)."""
    if any(
        i.get("kind", "").startswith("scene_region_")
        for i in p.get("layout_issues") or []
    ):
        return False
    if p["technical_pass"]:
        return True
    if prior.get("forced_handoff") and prior.get("identity") == key:
        # Kept for the admin with its findings (stages/tools/review.py handoff): only a crash or a non-deterministic render fails.
        w = p.get("worker") or {}
        return bool(w.get("deterministic", True) and not w.get("errors"))
    waived = {i.get("kind") for i in prior.get("waived_issues") or []}
    if not waived or prior.get("identity") != key or not prior.get("technical_pass"):
        return False
    w = p.get("worker") or {}
    clean = (
        w.get("deterministic", True)
        and not w.get("errors")
        and (
            p.get("worker", {}).get("full_region_scan")
            or (p.get("motion") or {}).get("pass", True)
        )
        and not p.get("overflow")
        and not p.get("caption_issues")
    )
    return bool(
        clean and {i.get("kind") for i in p.get("layout_issues") or []} <= waived
    )


def ensure_dir(path):
    """建目录：已经存在就通过。

    沙箱/代理文件系统里 `mkdir(exist_ok=True)` 有时仍抛 EEXIST（不认这个参数），
    导出因此整个失败（11-11 整片段实测）。存在即返回，别让环境问题挡住出片。
    """
    if path.is_dir():
        return path
    try:
        path.mkdir(parents=True, exist_ok=True)
    except FileExistsError:
        if not path.is_dir():
            raise
    return path


def export(folder, *, released=False, draft=False, inspection=False, on_progress=None):
    """Encode the exact shot sources at 24 fps and verify the real movie.

    `released=True` is the deterministic path for a film the admin has already
    signed off shot by shot (11-18 黑箱片). Rendering-host upgrades change every
    source identity, and an accepted shot may never have been previewed at all;
    the normal gates then reject all six shots forever while the agent loops on
    a single preview. After sign-off we render every shot from its *current*
    source and export. No LLM, no re-review, no identity archaeology.

    `on_progress(stage, **detail)` reports each real step (11-18: the admin
    used to stare at a spinning button for 4m35s with no idea what was running).
    Optional so every existing caller keeps its behaviour.

    `draft=True` is an explicitly unapproved inspection render. Use it on an
    isolated snapshot through candidate.build_review_draft, never to grant
    live shot approvals. It still checks worker determinism and full encoding.
    """

    def progress(stage, **detail):
        if on_progress:
            on_progress(stage, **detail)

    if released and draft:
        raise VideoError("draft and admin release are different export modes")
    if inspection and not draft:
        raise VideoError("inspection export requires an isolated review draft")
    fresh = released or draft
    s = DirectorSession(folder)
    if fresh:
        story = s.effective_story()
        shots = (story or {}).get("shots") or []
        if not shots:
            raise VideoError("这个视频没有可导出的分镜剧本")
        no_source = [
            shot["id"]
            for shot in shots
            if not s.state["components"].get(shot["id"], {}).get("source")
            and not inspection
        ]
        if no_source:
            raise VideoError("这些镜头还没有画面源码，无法导出：" + ",".join(no_source))
    else:
        s.assert_story_reviewed()
        missing = s.missing()
        if missing:
            raise VideoError("unreviewed current shots: " + ",".join(missing))
        story = s.effective_story()
    probe = ff.ffprobe_exe()
    dest = s.folder / "candidate"
    ensure_dir(dest)
    outputs = []
    findings = []
    shots_total = len(story["shots"])
    for index, shot in enumerate(story["shots"]):
        progress(
            "render_shots",
            shot=shot["id"],
            shots_done=index,
            shots_total=shots_total,
        )
        source = (s.state["components"].get(shot["id"]) or {}).get("source")
        key = identity(shot, source) if source else None
        reused = False
        if fresh:
            try:
                if not source:
                    raise VideoError("缺少画面源码")
                p = (
                    _inspection_segment(s.folder, shot, source, key, probe)
                    if inspection
                    else None
                )
                if p is None:
                    print(
                        "draft encode" if draft else "released encode",
                        shot["id"],
                        shot["duration"],
                        flush=True,
                    )
                    p = capture(s.folder, shot, source, video=True)
                    if inspection:
                        _check_segment(
                            probe, shot, Path(p["directory"]) / "picture.mp4"
                        )
                else:
                    reused = True
                    print("reuse", shot["id"], flush=True)
                worker = p.get("worker") or {}
                if worker.get("errors") or not worker.get("deterministic", True):
                    raise VideoError(
                        f"镜头 {shot['id']} 渲染异常：{str(worker.get('errors'))[:200]}"
                    )
            except (VideoError, subprocess.SubprocessError) as error:
                if not inspection:
                    raise
                reason = str(ShotExportError(shot["id"], error))
                findings.append(
                    {
                        "shot_id": shot["id"],
                        "identity": key,
                        "kind": "placeholder",
                        "evidence": reason,
                        "seconds": 0,
                        "shot_duration": shot["duration"],
                    }
                )
                placeholder = (
                    "function draw(ctx,t,d,A){ A.backdrop(ctx); "
                    'A.text(ctx,"镜头画面待补",640,290,40,A.C.ink); '
                    f"A.text(ctx,{json.dumps(shot['id'])},640,350,22,A.C.muted); return {{}}; }}"
                )
                basic = {
                    k: shot[k]
                    for k in ("id", "duration", "captions", "theme")
                    if k in shot
                }
                key = identity(basic, placeholder)
                p = capture(s.folder, basic, placeholder, video=True)
                _check_segment(probe, shot, Path(p["directory"]) / "picture.mp4")
            s.state["previews"][shot["id"]] = p
            issues = p.get("layout_issues") or []
            if inspection:
                findings.extend(
                    {
                        "shot_id": shot["id"],
                        "identity": p["identity"],
                        "kind": issue["kind"],
                        "seconds": issue.get("seconds", issue.get("worst_seconds")),
                        "evidence": issue.get("evidence") or issue["kind"],
                        "bounds": issue.get("bounds"),
                    }
                    for issue in [*issues, *(p.get("caption_issues") or [])]
                )
            elif any(i.get("kind", "").startswith("scene_region_") for i in issues):
                raise VideoError("区域检查未通过：" + shot["id"])
        else:
            prior = s.state["previews"][shot["id"]]
            directory = Path(prior["directory"])
            if not directory.is_absolute():
                # 早期会话里存的是相对路径（相对当时的 CWD），拼 ffmpeg 输入会变成
                # ".../candidate/../data/..." 这种打不开的地址。
                directory = (Path.cwd() / directory).resolve()
            path = directory / "picture.mp4"
            manifest = path.with_name("encoded-source.json")
            cached = json.loads(manifest.read_text()) if manifest.exists() else {}
            if (
                path.exists()
                and cached.get("identity") == key
                and cached.get("sha256") == file_digest(path)
            ):
                p = prior
                print("reuse", shot["id"], flush=True)
            else:
                print("encode", shot["id"], shot["duration"], flush=True)
                try:
                    p = capture(s.folder, shot, source, video=True)
                except (VideoError, subprocess.SubprocessError) as error:
                    raise ShotExportError(shot["id"], error) from error
            if p["identity"] != key or not passes(p, prior, key):
                raise ShotExportError(shot["id"], "encoded shot invalid")
        segment = Path(p["directory"]) / "picture.mp4"
        if not inspection:
            try:
                _check_segment(probe, shot, segment)
            except (VideoError, subprocess.SubprocessError) as error:
                if fresh:
                    raise
                raise ShotExportError(shot["id"], error) from error
        if not reused:
            _save(
                segment.with_name("encoded-source.json"),
                {
                    "identity": key,
                    "sha256": file_digest(segment),
                    "frames": round(shot["duration"] * 24),
                },
            )
        outputs.append(p)
        progress(
            "render_shots",
            shot=shot["id"],
            shots_done=index + 1,
            shots_total=shots_total,
        )
    if fresh:
        # 审核包和封面都要读 previews：把刚渲染的当前版本写回会话。
        s.persist()
    progress("concat")
    listing = dest / "segments.txt"
    listing.write_text(
        "".join(
            "file '"
            + str(Path(p["directory"]) / "picture.mp4").replace("'", "'\\''")
            + "'\n"
            for p in outputs
        )
    )
    ff.run(
        [
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(listing),
            "-c",
            "copy",
            str(dest / "picture.mp4"),
        ]
    )
    from ..sound.compose import load as load_score

    chosen = load_score(
        s.folder
    )  # written by the composer after the pictures were final (submit_film)
    visual_folder = s.folder
    if draft and visual_folder.parent.name == "review-drafts":
        visual_folder = visual_folder.parent.parent
    if (visual_folder.parent / "course-video-task.json").is_file():
        from ..sound.score import fallback

        chosen = {**(chosen or fallback(story)), "cues": []}
    audio = score(story, dest / "soundtrack.wav", chosen)
    _save(dest / "sound-design.json", audio)
    _save(dest / "sound-score.json", {"score": audio["score"]})
    progress("sound")
    movie = dest / "film.mp4"
    duration = sum(s["duration"] for s in story["shots"])
    ff.run(
        [
            "-i",
            str(dest / "picture.mp4"),
            "-i",
            str(dest / "soundtrack.wav"),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-t",
            str(duration),
            "-movflags",
            "+faststart",
            str(movie),
        ]
    )
    report = verify_encoding(movie, story, outputs)
    progress("verify")
    subtitles = export_subtitles({"shots": story["shots"]}, dest)
    _save(dest / "story.json", story)
    # Brand intro ("Made by Wesmartflow") + topic card; the reviewed body stays as body.mp4.
    from . import intro as brand_intro

    intro_meta = None
    try:
        genre = None
        editorial_state = s.folder.parent / "editorial" / "editorial-session.json"
        if editorial_state.exists():
            genre = (json.loads(editorial_state.read_text()).get("brief") or {}).get(
                "genre"
            )
        intro_meta = brand_intro.attach(
            dest,
            story,
            genre=genre,
            hero=brand_intro.richest_frame(s.folder, story, s.state),
        )
        duration += intro_meta["duration"]
    except Exception as error:
        # The reviewed film is still valid without its intro; say so instead of losing it.
        print("intro:", error, flush=True)
        intro_meta = {"error": str(error)[:300]}
    # A simple playable preview of the actual encoded movie, not a new renderer.
    (dest / "preview.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>'
        + story["title"]
        + '</title><style>body{margin:0;background:#07101b;color:#d4dfe9;font:16px sans-serif}main{max-width:1280px;margin:24px auto}video{width:100%}p{padding:12px}</style><main><video controls src="'
        + movie.name
        + '"></video><p>'
        + story["title"]
        + " · "
        + str(duration)
        + "秒 · 中英字幕 / 无人声</p></main>"
    )
    progress("composed")
    result = {
        "status": "review_draft_unapproved" if draft else "pending_human_review",
        "title": story["title"],
        "duration": duration,
        "fps": 24,
        "video": str(movie),
        "preview": str(dest / "preview.html"),
        "subtitles": subtitles,
        "technical_verification": report,
        "intro": intro_meta,
        "released_without_agent_review": released,
        "review_draft": draft,
        "provenance": {
            "model": "deepseek-v4-flash",
            "workflow": "complete director script → individual source → real preview → critique → local revision",
            "legacy_sky_imports": False,
            "story_key": s.state["story_key"],
            "components": {k: v["identity"] for k, v in s.state["components"].items()},
        },
    }
    if inspection:
        result["provenance"]["components"] = {
            shot["id"]: output["identity"]
            for shot, output in zip(story["shots"], outputs)
        }
        result["export_findings"] = findings
        _save(dest / "export-findings.json", {"findings": findings})
    _save(s.folder / "result.json", result)
    s.state["status"] = result["status"]
    s.persist()
    print(
        json.dumps(
            {
                "status": result["status"],
                "video": str(movie),
                "duration": duration,
                "fps": 24,
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    args = p.parse_args()
    export(args.folder)
