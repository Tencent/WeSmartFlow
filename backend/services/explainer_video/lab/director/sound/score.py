"""The score the agent writes after the pictures are final: key, tempo, per-shot harmony and energy, cues on visible events.

Why (11-04): music was chosen once while writing the script (no picture yet) as one of four presets plus gain/bpm,
and 15 of 25 films used exactly the example numbers from the prompt. The synthesis was fixed (four hard-coded
chords). Now the agent sees each shot's duration, its visible events (action timeline, declared key frames,
subtitle starts) and its purpose, and writes a structured score; sound/synth.py renders it deterministically
(original, local, no samples, no voice); sound/checks.py measures it. The prompt gives allowed ranges only, never
example values to copy.

House style (docs/sound_style.json, the admin's brief 11-05: light, cheerful easy-listening): the allowed modes,
the tempo range and how much of the film carries a melody and a groove come from that file and are enforced by
validate(), so every subject gets the same kind of music while key, harmony, theme and arrangement stay the agent's.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

STYLE = json.loads(
    (Path(__file__).resolve().parent.parent / "docs" / "sound_style.json").read_text()
)

KEYS = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")
MODES = {
    "major": (0, 2, 4, 5, 7, 9, 11),
    "minor": (0, 2, 3, 5, 7, 8, 10),
    "dorian": (0, 2, 3, 5, 7, 9, 10),
    "mixolydian": (0, 2, 4, 5, 7, 9, 10),
    "lydian": (0, 2, 4, 6, 7, 9, 11),
}
LAYERS = {
    "melody": "主旋律（马林巴音色），反复演奏你写的 theme，偶数遍原样、奇数遍作为回答句落回主音",
    "keys": "电钢琴和弦，按 pattern 弹",
    "pluck": "拨弦音，按 pattern 弹和弦音",
    "bass": "低音，按拍走根音和五音",
    "shaker": "很轻的沙锤，八分音符",
    "pulse": "很轻的底鼓，每小节第 1、3 拍",
    "pad": "持续的和声铺底（只作垫底）",
    "bell": "钟琴音，和弦变化时点一下",
    "shimmer": "很高很轻的泛音闪烁",
}
PATTERNS = {
    "bounce": "反拍和弦（每拍的后半拍弹一下，轻快）",
    "arpeggio": "八分音符分解和弦",
    "pulse": "每拍一下",
    "sparse": "每两拍一下",
    "sustain": "和弦变化时弹一下并延长",
}
BEATS = (0.5, 1, 1.5, 2, 3, 4)  # allowed note lengths in the theme
CUES = {
    "tick": "短促的轻点（计数、刻度）",
    "reveal": "上行的钟琴（新东西出现）",
    "whoosh": "气流扫过（移动、转场）",
    "pulse": "低沉的一下（强调、撞击感但不写实）",
    "spark": "明亮的短音（想法、连接成立）",
    "resolve": "主和弦落定（结论）",
    "rise": "0.8 秒的上行滑音，在该时刻结束（铺垫）",
}
ROMAN = re.compile(r"^(b?)(vii|vi|iv|v|iii|ii|i)(7?)$", re.I)
TEMPO, MASTER = (50, 132), (0.05, 0.25)
CUE_TOLERANCE = 0.4  # s: a cue must sit this close to a listed visible event
CUE_GAP = 0.6  # s: minimum spacing between cues


def timeline(story, previews=None):
    """[(shot_id, start, duration)] and the visible events per shot (action timeline, key frames, subtitle starts)."""
    rows, events, at = [], {}, 0.0
    for shot in story["shots"]:
        sid, d = shot["id"], float(shot["duration"])
        rows.append((sid, at, d))
        ev = [
            {
                "t": round(float(a["at"]), 2),
                "what": str(a.get("action") or a.get("focus") or "")[:60],
            }
            for a in shot.get("action_timeline") or []
            if isinstance(a.get("at"), (int, float))
        ]
        keys = ((previews or {}).get(sid) or {}).get("worker", {}).get(
            "key_frames"
        ) or []
        ev += [
            {
                "t": round(float(k["seconds"]), 2),
                "what": "关键帧：" + str(k.get("shows") or "")[:50],
            }
            for k in keys
        ]
        ev += [
            {
                "t": round(float(c["start"]), 2),
                "what": "字幕：" + str(c.get("zh") or "")[:24],
            }
            for c in shot.get("captions") or []
            if c.get("start", 0) > 0.2
        ]
        if shot.get("reveal_at") is not None:
            ev.append({"t": round(float(shot["reveal_at"]), 2), "what": "揭示时刻"})
        seen, uniq = set(), []
        for e in sorted(ev, key=lambda e: e["t"]):
            if 0 <= e["t"] <= d and (e["t"], e["what"]) not in seen:
                seen.add((e["t"], e["what"]))
                uniq.append(e)
        events[sid] = uniq
        at += d
    return rows, events


def prompt(story, previews=None, issues=None, previous=None):
    rows, events = timeline(story, previews)
    shots = [
        {
            "shot_id": sid,
            "starts_at": round(start, 2),
            "duration": d,
            "purpose": (
                next(s for s in story["shots"] if s["id"] == sid).get("story_function")
                or ""
            )[:80],
            "captions": [
                str(c.get("zh") or "")[:40]
                for c in next(s for s in story["shots"] if s["id"] == sid).get(
                    "captions"
                )
                or []
            ],
            "visible_events": events[sid],
        }
        for sid, start, d in rows
    ]
    modes, tempo = STYLE["modes"], STYLE["tempo"]
    lines = [
        "你是讲解视频的作曲。画面已经定稿，现在为整片写配乐的结构化乐谱，由本地合成器演奏（原创、无采样、无人声）。",
        "本系列的配乐风格（管理员定的，所有片子一致）：" + STYLE["brief"],
        "音乐服务讲解：不抢字幕；在这个风格之内，情绪跟着每镜的作用走（提问时轻一点、揭示时亮一点、结论时落定）；关键的视觉事件可以配一个短音效。",
        f"片名：{story.get('title')}。一句话：{str(story.get('logline') or '')[:120]}。全片 {round(sum(d for _, _, d in rows), 1)} 秒，{len(rows)} 镜。"
        f"写剧本时你只粗略想过“{(story.get('sound_design') or {}).get('music', '未定')}”的感觉（那时还没有画面，可以推翻）。",
        "调和速度在风格范围内从这部片的内容和节奏推出来，不要用习惯值：先在 rationale 里写本片的情绪曲线，再说明为什么选这个调、调式和速度。"
        "旋律 theme 是这部片的签名：写一条好记、轻快、能哼出来的短旋律（有重复的节奏型、以级进为主、偶尔小跳），片头片尾也用它。"
        f"至少 {STYLE['melody_share']:.0%} 的时长要有 melody，至少 {STYLE['rhythm_share']:.0%} 的时长要有律动声部（{'/'.join(STYLE['rhythm_layers'])} 之一）；"
        "提问、铺垫的镜头可以只留轻的律动，揭示和结论的镜头让旋律回来。",
        "每镜的信息（visible_events 是画面上真实发生的事，t 为镜内秒数）："
        + json.dumps(shots, ensure_ascii=False),
        "可选值：key ∈ "
        + "/".join(KEYS)
        + "；mode ∈ "
        + "/".join(modes)
        + f"；tempo 为 {tempo[0]}–{tempo[1]} 的整数（每分钟拍数）；master 为 {MASTER[0]}–{MASTER[1]}（整体音量，越大越响）。",
        "theme：[[级数, 拍数], …]，3–12 个音，总长正好 4 拍或 8 拍。级数 1–7 是调内音级（1 为主音），8–10 是高八度的 1–3，0 是休止；拍数取 "
        + "/".join(str(b) for b in BEATS)
        + "。",
        "声部 layers（可为空表示这一镜只有音效或静默）："
        + "；".join(f"{k}={v}" for k, v in LAYERS.items()),
        "织体 pattern：" + "；".join(f"{k}={v}" for k, v in PATTERNS.items()),
        "和弦 chords：每镜 1–4 个罗马数字级数（I–VII，可加 b 表示降、加 7 表示七和弦，大小写不区分，和弦性质由调式决定），在本镜内平均分配。相邻镜头的最后一个和弦与下一个的第一个最好有联系。",
        "energy：[本镜开头, 本镜结尾]，0–1，相邻镜头衔接处不要突变（除非是刻意的转折，并在 rationale 里说明）。",
        "音效 cues："
        + "；".join(f"{k}={v}" for k, v in CUES.items())
        + f"。每个 cue 的 time 必须落在该镜某个 visible_event 的 ±{CUE_TOLERANCE} 秒内，event 字段抄那个事件的描述；两个 cue 至少隔 {CUE_GAP} 秒；全片音效宁少勿多。",
        "intro / outro：片头片尾各几秒的标识音，用同一调性；motif 取 rise / fall / still。",
        '只输出 JSON：{"rationale":"整体构思（调性、情绪曲线、为什么这样配）","key":"…","mode":"…","tempo":…,"master":…,'
        '"sections":[{"shot_id":"…","chords":["…"],"energy":[…,…],"layers":["…"],"pattern":"…"}],'
        '"cues":[{"shot_id":"…","time":…,"sound":"…","event":"…"}],"intro":{"motif":"…"},"outro":{"motif":"…"},"theme":[[…,…]]}',
    ]
    if issues:
        lines.append(
            "你上一版乐谱有这些问题，请改正后输出完整乐谱：\n- " + "\n- ".join(issues)
        )
        if previous:
            lines.append("上一版：" + json.dumps(previous, ensure_ascii=False)[:6000])
    return "\n".join(lines)


def validate(raw, story, previews=None):
    """Returns (score, errors). errors are written so the composer can fix them."""
    errors = []
    if not isinstance(raw, dict):
        return None, ["乐谱必须是一个 JSON 对象"]
    rows, events = timeline(story, previews)
    ids = [sid for sid, _, _ in rows]
    score = {"rationale": str(raw.get("rationale") or "").strip()[:800]}
    key = raw.get("key")
    score["key"] = key if key in KEYS else None
    if score["key"] is None:
        errors.append(f"key {key!r} 不在 {list(KEYS)} 里")
    score["mode"] = raw.get("mode") if raw.get("mode") in STYLE["modes"] else None
    if score["mode"] is None:
        errors.append(
            f"mode {raw.get('mode')!r} 不在本系列风格允许的 {STYLE['modes']} 里"
        )
    lo, hi = STYLE["tempo"]
    try:
        score["tempo"] = int(raw.get("tempo"))
        if not lo <= score["tempo"] <= hi:
            errors.append(f"tempo {score['tempo']} 超出本系列风格的 {lo}–{hi}")
    except (TypeError, ValueError):
        errors.append("tempo 必须是整数")
        score["tempo"] = None
    try:
        score["master"] = float(raw.get("master"))
        if not MASTER[0] <= score["master"] <= MASTER[1]:
            errors.append(f"master {score['master']} 超出 {MASTER[0]}–{MASTER[1]}")
    except (TypeError, ValueError):
        errors.append("master 必须是数字")
        score["master"] = None
    sections = {
        s.get("shot_id"): s for s in raw.get("sections") or [] if isinstance(s, dict)
    }
    missing = [sid for sid in ids if sid not in sections]
    if missing:
        errors.append("这些镜头没有 sections：" + ", ".join(missing))
    extra = [sid for sid in sections if sid not in ids]
    if extra:
        errors.append(
            "sections 里有不存在的镜头："
            + ", ".join(map(str, extra))
            + "；镜头是 "
            + ", ".join(ids)
        )
    score["sections"] = []
    for sid in ids:
        s = sections.get(sid) or {}
        chords = [str(c).strip() for c in s.get("chords") or [] if str(c).strip()]
        bad = [c for c in chords if not ROMAN.match(c)]
        if sid in sections and (not 1 <= len(chords) <= 4 or bad):
            errors.append(
                f"{sid}: chords 要 1–4 个罗马数字级数"
                + (f"，看不懂 {bad}" if bad else "")
            )
        energy = s.get("energy")
        ok = (
            isinstance(energy, list)
            and len(energy) == 2
            and all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in energy)
        )
        if sid in sections and not ok:
            errors.append(f"{sid}: energy 要 [开头, 结尾]，各 0–1")
        layers = [lx for lx in s.get("layers") or [] if isinstance(lx, str)]
        if [lx for lx in layers if lx not in LAYERS]:
            errors.append(
                f"{sid}: layers 只能用 {list(LAYERS)}，不认识 {[lx for lx in layers if lx not in LAYERS]}"
            )
        pattern = s.get("pattern") or "sustain"
        if pattern not in PATTERNS:
            errors.append(f"{sid}: pattern {pattern!r} 不在 {list(PATTERNS)} 里")
        score["sections"].append(
            {
                "shot_id": sid,
                "chords": [c for c in chords if ROMAN.match(c)] or ["I"],
                "energy": [float(v) for v in energy] if ok else [0.3, 0.3],
                "layers": [lx for lx in layers if lx in LAYERS],
                "pattern": pattern if pattern in PATTERNS else "sustain",
            }
        )
    theme, theme_errors = _theme(raw.get("theme"))
    score["theme"] = theme
    errors += theme_errors
    durs_ = {sid: d for sid, _, d in rows}
    total = sum(durs_.values()) or 1

    def share(names):
        return (
            sum(
                durs_[x["shot_id"]]
                for x in score["sections"]
                if set(x["layers"]) & set(names)
            )
            / total
        )

    if share(["melody"]) < STYLE["melody_share"] - 1e-9:
        errors.append(
            f"melody 只覆盖了 {share(['melody']):.0%} 的时长，本系列风格要求至少 {STYLE['melody_share']:.0%}：给更多镜头加 melody"
        )
    if share(STYLE["rhythm_layers"]) < STYLE["rhythm_share"] - 1e-9:
        errors.append(
            f"律动声部只覆盖了 {share(STYLE['rhythm_layers']):.0%} 的时长，本系列风格要求至少 {STYLE['rhythm_share']:.0%}："
            f"给更多镜头加 {'/'.join(STYLE['rhythm_layers'])} 之一"
        )
    score["cues"] = []
    starts = {sid: start for sid, start, _ in rows}
    durs = {sid: d for sid, _, d in rows}
    last = None
    for c in sorted(
        [c for c in raw.get("cues") or [] if isinstance(c, dict)],
        key=lambda c: (
            ids.index(c["shot_id"]) if c.get("shot_id") in ids else 99,
            c.get("time") or 0,
        ),
    ):
        sid, t, kind = c.get("shot_id"), c.get("time"), c.get("sound")
        if sid not in ids or not isinstance(t, (int, float)) or kind not in CUES:
            errors.append(
                f"cue {json.dumps(c, ensure_ascii=False)[:120]}：shot_id 要是已有镜头，time 是数字，sound 在 {list(CUES)} 里"
            )
            continue
        if not 0 <= t <= durs[sid]:
            errors.append(f"cue {sid}@{t}s 不在镜头时长 0–{durs[sid]} 内")
            continue
        near = min(events[sid], key=lambda e: abs(e["t"] - t), default=None)
        if near is None or abs(near["t"] - t) > CUE_TOLERANCE:
            errors.append(
                f"cue {sid}@{t}s（{kind}）附近 ±{CUE_TOLERANCE}s 没有可见事件"
                + (f"；最近的是 {near['t']}s「{near['what']}」" if near else "")
            )
            continue
        absolute = starts[sid] + t
        if last is not None and absolute - last < CUE_GAP:
            errors.append(
                f"cue {sid}@{t}s 与上一个 cue 只隔 {absolute - last:.2f}s（至少 {CUE_GAP}s）"
            )
            continue
        last = absolute
        score["cues"].append(
            {
                "shot_id": sid,
                "time": float(t),
                "at": round(absolute, 3),
                "sound": kind,
                "event": near["what"],
            }
        )
    for part in ("intro", "outro"):
        motif = (
            (raw.get(part) or {}).get("motif")
            if isinstance(raw.get(part), dict)
            else None
        )
        score[part] = {
            "motif": motif
            if motif in ("rise", "fall", "still")
            else ("rise" if part == "intro" else "fall")
        }
    return score, errors


def _theme(raw):
    """[[degree, beats], ...] -> (theme, errors). degree 0 rest, 1–7 scale degrees, 8–10 the next octave's 1–3.

    The length is fitted, not refused (smoke 11-05: the composer failed three rounds summing beats to 6 and 4.5):
    beats snap to the allowed values, zero-length items are dropped, a short phrase is padded with a rest to 4 or 8
    beats and a long one is cut at 8. Only an unusable melody is an error."""
    if not isinstance(raw, list) or not raw:
        return None, [
            "theme 缺失：写一条 3–12 个音、总长 4 或 8 拍的旋律 [[级数, 拍数], …]"
        ]
    notes, errors = [], []
    for item in raw:
        ok = (
            isinstance(item, (list, tuple))
            and len(item) == 2
            and all(isinstance(v, (int, float)) for v in item)
        )
        if not ok or int(item[0]) != item[0] or not 0 <= item[0] <= 10:
            errors.append(
                f"theme 里的 {json.dumps(item, ensure_ascii=False)[:40]} 不对：每项是 [级数 0–10 的整数, 拍数]"
            )
            continue
        if item[1] <= 0:
            continue
        notes.append(
            [int(item[0]), float(min(BEATS, key=lambda b: abs(b - float(item[1]))))]
        )
    if errors:
        return None, errors
    fitted, total = [], 0.0
    for d, b in notes:
        if total >= 8:
            break
        b = min(b, 8 - total)
        fitted.append([d, b])
        total += b
    target = 4 if total <= 4 else 8
    if total < target:
        fitted.append([0, target - total])
    if sum(1 for d, _ in fitted if d) < 3 or len(fitted) > 13:
        return None, [
            f"theme 要有至少 3 个音、最多 12 个音（现在 {sum(1 for d, _ in fitted if d)} 个不是休止的音）"
        ]
    return fitted, []


FALLBACK_THEME = [
    [1, 1],
    [3, 0.5],
    [5, 0.5],
    [6, 1],
    [5, 1],
    [4, 0.5],
    [3, 0.5],
    [2, 1],
    [1, 2],
]  # only when no composer answer


def fallback(story):
    """When no composer is available or it fails: a quiet score derived from the script's sound_design and events."""
    plan = (
        story.get("sound_design") if isinstance(story.get("sound_design"), dict) else {}
    )  # a hint, not validated

    def num(v, d):
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) else d

    plan = {**plan, "bpm": num(plan.get("bpm"), 0), "gain": num(plan.get("gain"), 0.1)}
    music = plan.get("music", "ambient")
    layers = {
        "none": [],
        "ambient": ["pad", "keys", "melody"],
        "pulse": ["keys", "bass", "melody", "shaker"],
        "playful": ["keys", "bass", "melody", "shaker"],
    }.get(music, ["keys", "melody"])
    progression = ["I", "vi", "IV", "V"]
    rows, events = timeline(story)
    cues, at_prev = [], None
    for shot in story["shots"]:
        for e in shot.get("sound_events") or []:
            if not isinstance(e, dict):
                continue
            kind = {"collision": "pulse"}.get(e.get("kind"), e.get("kind"))
            start = next(start for sid, start, _ in rows if sid == shot["id"])
            if (
                kind in CUES
                and isinstance(e.get("time"), (int, float))
                and (at_prev is None or start + e["time"] - at_prev >= CUE_GAP)
            ):
                cues.append(
                    {
                        "shot_id": shot["id"],
                        "time": float(e["time"]),
                        "at": round(start + e["time"], 3),
                        "sound": kind,
                        "event": "script sound_events",
                    }
                )
                at_prev = start + e["time"]
    return {
        "rationale": "fallback: derived from the script sound_design (no composer result)",
        "key": "C",
        "mode": "major",
        "tempo": int(
            min(STYLE["tempo"][1], max(STYLE["tempo"][0], plan.get("bpm") or 0))
        ),
        "master": float(
            min(MASTER[1], max(MASTER[0], (plan.get("gain") or 0.1) * 0.8))
        ),
        "sections": [
            {
                "shot_id": sid,
                "chords": [progression[i % 4]],
                "energy": [0.4, 0.4],
                "layers": layers,
                "pattern": "bounce",
            }
            for i, (sid, _, _) in enumerate(rows)
        ],
        "cues": cues,
        "intro": {"motif": "rise"},
        "outro": {"motif": "fall"},
        "theme": FALLBACK_THEME,
        "fallback": True,
    }
