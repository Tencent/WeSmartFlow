"""The composer step: after the pictures are final, the agent writes the score; the program checks and renders it.

Loop (at most ROUNDS model calls): prompt -> JSON score -> validate (sound/score.py) -> render and measure
(sound/synth.py, sound/checks.py) -> problems go back to the composer. After ROUNDS the last valid score is used and
its remaining problems are recorded for the admin; with no usable answer the fallback score is used. Never blocks
the film. Every round is a decision row (plugin 'sound.compose'); the model calls are saved by the caller's
recording wrapper like any other review call (trace label 配乐).

Also a CLI to re-score a finished film without re-rendering pictures:
    python -m services.explainer_video.lab.director.sound.compose RUN_DIR
writes RUN_DIR/visual/candidate/rescore-<stamp>/ (film.mp4 with intro/outro, soundtrack, score, report).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path

from ....common import _save
from ....common import parse_json
from ..plugins import record_decision
from . import checks, score as scoring, synth
from ..core.context import prepare_request, response_metrics

ROUNDS = 3


async def compose(folder, story, previews, llm, *, log=None):
    """Returns (score, report). folder: where sound-score.json and decisions go."""
    folder = Path(folder)
    previous, issues, best, report = None, None, None, {"rounds": []}
    for round_ in range(1, ROUNDS + 1):
        text = scoring.prompt(story, previews, issues, previous)
        messages = [
            {"role": "system", "content": text.split("\n")[0]},
            {"role": "user", "content": text},
        ]
        stamp = time.time_ns()
        try:
            context, config = prepare_request(
                folder,
                "sound-review",
                stamp,
                "sound",
                messages,
                {"max_tokens": 12000, "temperature": 0.5, "reasoning_effort": "none"},
                dependencies={
                    "round": round_,
                    "preview_identities": {
                        sid: preview["identity"]
                        for sid, preview in previews.items()
                        if preview.get("identity")
                    },
                },
            )
            response = await llm.async_think(messages, config=config)
            meta = dict(response.metadata or {})
            meta.setdefault("model", getattr(llm, "model_name", None))
            _save(
                folder / f"sound-review-response-{stamp}.json",
                {
                    "content": response.content,
                    "usage": response.usage,
                    "finish_reason": response.finish_reason,
                    "metadata": meta,
                    "context": response_metrics(context, response),
                },
            )
            raw = (
                parse_json(response.content)
                if not response.is_error and (response.content or "").strip()
                else None
            )
        except Exception as error:  # the composer is an aid; the film never waits on it
            raw = None
            if log:
                log(
                    "sound_compose_error",
                    error=f"{type(error).__name__}: {error}"[:300],
                )
        if raw is None:
            report["rounds"].append({"round": round_, "usable": False})
            record_decision(
                folder,
                "sound.compose",
                decision="error",
                round=round_,
                reason="no usable JSON score",
            )
            continue
        candidate, errors = scoring.validate(raw, story, previews)
        stats, problems = None, []
        if not errors:
            samples, cues = synth.render_body(candidate, story)
            stats = checks.measure(samples, story, cues)
            problems = checks.problems(stats)
            best = candidate
        report["rounds"].append(
            {"round": round_, "errors": errors, "problems": problems, "stats": stats}
        )
        record_decision(
            folder,
            "sound.compose",
            decision="accept" if not errors and not problems else "revise",
            round=round_,
            errors=errors[:8],
            problems=problems[:8],
            stats=stats,
            key=candidate.get("key") if candidate else None,
            mode=candidate.get("mode") if candidate else None,
            tempo=candidate.get("tempo") if candidate else None,
        )
        if not errors and not problems:
            break
        previous, issues = raw, errors + problems
    if best is None:
        best = scoring.fallback(story)
        report["fallback"] = True
        record_decision(
            folder,
            "sound.compose",
            decision="fallback",
            reason="no valid score after the composer rounds",
        )
    elif report["rounds"][-1].get("problems") or report["rounds"][-1].get("errors"):
        report["admin_attention"] = (report["rounds"][-1].get("errors") or []) + (
            report["rounds"][-1].get("problems") or []
        )
    report["model"] = getattr(llm, "model_name", None)
    _save(
        folder / "sound-score.json",
        {"score": best, "report": report, "at": time.time()},
    )
    return best, report


def load(folder):
    path = Path(folder) / "sound-score.json"
    try:
        return json.loads(path.read_text())["score"] if path.exists() else None
    except (OSError, ValueError, KeyError):
        return None


def soundtrack(story, path, score=None):
    """Write the body soundtrack for a story (its own score, else the fallback). Returns the sound-design record."""
    score = score or scoring.fallback(story)
    samples, cues = synth.render_body(score, story)
    synth.write_wav(path, samples)
    stats = checks.measure(samples, story, cues)
    from ..plugins import identity_digest

    return {
        "agent_sound_plan": story.get("sound_design"),
        "score": score,
        "sound_identity": identity_digest("sound"),
        "synthesis": "original local instruments (sine, FM, Karplus-Strong); no samples, no voice",
        "sample_rate": synth.RATE,
        "channels": 2,
        "peak": 10 ** (stats["peak_dbfs"] / 20),
        "rms": 10 ** (stats["rms_dbfs"] / 20),
        "stats": stats,
        "events": [
            {
                "seconds": c["at"],
                "shot_id": c["shot_id"],
                "kind": c["sound"],
                "event": c.get("event"),
            }
            for c in cues
        ],
    }


def _rescore(run, score_file=None):
    """Re-score a finished film: new soundtrack + intro/outro idents, remuxed with the reviewed pictures (no re-render)."""
    from .... import ffmpeg as ff
    from ..robust.models import agent_llm

    run = Path(run)
    visual = run / "visual"
    cand = visual / "candidate"
    story = json.loads((cand / "story.json").read_text())
    previews = (
        json.loads((visual / "director-session.json").read_text()).get("previews") or {}
    )
    out = cand / f"rescore-{time.strftime('%Y%m%d-%H%M%S')}"
    out.mkdir(parents=True)
    if (
        score_file
    ):  # re-render a saved score (no model call), e.g. after a synthesis change
        score, report = (
            json.loads(Path(score_file).read_text())["score"],
            {"rounds": [], "reused": str(score_file)},
        )
    else:
        score, report = asyncio.run(compose(out, story, previews, agent_llm()))
    design = soundtrack(story, out / "soundtrack.wav", score)
    _save(out / "sound-design.json", design)
    duration = sum(s["duration"] for s in story["shots"])
    ff.run(
        [
            "-i",
            str(cand / "picture.mp4"),
            "-i",
            str(out / "soundtrack.wav"),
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
            str(out / "body.mp4"),
        ]
    )
    parts = []
    intro_dir = cand / "intro"
    for mode in ("intro", "outro"):
        picture = intro_dir / f"{mode}-picture.mp4"
        if not picture.exists():
            continue
        seconds = float(
            json.loads((cand / "intro.json").read_text()).get(
                "duration" if mode == "intro" else "outro_duration"
            )
        )
        synth.write_wav(
            out / f"{mode}-sound.wav", synth.render_ident(score, seconds, mode)
        )
        ff.run(
            [
                "-i",
                str(picture),
                "-i",
                str(out / f"{mode}-sound.wav"),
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
                "-ar",
                "48000",
                "-ac",
                "2",
                "-t",
                str(seconds),
                str(out / f"{mode}.mp4"),
            ]
        )
        parts.append((mode, out / f"{mode}.mp4"))
    films = (
        [p for m, p in parts if m == "intro"]
        + [out / "body.mp4"]
        + [p for m, p in parts if m == "outro"]
    )
    if len(films) > 1:
        n = len(films)
        ff.run(
            [x for f in films for x in ("-i", str(f))]
            + [
                "-filter_complex",
                "".join(f"[{i}:v][{i}:a]" for i in range(n))
                + f"concat=n={n}:v=1:a=1[v][a]",
                "-map",
                "[v]",
                "-map",
                "[a]",
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-crf",
                "18",
                "-pix_fmt",
                "yuv420p",
                "-r",
                "24",
                "-c:a",
                "aac",
                "-b:a",
                "160k",
                "-ar",
                "48000",
                "-movflags",
                "+faststart",
                str(out / "film.mp4"),
            ]
        )
    else:
        (out / "film.mp4").write_bytes((out / "body.mp4").read_bytes())
    summary = {
        "folder": str(out),
        "film": str(out / "film.mp4"),
        "key": score.get("key"),
        "mode": score.get("mode"),
        "tempo": score.get("tempo"),
        "rationale": score.get("rationale"),
        "cues": len(score.get("cues") or []),
        "stats": design["stats"],
        "rounds": len(report["rounds"]),
        "fallback": bool(report.get("fallback")),
        "admin_attention": report.get("admin_attention"),
    }
    _save(out / "rescore.json", summary)
    return summary


if __name__ == "__main__":
    import config  # noqa: F401  (loads .env)

    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=Path)
    parser.add_argument(
        "--score",
        type=Path,
        help="re-render this sound-score.json instead of composing a new one",
    )
    args = parser.parse_args()
    print(json.dumps(_rescore(args.run, args.score), ensure_ascii=False, indent=2))
