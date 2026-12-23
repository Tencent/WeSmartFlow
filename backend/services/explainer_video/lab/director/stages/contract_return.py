"""Return version-bound visual contract findings to the original editorial agent."""

import json
import time
from pathlib import Path

from .... import VideoError
from ....common import digest
from ..plugins import record_decision


def receive(session, visual_folder):
    folder = Path(visual_folder).resolve()
    path = folder / "visual-session.json"
    state = json.loads(path.read_text())
    review = state.get("storyboard_review") or {}
    parts = state.get("binding_parts") or {}
    if digest(parts) != state.get("binding") or review.get("key") != digest(
        {"board": state.get("storyboard"), "binding": state.get("binding")}
    ):
        raise VideoError(
            "contract return needs a review bound to the current saved storyboard"
        )
    findings = [
        row
        for row in review.get("contract_followups") or []
        if isinstance(row, dict) and row.get("severity", "blocker") == "blocker"
    ]
    if not findings:
        raise VideoError("visual review has no blocking contract findings to return")
    receipt_key = digest({"binding": state["binding"], "review": review})
    receipts = session.state.setdefault("contract_returns", [])
    existing = next((row for row in receipts if row["id"] == receipt_key), None)
    if existing:
        return existing
    if parts.get("editorial_key") != session.state.get("story_key"):
        raise VideoError(
            "contract return is for a different editorial version; do not apply stale findings"
        )
    if any(row.get("status") == "pending" for row in receipts):
        raise VideoError(
            "resolve the pending contract return before accepting another revision"
        )
    session.assert_reviewed()
    receipt = {
        "id": receipt_key,
        "status": "pending",
        "received_at": time.time(),
        "source": str(path),
        "review_key": review["key"],
        "previous_story_key": session.state["story_key"],
        "previous_editorial_identity": session.state["identity"],
        "previous_story_digest": digest(session.state["story"]),
        "findings": findings,
        "review_base": len(session.state.get("review_ledger") or []),
        "baseline_story": json.loads(json.dumps(session.state["story"])),
        "instruction": "核查来源和当前完整稿，用原生 patch_story 修订条件/比较/范围等相关字段，"
        "同步检查字幕、节拍 invariant、科学边界和教学说明；不要画图替合同兜底。"
        "保留未受影响内容，重新 review_story 科学与故事双审后 submit_story。",
    }
    receipts.append(receipt)
    # Accepted old inputs survive a code change, but the unfinished revision
    # must resume under the implementation actually handling this receipt.
    from .editorial import editorial_identity

    session.state["identity"] = editorial_identity()
    session.state["status"] = "contract_revision_required"
    session.persist()
    record_decision(
        session.folder,
        "stages.contract_return",
        decision="received",
        receipt_id=receipt_key,
        previous_story_key=receipt["previous_story_key"],
        source=str(path),
        findings=findings,
    )
    return receipt


def pending(state):
    return [
        row
        for row in state.get("contract_returns") or []
        if row.get("status") == "pending"
    ]


def assert_changed(session):
    if any(
        row["previous_story_digest"] == digest(session.state["story"])
        for row in pending(session.state)
    ):
        raise VideoError(
            "pending contract return requires a revised story and fresh science/story reviews; old approval cannot close it"
        )


def close(session):
    for row in pending(session.state):
        row.update(
            status="resolved",
            resolved_at=time.time(),
            story_key=session.state["story_key"],
        )
        record_decision(
            session.folder,
            "stages.contract_return",
            decision="resolved_after_dual_review",
            receipt_id=row["id"],
            story_key=session.state["story_key"],
        )


def review_context(state):
    rows = pending(state)
    if not rows:
        return ""
    return (
        "\n视觉阶段基于真实版本退回的合同疑问（不是既定结论，请核查来源与当前完整稿）："
        + json.dumps(context_returns(state, only_pending=True), ensure_ascii=False)
        + "\n逐项确认当前稿件是否解决；仍有条件、结论强度或范围矛盾时列为 blocker。"
        "对照字幕、beats/invariant、must_see、scientific_boundary 和 education，"
        "区分示例与一般主张，不允许用幕后条件掩盖可见层的错误。"
        + revision_prompt(state)
    )


FIELDS = (
    "captions",
    "beats",
    "must_see",
    "start_image",
    "end_image",
    "action_timeline",
    "scientific_boundary",
    "education",
    "fact_ids",
)


def context_returns(state, only_pending=False):
    rows = pending(state) if only_pending else state.get("contract_returns") or []
    return [
        {key: value for key, value in row.items() if key != "baseline_story"}
        for row in rows
    ]


def revision_impact(state, candidate=None):
    """A mechanical dependency aid, never an assertion that prose is correct.

    Keep the accepted baseline across partial edits. Evidence shared by shots
    makes them related; the semantic reviewer still has to inspect actual uses.
    """
    receipts = pending(state)
    if not receipts:
        return {}
    receipt = receipts[-1]
    baseline = receipt.get("baseline_story") or {}
    current = candidate if candidate is not None else state.get("story") or {}
    before = {s["id"]: s for s in baseline.get("shots") or []}
    after = {s["id"]: s for s in current.get("shots") or []}
    changed = {
        sid: [
            key
            for key in sorted(set(before.get(sid, {})) | set(shot))
            if before.get(sid, {}).get(key) != shot.get(key)
        ]
        for sid, shot in after.items()
        if before.get(sid) != shot
    }
    global_change = (
        not baseline
        or set(before) - set(after)
        or any(
            baseline.get(key) != current.get(key)
            for key in (set(baseline) | set(current)) - {"shots"}
        )
    )
    findings = {r.get("shot_id") for r in receipt.get("findings") or []}
    affected = set(after) if global_change else set(changed) | (findings & set(after))
    references = {
        ref
        for sid in affected
        for s in (before.get(sid, {}), after.get(sid, {}))
        for ref in s.get("fact_ids") or []
    }
    affected.update(
        sid
        for sid, shot in after.items()
        if references & set(shot.get("fact_ids") or [])
    )
    rows = []
    for sid in sorted(affected):
        old = before.get(sid, {})
        # The full new draft is already provided to the editor. Before values
        # locate conditions at risk without duplicating the whole source book.
        rows.append(
            {
                "shot_id": sid,
                "changed_fields": changed.get(sid, []),
                "previous": {k: old[k] for k in FIELDS if k in old},
            }
        )
    return {
        "receipt_id": receipt["id"],
        "baseline_digest": receipt["previous_story_digest"],
        "candidate_digest": digest(current),
        "changed_shots": sorted(changed),
        "changed_fields": changed,
        "affected_shots": sorted(affected),
        "required_fields": {
            sid: [key for key in FIELDS if key in after[sid]]
            for sid in sorted(affected)
        },
        "before": rows,
        "scope": "changed fields and shared evidence dependencies; semantic validity must be rechecked",
    }


def revision_prompt(state):
    impact = revision_impact(state)
    if not impact:
        return ""
    return (
        "\n合同返修的前后依赖（当前稿不能只修被点名的句子）："
        + json.dumps(impact, ensure_ascii=False)
        + "\n科学编辑必须逐个 affected_shots 核对 required_fields：同一个对象/量的定义、样本数量、单位、比较基准、公式适用条件，"
        "以及字幕、画面与invariant是否一起更新。复算可计算的例子；不能将示例换了对象后仍沿用旧数值。"
        "保留旧稿中仍成立的条件，检查新术语/新条件是否产生新的矛盾。"
        '\n科学编辑JSON另含 revision_checks:[{shot_id:"实际镜头ID",status:"consistent|conflict|unknown",'
        'checked_fields:["required_fields列出的全部字段"],evidence:"本版的具体数量、定义和可见措辞如何相符，或哪处仍冲突/未能验证"}]。'
        "consistent需要当前证据，conflict/unknown仍阻塞；不能用旧pass或一句已修复代替本版核对。"
    )


def revision_issues(state, review):
    impact = revision_impact(state)
    if not impact:
        return []
    rows = review.get("revision_checks")
    if not isinstance(rows, list):
        raise VideoError(
            "science review needs revision_checks for the affected contract dependencies"
        )
    indexed = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("shot_id") in indexed:
            raise VideoError("revision_checks needs distinct shot_id objects")
        indexed[row.get("shot_id")] = row
    issues = []
    for sid, fields in impact["required_fields"].items():
        row = indexed.get(sid) or {}
        if (
            row.get("status") not in ("consistent", "conflict", "unknown")
            or not isinstance(row.get("checked_fields"), list)
            or not all(isinstance(field, str) for field in row["checked_fields"])
            or not set(fields) <= set(row["checked_fields"])
            or not isinstance(row.get("evidence"), str)
            or not row["evidence"].strip()
        ):
            raise VideoError(
                f"revision_checks for {sid} needs status, evidence and checked_fields covering {fields}"
            )
        if row["status"] != "consistent":
            issues.append(
                {
                    "target_id": sid,
                    "route": "story",
                    "severity": "blocker",
                    "rule": "contract_revision",
                    "evidence": row["evidence"],
                }
            )
    return issues
