"""The eyes: a vision model looks at a blind author's new preview and writes what it sees, with coordinates.

Two modes.
- look: only composition problems are left (empty stage, sparse drawing, small or hollow subject); one model
  compares the frames with the reference frames. A clean preview goes to review instead (the aesthetic gate
  judges it there). At most EYES_PER_SHOT looks per shot.
- diagnose (escalation level 2, reviews/ladder.py): the same kind of problem failed on several versions in a row,
  whatever its kind. Two models of different families (the eyes model and the image reviewer) each look at the
  frames *with the evidence pack* (perceive/evidence.py: numbered source + scene record) and return problems with
  line numbers and pixel boxes; findings both name are marked as agreed. At most DIAGNOSES_PER_SHOT per shot.
Every model call is saved (visual-eyes-input/response-*.json) and each decision to look or not is recorded.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

from ....common import _save
from ..paths import DOCS
from ..plugins import record_decision


EYES_PROMPT = (
    "你是讲解视频的美术指导，帮一位看不见画面的作者看他刚画出的镜头。第一张图是范例帧（本片要达到的水准），第二张是反例帧，"
    "第三张是作者这一版的关键帧拼图{strip}。画布 1280×720，标题带 y 40–124，舞台 y 132–548，字幕在下方。\n"
    "镜头 {sid} 的字幕：{captions}\n本镜必须看到：{must_see}\n"
    "用不超过 220 字、带像素坐标地告诉作者：1) 主物体是什么、在画面哪里、大约多大，有没有伸进标题带或画出画面；"
    "2) 哪块区域空着（给出大致坐标范围）；3) 字幕说的那件事是否真的画出来了；4) 有没有文字压在图形上、元素重叠或零散的小标记；"
    "5) 最重要的 3 处修改，每处写清改哪个元素（写源码行号）、改到哪里、多大；改动要保住现有文字不重叠、不出界，优先放大和移动已有元素，而不是推倒重画；只能用组件说明（component_api）里写明的参数，不要编造参数。"
    "只写看到的事实和具体改法，不要客套。"
)

DIAGNOSE_PROMPT = (
    "你是讲解视频的技术美术，帮一位看不见画面的作者找出一个反复改不好的问题。作者已经连续 {streak} 版没有解决下面这些问题：\n{issues}\n"
    "第一张图是这一版的关键帧拼图{strip}。画布 1280×720，标题带 y 40–124，舞台 y 132–548，字幕在下方。"
    "下面的证据包里有这一版的源码（带行号）和画面记录（每个组件实际画在哪里）。\n"
    "请找出问题的真正原因，具体到源码行号与像素位置，并给出最小的改法（改哪几行、改成什么；只能用源码里已有的写法或组件说明里写明的参数，不要编造参数）。"
    "如果原因是布局太挤，直接说该删掉或合并哪个元素。\n"
    '只输出 JSON：{{"problems":[{{"lines":[行号,...],"box":[x0,y0,x1,y1]或null,"what":"看到了什么、为什么会这样","fix":"改哪几行、改成什么"}}]}}，最多 4 条，按重要性排列。\n\n{evidence}'
)

EYES_PER_SHOT = 4
DIAGNOSES_PER_SHOT = 3
COMPOSITION_KINDS = {
    "stage_mostly_empty",
    "stage_sparse",
    "subject_hollow",
    "subject_box_too_large",
    "subject_too_small",
    "subject_missing",
}


async def describe_frames(memory, sid, session, eyes, second=None):
    """For an author that cannot see: after a render, a vision helper may look and its notes go into the conversation."""
    preview = (session.director.state.get("previews") or {}).get(sid) or {}
    paths = [
        Path(x)
        for x in (preview.get("contact"), preview.get("motion_strip"))
        if x and Path(x).exists()
    ]
    if not paths or not preview.get("identity"):
        return
    step = (session.state.get("ladder") or {}).get(sid) or {}
    if step.get("level", 1) >= 2:
        if await _diagnose(
            memory,
            sid,
            session,
            preview,
            paths,
            step,
            [m for m in (eyes, second) if m is not None],
        ):
            return
    # One thing at a time: while text/layout errors remain, the author fixes those from render_preview;
    # the eyes come in once only composition issues (or none) are left, so big redraws do not reopen text errors.
    left = {i.get("kind") for i in preview.get("layout_issues") or []} | (
        {"overflow"} if preview.get("overflow") else set()
    )
    # Only when composition issues are all that is left. A clean preview goes to review_preview (the aesthetic gate
    # judges it there); describing it invited endless redraws (67 renders for one shot in smoke-v31c).
    if not left or left - COMPOSITION_KINDS:
        _decide(
            session,
            sid,
            preview,
            "skip",
            "clean preview: goes to review"
            if not left
            else "non-composition problems remain: "
            + ", ".join(sorted(left - COMPOSITION_KINDS)),
        )
        return
    looks = session.state.setdefault("eyes_per_shot", {})
    if looks.get(sid, 0) >= EYES_PER_SHOT:
        _decide(
            session,
            sid,
            preview,
            "skip",
            f"look limit reached ({EYES_PER_SHOT} per shot)",
        )
        return
    cache = session.state.setdefault("eyes", {})
    text = cache.get(preview["identity"])
    if text is None:
        shot = session.director.shot(sid)
        ref = DOCS / "reference"
        prompt = EYES_PROMPT.format(
            strip="和动作条带（第四张）" if len(paths) > 1 else "",
            sid=sid,
            captions=" / ".join(
                str(c.get("zh") or "") for c in shot.get("captions") or []
            ),
            must_see=shot.get("must_see") or "（未写）",
        )
        from .evidence import pack

        source = (
            (session.director.state.get("components") or {}).get(sid, {}).get("source")
        )
        prompt += "\n\n" + pack(source, (preview.get("worker") or {}).get("states"))
        response = await _ask(
            session,
            sid,
            preview,
            eyes,
            prompt,
            [ref / "good-frames.jpg", ref / "bad-frames.jpg", *paths],
            6000,
            "look",
        )
        if response is None:
            return
        text = response.content.strip()[:1600]
        _decide(
            session,
            sid,
            preview,
            "look",
            "only composition problems left: " + ", ".join(sorted(left)),
            model=getattr(eyes, "model_name", None),
        )
        cache[preview["identity"]] = text
        looks[sid] = looks.get(sid, 0) + 1
        session.state["eyes_calls"] = session.state.get("eyes_calls", 0) + 1
        session.persist()
    memory.append(
        {
            "role": "user",
            "content": "[看图助手] 我看了你刚渲染的这一版画面（"
            + preview["identity"][:12]
            + "）：\n"
            + text
            + "\n技术问题以 render_preview 的结果为准；构图和画法照上面改。",
        }
    )


async def _ask(session, sid, preview, model, prompt, images, max_tokens, mode):
    from services.explainer_video.common import image_message
    from ..core.context import prepare_request, response_metrics

    stamp = time.time_ns()
    folder = getattr(session, "folder", None)
    try:
        messages = image_message(prompt, images)
        config = {
            "max_tokens": max_tokens,
            "temperature": 0.2,
            "reasoning_effort": "none",
        }
        if folder is not None:
            context, config = prepare_request(
                folder,
                "visual-eyes",
                stamp,
                "shot_diagnosis",
                messages,
                config,
                shot_id=sid,
                dependencies={"shot_identity": preview["identity"]},
                saved_messages=[
                    {"role": "user", "content": prompt},
                ],
                log_fields={
                    "prompt": prompt,
                    "images": [str(path) for path in images],
                    "mode": mode,
                },
            )
        response = await model.async_think(messages, config=config)
    except Exception as error:  # the eyes are an aid; a failure must not stop the shot
        session.log(
            "eyes_error", shot_id=sid, error=f"{type(error).__name__}: {error}"[:300]
        )
        return None
    if folder is not None:
        meta = dict(response.metadata or {})
        meta.setdefault("model", getattr(model, "model_name", None))
        _save(
            folder / f"visual-eyes-response-{stamp}.json",
            {
                "shot_id": sid,
                "mode": mode,
                "content": response.content,
                "usage": response.usage,
                "finish_reason": response.finish_reason,
                "metadata": meta,
                "context": response_metrics(context, response),
            },
        )
    if response.is_error or not (response.content or "").strip():
        session.log(
            "eyes_error",
            shot_id=sid,
            error=str((response.metadata or {}).get("error_message") or "empty")[:300],
        )
        return None
    return response


def _issues_for(session, sid, preview, step):
    """The repeated problems, as the author was told them: check findings, else the latest review blockers."""
    from ..stages.tools.common import compact_issues

    stuck = {k for k, n in (step.get("streak") or {}).items() if n >= 2}
    rows = [
        r
        for r in compact_issues(preview.get("layout_issues") or [], 8)
        if not stuck or r.get("kind") in stuck
    ]
    lines = [
        f"- {r.get('kind')}: {str(r.get('evidence') or r.get('text') or '')[:220]}"
        for r in rows[:6]
    ]
    if not lines:
        review = (session.state.get("shot_reviews") or {}).get(sid) or {}
        lines = [
            f"- review {b.get('rule')}{(':' + b['check']) if b.get('check') else ''}: {str(b.get('evidence'))[:260]}"
            for b in review.get("blockers") or []
            if b.get("check") != "fixes"
        ][:6]
    return "\n".join(lines)


def _line(x):
    try:
        return int(str(x).strip().lstrip("Ll"))
    except ValueError:
        return None


def parse_problems(text):
    """The diagnosis JSON -> [{lines, box, what, fix}]; None when unusable."""
    from services.explainer_video.common import parse_json

    try:
        data = parse_json(text)
    except Exception:
        return None
    rows = data.get("problems") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return None
    out = []
    for row in rows[:4]:
        if not isinstance(row, dict) or not str(row.get("what") or "").strip():
            continue
        lines = sorted(
            {n for n in (_line(x) for x in row.get("lines") or []) if n is not None}
        )
        box = (
            row.get("box")
            if isinstance(row.get("box"), list)
            and len(row["box"]) == 4
            and all(isinstance(v, (int, float)) for v in row["box"])
            else None
        )
        out.append(
            {
                "lines": lines,
                "box": box,
                "what": str(row["what"]).strip()[:400],
                "fix": str(row.get("fix") or "").strip()[:400],
            }
        )
    return out


def _same(a, b):
    """Two findings about the same thing: nearby source lines, or overlapping pixel boxes."""
    if (
        a["lines"]
        and b["lines"]
        and any(abs(x - y) <= 2 for x in a["lines"] for y in b["lines"])
    ):
        return True
    if a["box"] and b["box"]:
        w = min(a["box"][2], b["box"][2]) - max(a["box"][0], b["box"][0])
        h = min(a["box"][3], b["box"][3]) - max(a["box"][1], b["box"][1])
        if w > 0 and h > 0:

            def area(r):
                return max(1, (r[2] - r[0]) * (r[3] - r[1]))

            return w * h / min(area(a["box"]), area(b["box"])) >= 0.3
    return False


def merge(found):
    """found: {model: [problems]} -> one row per problem, tagged with the models that named it; agreed ones first."""
    names = list(found)
    used = {m: set() for m in names}
    rows = []
    for i, m in enumerate(names):
        for j, p in enumerate(found[m]):
            if j in used[m]:
                continue
            used[m].add(j)
            who = [m]
            for other in names[i + 1 :]:
                for k, q in enumerate(found[other]):
                    if k not in used[other] and _same(p, q):
                        used[other].add(k)
                        who.append(other)
                        p = {
                            **p,
                            "lines": sorted(set(p["lines"]) | set(q["lines"])),
                            "fix": p["fix"] or q["fix"],
                        }
                        break
            rows.append({**p, "who": who})
    rows.sort(key=lambda r: -len(r["who"]))
    return rows


async def _diagnose(memory, sid, session, preview, paths, step, models):
    if not models:
        return False
    done = session.state.setdefault("diagnoses_per_shot", {})
    cache = session.state.setdefault("diagnoses", {})
    if preview["identity"] in cache:
        memory.append({"role": "user", "content": cache[preview["identity"]]})
        return True
    if done.get(sid, 0) >= DIAGNOSES_PER_SHOT:
        _decide(
            session,
            sid,
            preview,
            "skip",
            f"diagnosis limit reached ({DIAGNOSES_PER_SHOT} per shot)",
            mode="diagnose",
        )
        return False
    issues = _issues_for(session, sid, preview, step)
    if not issues:
        return False
    from .evidence import pack

    source = (session.director.state.get("components") or {}).get(sid, {}).get("source")
    streak = max(
        [
            0,
            *(step.get("streak") or {}).values(),
            *(step.get("review_streak") or {}).values(),
        ]
    )
    prompt = DIAGNOSE_PROMPT.format(
        streak=streak,
        issues=issues,
        strip="和动作条带（第二张）" if len(paths) > 1 else "",
        evidence=pack(source, (preview.get("worker") or {}).get("states")),
    )
    answers = await asyncio.gather(
        *[
            _ask(session, sid, preview, m, prompt, paths, 8000, "diagnose")
            for m in models
        ]
    )
    found = {}
    for model, response in zip(models, answers):
        rows = parse_problems(response.content) if response is not None else None
        if rows:
            found[getattr(model, "model_name", f"model{len(found) + 1}")] = rows
    if not found:
        _decide(
            session,
            sid,
            preview,
            "error",
            "no usable diagnosis",
            mode="diagnose",
            models=[getattr(m, "model_name", None) for m in models],
        )
        return False
    rows = merge(found)
    lines = [
        f"[看图助手·诊断] 同类问题已连续 {streak} 版没有改好。{len(found)} 个模型（{'、'.join(found)}）带着你的源码和画面记录看了这一版（{preview['identity'][:12]}）："
    ]
    for r in rows:
        tag = "两位都指出" if len(r["who"]) > 1 else f"只有 {r['who'][0]} 指出"
        where = (f"L{','.join(map(str, r['lines']))}" if r["lines"] else "") + (
            f" 位置{r['box']}" if r["box"] else ""
        )
        lines.append(f"- [{tag}] {where} {r['what']} → 改法：{r['fix']}")
    lines.append(
        "先改“两位都指出”的；只有一方指出的，先用 render_preview 的结果核实再改。用 patch_canvas 只改这些行。"
    )
    text = "\n".join(lines)
    cache[preview["identity"]] = text
    done[sid] = done.get(sid, 0) + 1
    _decide(
        session,
        sid,
        preview,
        "diagnose",
        f"escalation level {step.get('level')}: " + issues.splitlines()[0][:160],
        mode="diagnose",
        models=list(found),
        agreed=sum(1 for r in rows if len(r["who"]) > 1),
        problems=len(rows),
    )
    session.persist()
    memory.append({"role": "user", "content": text})
    return True


def _decide(session, sid, preview, decision, reason, **extra):
    folder = getattr(session, "folder", None)
    if folder is not None:
        record_decision(
            folder,
            "perceive.eyes",
            shot_id=sid,
            identity=preview.get("identity"),
            decision=decision,
            reason=reason,
            **extra,
        )
