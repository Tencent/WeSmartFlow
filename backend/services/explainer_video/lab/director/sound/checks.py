"""Measurements of a rendered soundtrack. Problems come back to the composer with what to change.

- level:    RMS of the whole body in dBFS (too quiet to hear under speech-free subtitles, or too loud);
- peak:     after the limiter it can't clip, but a peak at the ceiling for long stretches means it is squashed;
- jumps:    the level over 2 s before vs 2 s after each shot boundary (0.5 s at the cut left out) (an abrupt change the score did not intend);
- density:  cues per minute (a film full of effects is tiring).
Thresholds are deliberately loose: the score is also listened to by the admin; this catches mistakes, not taste.
"""

from __future__ import annotations

import numpy as np

from .synth import RATE, PEAK

LEVEL_DB = (-34.0, -17.0)
JUMP = 2.5  # x louder or quieter across a boundary (flat score ~1.1, energy .1<->.9 ~3, all layers -> pad only ~2.6)
CUES_PER_MINUTE = 14


def _db(x):
    return 20 * np.log10(max(float(x), 1e-9))


def weighted(samples, cutoff=200.0):
    """Roughly perceptual loudness input: mono, first-order high-pass (low notes carry RMS but sound quieter)."""
    from scipy.signal import lfilter

    x = samples.mean(axis=1) if samples.ndim == 2 else samples
    if not len(x):
        return x
    a = 1 / (1 + 2 * np.pi * cutoff / RATE)
    return lfilter([a, -a], [1, -a], x)


def measure(samples, story, cues):
    loud = weighted(samples)
    rms = float(np.sqrt(np.mean(samples**2)))
    peak = float(np.max(np.abs(samples))) if len(samples) else 0.0
    at_ceiling = float(np.mean(np.abs(samples) > PEAK * 0.97)) if len(samples) else 0.0
    jumps, cursor = [], 0.0
    for a, b in zip(story["shots"], story["shots"][1:]):
        cursor += float(a["duration"])
        i = int(cursor * RATE)
        # 2 s on each side, leaving out 0.5 s at the cut (a new chord's attack is not a jump)
        before = loud[max(0, i - int(2.5 * RATE)) : max(0, i - RATE // 2)]
        after = loud[i + RATE // 2 : i + int(2.5 * RATE)]
        if len(before) and len(after):
            rb, ra = (
                float(np.sqrt(np.mean(before**2))) or 1e-9,
                float(np.sqrt(np.mean(after**2))) or 1e-9,
            )
            jumps.append(
                {
                    "between": [a["id"], b["id"]],
                    "seconds": round(cursor, 2),
                    "ratio": round(max(rb, ra) / min(rb, ra), 2),
                }
            )
    minutes = sum(float(s["duration"]) for s in story["shots"]) / 60
    return {
        "rms_dbfs": round(_db(rms), 1),
        "peak_dbfs": round(_db(peak), 1),
        "at_ceiling": round(at_ceiling, 4),
        "boundary_jumps": jumps,
        "cues": len(cues),
        "cues_per_minute": round(len(cues) / max(minutes, 1e-6), 1),
    }


def problems(stats):
    out = []
    if stats["rms_dbfs"] < LEVEL_DB[0]:
        out.append(
            f"整体太轻（{stats['rms_dbfs']} dBFS，低于 {LEVEL_DB[0]}）：提高 master，或给更多镜头加 pad/bass"
        )
    if stats["rms_dbfs"] > LEVEL_DB[1]:
        out.append(
            f"整体太响（{stats['rms_dbfs']} dBFS，高于 {LEVEL_DB[1]}）：降低 master"
        )
    if stats["at_ceiling"] > 0.002:
        out.append(
            f"{stats['at_ceiling']:.1%} 的采样贴着上限（被压扁）：降低 master 或减少同时出现的声部"
        )
    for j in stats["boundary_jumps"]:
        if j["ratio"] > JUMP:
            out.append(
                f"{j['between'][0]}→{j['between'][1]}（{j['seconds']}s）音量突变 {j['ratio']} 倍：让两镜衔接处的 energy 接近，或减少声部的突然增减"
            )
    if stats["cues_per_minute"] > CUES_PER_MINUTE:
        out.append(
            f"音效太密（每分钟 {stats['cues_per_minute']} 个，上限 {CUES_PER_MINUTE}）：只留最关键的视觉事件"
        )
    return out
