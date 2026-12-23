"""Canonical measured findings and routing; proxies request judgement, never approve it."""

from __future__ import annotations

ALIASES = {"hollow": "subject_hollow", "empty_area": "stage_mostly_empty"}
COMPOSITION_PROXIES = frozenset(
    {
        "subject_hollow",
        "stage_mostly_empty",
        "stage_sparse",
        "subject_too_small",
        "orphan_symbol",
        "duplicate_labels",
        "contract_symbol_missing",
    }
)
REVIEW_REQUIRED = COMPOSITION_PROXIES | {"text_over_graphics"}
COMBINED_REVIEW_REQUIRED = REVIEW_REQUIRED | {
    "geometry_violation",
    "geometry_unobserved",
    "relation_regression",
    "relation_evidence_missing",
    "model_relation_violation",
    "model_binding_missing",
    "calculation_binding_missing",
    "graphics_in_heading_band",
    "graphics_in_caption_band",
    "text_masks_graphics",
}


def canonical(kind):
    return ALIASES.get(kind, kind)


def normalize(issues, *, combined=False):
    """Unify names and preserve all measurements when producers describe the same concern."""
    review_required = COMBINED_REVIEW_REQUIRED if combined else REVIEW_REQUIRED
    out = {}
    for issue in issues or []:
        kind = canonical(issue.get("kind", "layout"))
        names = tuple(
            str(name)
            for name in (
                issue.get("texts") or issue.get("elements") or [issue.get("text") or ""]
            )
        )
        # Density/empty-space producers often use different subject names;
        # combine their evidence, rather than issuing conflicting instructions.
        key = (
            (kind, ())
            if kind in COMPOSITION_PROXIES
            else (
                kind,
                names,
                issue.get("requirement_id"),
                issue.get("problem_code"),
                issue.get("source_line"),
                issue.get("object_id"),
                issue.get("seconds"),
                issue.get("first_seconds"),
                issue.get("last_seconds"),
            )
        )
        severity = "review_required" if kind in review_required else "blocker"
        if key not in out:
            out[key] = {
                **issue,
                "kind": kind,
                "severity": severity,
                "measurements": list(issue.get("measurements") or [dict(issue)]),
            }
        else:
            row = out[key]
            for measured in issue.get("measurements") or [dict(issue)]:
                if measured not in row["measurements"]:
                    row["measurements"].append(measured)
            if issue.get("evidence") and issue["evidence"] not in str(
                row.get("evidence", "")
            ):
                row["evidence"] = (
                    str(row.get("evidence", "")) + "\n" + issue["evidence"]
                )
    return list(out.values())


def reviewable(issues):
    return bool(issues) and all(
        canonical(row.get("kind")) in REVIEW_REQUIRED for row in issues
    )
