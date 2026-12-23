"""review_storyboard: one independent review of the whole storyboard."""

from __future__ import annotations

import json
import re
import time
from copy import deepcopy
from math import isclose, isfinite
from pathlib import Path

from ..... import VideoError
from .....common import parse_json
from ...plugins import record_decision
from ..editorial import aesthetic


def calculation_preflight(story, evidence=None):
    """Run cited calculations on shot time before the board can enter drawing."""
    from ...checks.model_relations import checks
    from ...render.calculation import evaluate

    calculations = {
        row["id"]: row
        for row in (story.get("teaching_model") or {}).get("calculations", [])
    }
    followups, blockers = [], []
    for shot in story["shots"]:
        calculation = calculations.get(shot.get("teaching_calculation_id"))
        if not calculation:
            continue
        duration = shot["duration"]
        authored = [
            {
                **row,
                "when": [row["when"][0], min(row["when"][1], duration)]
                if "when" in row
                else [0, duration],
            }
            for row in calculation["checks"]
            if "when" not in row or row["when"][0] < duration
        ]
        planned = [
            row
            for row in shot.get("model_relations") or []
            if not any("object" in row[side] for side in ("left", "right"))
        ]
        times = sorted(
            {
                0,
                duration / 2,
                duration,
                *(
                    t
                    for row in authored + planned
                    for t in (row["when"][0], sum(row["when"]) / 2)
                ),
            }
        )
        context = f"{shot['id']} 的共同计算 {calculation['id']} 按实际镜头 {duration:g}s 预演。"
        upstream = {
            "shot_id": shot["id"],
            "severity": "blocker",
            "rule": "calculation_preflight",
            "calculation_id": calculation["id"],
            "duration": duration,
        }
        try:
            samples = [
                sample
                for offset in range(0, len(times), 36)
                for sample in evaluate(
                    calculation["source"], duration, times[offset : offset + 36]
                )
            ]
        except VideoError as error:
            if not str(error).startswith("calculation rejected:"):
                raise
            followups.append({**upstream, "evidence": context + str(error)[:450]})
            continue
        if evidence is not None:
            from ..teaching_model import evidence_summary

            values = evidence_summary(
                [
                    {
                        "id": calculation["id"],
                        "samples": [
                            samples[0],
                            samples[len(samples) // 2],
                            samples[-1],
                        ],
                        "checks": [],
                    }
                ]
            )[0]
            evidence.append(
                {
                    "shot_id": shot["id"],
                    "calculation_id": calculation["id"],
                    "samples": values["samples"],
                    "checked_windows": [],
                }
            )
        for requirements, findings, receipt in (
            (authored, followups, upstream),
            (
                planned,
                blockers,
                {"shot_id": shot["id"], "severity": "blocker", "rule": "feasibility"},
            ),
        ):
            observations = {}
            for sample in samples:
                state = {
                    "seconds": sample["seconds"],
                    "calculation_model": sample["id"],
                    "models": {sample["id"]: sample},
                }
                for result in checks(requirements, state, require_visual=False):
                    observations.setdefault(result["id"], []).append(result)
            if evidence is not None:
                for requirement in requirements:
                    rows = observations.get(requirement["id"], [])
                    if not rows:
                        continue

                    def witness(row):
                        return {
                            key: row[key]
                            for key in ("seconds", "left_value", "right_value")
                            if key in row
                        }

                    evidence[-1]["checked_windows"].append(
                        {
                            "id": requirement["id"],
                            "when": requirement["when"],
                            "scope": "internal values",
                            "samples": len(rows),
                            "passed": all(row["status"] == "passed" for row in rows),
                            "first": witness(rows[0]),
                            "last": witness(rows[-1]),
                        }
                    )
            failures = [
                next((row for row in rows if row["status"] != "passed"), None)
                for rows in observations.values()
            ]
            for result in [failure for failure in failures if failure is not None][:3]:
                remedy = (
                    "在教学合同内检查 t、d 的秒数与无量纲输入的映射，并用 set_teaching_model 重算。"
                    if findings is followups
                    else "核对分镜选择器的节点、分量、预期值和有效时段。"
                )
                findings.append(
                    {
                        **receipt,
                        "requirement_id": result["id"],
                        "seconds": result["seconds"],
                        "evidence": context
                        + f"{result['seconds']:g}s 时 {result['evidence']}。"
                        + remedy,
                    }
                )
    return followups, blockers


def measured_contract_findings(review, calculations, story):
    """Attach measured values to a review finding about an already approved action."""
    samples = {entry["shot_id"]: entry["samples"] for entry in calculations}
    approved_shots = {shot["id"]: shot for shot in story["shots"]}
    findings = []
    for shot in review.get("shots") or []:
        if not isinstance(shot, dict):
            continue
        shot_id = shot.get("shot_id")
        approved = approved_shots.get(shot_id)
        conflicts = shot.get("calculation_conflicts")
        if not approved or not isinstance(conflicts, list):
            continue
        sources = [
            row.get(field, "")
            for group, fields in (
                ("beats", ("see", "invariant")),
                ("action_timeline", ("action",)),
                ("captions", ("zh", "en")),
            )
            for row in approved.get(group) or []
            for field in fields
        ]
        for item in conflicts:
            if not isinstance(item, dict):
                continue
            at, node, expected = (
                item.get(key) for key in ("seconds", "node", "expected")
            )
            quote = item.get("quote")
            if (
                type(at) not in (float, int)
                or not isinstance(node, str)
                or type(expected) not in (float, int)
                or not isfinite(expected)
                or not isinstance(quote, str)
                or not quote.strip()
                or not any(
                    isinstance(source, str) and quote in source for source in sources
                )
            ):
                continue
            quoted_values = re.findall(
                r"(?<![A-Za-z0-9_.])[+\-−]?\d+(?:\.\d+)?(?!\d|\.\d)", quote
            )
            if not any(
                float(value.replace("−", "-")) == expected for value in quoted_values
            ):
                continue
            for sample in samples.get(shot_id, []):
                actual = sample["values"].get(node)
                if sample["seconds"] != at or type(actual) not in (float, int):
                    continue
                if not isclose(actual, expected, rel_tol=1e-8, abs_tol=1e-8):
                    findings.append(
                        {
                            "shot_id": shot_id,
                            "severity": "blocker",
                            "rule": "calculation_preflight",
                            "why_here": "contract",
                            "node": node,
                            "seconds": at,
                            "actual": actual,
                            "expected": expected,
                            "evidence": f"{at:g}s：{node} 实测为 {actual:g}，审定动作要求 {expected:g}。"
                            + quote.strip()[:250],
                        }
                    )
                break
    return findings


def collapsed_segment_conflicts(shot, preview):
    """Find a visible endpoint witness when a required line has collapsed to a point."""
    from math import dist

    from ...checks.model_relations import checks
    from ...checks.scene_geometry import anchor_position, point

    worker = preview.get("worker") or {}
    unobserved = {
        row["id"]
        for row in worker.get("relation_observations") or []
        if row.get("status") == "unobserved"
    }
    equalities = [
        row
        for row in shot.get("model_relations") or []
        if row.get("relation") == "equal"
        and all("object" in row[side] for side in ("left", "right"))
        and row["left"]["object"] != row["right"]["object"]
    ]
    conflicts = []
    for requirement in shot.get("geometry") or []:
        if (
            requirement.get("relation") != "point_on_segment"
            or requirement["id"] not in unobserved
        ):
            continue
        start, end = requirement["when"]
        for frame in worker.get("states") or []:
            seconds = frame["seconds"]
            if not start <= seconds < end:
                continue
            geometry = frame.get("geometry") or {}
            segment = geometry.get(requirement["segment"]) or {}
            ends = segment.get("points")
            if (
                segment.get("type") != "segment"
                or segment.get("alpha", 0) < 0.95
                or segment.get("clipped")
                or segment.get("anchor_visible") is not True
                or not isinstance(ends, list)
                or len(ends) != 2
                or not all(point(p) for p in ends)
                or dist(*ends) > 1e-6
            ):
                continue
            point_id = requirement["point"]
            base = {"requirement_id": requirement["id"], "seconds": seconds}
            marker, _ = anchor_position(
                geometry.get(point_id) or {}, "point", point_id, base
            )
            if marker is None or dist(marker, ends[0]) > 1e-6:
                continue
            bindings = frame.get("model_bindings") or {}
            for equality in equalities:
                endpoint_ids = [equality[side]["object"] for side in ("left", "right")]
                values = [
                    (bindings.get(object_id) or {}).get("value")
                    for object_id in endpoint_ids
                ]
                coordinates = [
                    anchor_position(
                        geometry.get(object_id) or {}, "point", object_id, base
                    )[0]
                    for object_id in endpoint_ids
                ]
                if (
                    not all(point(value) for value in values)
                    or dist(*values) > 1e-8
                    or not all(
                        p is not None and dist(p, ends[0]) <= 1e-6 for p in coordinates
                    )
                    or not any(
                        row["status"] == "passed" for row in checks([equality], frame)
                    )
                ):
                    continue
                conflicts.append(
                    {
                        "id": requirement["id"],
                        "relation": requirement["relation"],
                        "when": requirement["when"],
                        "status": "unobserved",
                        "problems": [
                            {
                                "code": "collapsed_segment",
                                "repair_owner": "planning",
                                "seconds": seconds,
                                "segment": requirement["segment"],
                                "marker": point_id,
                                "endpoint_objects": endpoint_ids,
                                "coordinate_px": marker,
                                "endpoint_model_values": values,
                                "verified_relation": equality["id"],
                                "evidence": (
                                    f"{seconds:g}s 时线段 {requirement['segment']} 的端点均在 {marker}。"
                                    f"可见点 {endpoint_ids[0]} 与 {endpoint_ids[1]} 也落在此处，{equality['id']} 实测成立。"
                                ),
                                "repair": "分镜复核退化状态，保留端点相等与已满足的关系，用实际可见点核验重合。",
                            }
                        ],
                    }
                )
                break
            if conflicts and conflicts[-1]["id"] == requirement["id"]:
                break
    return conflicts


def request_replan(session, shot_id, requirement_ids, reason):
    """Author-requested upstream review grounded in current measured types."""
    from .....common import digest

    component = session.director.state["components"].get(shot_id) or {}
    preview = session.director.state["previews"].get(shot_id) or {}
    if (
        not component.get("identity")
        or preview.get("identity") != component["identity"]
    ):
        raise VideoError(
            "return_to_planning needs a current actual preview; render the current source first"
        )
    if (
        not isinstance(requirement_ids, list)
        or not 1 <= len(requirement_ids) <= 8
        or len(set(requirement_ids)) != len(requirement_ids)
        or not isinstance(reason, str)
        or not 8 <= len(reason) <= 1600
    ):
        raise VideoError(
            "return_to_planning needs 1–8 distinct measured requirement_ids and a concrete reason (8–1600 characters)"
        )
    current = {
        row["id"]: row
        for row in (preview.get("binding_feedback") or {}).get("requirements") or []
    }
    current.update(
        {
            row["id"]: row
            for row in collapsed_segment_conflicts(
                session.director.shot(shot_id), preview
            )
        }
    )
    requirements = []
    for rid in requirement_ids:
        row = current.get(rid) or {}
        if not any(
            p.get("repair_owner") == "planning" for p in row.get("problems") or []
        ):
            raise VideoError(
                f"{rid}: no current measured planning conflict; fix drawing/layout findings in this stage"
            )
        requirements.append(deepcopy(row))
    calculation = deepcopy(
        (session.director.state.get("calculation_contracts") or {}).get(shot_id)
    )
    numeric = []
    numeric_error = None
    if calculation:
        from ...render.calculation import evaluate

        duration = session.director.shot(shot_id)["duration"]
        try:
            for sample in evaluate(calculation["source"], duration):
                values = {
                    node: (
                        value
                        if not isinstance(value, list)
                        else {"shape": f"array[{len(value)}]", "head": value[:2]}
                    )
                    for node, value in list(sample["values"].items())[:32]
                }
                numeric.append(
                    {
                        "seconds": sample["seconds"],
                        "model": sample["id"],
                        "values": values,
                        "dependencies": {
                            name: deps
                            for name, deps in sample["dependencies"].items()
                            if name in values
                        },
                    }
                )
        except VideoError as error:
            numeric_error = str(error)[:1000]
    receipt = {
        "shot_id": shot_id,
        "identity": component["identity"],
        "board_key": session.storyboard_key(),
        "requirements": requirements,
        "reason": reason,
        "contact": preview.get("contact"),
        "available_nodes": deepcopy(
            (preview.get("binding_feedback") or {}).get("available_nodes") or []
        ),
        "calculation": calculation,
        "calculation_evidence": numeric,
        "calculation_error": numeric_error,
        "calculation_scope": "actual bounded numeric evaluation, not proof of graphical encoding, general scientific validity or visible conditions",
        "status": "pending",
        "approved": False,
        "at": time.time(),
    }
    receipt["key"] = digest({k: v for k, v in receipt.items() if k != "at"})
    session.state.setdefault("drawing_plan_returns", {})[shot_id] = receipt
    session.state.setdefault("handoff", {})[shot_id] = {
        "scope": "drawing_plan",
        "identity": component["identity"],
        "stop_reason": "planning_conflict",
        "blockers": [{"rule": "planning", "evidence": reason}],
        "suggestion": [
            "Return the measured selector/type conflict to planning and independently review any changed contract."
        ],
    }
    session.persist()
    record_decision(
        session.folder,
        "stages.tools.board",
        decision="return_measured_plan_conflict",
        shot_id=shot_id,
        receipt=receipt["key"],
        requirements=requirement_ids,
        approved=False,
    )
    return {
        "status": "needs_planning_revision",
        "receipt": receipt,
        "approved": False,
        "next": "Stop this shot. The shared coordinator returns current measurements to planning; old review does not approve a changed plan.",
    }


def storyboard_frame_evidence(session, director):
    """Use a reviewed repair in place of older frames from the same shot."""
    from ..prototype import prototype_review_evidence, rendered_calculation

    evidence = prototype_review_evidence(session)
    replacement_shots = set()
    for row in evidence:
        if row["matches_current_shot_plan"]:
            row["origin"] = "reviewed_trial_replacement"
            replacement_shots.add(row["shot_id"])

    pending_returns = [
        row
        for row in (session.state.get("drawing_plan_evidence") or {}).values()
        if row.get("status") == "pending" and row.get("contact")
    ]
    if not pending_returns:
        return evidence
    for sid, review in (session.state.get("shot_reviews") or {}).items():
        if sid in replacement_shots:
            continue
        preview = director.state["previews"].get(sid) or {}
        if not preview.get("contact") or not session.shot_gate(sid)[0]:
            continue
        planned_model = (session.storyboard_entry(sid) or {}).get("calculation_source")
        if planned_model != director.shot(sid).get("calculation_source"):
            continue
        samples = rendered_calculation(preview)
        if samples:
            evidence.append(
                {
                    "shot_id": sid,
                    "identity": review["identity"],
                    "origin": "current_reviewed_drawing",
                    "matches_current_shot_plan": True,
                    "contact": preview["contact"],
                    "rendered_calculation": samples,
                }
            )
    evidence.extend(
        row for row in pending_returns if row.get("shot_id") not in replacement_shots
    )
    return evidence


def build(c):
    session, director, llm = c.session, c.director, c.llm

    def patch_board(shots, expected_key):
        board = session.state.get("storyboard")
        if not board:
            raise VideoError("write_storyboard first")
        key = session.storyboard_key()
        if expected_key not in (key, key[:16]):
            raise VideoError(
                f"storyboard changed; inspect_visual and use current storyboard_key {key[:16]}"
            )
        if (
            not isinstance(shots, list)
            or not shots
            or not all(isinstance(row, dict) for row in shots)
        ):
            raise VideoError(
                "patch_storyboard needs complete replacement entries for the changed shots"
            )
        known = {row["shot_id"] for row in board["shots"]}
        ids = [row.get("shot_id") for row in shots]
        if any(not isinstance(sid, str) or sid not in known for sid in ids) or len(
            set(ids)
        ) != len(ids):
            raise VideoError("patch_storyboard shot_ids must be known and unique")
        replacements = {row["shot_id"]: deepcopy(row) for row in shots}
        candidate = [
            replacements.get(row["shot_id"], deepcopy(row)) for row in board["shots"]
        ]
        changed = [
            row["shot_id"] for row, old in zip(candidate, board["shots"]) if row != old
        ]
        if not changed:
            raise VideoError(
                "patch_storyboard made no changes; fix the current findings before requesting another review"
            )
        # The same validation, freeze and identity checks as a whole-board write.
        result = session.set_storyboard(
            candidate, theme=board["theme"], theme_reason=board["theme_reason"]
        )
        record_decision(
            session.folder,
            "stages.tools.board",
            decision="patch",
            shot_id=",".join(changed),
            previous_key=key,
            current_key=session.storyboard_key(),
        )
        return {**result, "changed_shots": changed}

    async def review_board():
        from .. import storyboard

        if not session.state.get("storyboard"):
            raise VideoError("write_storyboard first")
        key = session.storyboard_key()
        reviews = session.state.setdefault("storyboard_reviews", [])
        story = director.effective_story()
        current = session.state.get("storyboard_review") or {}
        calculated = []
        if (
            current.get("key") == key
            and current.get("calculation_preflight")
            and not session.state.get("review_again_after_migration")
        ):
            followups, blockers = current["contract_followups"], current["blockers"]
        else:
            followups, blockers = calculation_preflight(story, evidence=calculated)
        if followups or blockers:
            row = {
                "key": key,
                "pass": False,
                "blockers": blockers,
                "minor": [],
                "contract_followups": followups,
                "previous_findings": [],
                "calculation_preflight": True,
                "at": time.time(),
            }
            session.state.update(storyboard_review=row, contract_followups=followups)
            stopped = session.finish_board() if followups else None
            session.persist()
            record_decision(
                session.folder,
                "stages.storyboard",
                decision="calculation_preflight_failed",
                contract_blockers=followups,
                blockers=blockers,
                stopped=bool(stopped),
            )
            return {
                **row,
                "stopped": bool(stopped),
                "status": session.state["status"],
                "next": stopped["next"]
                if stopped
                else "修正受影响的分镜节点或时段，再独立复审。",
            }
        if session.state.get("combined_film_review"):
            row = {
                "key": key,
                "pass": True,
                "blockers": [],
                "minor": [],
                "contract_followups": [],
                "previous_findings": [],
                "programmatic": True,
                "at": time.time(),
            }
            session.state.update(storyboard_review=row, contract_followups=[])
            reviews.append(row)
            session.persist()
            return {**row, "next": "select_style_shots, then submit_visual"}

        # 视觉规则改过之后（migrate_implementation 记的标记）：同一块板子允许按新规则重审一次，
        # 且这一次不占预算——旧审查是用旧尺子量的。
        retake = bool(
            session.state.pop("review_again_after_migration", False)
            or session.state.pop("prototype_review_requested", False)
            or session.state.pop("planning_review_requested", False)
        )
        if reviews and reviews[-1]["key"] == key and not retake:
            raise VideoError(
                "this exact storyboard was already reviewed and "
                + (
                    "PASSED: select_style_shots and start drawing."
                    if reviews[-1]["pass"]
                    else "did NOT pass: fix the affected shots with patch_storyboard, then review_storyboard."
                )
            )
        failed = 0
        for row in reversed(reviews):
            if row["pass"]:
                break
            failed += 1
        base = storyboard.MAX_FAILED_REVIEWS
        extra = int(session.state.get("storyboard_review_extensions") or 0)
        # 额度是"一次性令牌"，不是"把上限抬高"：失败轮数可能早就超过上限很多（soap2 是 11 轮），
        # 抬高上限永远追不上。有令牌就放这一轮，用掉即减。
        if failed >= base and not extra and not retake:
            # Exhaustion retains the failed plan; it grants no drawing approval.
            raise VideoError(
                f"storyboard review budget is used up ({failed} rounds without a pass; {extra} extra round(s) granted). "
                "Stop revising: call finish_board to save this failed plan and end this segment. "
                "Its open findings require a planning decision before drawing."
            )
        previous = reviews[-1] if reviews else session.state.get("storyboard_review")
        messages = storyboard.prompt(
            story,
            session.state["storyboard"],
            session.facts,
            aesthetic(),
            previous=previous,
        )
        evidence = storyboard_frame_evidence(session, director)
        replacement_shots = {
            row["shot_id"]
            for row in evidence
            if row.get("origin") == "reviewed_trial_replacement"
        }
        notes = storyboard.planning_notes(session.state["storyboard"])
        if calculated:
            messages[-1]["content"] += (
                "\n据真实镜头秒数重算的教学模型样本："
                + json.dumps(calculated, ensure_ascii=False)
                + "\nchecked_windows 是内部数值关系的实际采样回执。已从依赖和采样解决的内部关系无需重复填写。"
                "事实条件、实际图元绑定和观众需要的可见步骤仍须核对；提出阻塞时，指出剩下的具体对象或时段。"
                + "\n对照已审动作中明确要求改变的量。若共同模型固定了它，或按时计算出的状态与已审动作矛盾，"
                "引用数值和已审动作并标 owner=contract。分镜新增的选择器和显示安排仍由分镜修。"
                "同时在该镜的 calculation_conflicts 数组列出 {seconds: 样本中的精确秒数, node: 样本节点名, "
                "expected: 审定动作明确要求的数值, quote: beats、action_timeline 或字幕中含这个数值的逐字原文}。"
                "只使用给出的样本和已审动作明确给出的数值，不能用自己设定的值。"
            )
        if notes:
            messages[-1]["content"] += (
                "\n程序规划提示（不是画面质量判决，需你核对实际关系）："
                + json.dumps(notes, ensure_ascii=False)
            )
        drawing_returns = {
            key: row
            for key, row in (session.state.get("drawing_plan_evidence") or {}).items()
            if row.get("shot_id") not in replacement_shots
        }
        if drawing_returns:
            messages[-1]["content"] += (
                "\n实际绘图回交的基线冲突与模型节点："
                + json.dumps(drawing_returns, ensure_ascii=False)
                + (
                    "\n这些requirements/帧来自修改前的基线版本；以本次完整storyboard作为当前提案，逐项核对原冲突是否被当前提案解决。"
                    "不能把基线旧选择器原文误当当前计划，也不能因计划文字改变就断言实际新图已通过。"
                    "用available_nodes和calculation核对内部节点类型、计算含义；仍缺的教学量可提出绘图所需派生节点，不凭空假设现有节点已存在。"
                )
            )
        report = storyboard.timeline_report(story, session.state["storyboard"])
        if report:
            # The program did the arithmetic the reviewer would otherwise do by eye. A sentence may legitimately
            # name something before it appears, so this is evidence for the judgement, not a verdict.
            messages[-1] = {
                "role": "user",
                "content": messages[-1]["content"]
                + "\n\n程序核算的字幕/关键帧与出场时间（只做核对，不代替你的判断；一条字幕提前说到某个元素有时是对的，"
                + "只有会让观众先听到画面里还没有的东西时才算 blocker）："
                + json.dumps(report, ensure_ascii=False),
            }

        async def ask(msgs):
            if evidence:
                from .....common import image_message

                contacts = [
                    Path(r["contact"]) for r in evidence if Path(r["contact"]).is_file()
                ]
                if contacts:
                    msgs = list(msgs) + image_message(
                        "这些帧属于各条证据列出的渲染版本。核对读数时，以同一条证据中的 rendered_calculation 为准。"
                        "其中记录实际绘图对象使用的节点、值与依赖。用当前分镜判断当前设计能否成立。"
                        "对 reviewed_trial_replacement，用这份与当前镜头分镜一致、已独立审查的修订试画复核旧意见，逐条判断当前图片是否已经解决。"
                        "对 current_reviewed_drawing，当前画面与共同模型已在对应镜头得到独立复核。若提出绑定或节点缺失，引用当前计划与当前测量中的具体缺口。"
                        "若 matches_current_shot_plan 为 false，仅用该帧说明旧版曾实现什么，并按当前计划检查后续要重新验证的内容。"
                        "保留仍缺少的教学关系。\n"
                        + json.dumps(evidence, ensure_ascii=False),
                        contacts,
                    )
            response = await llm.async_think(
                msgs,
                config={
                    "max_tokens": 16000,
                    "temperature": 0.1,
                    "reasoning_effort": "none",
                },
            )
            if response.is_error or response.finish_reason != "stop":
                raise VideoError(
                    "storyboard reviewer unavailable; call review_storyboard again"
                )
            return parse_json(response.content)

        try:
            response = await ask(messages)
            verdict = storyboard.verdict(
                response, story, previous=previous, board=session.state["storyboard"]
            )
        except VideoError as error:
            response = await ask(
                messages[:-1]
                + [
                    {
                        "role": "user",
                        "content": messages[-1]["content"]
                        + "\n上一次回答不完整："
                        + str(error)
                        + "。请重新给出完整 JSON。",
                    }
                ]
            )
            verdict = storyboard.verdict(
                response, story, previous=previous, board=session.state["storyboard"]
            )
        followups = (
            verdict.get("contract_followups") or []
        ) + measured_contract_findings(response, calculated, story)
        row = {
            "key": key,
            "pass": verdict["pass"],
            "blockers": verdict["blockers"],
            "minor": verdict["minor"],
            "contract_followups": followups,
            "previous_findings": verdict["previous_findings"],
            "reviewer_model": getattr(llm, "model_name", None),
            "at": time.time(),
        }
        if not verdict["pass"] and failed + 1 >= base:
            # Preserve the failed verdict and end this planning segment.
            if extra:
                # 这一轮用的就是管理员给的重审额度，用掉即减。
                session.state["storyboard_review_extensions"] = extra - 1
            row["budget_exhausted"] = True
            session.state["storyboard_attention"] = verdict["blockers"]
        # Contract errors go upstream; drawing cannot silently repair the claim.
        # Only the current independently reviewed findings own this handoff.
        if followups:
            session.state["contract_followups"] = followups
        else:
            session.state.pop("contract_followups", None)
        reviews.append(row)
        session.state["storyboard_review"] = row
        if not row["pass"] and session.state.get("drawing_plan_return_ledger"):
            session.drawing_plan_shots(remember=True)
        if row["pass"] and not session.contract_blockers():
            session.state.pop("planning_handoff", None)
            session.state["handoff"] = {
                sid: issue
                for sid, issue in session.state.get("handoff", {}).items()
                if issue.get("scope") not in ("storyboard", "drawing_plan")
            }
            session.state["status"] = "selecting_style_shots"
            for receipt in session.state.get("drawing_plan_evidence", {}).values():
                receipt.update(
                    status="resolved_by_independent_plan_review", resolved_board_key=key
                )
        session.persist()
        stopped = None
        if row.get("budget_exhausted") or session.contract_blockers():
            # Ending a loop is a disposition, not an approval. Preserve a
            # reviewable board report and stop before spending drawing calls.
            stopped = session.finish_board()
        record_decision(
            session.folder,
            "stages.storyboard",
            decision="contract_revision"
            if session.contract_blockers()
            else "pass"
            if row["pass"]
            else ("failed_plan_retained" if row.get("budget_exhausted") else "fail"),
            blockers=[
                str(b.get("evidence") if isinstance(b, dict) else b)[:300]
                for b in row["blockers"]
            ],
            round=len(reviews),
            contract_blockers=session.contract_blockers(),
            stopped=bool(stopped),
        )
        caption_note = (
            f" 另有 {len(followups)} 条意见在字幕原文/must_see 上；阻塞项须先回合同阶段更正并重审。"
            if followups
            else ""
        )
        if stopped:
            nxt = stopped["next"]
        elif verdict["pass"]:
            nxt = "select_style_shots and start drawing; follow the storyboard (the shot reviewer checks it)."
        else:
            nxt = "fix the affected shots with patch_storyboard (current storyboard_key); preserve unaffected shots, then review_storyboard."
        nxt += caption_note
        return {
            **{k: row[k] for k in ("pass", "blockers", "minor")},
            "contract_followups": followups,
            "previous_findings": row["previous_findings"],
            "stopped": bool(stopped),
            "status": stopped["status"] if stopped else session.state["status"],
            "reviews_left": max(0, storyboard.MAX_FAILED_REVIEWS - failed - 1),
            "next": nxt,
        }

    return {"review_board": review_board, "patch_board": patch_board}
