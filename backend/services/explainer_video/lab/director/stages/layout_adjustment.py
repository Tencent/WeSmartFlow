"""Administrator workbench for moving and scaling individual scene elements."""

import json
import math
import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

from .... import VideoError
from ....common import _save, digest
from ..render.canvas import ACORN, HERE, brand_svg, themed, validate_source
from .session import DirectorSession


def _calls(source, label, kind):
    literal = re.escape(label)
    api = {"text": "text", "graphic": "graphic"}[kind]
    return list(
        re.finditer(
            rf"""\bA\.{api}(?=\(\s*\w+\s*,\s*(?:"{literal}"|'{literal}')\s*,)""",
            source,
        )
    )


def _adjustments(folder):
    path = folder / "admin-layout.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def apply_adjustments(source, saved):
    edits = []
    for correction in saved.values():
        label, kind = correction["label"], correction["kind"]
        matches = _calls(source, label, kind)
        if len(matches) != 1:
            continue
        dx, dy, scale = (json.dumps(correction[k]) for k in ("dx", "dy", "scale"))
        if kind == "text":
            wrapped = (
                "((ctx, value, x, y, size = 24, ...style) => "
                f"A.text(ctx, value, x + ({dx}), y + ({dy}), size * ({scale}), ...style))"
            )
        else:
            x, y = (json.dumps(value) for value in correction["anchor"])
            wrapped = f"""((ctx, name, draw, options) => {{
                const transform = ctx.getTransform();
                const factor = {scale};
                ctx.save();
                try {{
                    ctx.setTransform(transform.a*factor, transform.b*factor,
                        transform.c*factor, transform.d*factor,
                        transform.e*factor + ({x})*(1-factor) + ({dx}),
                        transform.f*factor + ({y})*(1-factor) + ({dy}));
                    return A.graphic(ctx, name, draw, options);
                }} finally {{
                    ctx.restore();
                }}
            }})"""
        edits.append((matches[0], wrapped))
    for match, wrapped in sorted(edits, key=lambda row: row[0].start(), reverse=True):
        source = source[: match.start()] + wrapped + source[match.end() :]
    return source


def targets(folder):
    try:
        state = json.loads(
            (folder / "director-session.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return []
    found = {}
    for sid, preview in (state.get("previews") or {}).items():
        source = (state.get("components", {}).get(sid) or {}).get("source") or ""
        if not source or preview.get("identity") != state["components"][sid].get(
            "identity"
        ):
            continue
        for issue in preview.get("layout_issues") or []:
            issue_kind = issue.get("kind")
            if issue_kind in {
                "scene_region_text_obstruction",
                "scene_region_text_collision",
            }:
                kind = "text"
            elif issue_kind == "scene_region_box_violation":
                kind = "graphic"
            else:
                continue
            if not isinstance(issue.get("seconds"), (float, int)):
                continue
            for label, bounds in zip(
                issue.get("elements") or [], issue.get("bounds") or []
            ):
                if isinstance(label, str) and len(_calls(source, label, kind)) == 1:
                    left, top, right, bottom = bounds
                    found.setdefault(
                        (sid, label, kind),
                        {
                            "shot_id": sid,
                            "label": label,
                            "seconds": issue["seconds"],
                            "kind": kind,
                            "source_key": digest(source),
                            "anchor": [(left + right) / 2, (top + bottom) / 2],
                        },
                    )
    return list(found.values())


def _target(folder, sid, label, kind, source_key):
    for row in targets(folder):
        if (row["shot_id"], row["label"], row["kind"], row["source_key"]) == (
            sid,
            label,
            kind,
            source_key,
        ):
            return row
    raise VideoError("标签或源码版本已变化，请刷新")


def save(folder, sid, label, kind, source_key, adjustment):
    target = _target(folder, sid, label, kind, source_key)
    data = _adjustments(folder)
    row = data.get(sid)
    if not row or row.get("source_key") != source_key:
        row = {"source_key": source_key, "labels": {}}
    row["labels"][f"{kind}:{label}"] = {
        **adjustment,
        "label": label,
        "kind": kind,
        "anchor": target["anchor"],
    }
    data[sid] = row
    _save(folder / "admin-layout.json", data)


def _legacy_source(folder, sid, source):
    saved = _adjustments(folder).get(sid, {})
    if saved.get("source_key") == digest(source):
        return apply_adjustments(source, saved.get("labels", {}))
    return source


@lru_cache(maxsize=32)
def _instrument(source):
    node = shutil.which("node")
    if not node:
        raise VideoError("镜头工作台需要 Node.js")
    try:
        result = subprocess.run(
            [node, str(Path(__file__).with_name("layout_calls.cjs")), str(ACORN)],
            input=source,
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
    except subprocess.SubprocessError as error:
        raise VideoError("当前镜头源码无法载入工作台") from error
    return json.loads(result.stdout)


def _editing_source(source, corrections):
    instrumented = _instrument(source)["source"]
    runtime = Path(__file__).with_name("layout_runtime.js").read_text(encoding="utf-8")
    return (
        instrumented
        + "\n"
        + runtime.replace(
            "__LAYOUT_CHANGES__", json.dumps(corrections, allow_nan=False)
        )
    )


def _boxes_path(folder):
    return folder / "admin-box-layout.json"


def _saved_boxes(folder):
    path = _boxes_path(folder)
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def inspection_source(folder, sid, source):
    source = _legacy_source(folder, sid, source)
    saved = _saved_boxes(folder).get(sid, {})
    if saved.get("source_key") == digest(source) and saved.get("boxes"):
        return _editing_source(source, saved["boxes"])
    return source


def shots(folder):
    try:
        state = json.loads(
            (folder / "director-session.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return []
    rows = []
    for shot in (state.get("story") or {}).get("shots", []):
        sid = shot["id"]
        source = (state.get("components", {}).get(sid) or {}).get("source")
        if source:
            rows.append({"shot_id": sid, "title": shot.get("title") or sid})
    return rows


def _current_shot(folder, sid):
    director = DirectorSession(folder)
    source = (director.state.get("components", {}).get(sid) or {}).get("source")
    if not source:
        raise VideoError("当前镜头还没有画面源码")
    return director, _legacy_source(folder, sid, source)


def edit_page(folder, sid):
    director, source = _current_shot(folder, sid)
    shot = director.shot(sid)
    key = digest(source)
    validate_source(source)
    saved = _saved_boxes(folder).get(sid, {})
    corrections = saved.get("boxes", {}) if saved.get("source_key") == key else {}
    preview = (director.state.get("previews") or {}).get(sid) or {}
    issues = preview.get("layout_issues") or []
    time = next(
        (
            row["seconds"]
            for row in issues
            if isinstance(row.get("seconds"), (int, float))
        ),
        None,
    )
    if time is None:
        time = shot["duration"] / 2
    data = {
        "shot_id": sid,
        "source_key": key,
        "seconds": time,
        "changes": corrections,
        "payload": {
            "shot": shot,
            "source": _editing_source(source, corrections),
            "brand_sprite": brand_svg(),
            "aesthetic": themed(
                shot.get("theme"), subject_required=shot.get("subject_required")
            ),
        },
    }
    host = (HERE / "canvas_host.js").read_text(encoding="utf-8")
    host = host.replace(
        " let regionScan = false", " let editorInk = [];\n let regionScan = false", 1
    )
    marker = "  if(regionScan&&!suppressText){frameRegions=[];"
    host = host.replace(marker, "  editorInk = [];\n" + marker, 1)
    marker = "  if(alpha<.15)return;"
    host = host.replace(marker, marker + "\n  editorInk.push(b);", 1)
    host = host.replace(
        " window.__hasMovableLayout=",
        " window.__clearMovableLayout=()=>{layoutFrames=[];movableOptions.clear();layoutOffsets.clear();};\n"
        " window.__hasMovableLayout=",
        1,
    )
    host = host.replace(
        "null:KEY_FRAMES];')();artist=built[0];",
        "null:KEY_FRAMES,__layoutWorkbench];')();artist=built[0];"
        "window.workbench = built[2]; window.workbench.observe(() => ({ink: editorInk, labels}));",
        1,
    )
    if "window.workbench = built[2]" not in host:
        raise VideoError("画布编辑接口已变化，请更新工作台")
    template = (
        Path(__file__).with_name("layout_adjustment.html").read_text(encoding="utf-8")
    )
    runtime = "\n".join(((HERE / "data_model.js").read_text(encoding="utf-8"), host))
    scripts = {
        "__EDITOR_DATA__": json.dumps(data, ensure_ascii=False).replace("<", "\\u003c"),
        "__CANVAS_RUNTIME__": runtime.replace("</script", "<\\/script"),
    }
    return re.sub(
        r"__EDITOR_DATA__|__CANVAS_RUNTIME__", lambda match: scripts[match[0]], template
    )


def save_boxes(folder, sid, source_key, changes):
    _, source = _current_shot(folder, sid)
    if digest(source) != source_key:
        raise VideoError("镜头源码版本已变化，请刷新工作台")
    sites = set(_instrument(source)["sites"])
    for box_id, correction in changes.items():
        match = re.fullmatch(r"([0-9]{1,5})(?:/[^\n]{1,200})?:[1-9][0-9]{0,4}", box_id)
        if not match or int(match[1]) not in sites:
            raise VideoError("元素已不存在，请刷新工作台")
        if any(
            not math.isfinite(value) or abs(value) > 10_000
            for value in correction["anchor"]
        ):
            raise VideoError("元素锚点位置无效")
    path = _boxes_path(folder)
    data = _saved_boxes(folder)
    previous = data.get(sid) or {}
    if previous.get("source_key") == source_key and previous.get("boxes") == changes:
        return False
    if changes:
        data[sid] = {"source_key": source_key, "boxes": changes}
    elif previous.get("boxes"):
        data.pop(sid)
    else:
        return False
    _save(path, data)
    return True
