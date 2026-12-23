"""Deterministic local synthesis of a score (sound/score.py): original instruments made from sines, FM (electric
piano, bell), a mallet, Karplus–Strong strings and filtered noise (shaker), no samples, no voice. Same score -> same bytes (noise uses a seed from the score).
"""

from __future__ import annotations

import hashlib
import json
import wave

import numpy as np

from .score import KEYS, MODES, ROMAN

RATE = 48000
PEAK = 0.89  # -1 dBFS ceiling after the limiter
NUMERALS = {"i": 0, "ii": 1, "iii": 2, "iv": 3, "v": 4, "vi": 5, "vii": 6}


def hz(midi):
    return 440.0 * 2 ** ((midi - 69) / 12)


def chord_notes(score, numeral, octave=4):
    """Diatonic triad (or seventh) on a scale degree of the score's key and mode, as MIDI numbers."""
    m = ROMAN.match(numeral) or ROMAN.match("I")
    flat, name, seventh = m.group(1), m.group(2).lower(), m.group(3)
    steps = MODES[score["mode"]]
    root = KEYS.index(score["key"]) + 12 * (octave + 1)
    degree = NUMERALS[name]
    tones = [degree, degree + 2, degree + 4] + ([degree + 6] if seventh else [])
    out = [root + steps[d % 7] + 12 * (d // 7) for d in tones]
    return [n - 1 for n in out] if flat else out


def _env(n, attack, release):
    t = np.arange(n) / RATE
    a = np.minimum(1, t / max(attack, 1e-3))
    r = np.minimum(1, (n / RATE - t) / max(release, 1e-3))
    return a * np.clip(r, 0, 1)


def _pad(freqs, n, rng):
    t = np.arange(n) / RATE
    out = np.zeros(n)
    for f in freqs:
        for detune, phase in (
            (1.0, 0),
            (1.0015, rng.uniform(0, 6.28)),
            (0.9985, rng.uniform(0, 6.28)),
        ):
            out += np.sin(
                2 * np.pi * f * detune * t + phase + 0.02 * np.sin(2 * np.pi * 0.3 * t)
            )
    out /= max(1, 3 * len(freqs))
    # gentle one-pole low-pass to soften the sum
    alpha = 0.2
    y = np.empty_like(out)
    acc = 0.0
    for i in range(0, n, 64):  # block-wise for speed; the pad is smooth anyway
        seg = out[i : i + 64]
        acc = acc + alpha * (seg.mean() - acc)
        y[i : i + 64] = seg * 0.7 + acc * 0.3
    return y * _env(n, 0.9, 0.9)


def _pluck(f, seconds, rng):
    n = int(seconds * RATE)
    period = max(2, int(RATE / f))
    buf = rng.uniform(-1, 1, period)
    blocks = []
    for _ in range(
        n // period + 1
    ):  # Karplus–Strong, one period at a time (vectorised)
        blocks.append(buf)
        buf = 0.5 * (buf + np.roll(buf, -1)) * 0.996
    return np.concatenate(blocks)[:n] * _env(n, 0.003, 0.3)


def _bell(f, seconds):
    t = np.arange(int(seconds * RATE)) / RATE
    index = 2.2 * np.exp(-3 * t)
    return (
        np.sin(2 * np.pi * f * t + index * np.sin(2 * np.pi * f * 3.5 * t))
        * np.exp(-2.6 * t)
        * np.minimum(1, t / 0.004)
    )


def _bass(f, seconds):
    t = np.arange(int(seconds * RATE)) / RATE
    return (
        (np.sin(2 * np.pi * f * t) + 0.3 * np.sin(4 * np.pi * f * t))
        * _env(len(t), 0.4, 0.9)
        * (0.75 + 0.25 * np.exp(-1.5 * t))
    )


def _thump(seconds=0.28):
    t = np.arange(int(seconds * RATE)) / RATE
    f = 50 + 70 * np.exp(-18 * t)
    return np.sin(2 * np.pi * np.cumsum(f) / RATE) * np.exp(-9 * t)


def _noise_sweep(seconds, rng, rising=True):
    n = int(seconds * RATE)
    t = np.arange(n) / RATE
    noise = rng.uniform(-1, 1, n)
    y = np.empty(n)
    acc = 0.0
    for i in range(n):  # resonant-ish moving low-pass
        q = (i / n) if rising else 1 - i / n
        a = 0.02 + 0.25 * q
        acc += a * (noise[i] - acc)
        y[i] = acc
    return y * np.sin(np.pi * np.minimum(1, t / seconds)) ** 2 * 2.5


def _add(buf, start, sig, gain, pan=0.0):
    start = int(start)
    if start >= len(buf) or len(sig) == 0:
        return
    end = min(len(buf), start + len(sig))
    sig = sig[: end - start] * gain
    buf[start:end, 0] += sig * (1 - pan) * 0.5 * 2**0.5
    buf[start:end, 1] += sig * (1 + pan) * 0.5 * 2**0.5


def _seed(score):
    return int(
        hashlib.sha256(
            json.dumps(score, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()[:8],
        16,
    )


def cue_sound(score, kind, rng):
    tonic = chord_notes(score, "I", 5)
    if kind == "tick":
        t = np.arange(int(0.05 * RATE)) / RATE
        return np.sin(2 * np.pi * 1760 * t) * np.exp(-60 * t) * 0.8
    if kind == "reveal":
        out = np.zeros(int(1.6 * RATE))
        for k, n in enumerate(tonic):
            s = _bell(hz(n), 1.4)
            out[int(k * 0.09 * RATE) : int(k * 0.09 * RATE) + len(s)] += s * 0.6
        return out
    if kind == "whoosh":
        return _noise_sweep(0.7, rng) * 0.7
    if kind == "pulse":
        return _thump() * 1.4
    if kind == "spark":
        return _bell(hz(tonic[-1] + 12), 0.6) * 0.8
    if kind == "resolve":
        out = np.zeros(int(2.2 * RATE))
        for n in chord_notes(score, "I", 4):
            s = _bell(hz(n), 2.0)
            out[: len(s)] += s * 0.45
        return out
    if kind == "rise":
        t = np.arange(int(0.8 * RATE)) / RATE
        f = hz(tonic[0] - 12) * 2 ** (t / 0.8)
        return (
            np.sin(2 * np.pi * np.cumsum(f) / RATE) * np.sin(np.pi * t / 0.8) ** 2 * 0.5
        )
    return np.zeros(1)


def _epiano(f, seconds):
    """Soft electric piano: FM at ratio 1 with a decaying index, plus a faint tine."""
    t = np.arange(int(seconds * RATE)) / RATE
    index = 1.3 * np.exp(-5 * t)
    body = np.sin(2 * np.pi * f * t + index * np.sin(2 * np.pi * f * t))
    tine = 0.12 * np.sin(2 * np.pi * f * 7.02 * t) * np.exp(-14 * t)
    return (
        (body + tine)
        * np.exp(-1.8 * t)
        * np.minimum(1, t / 0.005)
        * _env(len(t), 0.001, 0.08)
    )


def _mallet(f, seconds):
    """Marimba-like: fundamental plus a fast-decaying 4th partial; a short wooden attack."""
    t = np.arange(int(seconds * RATE)) / RATE
    return (
        (
            np.sin(2 * np.pi * f * t) * np.exp(-4.5 * t)
            + 0.35 * np.sin(2 * np.pi * f * 3.98 * t) * np.exp(-16 * t)
        )
        * np.minimum(1, t / 0.002)
        * _env(len(t), 0.001, 0.05)
    )


def _shake(rng, accent):
    n = int(0.05 * RATE)
    t = np.arange(n) / RATE
    noise = np.diff(rng.uniform(-1, 1, n + 1))  # first difference: a cheap high-pass
    return noise * np.exp(-70 * t) * (1.0 if accent else 0.55)


def _degree_midi(score, degree, octave=5):
    """Scale degree (1–7, 8–10 = next octave's 1–3) of the score's key and mode."""
    steps = MODES[score["mode"]]
    d = degree - 1
    return KEYS.index(score["key"]) + 12 * (octave + 1) + steps[d % 7] + 12 * (d // 7)


def theme_notes(score, answer=False):
    """[(midi or None, beats)]. The answer phrase ends on the tonic."""
    theme = score.get("theme") or []
    out = [(_degree_midi(score, d) if d else None, b) for d, b in theme]
    if answer and out:
        last = next(
            (i for i in range(len(out) - 1, -1, -1) if out[i][0] is not None), None
        )
        if last is not None:
            out[last] = (_degree_midi(score, 1), out[last][1])
    return out


def _fit_to_chord(midi, chord):
    """On a strong beat, a note a semitone away from a chord tone moves onto that chord tone (no clashes)."""
    pcs = {n % 12 for n in chord}
    if midi % 12 in pcs:
        return midi
    for step in (1, -1):
        if (midi + step) % 12 in pcs:
            return midi + step
    return midi


def render_body(score, story):
    """The film body's soundtrack as float stereo samples, plus the cue list with absolute times.

    Rhythm runs on one beat grid from the start of the film (no restart at each cut); a layer sounds while its
    shot lists it and fades in/out over ~2.5 s around the cut. The melody repeats the score's theme on the grid,
    alternating statement and answer (the answer ends on the tonic)."""
    rng = np.random.default_rng(_seed(score))
    shots = story["shots"]
    total = sum(float(s["duration"]) for s in shots)
    size = int(round(total * RATE))
    out = np.zeros((size, 2))
    names = (
        "pad",
        "bass",
        "bell",
        "shimmer",
        "pluck",
        "pulse",
        "keys",
        "melody",
        "shaker",
    )
    layer_out = {name: np.zeros((size, 2)) for name in names}
    active = {name: np.zeros(size) for name in names}
    beat = 60.0 / score["tempo"]
    by_id = {s["shot_id"]: s for s in score["sections"]}
    energy = np.zeros(len(out))
    spans, cursor = [], 0.0  # (start, end, section, [(chord_start, chord_end, notes)])
    for shot in shots:
        sec = by_id.get(shot["id"]) or {
            "chords": ["I"],
            "energy": [0.3, 0.3],
            "layers": [],
            "pattern": "sustain",
        }
        d = float(shot["duration"])
        n = int(round(d * RATE))
        start = int(round(cursor * RATE))
        energy[start : start + n] = np.linspace(sec["energy"][0], sec["energy"][1], n)[
            : len(energy) - start
        ]
        for name in sec["layers"]:
            if name in active:
                active[name][start : start + n] = 1.0
        span = d / len(sec["chords"])
        chords = [
            (cursor + k * span, cursor + (k + 1) * span, chord_notes(score, c, 4))
            for k, c in enumerate(sec["chords"])
        ]
        spans.append((cursor, cursor + d, sec, chords))
        for (
            c0,
            c1,
            notes,
        ) in chords:  # sustained layers: start early and ring on, so chords cross-fade
            lead = 0.45 if c0 > 0 else 0
            length = c1 - c0 + 0.9 + lead
            if "pad" in sec["layers"]:
                _add(
                    layer_out["pad"],
                    (c0 - lead) * RATE,
                    _pad([hz(x - 12) for x in notes[:3]], int(length * RATE), rng),
                    0.22,
                )
            if "bell" in sec["layers"]:
                _add(
                    layer_out["bell"],
                    c0 * RATE,
                    _bell(hz(notes[2] + 12), 1.6),
                    0.07,
                    pan=0.25,
                )
            if "shimmer" in sec["layers"]:
                t = np.arange(int(length * RATE)) / RATE
                sh = (
                    sum(np.sin(2 * np.pi * hz(x + 12) * t) for x in notes[:3])
                    / 3
                    * (0.5 + 0.5 * np.sin(2 * np.pi * 0.7 * t))
                    * _env(len(t), 1.2, 1.0)
                )
                _add(layer_out["shimmer"], (c0 - lead) * RATE, sh, 0.03, pan=-0.3)
        cursor += d

    def at(t):
        for s0, s1, sec, chords in spans:
            if s0 <= t < s1 or (t >= s1 and s1 >= total - 1e-6):
                for c0, c1, notes in chords:
                    if c0 <= t < c1:
                        return sec, notes, c0
                return sec, chords[-1][2], chords[-1][0]
        return spans[-1][2], spans[-1][3][-1][2], spans[-1][3][-1][0]

    eighth = beat / 2
    for k in range(int(total / eighth) + 1):
        t = k * eighth
        if t >= total - 0.05:
            break
        sec, notes, chord_start = at(t)
        layers, pattern = sec["layers"], sec["pattern"]
        on_beat, beat_no = k % 2 == 0, k // 2
        changed = t - chord_start < eighth - 1e-9
        hit = {
            "bounce": not on_beat,
            "arpeggio": True,
            "pulse": on_beat,
            "sparse": on_beat and beat_no % 2 == 0,
            "sustain": changed,
        }[pattern]
        if "keys" in layers and hit:
            voicing = (
                [notes[0], notes[1], notes[2]]
                if pattern != "arpeggio"
                else [notes[(k // 1) % len(notes)] + 12]
            )
            for v, m in enumerate(voicing):
                _add(
                    layer_out["keys"],
                    t * RATE,
                    _epiano(hz(m), 1.4 if pattern == "sustain" else 0.7),
                    0.11 if pattern != "arpeggio" else 0.14,
                    pan=(-0.15, 0.1, 0.2)[v % 3],
                )
        if "pluck" in layers and hit:
            _add(
                layer_out["pluck"],
                t * RATE,
                _pluck(
                    hz(notes[k % len(notes)] + (12 if pattern == "arpeggio" else 0)),
                    0.8,
                    rng,
                ),
                0.13,
                pan=(-0.25, 0.25)[k % 2],
            )
        if (
            "bass" in layers
            and on_beat
            and (beat_no % 2 == 0 or pattern in ("bounce", "arpeggio"))
        ):
            m = (
                notes[0] - 24 if beat_no % 4 != 2 else notes[2] - 24
            )  # root, root, fifth, root
            _add(layer_out["bass"], t * RATE, _bass(hz(m), beat * 1.6), 0.17)
        if "shaker" in layers:
            _add(
                layer_out["shaker"], t * RATE, _shake(rng, not on_beat), 0.05, pan=0.35
            )
        if "pulse" in layers and on_beat and beat_no % 2 == 0:
            _add(layer_out["pulse"], t * RATE, _thump(), 0.16)

    # melody: statement / answer on the grid, phrases aligned to the film's bars (4 beats)
    phrase = sum(b for _, b in theme_notes(score)) or 0
    if phrase:
        t, n = 0.0, 0
        while t < total - 0.2:
            for midi, beats in theme_notes(score, answer=n % 2 == 1):
                if t >= total - 0.2:
                    break
                sec, notes, _ = at(t)
                if midi is not None and "melody" in sec["layers"]:
                    strong = abs((t / beat) - round(t / beat)) < 1e-6
                    m = _fit_to_chord(midi, notes) if strong else midi
                    _add(
                        layer_out["melody"],
                        t * RATE,
                        _mallet(hz(m), min(1.6, beats * beat + 0.5)),
                        0.20,
                        pan=0.05,
                    )
                t += beats * beat
            n += 1
            if (
                n % 2 == 0
            ):  # a bar of rest after each statement+answer pair keeps it from nagging
                t += 4 * beat

    for name, sig in layer_out.items():
        out += sig * _smooth(active[name], 2.5)[:, None]
    out *= (0.35 + 0.65 * _smooth(energy, 2.0))[:, None]
    cues = []
    for c in score.get("cues") or []:
        sig = cue_sound(score, c["sound"], rng)
        at_ = c["at"] - (0.8 if c["sound"] == "rise" else 0)
        _add(
            out,
            max(0, at_) * RATE,
            sig,
            0.2,
            pan={"tick": 0.3, "spark": -0.25}.get(c["sound"], 0),
        )
        cues.append({**c, "seconds": c["at"]})
    fade = np.minimum(1, np.arange(len(out)) / RATE / 1.5) * np.minimum(
        1, (len(out) - 1 - np.arange(len(out))) / RATE / 2.0
    )
    out *= fade[:, None]
    return master(out, score["master"]), cues


def _smooth(curve, seconds):
    """Moving average over `seconds` (O(n)), edges held."""
    if not len(curve):
        return curve
    w = max(1, int(RATE * seconds))
    padded = np.concatenate(
        [np.full(w // 2, curve[0]), curve, np.full(w - w // 2, curve[-1])]
    )
    csum = np.concatenate([[0.0], np.cumsum(padded)])
    return (csum[w : w + len(curve)] - csum[: len(curve)]) / w


def master(samples, level):
    """Normalise to a loudness set by the score (level 0.05–0.25 -> about -30 to -20 dBFS RMS), then a soft limiter."""
    rms = float(np.sqrt(np.mean(samples**2))) or 1e-9
    target = 10 ** ((-30 + (level - 0.05) / 0.2 * 10) / 20)
    samples = samples * (target / rms)
    return np.tanh(samples / PEAK) * PEAK


def render_ident(score, seconds, mode):
    """Intro / outro sound in the film's key: the tonic chord on keys and the film's theme (outro: its answer) on the mallet.
    Scores without a theme (older ones) keep the three/four-note bell motif."""
    rng = np.random.default_rng(_seed(score) + (1 if mode == "outro" else 0))
    n = int(round(seconds * RATE))
    out = np.zeros((n, 2))
    tonic = chord_notes(score, "I", 4)
    _add(out, 0, _pad([hz(x - 12) for x in tonic], n, rng), 0.18)
    if score.get("theme"):
        start = 0.5 if mode == "intro" else 0.9
        for m in tonic:
            _add(out, start * RATE, _epiano(hz(m), 2.2), 0.10)
        notes = theme_notes(score, answer=mode == "outro")
        length = sum(b for _, b in notes)
        unit = min(
            60.0 / score["tempo"], max(0.12, (seconds - start - 1.2) / max(length, 1))
        )
        t = start
        for midi, beats in notes:
            if midi is not None and t < seconds - 0.4:
                _add(
                    out, t * RATE, _mallet(hz(midi), min(1.6, beats * unit + 0.5)), 0.26
                )
            t += beats * unit
    else:
        motif = (score.get(mode) or {}).get("motif") or (
            "rise" if mode == "intro" else "fall"
        )
        notes = [tonic[0] + 12, tonic[1] + 12, tonic[2] + 12, tonic[0] + 24]
        if motif == "fall":
            notes = notes[::-1]
        if motif == "still":
            notes = [tonic[0] + 12, tonic[0] + 12]
        times = (0.75, 1.0, 1.3, 2.2) if mode == "intro" else (1.3, 1.65, 2.0, 2.6)
        for k, (at, note) in enumerate(zip(times, notes)):
            _add(out, at * RATE, _bell(hz(note), 1.8), 0.25, pan=(-0.3, 0.3, 0, 0)[k])
    out *= (
        np.minimum(1, np.arange(n) / RATE / 0.4)
        * np.clip((n - np.arange(n)) / RATE / 1.2, 0, 1)
    )[:, None]
    return master(out, score["master"])


def write_wav(path, samples):
    with wave.open(str(path), "wb") as stream:
        stream.setparams((2, 2, RATE, 0, "NONE", "not compressed"))
        stream.writeframes(
            np.round(np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()
        )
