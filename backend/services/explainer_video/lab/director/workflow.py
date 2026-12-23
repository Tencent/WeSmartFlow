"""One bounded stage coordinator for development and business video production.

Stage success, available media and quality approval are separate. Existing
authoring/review loops own content; this module only owns handoffs and routing.
"""

from pathlib import Path
import json
import time

from ... import VideoError
from ...common import _save, digest
from .stages import segments
from .plugins import record_decision
from .core.context import stage_dependencies

STAGE_CONTRACTS = {
    "contract": {
        "owner": "editorial",
        "output": "reviewed story and shared teaching model",
        "failure_owner": "editorial",
    },
    "board": {
        "owner": "planner",
        "output": "reviewed executable visual plan",
        "failure_owner": "planner or editorial",
    },
    "canvas": {
        "owner": "shot author",
        "output": "current rendered and independently reviewed shots",
        "failure_owner": "shot author or editorial",
    },
    "film": {
        "owner": "coordinator",
        "output": "integrated film and publish verdict",
        "failure_owner": "affected shot or editorial",
    },
}


def transition(status, until="cut"):
    stop = segments.stop_at(until)
    if status == "research_ready":
        return {
            "next": "stop" if stop == "research" else "contract",
            "stage": "research",
        }
    if status == "story_ready_for_visual_development":
        return {
            "next": "stop" if stop in ("research", "contract") else "board",
            "stage": "contract",
        }
    if status == "board_ready":
        return {
            "next": "stop" if stop in ("research", "contract", "board") else "canvas",
            "stage": "board",
        }
    if status == "style_ready_for_full_production":
        return {"next": "stop" if stop == "board" else "canvas", "stage": "board"}
    if status == "canvas_ready":
        return {"next": "stop" if stop != "cut" else "film", "stage": "canvas"}
    if status == "prototype_reviewed":
        return {"next": "reconcile", "stage": "canvas"}
    if status == "needs_planning_revision":
        return {"next": "replan", "stage": "board"}
    return {
        "next": "stop",
        "stage": "film" if status == "film_ready_for_human_review" else "canvas",
    }


def _read(path):
    try:
        return json.loads(Path(path).read_text())
    except FileNotFoundError:
        return {}


def archive_stale_inputs(folder, name, error):
    """Keep only the named stale stage; unrelated errors never trigger restart."""
    if name not in ("editorial", "visual") or f"{name} inputs changed" not in str(
        error
    ):
        return None
    source = Path(folder) / name
    if not source.is_dir():
        return None
    if name == "editorial" and any(
        r.get("status") == "pending"
        for r in _read(source / "editorial-session.json").get("contract_returns") or []
    ):
        # An unfinished upstream return owns a baseline and dependency audit;
        # never discard it to make a fresh editorial run appear successful.
        return None
    target = Path(folder) / f"{name}.stale-{time.time_ns()}"
    source.rename(target)
    record_decision(
        folder,
        "workflow",
        decision="archived_stale_stage",
        stage=name,
        archive=str(target),
        reason=str(error),
    )
    return target


async def run(
    folder,
    topic,
    *,
    until=None,
    research_from=None,
    planning_from=None,
    report=None,
    runners=None,
    limits=None,
    user_id=None,
    moderate=None,
    _lock_held=False,
):
    from .core.tenant import (
        bind_user,
        enforce_user_preflight,
        guard_input_text,
        guard_story_output,
    )
    from .robust import gateway
    from .stages import editorial, visual, parallel, prototype

    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    if not _lock_held:
        from .core.progress import bind_progress
        from .stages.parallel import RunLock

        (folder / "coordination").mkdir(exist_ok=True)
        with bind_user(user_id):
            await guard_input_text(
                topic, user_id=user_id, label="视频主题", explicit=moderate
            )
            with RunLock(folder / "coordination"):
                with bind_progress(report):
                    return await run(
                        folder,
                        topic,
                        until=until,
                        research_from=research_from,
                        planning_from=planning_from,
                        report=report,
                        runners=runners,
                        limits=limits,
                        user_id=user_id,
                        moderate=moderate,
                        _lock_held=True,
                    )
    ed = folder / "editorial"
    vis = folder / "visual"
    stop = segments.stop_at(until)
    workflow_path = folder / "workflow-session.json"
    state = _read(workflow_path)
    if not state:
        state = {
            "schema": 1,
            "topic": topic,
            "events": [],
            "contract_returns": [],
            "combined_film_review": not (ed / "editorial-session.json").is_file(),
        }
        _save(workflow_path, state)
    if state["topic"] != topic:
        raise VideoError("workflow topic changed; use a new run directory")
    limits = limits or {}
    custom = runners or {}
    actions = []
    status = None
    prototype_result = None
    from .stages.tools.convergence import DEFAULT_LIMITS

    total_caps = enforce_user_preflight(
        user_id, {**DEFAULT_LIMITS, **dict(limits.get("total") or {})}
    )
    started = time.monotonic()
    spent = {name: 0 for name in ("steps", "tool_calls", "tokens", "credits")}
    recovered = set()

    def usage(name):
        return (
            _read(
                (ed if name in ("contract", "revision") else vis)
                / (
                    "editorial-session.json"
                    if name in ("contract", "revision")
                    else "visual-session.json"
                )
            ).get("budget")
            or {}
        )

    def stage_limits(name):
        out = dict(limits.get(name) or {})
        base = usage(name)
        for cap, key in (
            ("max_steps", "steps"),
            ("max_tool_calls", "tool_calls"),
            ("max_tokens", "tokens"),
            ("max_credits", "credits"),
        ):
            if total_caps.get(cap):
                ceiling = base.get(key, 0) + max(0, total_caps[cap] - spent[key])
                out[cap] = min(out[cap], ceiling) if out.get(cap) else ceiling
        if total_caps.get("timeout"):
            remaining = max(0.1, total_caps["timeout"] - (time.monotonic() - started))
            out["timeout"] = min(out.get("timeout") or remaining, remaining)
        return out

    async def invoke(name, extra):
        if name in custom:
            return await custom[name](folder=folder, topic=topic, **extra)
        if name == "contract":
            return await gateway.run_editorial(
                ed,
                topic,
                research_from=research_from,
                until="research" if stop == "research" else "contract",
                **stage_limits("contract"),
            )
        if name == "revision":
            return await editorial.run(
                ed,
                topic,
                revision_from=vis,
                until="contract",
                **stage_limits("contract"),
            )
        if name in ("board", "reconcile", "replan"):
            return await visual.run(
                vis,
                ed,
                until="board"
                if name == "replan" or stop == "board" or extra.get("preserved_pilots")
                else "cut",
                review_attached_evidence=name == "reconcile"
                and extra.get("preserved_pilots", False),
                **stage_limits("board"),
            )
        if name == "canvas":
            if stop == "cut" and _read(vis / "visual-session.json").get(
                "combined_film_review"
            ):
                return {"status": "canvas_ready"}
            return await parallel.canvas(vis, ed, **stage_limits("canvas"))
        if name == "prototype":
            return await prototype.run(
                vis, ed, focus_open_findings=True, **stage_limits("canvas")
            )
        if name == "film":
            return await parallel.film(vis, ed, **stage_limits("film"))
        raise VideoError("unknown workflow stage " + name)

    def exhausted_budget():
        exhausted = [
            cap
            for cap, key in (
                ("max_steps", "steps"),
                ("max_tool_calls", "tool_calls"),
                ("max_tokens", "tokens"),
                ("max_credits", "credits"),
            )
            if total_caps.get(cap) and spent[key] >= total_caps[cap]
        ]
        if (
            total_caps.get("timeout")
            and time.monotonic() - started >= total_caps["timeout"]
        ):
            exhausted.append("timeout")
        return exhausted

    async def call(name, **extra):
        nonlocal status, research_from
        before = usage(name)
        exhausted = exhausted_budget()
        if exhausted:
            status = "needs_agent_work"
            return {
                "status": status,
                "reason": "workflow total budget reached: " + ",".join(exhausted),
            }
        if report:
            from .core.progress import emit_progress, has_reporter

            stage_name = {
                "contract": "agent_story",
                "revision": "agent_story",
                "board": "agent_style",
                "canvas": "agent_style",
                "prototype": "agent_style",
                "reconcile": "agent_style",
                "replan": "agent_style",
                "film": "agent_film",
            }[name]
            stage_frac = {
                "contract": 0.02,
                "revision": 0.65,
                "board": 0.02,
                "canvas": 0.52,
                "prototype": 0.52,
                "reconcile": 0.48,
                "replan": 0.48,
                "film": 0.02,
            }[name]
            stage_note = {
                "contract": "研究、教学模型与合同",
                "revision": "回交当前合同错误",
                "board": "分镜规划与审查",
                "canvas": "代表镜头试画与验收",
                "prototype": "隔离试画验证设计",
                "reconcile": "用实际试画证据复核规划",
                "replan": "回交实际类型冲突并独立重审规划",
                "film": "开始全片逐镜渲染与审查",
            }[name]
            if has_reporter():
                emit_progress(stage_name, stage_frac, stage_note)
            else:
                report(stage_name, stage_frac, stage_note)
        try:
            value = await invoke(name, extra)
            if name in ("contract", "revision"):
                story = (_read(ed / "editorial-session.json").get("story")) or (
                    value.get("story") if isinstance(value, dict) else None
                )
                if story:
                    await guard_story_output(story, user_id=user_id, explicit=moderate)
        except VideoError as error:
            owner = "editorial" if name in ("contract", "revision") else "visual"
            if owner in recovered or name == "revision":
                raise
            kept = archive_stale_inputs(folder, owner, error)
            if kept is None:
                raise
            recovered.add(owner)
            state.setdefault("recoveries", []).append(
                {
                    "at": time.time(),
                    "stage": owner,
                    "archive": str(kept),
                    "reason": str(error),
                }
            )
            _save(folder / "workflow-session.json", state)
            if owner == "editorial":
                research_from = kept
                before = usage(name)
                value = await invoke(name, extra)
            else:
                # Re-enter planning from the retained accepted contract. Do not
                # retry film/canvas against an empty visual stage or grant new allowance.
                value = {
                    "status": "story_ready_for_visual_development",
                    "recovery": {"stage": owner, "archive": str(kept)},
                }
        status = value if isinstance(value, str) else value["status"]
        value = {"status": status} if isinstance(value, str) else value
        after = value.get("budget") or usage(name)
        for key in spent:
            spent[key] += max(0, after.get(key, 0) - before.get(key, 0))
        dependencies = stage_dependencies(
            _read(ed / "editorial-session.json"),
            _read(vis / "visual-session.json"),
            _read(vis / "director-session.json"),
        )
        entry = {
            "at": time.time(),
            "stage": name,
            "status": status,
            "result": value,
            "context_dependencies": dependencies,
        }
        actions.append(entry)
        state["events"].append(entry)
        _save(folder / "workflow-session.json", state)
        record_decision(folder, "workflow", decision=status, stage=name, until=stop)
        return value

    def finish(value, stage=None):
        status = value["status"]
        # The same stop status can originate in planning, a shot or the film.
        # Preserve its owner so business adapters can offer the correct draft.
        last = actions[-1]["stage"] if actions else None
        completed = status in (
            "research_ready",
            "story_ready_for_visual_development",
            "board_ready",
            "style_ready_for_full_production",
            "canvas_ready",
            "prototype_reviewed",
            "film_ready_for_human_review",
        )
        stage = (
            stage
            or (
                transition(status, stop)["stage"]
                if completed
                else {
                    "revision": "contract",
                    "prototype": "canvas",
                    "reconcile": "board",
                    "replan": "board",
                }.get(last, last)
            )
            or transition(status, stop)["stage"]
        )
        # A rendered film is reviewable; quality comes from its publish record.
        package = _read(vis / "candidate/review-package.json")
        publish = package.get("publish") or {}
        verdict = (
            "passed"
            if publish.get("publishable") is True
            else "failed"
            if publish.get("publishable") is False
            else "unknown"
        )
        video = value.get("video") or (
            str(vis / "candidate/film.mp4")
            if (vis / "candidate/film.mp4").is_file()
            else None
        )
        film_generated = bool(video and Path(video).is_file())
        out = {
            **value,
            "status": status,
            "stage": stage,
            "topic": topic,
            "editorial": str(ed),
            "visual": str(vis),
            "actions": actions,
            "media": {"film_generated": film_generated, "video": video},
            "quality": {"verdict": verdict, "publish": publish},
            "film_generated": film_generated,
            "visual_started": any(r["stage"] != "contract" for r in actions),
        }
        out["execution"] = {
            "state": "interrupted"
            if status in ("provider_unavailable", "environment_interrupted")
            else "completed"
            if status
            in (
                "research_ready",
                "story_ready_for_visual_development",
                "board_ready",
                "style_ready_for_full_production",
                "canvas_ready",
                "prototype_reviewed",
                "film_ready_for_human_review",
            )
            else "stopped",
            "new_usage": spent,
            "limits": total_caps,
            "elapsed_seconds": round(time.monotonic() - started, 2),
        }
        if prototype_result:
            out["prototype"] = prototype_result
        if status == "story_ready_for_visual_development" and stop == "contract":
            out.update(status="contract_ready", stage="contract")
        state["last_result"] = out
        _save(folder / "workflow-session.json", state)
        _save(folder / "workflow-result.json", out)
        return out

    value = await call("contract")
    if status not in ("research_ready", "story_ready_for_visual_development"):
        return finish(value, "editorial")
    saved_editorial = _read(ed / "editorial-session.json")
    saved_visual = _read(vis / "visual-session.json")
    if (
        saved_visual
        and saved_visual.get("binding_parts", {}).get("editorial_key")
        != saved_editorial.get("story_key")
        and any(
            r.get("status") == "resolved"
            for r in saved_editorial.get("contract_returns") or []
        )
    ):
        old_key = saved_visual.get("binding", "unbound")[:12]
        target = folder / f"visual.contract-{old_key}"
        if target.exists():
            raise VideoError(
                "visual contract archive already exists; inspect the retained run"
            )
        vis.rename(target)
        saved_visual = {}
    visual_phase = saved_visual.get("phase")
    parallel_scope = (saved_visual.get("parallel") or {}).get("scope")
    resuming_canvas = visual_phase == "canvas" or (
        visual_phase == "film"
        and parallel_scope == "representative_canvas"
        and saved_visual.get("pilot_parallel")
    )
    story_key = saved_editorial.get("story_key")
    resume_reconcile = (
        stop in ("board", "canvas", "cut")
        and saved_visual.get("prototype_review_requested")
        and saved_visual.get("prototype_evidence")
        and story_key
        and saved_visual.get("binding_parts", {}).get("editorial_key") == story_key
    )
    return_ledger = set(saved_visual.get("drawing_plan_return_ledger") or [])
    resume_replan = (
        stop in ("board", "canvas", "cut")
        and story_key
        and saved_visual.get("binding_parts", {}).get("editorial_key") == story_key
        and (
            saved_visual.get("planning_review_requested")
            or saved_visual.get("storyboard_review_extensions")
        )
        and any(
            key in return_ledger and row.get("status") == "pending"
            for key, row in (saved_visual.get("drawing_plan_evidence") or {}).items()
        )
    )
    ready_plan = False
    if stop in ("canvas", "cut", "board") and (
        saved_visual.get("storyboard_review") or {}
    ).get("pass"):
        from .stages.visual import VisualSession

        checkpoint = VisualSession(vis, ed)
        ready_plan = bool(
            checkpoint.storyboard_ready()
            and checkpoint.state.get("selected")
            and checkpoint.state.get("pilot_parallel")
            and visual_phase != "film"
        )
        if (
            checkpoint.storyboard_ready()
            and saved_visual.get("prototype_evidence")
            and (ready_plan or resuming_canvas)
            and stop in ("canvas", "cut")
        ):
            prototype.adopt_evidence(vis, ed)
    if planning_from:
        status = "needs_planning_revision"
        value = {"status": status, "folder": str(planning_from)}
    elif resume_reconcile:
        status = "prototype_reviewed"
        value = {"status": status, "resumed_from": "prototype_evidence"}
    elif resume_replan:
        status = "needs_planning_revision"
        value = {"status": status, "resumed_from": "board"}
    elif ready_plan:
        value = checkpoint.finish_board() if stop == "board" else checkpoint.submit()
        status = value["status"]
    elif resuming_canvas and stop in ("canvas", "cut"):
        status = "style_ready_for_full_production"
        value = {"status": status, "resumed_from": "canvas"}
    elif visual_phase == "film" and stop == "cut":
        status = "canvas_ready"
        value = {"status": status, "resumed_from": "film"}
    seen = set()
    reconcile_count = 0
    replan_count = 0
    calculation_returned = False
    contract_repairs = 0
    for _ in range(12):
        move = transition(status, stop)
        action = move["next"]
        if action == "stop":
            return finish(value)
        fingerprint = (
            action,
            status,
            len(recovered),
            digest(_read(ed / "editorial-session.json").get("story")),
            digest((_read(vis / "visual-session.json").get("storyboard_review"))),
        )
        if fingerprint in seen:
            return finish(
                {
                    **value,
                    "status": "needs_agent_work",
                    "reason": "stage made no new evidence",
                }
            )
        seen.add(fingerprint)
        if action == "replan":
            if replan_count:
                return finish(value, "board")
            if value.get("resumed_from") != "board":
                forwarded = prototype.forward_plan_return(
                    vis, ed, value.get("folder") or vis
                )
                if not forwarded["attached"]:
                    return finish(
                        {
                            **value,
                            "reason": "No fresh current planning conflict evidence",
                        },
                        "board",
                    )
            replan_count += 1
            value = await call("replan")
        elif action == "reconcile":
            if reconcile_count:
                return finish(value)
            if value.get("resumed_from") != "prototype_evidence":
                if not value.get("folder"):
                    return finish(value)
                attached = prototype.attach_evidence(vis, ed, value["folder"])
                if not attached["attached"] or not attached.get("new_evidence"):
                    return finish(
                        {
                            **value,
                            "status": "prototype_needs_work",
                            "reconciliation": attached,
                        }
                    )
            existing = _read(vis / "visual-session.json")
            reconcile_count += 1
            value = await call(
                "reconcile", preserved_pilots=bool(existing.get("selected"))
            )
            if value["status"] in ("board_ready", "style_ready_for_full_production"):
                prototype.adopt_evidence(vis, ed)
        else:
            value = await call(action)
        checkpoint_state = (
            _read(vis / "visual-session.json") if action in ("board", "replan") else {}
        )
        if (
            action in ("board", "replan")
            and status in ("needs_agent_work", "needs_human_visual_judgement")
            and (checkpoint_state.get("storyboard_review") or {}).get("pass")
            and not checkpoint_state.get("contract_followups")
            and (
                action == "replan"
                or (
                    checkpoint_state.get("pilot_parallel")
                    and checkpoint_state.get("selected")
                )
            )
        ):
            from .stages.visual import VisualSession

            checkpoint = VisualSession(vis, ed)
            if checkpoint.storyboard_ready():
                value = checkpoint.finish_board()
                status = value["status"]
                if checkpoint.state.get("prototype_evidence") and stop in (
                    "canvas",
                    "cut",
                ):
                    prototype.adopt_evidence(vis, ed)
        if action in ("board", "reconcile", "replan") and status in (
            "needs_agent_work",
            "needs_human_visual_judgement",
        ):
            while status in ("needs_agent_work", "needs_human_visual_judgement"):
                saved = _read(vis / "visual-session.json")
                follow = [
                    r
                    for r in saved.get("contract_followups") or []
                    if r.get("severity", "blocker") == "blocker"
                ]
                receipt = digest(
                    {
                        "binding": saved.get("binding"),
                        "review": saved.get("storyboard_review"),
                    }
                )
                measured = any(
                    row.get("rule") == "calculation_preflight" for row in follow
                )
                if not follow:
                    break
                if measured:
                    measured_receipts = state.setdefault("calculation_returns", [])
                    if calculation_returned or receipt in measured_receipts:
                        return finish(value, "contract")
                    receipts = measured_receipts
                else:
                    receipts = state["contract_returns"]
                    if contract_repairs >= 2 or receipt in receipts:
                        return finish(value, "contract")
                if exhausted_budget():
                    return finish(await call("revision"), "contract")
                receipts.append(receipt)
                calculation_returned |= measured
                contract_repairs += not measured
                _save(folder / "workflow-session.json", state)
                value = await call("revision")
                if status != "story_ready_for_visual_development":
                    return finish(value, "contract")
                target = folder / f"visual.contract-{receipt[:12]}"
                if target.exists():
                    raise VideoError(
                        "contract archive already exists; preserve it and inspect the run"
                    )
                vis.rename(target)
                value = await call("board")
            if status not in ("needs_agent_work", "needs_human_visual_judgement"):
                continue
            if stop == "board" or _read(vis / "visual-session.json").get(
                "combined_film_review"
            ):
                return finish(value, "board")
            value = await call("prototype")
            prototype_result = value
        elif action == "canvas" and status.startswith("prototype_"):
            prototype_result = value
    return finish(
        {
            **value,
            "status": "needs_agent_work",
            "reason": "workflow transition cap reached",
        }
    )
