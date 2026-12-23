"""Export saved shot candidates for inspection, with no approval or source rewrite.

Call under the same film RunLock as authoring. All rendering and export writes
go to a content-addressed snapshot; the live visual/director sessions stay put.
Missing shots and broken renders fail explicitly rather than being skipped.
"""

from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path

from .... import VideoError, ffmpeg as ff
from ....common import _save, digest, file_digest
from ..render.canvas import identity
from .session import DirectorSession
from .tools.convergence import ranked_versions


def final_duration(movie):
    """Read the finished file clock, including intro/outro and audio tail."""
    probe = subprocess.run(
        [
            ff.ffprobe_exe(),
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            str(movie),
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return float(json.loads(probe.stdout)["format"]["duration"])


def build_review_draft(folder, *, export_fn=None, inspection=False, on_progress=None):
    from .export import export

    folder = Path(folder).resolve()
    director = DirectorSession(folder)
    state = json.loads((folder / "visual-session.json").read_text())
    story = director.effective_story()
    shots = (story or {}).get("shots") or []
    if not shots:
        raise VideoError("没有可制作预览片的分镜")
    selected, manifest, missing = {}, [], []
    for shot in shots:
        sid = shot["id"]
        source, version = None, None
        for row in [] if inspection else ranked_versions(state, sid):
            try:
                source = (Path(row["directory"]) / "component.js").read_text()
            except OSError:
                continue
            if source.strip():
                version = row
                break
        if source is None:
            current = (director.state.get("components") or {}).get(sid) or {}
            source = current.get("source")
            version = {"identity": current.get("identity"), "n": None}
        if source and inspection:
            from .layout_adjustment import inspection_source

            source = inspection_source(folder, sid, source)
        if not source or not source.strip():
            missing.append(sid)
            continue
        version = version or {}
        key = identity(shot, source)
        review = (state.get("shot_reviews") or {}).get(sid) or {}
        # Original failures still matter when selecting a different/older
        # candidate; retain their origin without claiming they were rechecked.
        findings = [
            {
                "rule": row.get("rule"),
                "evidence": row.get("evidence"),
                "observed_identity": review.get("identity"),
                "checked_on_selected_source": review.get("identity") == key,
            }
            for row in review.get("blockers") or []
        ]
        findings.append(
            {
                "rule": "viewer",
                "evidence": "预览片未经当前版本完整内容与整片验收，不可直接发布",
            }
        )
        selected[sid] = {"source": source, "identity": key}
        manifest.append(
            {
                "shot_id": sid,
                "source_version": version.get("n"),
                "source_sha256": digest(source),
                "render_identity": key,
                "historical_identity": version.get("identity"),
                "historical_technical_pass": bool(version.get("technical_pass")),
                "content_status": "unverified",
                "open_findings": findings,
                "handoff": (state.get("handoff") or {}).get(sid),
            }
        )
    if missing and not inspection:
        raise VideoError(
            "这些镜头没有可用源码，不能拼完整预览片：" + "、".join(missing)
        )
    key = digest(
        {"story": story, "shots": manifest, **({"inspection": 1} if inspection else {})}
    )
    snapshot = folder / "review-drafts" / key[:20]
    result_path = snapshot / "draft-result.json"
    if result_path.is_file():
        cached = json.loads(result_path.read_text())
        movie = Path(cached["video"])
        retry_placeholders = inspection and any(
            row["kind"] == "placeholder" for row in cached.get("export_findings", [])
        )
        if (
            not retry_placeholders
            and movie.is_file()
            and file_digest(movie) == cached.get("video_sha256")
        ):
            if export_fn is None:
                cached["duration"] = final_duration(movie)
                _save(result_path, cached)
                _save(folder / "review-draft.json", cached)
            return cached
    snapshot.mkdir(parents=True, exist_ok=True)
    # All source edits, review fields and render caches are confined to the
    # snapshot. Never mark live shot reviews as passed to make encoding work.
    saved = copy.deepcopy(director.state)
    saved.update(
        story=story,
        components=selected,
        previews={},
        reviews={},
        caption_corrections={},
        theme=None,
        subject_required=False,
        status="review_draft_unapproved",
    )
    _save(snapshot / "director-session.json", saved)
    _save(snapshot / "draft-manifest.json", {"snapshot_key": key, "shots": manifest})
    options = {"inspection": True, "on_progress": on_progress} if inspection else {}
    result = (export_fn or export)(snapshot, draft=True, **options)
    movie = Path(result["video"])
    if not movie.is_file():
        raise VideoError("预览片导出没有产生视频文件")
    if export_fn is None:
        result["duration"] = final_duration(movie)
    result = {
        **result,
        "review_draft": True,
        "quality_status": "blocked",
        "snapshot_key": key,
        "snapshot": str(snapshot),
        "shots": manifest,
        "video_sha256": file_digest(movie),
    }
    _save(result_path, result)
    _save(folder / "review-draft.json", result)
    return result
