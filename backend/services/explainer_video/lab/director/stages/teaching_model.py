"""One authored definition/condition/calculation source before story and drawing.

The existing brief owns the learning goals and reasoning chain. This module
adds only shared definitions and executable quantities, not a second lesson plan.
"""

from copy import deepcopy
from math import inf, nextafter
from .... import VideoError
from ....common import digest, _save
from ..plugins import record_decision
from ..render.calculation import evaluate
from ..checks.model_relations import (
    validate as validate_relations,
    checks,
    SCHEMA as RELATION_SCHEMA,
    NODE_ID as ID,
    REFERENCE_SCHEMA as ID_SCHEMA,
)

SCHEMA = {
    "type": "object",
    "properties": {
        "quantities": {
            "type": "array",
            "maxItems": 32,
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "meaning": {"type": "string"},
                    "unit": {"type": "string"},
                },
                "required": ["id", "meaning", "unit"],
            },
        },
        "conditions": {
            "type": "array",
            "maxItems": 24,
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "statement": {"type": "string"},
                    "fact_ids": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["id", "statement", "fact_ids"],
            },
        },
        "calculations": {
            "type": "array",
            "maxItems": 12,
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "source": {
                        "type": "string",
                        "description": "function buildModel(t,d,A) returning A.model; no drawing; same source is consumed later",
                    },
                    "duration": {
                        "type": "number",
                        "minimum": 0,
                        "maximum": 180,
                        "default": 1,
                        "description": "Optional numeric preflight window, NOT a future shot duration. Omit for a static calculation; zero evaluates only t=0.",
                    },
                    "checks": {"type": "array", "items": {"type": "object"}},
                },
                "required": ["id", "source", "checks"],
            },
        },
    },
    "required": ["quantities", "conditions", "calculations"],
}
REFS = {
    "type": "object",
    "properties": {
        "quantities": {"type": "array", "items": {"type": "string"}},
        "conditions": {"type": "array", "items": {"type": "string"}},
        "calculation": {"type": "string"},
    },
    "required": ["quantities", "conditions"],
}
PREFLIGHT_CHECKS = deepcopy(RELATION_SCHEMA)
PREFLIGHT_CHECKS["description"] = (
    "For a pictured numerical example, compare the claimed label with its computed node "
    "using left:{node:...} and right:{value:...}. New objects or stages of a calculation need their own "
    "inputs and derived nodes for the values being shown. Omit when to check all preflight samples."
)
PREFLIGHT_CHECKS["items"]["required"].remove("when")
PREFLIGHT_CHECKS["items"]["properties"]["when"].update(
    minItems=2,
    maxItems=2,
    description="Optional [t,t] for an exact buildModel(t,d,A) sample or [start,end) for a numeric range; omit to check all sampled times. Numeric time is not necessarily the modeled quantity. Visible drawing intervals are separate.",
)
for _side in ("left", "right"):
    _selector = PREFLIGHT_CHECKS["items"]["properties"][_side]
    _selector["properties"].pop("object", None)
    _selector.pop("oneOf", None)
    _selector.update(
        oneOf=[{"required": ["node"]}, {"required": ["value"]}],
        additionalProperties=False,
    )
SCHEMA["properties"]["calculations"]["items"]["properties"]["checks"] = PREFLIGHT_CHECKS
for _field in ("quantities", "conditions", "calculations"):
    SCHEMA["properties"][_field]["items"]["properties"]["id"] = ID_SCHEMA
SCHEMA["properties"]["calculations"]["items"]["properties"]["source"]["description"] = (
    'function buildModel(t,d,A){return A.model("shared",{inputs:{a:2,b:3},derived:{sum:{deps:["a","b"],compute:(a,b)=>a+b}}});} '
    "compute receives positional args matching deps in order (NEVER an object x=>x.a). "
    "Return the actual A.model, not a plain object/snapshot; inspect_editorial.calculation_guide gives the complete API. No drawing."
)


def evidence_summary(measurements):
    rows = []
    for record in measurements:
        samples = []
        for sample in record["samples"][:4]:
            values = {
                name: value
                if not isinstance(value, list)
                else {"items": len(value), "head": value[:3]}
                for name, value in sample["values"].items()
            }
            samples.append(
                {
                    "seconds": sample["seconds"],
                    "values": values,
                    "dependencies": sample["dependencies"],
                }
            )
        rows.append(
            {
                "id": record["id"],
                "samples": samples,
                "checks": record["checks"][:12],
                "scope": "compact sample summary; full numeric evidence saved",
            }
        )
    return rows


def science_evidence(state):
    """Associate executed samples with only the shots that cite this version of the model."""
    story = state.get("story") or {}
    model = story.get("teaching_model")
    if not model or digest(model) != state.get("teaching_model_key"):
        return []
    evidence = {row["id"]: row for row in state.get("teaching_model_evidence") or []}
    result = []
    for calculation in model.get("calculations", []):
        ident = calculation["id"]
        shots = [
            shot["id"]
            for shot in story.get("shots", [])
            if (shot.get("teaching_refs") or {}).get("calculation") == ident
        ]
        if shots and ident in evidence:
            result.append(
                {
                    "id": ident,
                    "shot_ids": shots,
                    "samples": evidence[ident]["samples"],
                    "declared_checks": calculation["checks"],
                }
            )
    return result


def _preflight_checks(calculation_id, requirements, duration):
    """Translate numeric samples into the shared comparator's half-open windows.

    These windows never enter a storyboard or mutate the authored model. For an
    exact point use the next representable float as the exclusive upper bound.
    """
    limit = PREFLIGHT_CHECKS["maxItems"]
    if not isinstance(requirements, list) or len(requirements) > limit:
        raise VideoError(
            f"calculation {calculation_id}: checks must be a list of at most {limit}"
        )
    upper = nextafter(duration, inf)
    normalized = []
    for row in requirements:
        if not isinstance(row, dict):
            raise VideoError(f"calculation {calculation_id}: check must be an object")
        if "when" not in row:
            start, end = 0, upper
        else:
            when = row["when"]
            if not (
                isinstance(when, list)
                and len(when) == 2
                and all(type(t) in (int, float) and 0 <= t <= duration for t in when)
                and when[0] <= when[1]
            ):
                raise VideoError(
                    f"calculation {calculation_id} check {row.get('id')}: when must be "
                    f"[t,t] or [start,end] within 0–{duration:g}; omit to check all samples"
                )
            start, end = when
            if start == end:
                end = nextafter(end, inf)
        normalized.append({**row, "when": [start, end]})
    validate_relations(normalized, upper)
    return normalized


def validate(model, facts=None):
    if not isinstance(model, dict):
        raise VideoError("teaching model must be an object")
    measurements = []
    for field, maximum in (
        ("quantities", 32),
        ("conditions", 24),
        ("calculations", 12),
    ):
        rows = model.get(field)
        if not isinstance(rows, list) or len(rows) > maximum:
            raise VideoError(f"teaching model {field} needs a bounded list")
        ids = []
        for row in rows:
            value = row.get("id") if isinstance(row, dict) else None
            if not isinstance(value, str) or not ID.fullmatch(value):
                raise VideoError(
                    f"{field} invalid id {value!r}; use letters, digits, underscores or hyphens, starting with a letter or underscore (max 64 characters); update matching teaching_refs together"
                )
            ids.append(row["id"])
            if field == "quantities":
                if any(
                    not isinstance(row.get(k), str) or not row[k].strip()
                    for k in ("meaning", "unit")
                ):
                    raise VideoError(
                        "quantity needs meaning and unit; use dimensionless when appropriate"
                    )
            elif field == "conditions":
                if (
                    not isinstance(row.get("statement"), str)
                    or not row["statement"].strip()
                ):
                    raise VideoError("condition statement missing")
                refs = row.get("fact_ids")
                if (
                    not isinstance(refs, list)
                    or not refs
                    or (facts is not None and any(f not in facts for f in refs))
                ):
                    raise VideoError("condition needs known recorded fact ids")
            else:
                duration = row.get("duration", 1)
                if type(duration) not in (float, int) or not 0 <= duration <= 180:
                    raise VideoError(
                        f"calculation {row['id']} duration {duration!r} must be 0–180 seconds; omit duration for a static preflight"
                    )
                authored_checks = row.get("checks")
                requirements = _preflight_checks(row["id"], authored_checks, duration)
                if any(
                    "object" in r[side]
                    for r in requirements
                    for side in ("left", "right")
                ):
                    raise VideoError(
                        f"calculation {row['id']}: pre-story checks compare internal "
                        "nodes and expected values, not visible objects"
                    )
                times = {0, duration / 2, duration}
                for requirement in authored_checks:
                    if "when" in requirement:
                        start, end = requirement["when"]
                        times.update((start, (start + end) / 2))
                samples = evaluate(row["source"], duration, sorted(times))
                observations = [
                    r
                    for s in samples
                    for r in checks(
                        requirements,
                        {
                            "seconds": s["seconds"],
                            "calculation_model": s["id"],
                            "models": {s["id"]: s},
                        },
                        require_visual=False,
                    )
                ]
                observed_ids = {result["id"] for result in observations}
                for requirement in requirements:
                    if requirement["id"] not in observed_ids:
                        raise VideoError(
                            f"calculation {row['id']} check {requirement['id']}: "
                            "the window did not produce a numeric sample"
                        )
                bad = [r for r in observations if r["status"] != "passed"]
                if bad:
                    detail = "; ".join(
                        f"check {r['id']} at t={r['seconds']:g}: {r['evidence']}"
                        for r in bad[:4]
                    )
                    raise VideoError(
                        f"calculation {row['id']}: relations failed: {detail}"
                    )
                measurements.append(
                    {"id": row["id"], "samples": samples, "checks": observations}
                )
        if len(ids) != len(set(ids)):
            raise VideoError(f"duplicate teaching model {field} id")
    return measurements


def set_model(session, model):
    candidate = deepcopy(model)
    measurements = validate(candidate, session.state["facts"])
    session.state["teaching_model"] = candidate
    session.state["teaching_model_key"] = digest(candidate)
    session.state["teaching_model_evidence"] = evidence_summary(measurements)
    _save(
        session.folder / "teaching-model-evidence.json",
        {"model_key": digest(candidate), "measurements": measurements},
    )
    if session.state.get("story"):
        story = deepcopy(session.state["story"])
        story["teaching_model"] = candidate
        session.state.update(
            story=story,
            story_key=session.story_key_for(story),
            reviews={},
            status="draft",
        )
        _save(session.folder / "editorial-draft.json", story)
        _save(session.folder / "editorial-story.json", story)
    session.persist()
    record_decision(
        session.folder,
        "stages.teaching_model",
        decision="computed",
        model_key=digest(candidate),
        numeric_checks=measurements,
        scope="numeric consistency; definitions and visible teaching still require review",
    )
    return {
        "model_key": digest(candidate),
        "numeric_checks": evidence_summary(measurements),
        "next": "write_story with teaching_refs. For each pictured numerical example, read the named "
        "outputs from this calculation. If a later step introduces other inputs, compute its "
        "new outputs and compare them to the intended labels before using them.",
    }


def validate_story_refs(story, required=False):
    model = story.get("teaching_model")
    if not model:
        if required:
            raise VideoError(
                "set_teaching_model before write_story; reuse brief goals rather than duplicate them"
            )
        return
    for shot in story["shots"]:
        refs = shot.get("teaching_refs")
        if not isinstance(refs, dict):
            raise VideoError(
                f"{shot['id']}: teaching_refs must name relevant quantities and conditions"
            )
        for field in ("quantities", "conditions"):
            known = {r["id"] for r in model[field]}
            if not isinstance(refs.get(field), list) or any(
                v not in known for v in refs[field]
            ):
                raise VideoError(f"{shot['id']}: unknown teaching_refs {field}")
        if refs.get("calculation") and refs["calculation"] not in {
            r["id"] for r in model["calculations"]
        }:
            raise VideoError(f"{shot['id']}: unknown teaching calculation")


def shot_view(story, shot):
    model = story.get("teaching_model")
    refs = shot.get("teaching_refs")
    if not model or not refs:
        return shot
    out = deepcopy(shot)
    out["teaching_contract"] = {
        field: [r for r in model[field] if r["id"] in refs.get(field, [])]
        for field in ("quantities", "conditions")
    }
    calc = next(
        (r for r in model["calculations"] if r["id"] == refs.get("calculation")), None
    )
    if calc:
        out["calculation_source"] = calc["source"]
        out["teaching_calculation_id"] = calc["id"]
    return out
