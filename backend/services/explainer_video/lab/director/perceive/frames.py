"""Frames for an author that can see: its own key frames after each preview, and the reference sheets.

Pictures are stored in the conversation as file paths and encoded only when sent; only the newest
picture message is sent as images (request size, WAF exposure, context).
"""

from __future__ import annotations

import json
from pathlib import Path


FRAME_URL = "file://"


def frame_message(text, paths):
    """A user message showing the shot agent its own rendered frames (stored as file paths)."""
    return {
        "role": "user",
        "content": [
            {"type": "text", "text": text},
            *[
                {"type": "image_url", "image_url": {"url": FRAME_URL + str(p)}}
                for p in paths
            ],
        ],
    }


def course_reference_message(base, course_task, *, drawing=False, indices=None):
    """Attach the daily-course illustrations captured when this video started."""
    references = []
    for index, card in enumerate((course_task or {}).get("cards") or [], 1):
        if indices is not None and index not in indices:
            continue
        images = card.get("images") or [card.get("image")]
        for name in images:
            if not name or Path(name).name != name:
                continue
            path = Path(base) / name
            if path.is_file():
                references.append((f"{index}. {card['title']}", path))
    if not references:
        return None
    titles, paths = zip(*references)
    purpose = (
        "按已审分镜把相关插图里的物体重画成可独立控制的图形。"
        if drawing
        else "优先采纳能直接讲清本课机制的构图与阶段，在分镜的主物体和动作里写明沿用的造型、方向和位置。"
    )
    return {
        **frame_message(
            "每日课程已有配图，图片顺序为 "
            + " / ".join(titles)
            + "。"
            + purpose
            + "相邻镜头延续共同物体的轮廓、方位和运动方向。图中的数字与箭头以已核实的合同为准。",
            paths,
        ),
        "reference_kind": "course",
    }


def attach_frames(messages):
    """Encode the latest evidence and the references selected for the current shot."""
    import base64
    import io
    from PIL import Image

    rows = [
        i
        for i, m in enumerate(messages)
        if isinstance(m.get("content"), list)
        and any(
            str((part.get("image_url") or {}).get("url", "")).startswith(FRAME_URL)
            for part in m["content"]
            if isinstance(part, dict)
        )
    ]
    if not rows:
        return messages
    out = list(messages)
    selected = {rows[-1]}
    for kind in ("course", "continuity", "preview"):
        latest = next(
            (i for i in reversed(rows) if messages[i].get("reference_kind") == kind),
            None,
        )
        if latest is not None and (
            kind != "course" or messages[latest].get("keep_with_preview")
        ):
            selected.add(latest)
    for i in rows:
        parts = []
        for part in out[i]["content"]:
            url = (
                str((part.get("image_url") or {}).get("url", ""))
                if isinstance(part, dict)
                else ""
            )
            if not url.startswith(FRAME_URL):
                parts.append(part)
                continue
            path = Path(url[len(FRAME_URL) :])
            if i not in selected or not path.exists():
                parts.append({"type": "text", "text": "[较早的预演图已省略]"})
                continue
            im = Image.open(path).convert("RGB")
            im.thumbnail((1280, 1280))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=80)
            parts.append(
                {
                    "type": "image_url",
                    "image_url": {
                        "url": "data:image/jpeg;base64,"
                        + base64.b64encode(buf.getvalue()).decode()
                    },
                }
            )
        if i not in selected:
            parts = [
                {
                    "type": "text",
                    "text": " ".join(
                        p.get("text", "") for p in parts if p.get("type") == "text"
                    ),
                }
            ]
            content = parts[0]["text"]
        else:
            content = parts
        out[i] = {
            key: value
            for key, value in out[i].items()
            if key not in {"reference_kind", "keep_with_preview"}
        }
        out[i]["content"] = content
    return out


FRAMES_NOTE = (
    "[预演画面] 这是你刚画出的关键帧拼图{strip}。先看画面再改：主物体够不够大、哪里空着、"
    "有没有挤在一角或缩成细线、字幕里说的那件事是否真的画出来了、和范例帧比差在哪。"
    "技术问题以 render_preview 的结果为准；构图以你看到的画面和 composition 测量为准。"
)


REFERENCE_NOTE = (
    "[画面水准] 第一张是范例帧（绿条）：一个画大的主物体占住舞台、概念本身被画出来、强调色只给最重要的一两样、侧栏只放少量读数。"
    "第二张是反例（红条）：空盒子当主物体、缩在一角、只有平行线和小标签没画出概念、细线小图。"
    "按范例的水准画；每次 render_preview 之后你会看到自己的画面，拿它和范例比。"
)


def show_frames(memory, sid, session):
    """After a preview, show the shot agent its own frames (once per preview; the newest replaces older ones when sent)."""
    preview = (session.director.state.get("previews") or {}).get(sid) or {}
    paths = [
        Path(x)
        for x in (preview.get("contact"), preview.get("motion_strip"))
        if x and Path(x).exists()
    ]
    if not paths:
        return
    last = memory.all_messages()[-1] if memory.all_messages() else {}
    if isinstance(last.get("content"), list) and str(paths[0]) in json.dumps(
        last["content"]
    ):
        return
    shown = session.state.setdefault("author_observations", {})
    prior = shown.get(sid) or {}
    current = preview.get("identity")
    if prior.get("identity") == current and any(
        isinstance(m.get("content"), list) and str(paths[0]) in json.dumps(m["content"])
        for m in memory.all_messages()
    ):
        return
    previous_path = Path(prior.get("contact") or "/nonexistent")
    compare = prior.get("identity") != current and previous_path.is_file()
    note = FRAMES_NOTE.format(strip="和动作条带" if len(paths) > 1 else "")
    if compare:
        note += (
            f"\n第一张为上一版 {str(prior.get('identity'))[:16]}；后面为当前版 {str(current)[:16]}。"
            "对照本次修改目标检查：问题是否解决，原来正确的关系是否保留。"
            "新版不自动更好；不要只为消除面积/密度提示而增加装饰或无关内容。"
        )
        paths.insert(0, previous_path)
    else:
        note += f"\n当前版本 {str(current)[:16]}。先确认对象、数值和动作确实解释了本镜目标，再修局部外观。"
    clarity = preview.get("readability") or {}
    if clarity:
        note += "\n可读性与修复证据：" + json.dumps(clarity, ensure_ascii=False)[:5000]
    memory.append({**frame_message(note, paths), "reference_kind": "preview"})
    shown[sid] = {"identity": current, "contact": preview.get("contact")}
