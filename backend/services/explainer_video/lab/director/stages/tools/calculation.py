"""Write once, calculate now, consume the exact model later in the drawing host."""

from copy import deepcopy
from ..... import VideoError
from ...render.calculation import evaluate
from ...plugins import record_decision
from ...core.context import (
    calculation_summary,
    read_calculation_evidence,
    save_calculation_evidence,
)
from .....common import digest


def build(c):
    def write_calculation(shot_id, source, times=None):
        if not c.session.drawing_allowed(shot_id):
            raise VideoError(
                "calculation needs a current drawable shot or eligible prototype"
            )
        from .convergence import runnable_shots

        if not runnable_shots([shot_id], c.session.state):
            raise VideoError(
                f"{shot_id} is stopped; changing its calculation does not reopen drawing"
            )
        if getattr(c, "film_frozen", lambda: False)():
            raise VideoError("film is frozen; its calculation cannot be changed")
        shot = c.session.selected_shot(shot_id)
        if shot.get("teaching_calculation_id") and source != shot.get(
            "calculation_source"
        ):
            raise VideoError(
                "calculation is owned by the teaching model; return to set_teaching_model and fresh science/story review to change it"
            )
        from ...checks.model_relations import checks, CONSUMER_API

        internal = [
            r
            for r in shot.get("model_relations") or []
            if not any("object" in r[side] for side in ("left", "right"))
        ]
        if times is None:
            times = sorted(
                {
                    0,
                    shot["duration"] / 2,
                    shot["duration"],
                    *[t for r in internal for t in (r["when"][0], sum(r["when"]) / 2)],
                }
            )
        rows = evaluate(source, shot["duration"], times)
        observations = []
        for row in rows:
            observations.extend(
                checks(
                    internal,
                    {
                        "seconds": row["seconds"],
                        "calculation_model": row["id"],
                        "models": {row["id"]: row},
                    },
                    require_visual=False,
                )
            )
        failed = [r for r in observations if r["status"] != "passed"]
        missing = {r["id"] for r in internal} - {r["id"] for r in observations}
        source_digest = digest(source)
        evidence_id = save_calculation_evidence(
            c.session.folder, shot_id, source_digest, rows, observations
        )
        if missing:
            raise VideoError(
                f"calculation times did not cover internal relation intervals: {sorted(missing)}. "
                f"evidence_id={evidence_id}"
            )
        if failed:
            record_decision(
                c.session.folder,
                "stages.tools.calculation",
                shot_id=shot_id,
                decision="numeric_check_failed",
                source_digest=source_digest,
                evidence_id=evidence_id,
                checks=failed,
            )
            findings = " / ".join(
                f"{row['id']} ({row['seconds']:g}s) {row['evidence']}"
                for row in failed[:6]
            )
            raise VideoError(
                f"共同计算内部关系未成立。{findings}。evidence_id={evidence_id}"
            )
        result = {
            "source_digest": source_digest,
            "evidence_id": evidence_id,
            "sample_count": len(rows),
            "samples": calculation_summary(rows),
            "internal_checks": [
                {"id": rid, "status": "passed"}
                for rid in sorted({r["id"] for r in observations})
            ],
            "consumer_api": CONSUMER_API,
            "scope": "Numeric preflight only. Use read_calculation_evidence for exact values at other samples.",
            "next": "Draw with const M=A.calculation(); consume M.ref(node) in the actual component.",
        }
        models = c.director.state.setdefault("calculation_contracts", {})
        if models.get(shot_id, {}).get("source") == source:
            return {**result, "unchanged": True}
        previous_model = deepcopy(models.get(shot_id))
        models[shot_id] = {"source": source, "source_digest": source_digest}
        previous = (
            (c.director.state.get("components") or {}).get(shot_id, {}).get("source")
        )
        try:
            if previous:
                c.write(shot_id, previous)
            c.director.persist()
        except VideoError:
            if previous_model is None:
                models.pop(shot_id, None)
            else:
                models[shot_id] = previous_model
            c.director.persist()
            raise
        record_decision(
            c.session.folder,
            "stages.tools.calculation",
            shot_id=shot_id,
            decision="preflight",
            source_digest=source_digest,
            evidence_id=evidence_id,
            sample_count=len(rows),
            scope="numeric model samples; scientific definition remains to review",
        )
        return result

    def read_evidence(
        shot_id, evidence_id, node, sample_offset=0, element_offset=0, element_path=None
    ):
        c.session.selected_shot(shot_id)
        return read_calculation_evidence(
            c.session.folder,
            shot_id,
            evidence_id,
            node,
            sample_offset,
            element_offset,
            element_path,
        )

    return {
        "write_calculation": write_calculation,
        "read_calculation_evidence": read_evidence,
    }
