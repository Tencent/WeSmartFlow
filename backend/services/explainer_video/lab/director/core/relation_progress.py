"""Recheck measured relations on every revision; remember successful evidence without reusing its approval."""

import hashlib
import json
from pathlib import Path

from ..checks.scene_geometry import check as check_geometry


def requirement_key(requirement):
    return hashlib.sha256(
        json.dumps(requirement, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def observe(state, shot_id, identity, requirements, observations):
    ledger = state.setdefault("relation_progress", {}).setdefault(shot_id, {})
    current = []
    regressions = []
    for requirement in requirements:
        key = requirement_key(requirement)
        slot = ledger.setdefault(requirement["id"], {"requirement_key": key})
        if slot["requirement_key"] != key:
            # A changed contract requires fresh evidence, not a regression
            # judgement against the different old question.
            slot = {"requirement_key": key}
            ledger[requirement["id"]] = slot
        rows = [row for row in observations if row["id"] == requirement["id"]]
        status = (
            "unobserved"
            if not rows or any(row["status"] == "unobserved" for row in rows)
            else "failed"
            if any(row["status"] == "failed" for row in rows)
            else "passed"
        )
        evidence = {
            "identity": identity,
            "status": status,
            "samples": len(rows),
            "seconds": [row["seconds"] for row in rows[:8]],
            "evidence": next(
                (row.get("evidence", "") for row in rows if row["status"] != "passed"),
                "",
            ),
        }
        previous = slot.get("passed")
        if previous and previous["identity"] != identity and status != "passed":
            regressions.append(
                {
                    "kind": "relation_regression",
                    "requirement_id": requirement["id"],
                    "severity": "blocker",
                    "previous_identity": previous["identity"],
                    "current_identity": identity,
                    "evidence": f"关系 {requirement['id']} 在版本 {previous['identity'][:12]} 的 {previous['samples']} 个测量时刻成立，本版重新测量为 {status}。"
                    + evidence["evidence"]
                    + "；保留当前修复目标，同时恢复该关系的数据依赖和有效时段，不能仅删除声明。",
                }
            )
        if status == "passed":
            slot["passed"] = evidence
        slot["current"] = evidence
        current.append({"id": requirement["id"], **evidence})
    return {
        "current": current,
        "regressions": regressions,
        "scope": "measured declared relations only; not semantic approval or proof between samples",
    }


def _geometry_sample(requirement, frames, source):
    """Report a checked keyframe. Archived scene call sites are frame-level, not object IDs."""
    if requirement["relation"] == "arc_length_ratio":
        ids = requirement["arcs"]
        components = {"ring"}
    elif requirement["relation"] == "length_ratio":
        ids = requirement["segments"]
        components = {"dimension", "segment", "arrow", "modelCurve"}
    elif requirement["relation"] == "coincident":
        ids = [anchor["object"] for anchor in requirement["anchors"]]
        components = {"ring", "point", "segment"}
    elif requirement["relation"] == "point_on_segment":
        ids = [requirement["point"], requirement["segment"]]
        components = {"point", "segment", "modelCurve"}
    elif requirement["relation"] == "point_on_curve":
        ids = [requirement["point"], requirement["curve"]]
        components = {"point", "modelCurve", "path"}
    else:
        ids = [requirement["region"], *requirement["points"]]
        components = {"region", "point"}

    for frame in frames:
        if check_geometry([requirement], frame):
            continue
        objects = []
        for ident in ids[:5]:
            item = frame["geometry"][ident]
            obj = {
                "id": ident,
                **{
                    k: item[k]
                    for k in (
                        "type",
                        "center",
                        "radius",
                        "start",
                        "sweep",
                        "stroke_width_px",
                        "point",
                        "points",
                    )
                    if k in item
                },
            }
            if item.get("type") == "curve" and len(item.get("points") or []) > 8:
                obj["point_count"] = len(item["points"])
                obj.pop("points", None)
            if "vertices" in item:
                obj["vertex_count"] = len(item["vertices"])
                obj["first_vertices"] = item["vertices"][:8]
            objects.append(obj)
        sites = {}
        for call in (frame.get("scene") or {}).get("objects") or []:
            line = call.get("line")
            if (
                call.get("component") in components
                and type(line) is int
                and 0 < line <= len(source)
            ):
                sites[line] = {
                    "component": call["component"],
                    "source_line": line,
                    "source_excerpt": source[line - 1].strip()[:300],
                }
        return {
            "seconds": frame["seconds"],
            "object_count": len(ids),
            "objects": objects,
            **(
                {"anchors": requirement["anchors"]}
                if requirement["relation"] == "coincident"
                else {}
            ),
            "frame_draw_calls": list(sites.values())[:4],
        }


def preservation(state, shot_id, requirements):
    """Small source-backed reminders of the author's own measured relations."""
    ledger = (state.get("relation_progress") or {}).get(shot_id) or {}
    versions = {
        row["identity"]: row for row in (state.get("versions") or {}).get(shot_id) or []
    }
    cache = {}
    rows = []
    for requirement in requirements:
        slot = ledger.get(requirement["id"]) or {}
        proof = slot.get("passed") or {}
        identity = proof.get("identity")
        if slot.get("requirement_key") != requirement_key(requirement) or not identity:
            continue
        if identity not in cache:
            directory = versions.get(identity, {}).get("directory")
            try:
                folder = Path(directory)
                preview = json.loads((folder / "preview.json").read_text())
                if preview.get("identity") != identity:
                    continue
                worker = json.loads((folder / "worker-result.json").read_text())
                cache[identity] = (
                    worker.get("states") or [],
                    (folder / "component.js").read_text().splitlines(),
                )
            except (OSError, TypeError, ValueError):
                continue
        states, source = cache[identity]
        frames = [
            frame
            for frame in states
            if requirement["when"][0]
            <= frame.get("seconds", -1)
            < requirement["when"][1]
        ]
        row = {
            "id": requirement["id"],
            "when": requirement["when"],
            "previous_identity": identity,
            "previous_samples": proof["samples"],
        }
        if requirement["relation"] in (
            "arc_length_ratio",
            "length_ratio",
            "inside",
            "coincident",
            "point_on_segment",
            "point_on_curve",
        ):
            sample = _geometry_sample(requirement, frames, source)
            if sample:
                row.update(
                    geometry_sample=sample,
                    source_artifact=str(
                        Path(versions[identity]["directory"]) / "component.js"
                    ),
                )
                rows.append(row)
            if len(rows) >= 6:
                break
            continue
        consumers = {}
        wanted = {
            requirement[side]["object"]
            for side in ("left", "right")
            if isinstance(requirement.get(side), dict) and "object" in requirement[side]
        }
        for frame in frames:
            for oid, binding in (frame.get("model_bindings") or {}).items():
                if binding.get("alpha", 0) < 0.95 or (wanted and oid not in wanted):
                    continue
                line = binding.get("source_line")
                consumers[oid] = {
                    "id": oid,
                    **{
                        key: binding[key]
                        for key in (
                            "model",
                            "node",
                            "component",
                            "source_component",
                            "source_line",
                        )
                        if key in binding
                    },
                    "source_excerpt": source[line - 1].strip()[:300]
                    if type(line) is int and 0 < line <= len(source)
                    else None,
                }
                if len(consumers) >= 4:
                    break
        if not consumers:
            continue
        rows.append({**row, "consumers": list(consumers.values())[:4]})
        if len(rows) >= 6:
            break
    return {
        "scope": "previous measured source evidence, not approval of the current version; keep the relation and reconcile consumers with the current model, do not paste stale code blindly",
        "relations": rows,
    }
