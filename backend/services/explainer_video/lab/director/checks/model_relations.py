"""Numeric relations on opaque model references consumed by real drawing components."""

import re
import difflib
from .scene_geometry import ID, number

NODE_ID = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]{0,63}$")
REFERENCE_SCHEMA = {
    "type": "string",
    "pattern": NODE_ID.pattern,
    "description": "Stable case-sensitive reference: letters/digits/underscores/hyphens, starting with a letter or underscore; max 64 characters.",
}
CONSUMER_API = {
    "scalar_text": 'A.text(ctx,{id:"actual-object-id",value:M.ref("scalar-node"),digits:1,prefix:"",suffix:"",progress:1},x,y,size,color,align,family): actual numeric glyphs, no extra label/panel. For a vector node explicitly add component:index, which records only the displayed numeric component; scalar nodes omit it. A.modelReadout options support the same component.',
    "scalar_segment": 'A.segment(ctx,start,end,{id:"actual-object-id",value:M.ref("scalar-node"),domain:[min,max],progress:1,color:"blue",width:3}): actual endpoint encodes the scalar along the full start→end range; progress is visibility, animate value in the model; no extra marker or readout. For a vector node explicitly add component:index; a relation cannot claim another unshown component.',
    "point": 'A.point(ctx,"actual-object-id",M.ref("point-node"),{plane,radius:7,color}): point node is [x,y]; compare a coordinate with component:0 or 1.',
    "curve": 'A.modelCurve(ctx,"actual-object-id",M.ref("samples-node"),{plane,color:"blue",width:3}): ordered [x,y] points; actual line, not an extra evidence object.',
    "scope": "Only the host consumer draws and records the reference. Declaring M.ref, copying M.value into free Canvas or returning true does not bind anything. Choose the consumer that matches the planned object; do not add invisible or redundant evidence objects.",
}
try:
    from .... import VideoError
except ImportError:

    class VideoError(ValueError):
        pass


SELECTOR = {
    "type": "object",
    "properties": {
        "object": {
            "type": "string",
            "pattern": ID.pattern,
            "description": "实际绘图对象ID；小写字母/数字/连字符；与node二选一",
        },
        "node": {
            **REFERENCE_SCHEMA,
            "description": "共同计算内部节点；允许大小写与下划线；不要求额外显示读数，不能替代图形绑定",
        },
        "value": {
            "type": "number",
            "description": "合同中的有限预期数值；用于校验实际对象/计算，不另画一个常量读数。不能两侧都填常量；不填component。",
        },
        "component": {"type": "integer", "description": "可选数字向量下标；标量不填"},
    },
    "oneOf": [
        {"required": ["object"]},
        {"required": ["node"]},
        {"required": ["value"]},
    ],
}
ORDERS = ("equal", "less_or_equal", "greater_or_equal", "less_than", "greater_than")
SCHEMA = {
    "type": "array",
    "maxItems": 16,
    "description": "本镜实际呈现的可计算关系，引用绑定模型值的绘图对象ID。只验证采样数值，不证明一般定理。",
    "items": {
        "type": "object",
        "properties": {
            "id": REFERENCE_SCHEMA,
            "relation": {
                "type": "string",
                "enum": list(ORDERS),
                "description": "严格次序 less_than / greater_than 要求超出数值相等容差。接受相等时用 less_or_equal / greater_or_equal。",
            },
            "left": SELECTOR,
            "right": SELECTOR,
            "when": {
                "type": "array",
                "minItems": 2,
                "maxItems": 2,
                "items": {"type": "number"},
            },
        },
        "required": ["id", "relation", "left", "right", "when"],
    },
}


def validate(rows, duration):
    if not isinstance(rows, list) or len(rows) > 16:
        raise VideoError("model_relations needs at most 16 relations")
    seen = set()
    for row in rows:
        value = row.get("id") if isinstance(row, dict) else None
        if not isinstance(value, str) or not NODE_ID.fullmatch(value):
            raise VideoError(
                f"model relation invalid id {value!r}; use letters, digits, underscores or hyphens, starting with a letter or underscore (max 64 characters)"
            )
        if value in seen:
            raise VideoError(
                f"duplicate model relation id {value!r}; give each check a distinct stable id"
            )
        seen.add(row["id"])
        if row.get("relation") not in ORDERS:
            raise VideoError("unsupported numeric model relation")
        for side in ("left", "right"):
            selector = row.get(side)
            if (
                not isinstance(selector, dict)
                or sum(field in selector for field in ("object", "node", "value")) != 1
            ):
                raise VideoError(
                    "model selector needs exactly one of object, node or expected value"
                )
            if "value" in selector:
                if not number(selector["value"]) or "component" in selector:
                    raise VideoError(
                        "model expected value must be a finite scalar number with no component"
                    )
                continue
            field = "object" if "object" in selector else "node"
            if not (ID if field == "object" else NODE_ID).fullmatch(
                str(selector[field])
            ):
                raise VideoError("model selector needs a valid object or node ID")
            if "component" in selector and (
                type(selector["component"]) is not int
                or not 0 <= selector["component"] < 64
            ):
                raise VideoError("model component must be a numeric vector index")
        if all("value" in row[side] for side in ("left", "right")):
            raise VideoError(
                "model relation needs an actual object or computed node; two expected values are not evidence"
            )
        when = row.get("when")
        if (
            not isinstance(when, list)
            or len(when) != 2
            or not all(number(v) for v in when)
            or not 0 <= when[0] < when[1] <= duration
        ):
            raise VideoError("model relation needs a visible interval inside the shot")


def _shape(value):
    if number(value):
        return "scalar"
    if isinstance(value, list):
        return (
            f"vector[{len(value)}]"
            if all(number(v) for v in value)
            else f"array[{len(value)}]"
        )
    return "missing" if value is None else type(value).__name__


def _operand(selector, state, side, when, require_visual):
    if "value" in selector:
        return {"expected": True, "value": selector["value"]}, selector["value"], None
    name = selector.get("object", selector.get("node"))
    bindings = state.get("model_bindings") or {}
    binding = bindings.get(name) or {}
    problem = None
    if "node" in selector:
        model = state.get("calculation_model")
        snapshot = (state.get("models") or {}).get(model) or {}
        consumed = any(
            b.get("model") == model and b.get("alpha", 0) >= 0.95
            for b in bindings.values()
        )
        binding = {
            "model": model,
            "node": name,
            "value": (snapshot.get("values") or {}).get(name),
            "alpha": 1,
        }
        if not model or (require_visual and not consumed):
            problem = (
                "calculation_not_consumed",
                "共同计算没有被完整可见的实际图形消费；内部数值不能独立冒充画面证据",
                "用A.calculation()及M.ref驱动实际图形；内部校验量无需额外上屏。",
            )
    actual = {
        k: binding[k]
        for k in ("model", "node", "alpha", "source_line", "component")
        if k in binding
    }
    actual.update(
        {k: binding[k] for k in ("source_component", "source_shape") if k in binding}
    )
    value = binding.get("value")
    actual["shape"] = _shape(value)
    if number(value):
        actual["value"] = value
    elif isinstance(value, list) and len(value) <= 4 and all(number(v) for v in value):
        actual["value"] = value
    if not problem and not binding.get("model"):
        problem = (
            "object_missing",
            f"对象 {name} 没有本帧模型绑定",
            f"声明要求精确对象ID {name}；让实际组件以此ID消费M.ref，不要加隐藏点或伪造引用。",
        )
    if not problem and binding.get("alpha", 0) < 0.95:
        problem = (
            "object_not_visible",
            f"对象 {name} 的模型已绑定，但本帧 alpha={binding.get('alpha', 0):g}<0.95",
            f"声明区间 {when} 内保持实际对象完整可见；若关系只属于某一拍，应经规划修订验收区间，不能用不可见物体充数。",
        )
    if not problem and "component" in selector:
        index = selector["component"]
        if "source_component" in binding:
            if index != binding["source_component"]:
                problem = (
                    "component_not_encoded",
                    f"{name} 实际编码component={binding['source_component']}，声明却比较component={index}",
                    "核对计划要呈现的分量；实际图元和声明必须比较同一量，不能用未画出的分量冒充。",
                )
        elif not isinstance(value, list) or index >= len(value):
            problem = (
                "component_out_of_range",
                f"{name} 的 {actual['shape']} 没有component={index}",
                "按实际向量的分量和语义修订选择器；标量不要写component。",
            )
        else:
            value = value[index]
    if not problem and not number(value):
        code = (
            "component_required"
            if isinstance(value, list) and all(number(v) for v in value)
            else "value_not_scalar"
        )
        problem = (
            code,
            f"对象/节点 {name} 是 {actual['shape']}，没有可比较的有限标量",
            "点是[x,y]向量；比较某个坐标需在分镜选择器明确component:0或1，数值读数可绑定标量节点。不要重复绘制标量占位对象。"
            if code == "component_required"
            else "核对模型节点、数组形状与选择器；比较需要有限标量或明确向量分量。",
        )
    if problem:
        return (
            binding,
            None,
            {
                "side": side,
                "selector": selector,
                "target": name,
                "code": problem[0],
                "actual": actual,
                "evidence": problem[1],
                "repair": problem[2],
                "repair_owner": "planning"
                if problem[0]
                in (
                    "component_out_of_range",
                    "component_required",
                    "component_not_encoded",
                )
                else "drawing",
            },
        )
    return binding, value, None


def checks(rows, state, *, require_visual=True):
    observations = []
    for row in rows or []:
        if not row["when"][0] <= state["seconds"] < row["when"][1]:
            continue
        operands = []
        errors = []
        for side in ("left", "right"):
            binding, value, error = _operand(
                row[side], state, side, row["when"], require_visual
            )
            if error:
                errors.append(error)
            operands.append((binding, value))
        if (
            not errors
            and not any(binding.get("expected") for binding, value in operands)
            and operands[0][0]["model"] != operands[1][0]["model"]
        ):
            errors.append(
                {
                    "side": "both",
                    "code": "different_models",
                    "evidence": "两侧来自不同模型；必须共用同一数据来源",
                    "repair": "让相关图元消费同一共同计算的派生节点。",
                }
            )
        if errors:
            observations.append(
                {
                    "id": row["id"],
                    "status": "unobserved",
                    "seconds": state["seconds"],
                    "operand_errors": errors,
                    "evidence": "；".join(e["evidence"] for e in errors),
                }
            )
            continue
        a, b = operands[0][1], operands[1][1]
        tol = 1e-8 * max(1, abs(a), abs(b))
        rel = row["relation"]
        ok = {
            "equal": abs(a - b) <= tol,
            "less_or_equal": a <= b + tol,
            "greater_or_equal": a >= b - tol,
            "less_than": a < b - tol,
            "greater_than": a > b + tol,
        }[rel]
        model = next(
            (binding["model"] for binding, value in operands if binding.get("model")),
            None,
        )

        def operand_name(selector):
            return selector.get(
                "object", selector.get("node", str(selector.get("value")))
            )

        def _fmt_pair(left_val, right_val, passed):
            la, lb = f"{left_val:.12g}", f"{right_val:.12g}"
            if not passed and la == lb:
                la, lb = repr(left_val), repr(right_val)
            return la, lb

        la, lb = _fmt_pair(a, b, ok)
        delta_note = "" if ok else f" (diff={abs(a - b):.3g}, tol={tol:.3g})"
        observations.append(
            {
                "id": row["id"],
                "status": "passed" if ok else "failed",
                "seconds": state["seconds"],
                "model": model,
                "left_value": a,
                "right_value": b,
                "scope": "internal calculation"
                if any("node" in row[side] for side in ("left", "right"))
                else "drawn objects",
                "evidence": f"{operand_name(row['left'])}={la} {rel} {operand_name(row['right'])}={lb}{delta_note}；实际绑定/计算与合同数值的采样比较，不证明一般定理或图形位置正确",
            }
        )
    return observations


def issues(observations):
    return [
        {
            "kind": "model_relation_violation"
            if row["status"] == "failed"
            else "model_binding_missing",
            "requirement_id": row["id"],
            "seconds": row["seconds"],
            "severity": "blocker",
            "problem_code": "+".join(
                sorted({e["code"] for e in row.get("operand_errors", [])})
            )
            or "value_mismatch",
            "evidence": row["id"]
            + ": "
            + row["evidence"]
            + "。"
            + (
                " ".join(e["repair"] for e in row.get("operand_errors", []))
                or "修订共同计算，保留已有正确关系；不要只改显示数字或返回true。"
            ),
        }
        for row in observations
        if row["status"] != "passed"
    ]


def feedback(rows, states, observations=None):
    """Compact diagnostic evidence; it cannot approve a plan or change selectors."""
    observations = (
        observations
        if observations is not None
        else [r for s in states for r in checks(rows, s)]
    )
    inventory = {}
    for state in states:
        for name, b in (state.get("model_bindings") or {}).items():
            inventory[name] = {
                "id": name,
                "model": b.get("model"),
                "node": b.get("node"),
                "shape": _shape(b.get("value")),
                **{k: b[k] for k in ("source_line", "component") if k in b},
            }
    nodes = {}
    for state in states:
        for model, snapshot in (state.get("models") or {}).items():
            for name, value in (snapshot.get("values") or {}).items():
                if len(nodes) >= 32 and (model, name) not in nodes:
                    continue
                nodes[(model, name)] = {
                    "model": model,
                    "node": name,
                    "shape": _shape(value),
                    "dependencies": (snapshot.get("dependencies", {}).get(name) or [])[
                        :8
                    ],
                    **(
                        {"sample_value": value}
                        if number(value)
                        or (
                            isinstance(value, list)
                            and len(value) <= 4
                            and all(number(v) for v in value)
                        )
                        else {}
                    ),
                }
    reports = []
    for row in rows or []:
        measured = [r for r in observations if r["id"] == row["id"]]
        bad = {}
        for sample in measured:
            for e in sample.get("operand_errors", []):
                key = (e.get("side"), e.get("target"), e["code"])
                if key not in bad:
                    item = {
                        **e,
                        "first_seconds": sample["seconds"],
                        "last_seconds": sample["seconds"],
                        "samples": 0,
                    }
                    if e["code"] == "object_missing":
                        near = difflib.get_close_matches(
                            e.get("target", ""), sorted(inventory), n=3, cutoff=0.35
                        )
                        item["matching_objects"] = [inventory[n] for n in near]
                    bad[key] = item
                bad[key]["last_seconds"] = sample["seconds"]
                bad[key]["samples"] += 1
        status = (
            "unobserved"
            if not measured or any(r["status"] == "unobserved" for r in measured)
            else "failed"
            if any(r["status"] == "failed" for r in measured)
            else "passed"
        )
        reports.append(
            {
                "id": row["id"],
                "relation": row["relation"],
                "left": row["left"],
                "right": row["right"],
                "when": row["when"],
                "status": status,
                "sample_count": len(measured),
                "problems": list(bad.values()),
                "failed_values": [
                    {
                        k: s[k]
                        for k in ("seconds", "left_value", "right_value")
                        if k in s
                    }
                    for s in measured
                    if s["status"] == "failed"
                ][:3],
            }
        )
    return {
        "scope": "diagnostic sampled bindings only; suggestions are not approval or automatic selector changes",
        "requirements": reports,
        "observed_objects": list(inventory.values())[:40],
        "available_nodes": list(nodes.values()),
        "consumer_api": CONSUMER_API,
    }
