"""Version-bound, isolated trial shots before whole-board approval.

Design hypotheses can be tested on frames. Scientific contradictions cannot be
repaired by trial drawing, and no trial verdict authorizes film production.
"""

from copy import deepcopy
import json
from pathlib import Path
from shutil import copytree, ignore_patterns

from .... import VideoError
from ....common import _save, digest
from ..plugins import record_decision

DEFERRED_RULES = frozenset(("layout", "pacing", "coverage", "link", "consistency"))


def eligibility(session):
    review = session.state.get("storyboard_review") or {}
    known = {s["id"] for s in session.director.effective_story()["shots"]}
    eligible = {}
    blocked = {}
    current = review.get("key") == session.storyboard_key()
    findings = list(review.get("blockers") or []) + list(
        review.get("contract_followups") or []
    )
    contract = list(review.get("contract_followups") or [])
    for sid in sorted(known):
        local = [
            r
            for r in findings
            if r.get("shot_id") not in known or r.get("shot_id") == sid
        ]
        hard = [
            r for r in local if r in contract or r.get("rule") not in DEFERRED_RULES
        ]
        if not current or not session.storyboard_entry(sid):
            blocked[sid] = ["A current independent storyboard review is required."]
        elif hard:
            blocked[sid] = hard
        else:
            eligible[sid] = {
                "open_findings": local,
                "scope": "trial drawing only; no board or film approval",
            }
    return {
        "board_key": session.storyboard_key(),
        "eligible": eligible,
        "blocked": blocked,
    }


def allowed(session, sid):
    scope = session.state.get("prototype_scope")
    if not scope or sid not in scope.get("shot_ids", []):
        return False
    if scope.get("board_key") != session.storyboard_key():
        return False
    if scope.get("review_digest") != digest(session.state.get("storyboard_review")):
        return False
    return sid in eligibility(session)["eligible"]


def _copy_preview(preview, target, shot_id):
    """Keep writes from the trial reviewer in the trial's own render folder."""
    directory = Path(preview["directory"]).resolve()
    destination = target / "shots" / shot_id / preview["identity"][:16]
    copytree(
        directory,
        destination,
        dirs_exist_ok=True,
        ignore=ignore_patterns("visual-review.json"),
    )
    copied = deepcopy(preview)
    copied["directory"] = str(destination)
    copied["visual_review"] = "pending"
    for key in ("contact", "motion_strip"):
        if copied.get(key):
            copied[key] = str(
                destination / Path(copied[key]).resolve().relative_to(directory)
            )
    worker = copied.get("worker") or {}
    if worker.get("pictures"):
        worker["pictures"] = [
            str(destination / Path(picture).resolve().relative_to(directory))
            for picture in worker["pictures"]
        ]
        _save(destination / "worker-result.json", worker)
    _save(destination / "preview.json", copied)
    return copied


async def run(
    folder,
    editorial_folder,
    *,
    shot_ids=None,
    repair_from=None,
    allow_replanned_board=False,
    focus_open_findings=False,
    repair_direction=None,
    **kwargs,
):
    from .visual import VisualSession, registry
    from .parallel import RunLock, run_film

    parent = VisualSession(
        folder,
        editorial_folder,
        reviewer_model=getattr(kwargs.get("review_raw"), "model_name", None),
    )
    if parent.state.get("prototype_scope"):
        raise VideoError("nested prototype runs are not allowed")
    candidates = eligibility(parent)
    eligible = candidates["eligible"]
    if shot_ids is not None:
        wanted = list(shot_ids)
    elif focus_open_findings:
        wanted = [
            sid
            for sid, entry in eligible.items()
            if any(
                finding.get("shot_id") == sid
                and finding.get("severity", "blocker") == "blocker"
                for finding in entry["open_findings"]
            )
        ][:2]
    else:
        wanted = list(eligible)[:2]
    if not wanted:
        result = {
            "status": "prototype_blocked",
            "eligibility": candidates,
            "full_film_generated": False,
        }
        if focus_open_findings and shot_ids is None:
            result["reason"] = (
                "No eligible shot has a local storyboard blocker to verify in a prototype."
            )
        return result
    if len(wanted) != len(set(wanted)) or any(
        sid not in candidates["eligible"] for sid in wanted
    ):
        raise VideoError(
            "prototype requested a blocked or unknown shot; inspect eligibility first"
        )
    seeds = {}
    if focus_open_findings and shot_ids is None and repair_from is None:
        for sid in wanted:
            if not parent.shot_gate(sid)[0]:
                continue
            preview = parent.director.state["previews"][sid]
            if not preview.get("directory"):
                continue
            directory = Path(preview["directory"]).resolve()
            paths = [
                preview.get(key)
                for key in ("contact", "motion_strip")
                if preview.get(key)
            ]
            paths += (preview.get("worker") or {}).get("pictures") or []
            if preview.get("contact") and all(
                Path(path).resolve().is_relative_to(directory) and Path(path).is_file()
                for path in paths
            ):
                seeds[sid] = preview
    prior_state = None
    prior_director = None
    board_changed = False
    if repair_from is not None:
        repair_from = Path(repair_from).resolve()
        prior_state = json.loads((repair_from / "visual-session.json").read_text())
        prior_director = json.loads((repair_from / "director-session.json").read_text())
        if (prior_state.get("binding_parts") or {}).get(
            "editorial_key"
        ) != parent.state["binding_parts"]["editorial_key"]:
            raise VideoError("repair trial requires the same reviewed story")
        board_changed = prior_state.get("storyboard") != parent.state.get("storyboard")
        if board_changed and not allow_replanned_board:
            raise VideoError(
                "repair trial requires the unchanged storyboard or explicit reuse on the reviewed new plan"
            )
        if any(
            not (prior_director.get("components") or {}).get(sid, {}).get("source")
            for sid in wanted
        ):
            raise VideoError(
                "repair trial needs an existing authored source for every requested shot"
            )
    scope = {
        "board_key": candidates["board_key"],
        "review_digest": digest(parent.state["storyboard_review"]),
        "shot_ids": wanted,
        "parent": str(parent.folder),
        "open_findings": {
            sid: candidates["eligible"][sid]["open_findings"] for sid in wanted
        },
    }
    if seeds:
        scope["seeded_previews"] = {
            sid: preview["identity"] for sid, preview in seeds.items()
        }
    if repair_from is not None:
        reason = (
            "reuse original drawing on the independently reviewed new plan"
            if board_changed
            else "explicit finite repair after framework feedback changed"
        )
        if repair_direction:
            reason = repair_direction
        scope.update(
            repair_from=str(repair_from),
            repair_reason=reason,
            prior_sources={
                sid: prior_director["components"][sid]["identity"] for sid in wanted
            },
        )
        previous_scope = prior_state.get("prototype_scope") or {}
        if (
            previous_scope.get("seeded_previews")
            and not previous_scope.get("repair_from")
            and not board_changed
        ):
            for sid in wanted:
                review = (prior_state.get("shot_reviews") or {}).get(sid) or {}
                source_identity = scope["prior_sources"][sid]
                if (
                    review.get("identity") != source_identity
                    or review.get("pass") is not False
                    or not (review.get("aesthetic") or {}).get("handed_to_admin")
                ):
                    continue
                scope.setdefault("seeded_previews", {})[sid] = source_identity
                scope.setdefault("carry_feedback", {})[sid] = deepcopy(
                    review.get("blockers") or []
                )
                scope["open_findings"][sid] = [
                    *scope["open_findings"][sid],
                    *scope["carry_feedback"][sid],
                ]
    target = parent.folder / "prototypes" / digest(scope)[:16]
    target.mkdir(parents=True, exist_ok=True)
    with RunLock(target):
        if not (target / "visual-session.json").exists():
            state = deepcopy(prior_state if prior_state is not None else parent.state)
            if prior_state is not None:
                from .tools.convergence import begin_repair_cycle

                for sid in wanted:
                    begin_repair_cycle(state, sid, scope["repair_reason"])
                state.update(
                    binding=parent.state["binding"],
                    binding_parts=parent.state["binding_parts"],
                    implementation_files=parent.state["implementation_files"],
                    editorial_folder=str(Path(editorial_folder).resolve()),
                    storyboard=deepcopy(parent.state["storyboard"]),
                    storyboard_review=deepcopy(parent.state["storyboard_review"]),
                    contract_followups=deepcopy(
                        parent.state.get("contract_followups") or []
                    ),
                )
                state.pop("prototype_limits", None)
                previous_baseline = state.pop("repair_baseline", None)
                if previous_baseline:
                    state.setdefault("repair_baseline_history", []).append(
                        {
                            "scope": deepcopy(prior_state.get("prototype_scope")),
                            "measurements": previous_baseline,
                        }
                    )
            state.update(
                prototype_scope=scope,
                phase="prototype",
                status="producing_prototype",
                pilot_parallel=False,
                selected={
                    sid: "Test the current design on actual frames" for sid in wanted
                },
                accepted_style_key=None,
                style_reviews={},
                shot_reviews={},
                shot_review_history={},
                style_gate="prototype_only",
            )
            # A planning stop is retained as an open trial question. Drawing
            # handoffs and failure budgets are never erased to retry a shot.
            for sid in wanted:
                handoff = state.get("handoff", {}).get(sid) or {}
                if handoff.get("scope") == "storyboard":
                    state["handoff"].pop(sid)
            director = deepcopy(parent.director.state)
            director.update(components={}, previews={}, reviews={})
            if prior_director is not None:
                artifact_names = (
                    ("calculation_contracts",)
                    if board_changed
                    else ("components", "previews", "calculation_contracts")
                )
                for name in artifact_names:
                    director[name] = {
                        sid: deepcopy(v)
                        for sid, v in (prior_director.get(name) or {}).items()
                        if sid in wanted
                    }
                state["run_version_base"] = {
                    sid: len((state.get("versions") or {}).get(sid) or [])
                    for sid in wanted
                }
            elif seeds:
                from ..core import versions
                from ..reviews.shot_review import MAX_FRESH_REVIEWS
                from .tools.convergence import begin_repair_cycle

                director["calculation_contracts"] = {
                    sid: director["calculation_contracts"][sid]
                    for sid in seeds
                    if sid in (director.get("calculation_contracts") or {})
                }
                for sid, preview in seeds.items():
                    reason = (
                        "从当前画面按对应分镜意见做局部修订，再重新预演和独立审片。"
                    )
                    begin_repair_cycle(state, sid, reason)
                    component = deepcopy(parent.director.state["components"][sid])
                    copied = _copy_preview(preview, target, sid)
                    director["components"][sid] = component
                    director["previews"][sid] = copied
                    # Keep cumulative usage, with one fresh review available for this new trial.
                    reviews = (state.get("review_ledger") or {}).get(sid) or []
                    if reviews and reviews[-1]["version"] >= MAX_FRESH_REVIEWS:
                        extra = state.setdefault(
                            "review_budget_extensions", {}
                        ).setdefault(sid, {})
                        extra["extra"] = max(
                            extra.get("extra", 0),
                            reviews[-1]["version"] - MAX_FRESH_REVIEWS + 1,
                        )
                    (state.get("aesthetic_handoff_identities") or {}).pop(sid, None)
                    (state.get("pending_aesthetic_reviews") or {}).pop(
                        preview["identity"], None
                    )
                    state.setdefault("versions", {}).pop(sid, None)
                    state["run_version_base"][sid] = 0
                    versions.record_write(
                        state,
                        sid,
                        preview["identity"],
                        component["source"],
                        None,
                        "prototype_seed",
                    )
                    versions.note_preview(
                        state,
                        sid,
                        preview["identity"],
                        technical_pass=copied["technical_pass"],
                        kinds={
                            row["kind"] for row in copied.get("layout_issues") or []
                        },
                        directory=copied["directory"],
                    )
            _save(target / "visual-session.json", state)
            _save(target / "director-session.json", director)
            _save(
                target / "prototype-input.json",
                {"scope": scope, "eligibility": candidates},
            )
        child = VisualSession(
            target, editorial_folder, reviewer_model=parent.reviewer_model
        )
        if any(not allowed(child, sid) for sid in wanted):
            raise VideoError("prototype input or review changed")
        for sid in scope.get("carry_feedback", {}):
            from ..reviews.shot_review import MAX_FRESH_REVIEWS

            reviews = (child.state.get("review_ledger") or {}).get(sid) or []
            done = reviews[-1]["version"] if reviews else 0
            allowance = (child.state.get("review_budget_extensions") or {}).get(
                sid
            ) or {}
            granted = any(
                row.get("reviewer") == "prototype_repair"
                for row in allowance.get("grants") or []
            )
            if not granted and done >= MAX_FRESH_REVIEWS + allowance.get("extra", 0):
                child.extend_review_budget(
                    sid,
                    extra=1,
                    reviewer="prototype_repair",
                    reason="Review one changed preview against the retained findings",
                )
        record_decision(
            target,
            "stages.prototype",
            decision="trial_dispatch",
            shots=wanted,
            board_key=scope["board_key"],
            open_findings=scope["open_findings"],
            film_approved=False,
        )
        # Stored original caps survive resume; reopening grants no fresh budget.
        caps = child.state.get("prototype_limits")
        if caps is None:
            spent = child.state.get("budget") or {}
            caps = {
                "max_steps": spent.get("steps", 0) + 50,
                "max_tool_calls": spent.get("tool_calls", 0) + 65,
                "max_tokens": spent.get("tokens", 0) + 1_500_000,
                "timeout": 600,
            }
            child.state["prototype_limits"] = caps
            child.persist()
        for key, value in caps.items():
            kwargs.setdefault(key, value)
        if repair_from is not None:
            # Measure the untouched source under the current host once, before
            # the author sees it. This is a real failed attempt in the new cycle,
            # not an operator repair or an inherited old verdict.
            baseline = child.state.setdefault("repair_baseline", {})
            tools = registry(
                child,
                None,
                capture_fn=kwargs.get("capture_fn"),
                calibrate_fn=kwargs.get("calibrate_fn"),
            )
            for sid in wanted:
                if sid in baseline:
                    continue
                source = prior_director["components"][sid]["source"]
                try:
                    from ..render.canvas import identity

                    current = child.director.state["components"].get(sid) or {}
                    if current.get("identity") != identity(
                        child.director.shot(sid), source
                    ):
                        tools.get("write_canvas").fn(shot_id=sid, source=source)
                    measured = await tools.get("render_preview").fn(shot_id=sid)
                    baseline[sid] = {
                        "identity": measured["identity"],
                        "technical_pass": measured["technical_pass"],
                        "binding_feedback": measured.get("binding_feedback"),
                        "directory": child.current_preview(sid).get("directory"),
                    }
                except VideoError as error:
                    baseline[sid] = {"error": str(error)[:2000]}
                    if board_changed and sid not in child.director.state["components"]:
                        baseline[sid]["reference_source"] = source
                child.persist()
            _save(target / "repair-baseline.json", baseline)
        result = await run_film(
            target, editorial_folder, representatives_only=True, **kwargs
        )
        result.update(
            folder=str(target),
            eligibility=candidates,
            production_approved=False,
            full_film_generated=False,
        )
        _save(target / "prototype-result.json", result)
        return result


def rendered_calculation(preview):
    """Report values actually consumed by visible objects at reviewed frame times."""
    from ..checks.scene_geometry import number

    def small(value):
        return number(value) or (
            isinstance(value, list)
            and 1 <= len(value) <= 4
            and all(number(v) for v in value)
        )

    frames = []
    for frame in (preview.get("worker") or {}).get("states", [])[:6]:
        model = frame.get("calculation_model")
        snapshot = (frame.get("models") or {}).get(model) or {}
        if not snapshot:
            continue
        bindings = [
            {
                "object": object_id,
                **{
                    k: binding[k]
                    for k in ("node", "value", "component", "source_line")
                    if k in binding
                },
            }
            for object_id, binding in (frame.get("model_bindings") or {}).items()
            if binding.get("model") == model
            and binding.get("alpha", 0) >= 0.95
            and small(binding.get("value"))
        ][:8]
        if not bindings:
            continue
        dependencies = snapshot.get("dependencies") or {}
        values = snapshot.get("values") or {}
        remaining = [binding.get("node") for binding in bindings]
        visited, nodes = set(), {}
        for node in remaining:
            if node in visited or len(visited) >= 20:
                continue
            visited.add(node)
            deps = dependencies.get(node, [])[:8]
            remaining.extend(deps)
            if small(values.get(node)):
                nodes[node] = {"value": values[node], "depends_on": deps}
        frames.append(
            {
                "seconds": frame["seconds"],
                "model": model,
                "bindings": bindings,
                "nodes": nodes,
            }
        )
    return frames


def prototype_review_evidence(session):
    """Read attached immutable previews that still apply to the current local shot plan."""
    from ..reviews.policy import review_passed

    board = session.state.get("storyboard") or {}
    result = []
    for sid, proof in (session.state.get("prototype_evidence") or {}).items():
        if proof.get("story_key") != session.director.state.get("story_key"):
            continue
        contact = Path(proof["contact"])
        try:
            trial = json.loads(
                (Path(proof["trial_folder"]) / "visual-session.json").read_text()
            )
        except (OSError, ValueError):
            continue
        trial_board = trial.get("storyboard") or {}
        entry = next(
            (row for row in trial_board.get("shots", []) if row.get("shot_id") == sid),
            None,
        )
        review = (trial.get("shot_reviews") or {}).get(sid)
        if (
            not entry
            or not review_passed(review)
            or review.get("identity") != proof.get("identity")
            or digest(review) != proof.get("review_digest")
            or not contact.is_file()
        ):
            continue
        same_plan = entry == session.storyboard_entry(sid) and trial_board.get(
            "theme"
        ) == board.get("theme")
        row = {"shot_id": sid, **proof, "matches_current_shot_plan": same_plan}
        row.pop("rendered_calculation", None)
        try:
            preview = json.loads((contact.parent / "preview.json").read_text())
        except (OSError, ValueError):
            preview = {}
        if preview.get("identity") == proof.get("identity"):
            calculated = rendered_calculation(preview)
            if calculated:
                row["rendered_calculation"] = calculated
        result.append(row)
    return result


def attach_evidence(folder, editorial_folder, trial_folder):
    """Expose current successful trial frames to planning; no parent approval."""
    from .visual import VisualSession
    from ..reviews.policy import review_passed

    parent = VisualSession(folder, editorial_folder)
    child = VisualSession(trial_folder, editorial_folder)
    scope = child.state.get("prototype_scope") or {}
    if (
        scope.get("parent") != str(parent.folder)
        or scope.get("board_key") != parent.storyboard_key()
        or child.state.get("storyboard") != parent.state.get("storyboard")
    ):
        raise VideoError(
            "prototype plan or contract changed; current planning evidence required"
        )
    evidence = {}
    for sid in scope.get("shot_ids") or []:
        if not child.shot_gate(sid)[0]:
            continue
        preview = child.current_preview(sid)
        review = child.state["shot_reviews"][sid]
        if preview["identity"] == (scope.get("seeded_previews") or {}).get(sid):
            continue
        if not review_passed(review) or not Path(preview["contact"]).is_file():
            continue
        evidence[sid] = {
            "trial_folder": str(child.folder),
            "identity": preview["identity"],
            "contact": preview["contact"],
            "story_key": parent.director.state["story_key"],
            "board_key": parent.storyboard_key(),
            "review_digest": digest(review),
            "open_findings": scope.get("open_findings", {}).get(sid, []),
            "scope": "current real frames for planning; no board approval inherited",
        }
    if evidence:
        key = digest(evidence)
        ledger = parent.state.setdefault("prototype_evidence_ledger", [])
        fresh = key not in ledger
        if fresh:
            parent.state["prototype_evidence"] = evidence
            ledger.append(key)
            parent.state["prototype_review_requested"] = key
            parent.state["storyboard_review_extensions"] = (
                int(parent.state.get("storyboard_review_extensions") or 0) + 1
            )
            parent.persist()
            record_decision(
                parent.folder,
                "stages.prototype",
                decision="evidence_returned_to_planning",
                evidence_key=key,
                shots=list(evidence),
                approved=False,
            )
    return {
        "attached": list(evidence),
        "evidence": evidence,
        "new_evidence": bool(evidence) and fresh,
        "parent_approved": False,
    }


def forward_plan_return(folder, editorial_folder, trial_folder):
    """A failed rendered type conflict grants one upstream review, no approval."""
    from .visual import VisualSession

    parent = VisualSession(folder, editorial_folder)
    child = (
        parent
        if Path(trial_folder).resolve() == parent.folder
        else VisualSession(trial_folder, editorial_folder)
    )
    if child.director.state["story_key"] != parent.director.state[
        "story_key"
    ] or child.state.get("storyboard") != parent.state.get("storyboard"):
        raise VideoError("planning return needs the same current story and board")
    if child is not parent and (child.state.get("prototype_scope") or {}).get(
        "parent"
    ) != str(parent.folder):
        raise VideoError("planning return does not belong to this parent run")
    evidence = {}
    for sid, row in child.state.get("drawing_plan_returns", {}).items():
        component = child.director.state["components"].get(sid) or {}
        preview = child.director.state["previews"].get(sid) or {}
        if (
            row.get("status") != "pending"
            or row.get("board_key") != child.storyboard_key()
            or row.get("identity") != component.get("identity")
            or preview.get("identity") != row["identity"]
        ):
            continue
        evidence[row["key"]] = {**deepcopy(row), "trial_folder": str(child.folder)}
    ledger = parent.state.setdefault("drawing_plan_return_ledger", [])
    fresh = {key: value for key, value in evidence.items() if key not in ledger}
    if fresh:
        parent.state.setdefault("drawing_plan_evidence", {}).update(fresh)
        ledger.extend(fresh)
        parent.state["planning_review_requested"] = digest(fresh)
        parent.state["storyboard_review_extensions"] = (
            int(parent.state.get("storyboard_review_extensions") or 0) + 1
        )
        parent.state["status"] = "needs_planning_revision"
        parent.state["accepted_style_key"] = None
        parent.persist()
        record_decision(
            parent.folder,
            "stages.prototype",
            decision="measured_drawing_conflict_to_planning",
            receipts=list(fresh),
            approved=False,
        )
    return {
        "attached": list(fresh),
        "approved": False,
        "needs_independent_review": bool(fresh),
    }


def adopt_evidence(folder, editorial_folder):
    """Reuse reviewed exact-shot artifacts only after an independent board pass."""
    from .visual import VisualSession
    from ..render.canvas import identity
    from ..reviews.policy import review_passed
    from ..core.versions import record_write

    parent = VisualSession(folder, editorial_folder)
    if not parent.storyboard_ready():
        raise VideoError(
            "current board approval required before prototype evidence adoption"
        )
    adopted = []
    invalid = []
    for sid, proof in (parent.state.get("prototype_evidence") or {}).items():
        child = VisualSession(proof["trial_folder"], editorial_folder)
        component = child.director.state["components"].get(sid) or {}
        preview = child.director.state["previews"].get(sid) or {}
        review = child.state.get("shot_reviews", {}).get(sid) or {}
        if (
            parent.director.state["story_key"] != proof["story_key"]
            or component.get("identity") != proof["identity"]
            or preview.get("identity") != proof["identity"]
            or digest(review) != proof["review_digest"]
            or not review_passed(review)
            or not child.shot_gate(sid)[0]
        ):
            invalid.append(sid)
            continue
        shot = deepcopy(parent.director.shot(sid))
        calculation = child.director.state.get("calculation_contracts", {}).get(sid)
        if calculation:
            shot["calculation_source"] = calculation["source"]
        if identity(shot, component["source"]) != proof["identity"]:
            invalid.append(sid)
            continue
        if calculation:
            parent.director.state.setdefault("calculation_contracts", {})[sid] = (
                deepcopy(calculation)
            )
        parent.director.state["components"][sid] = deepcopy(component)
        parent.director.state["previews"][sid] = deepcopy(preview)
        parent.director.state["reviews"][sid] = deepcopy(review)
        parent.state["shot_reviews"][sid] = deepcopy(review)
        parent.state.setdefault("shot_review_history", {})[proof["identity"]] = (
            deepcopy(review)
        )
        record_write(
            parent.state,
            sid,
            proof["identity"],
            component["source"],
            None,
            "prototype_adoption",
        )
        if (parent.state.get("handoff", {}).get(sid) or {}).get(
            "scope"
        ) == "storyboard":
            parent.state["handoff"].pop(sid)
        adopted.append(sid)
    parent.state["accepted_style_key"] = None
    parent.director.persist()
    parent.persist()
    record_decision(
        parent.folder,
        "stages.prototype",
        decision="adopt_exact_reviewed_shots",
        shots=adopted,
        invalid=invalid,
        reason="independent board approval plus matching current render identities; film/style gates remain",
    )
    return {"adopted": adopted, "invalidated": invalid, "film_approved": False}
