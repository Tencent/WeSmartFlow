"""批 A：确定性收敛闸门（11-18《大模型服务限流背后》事故）。

不改审片质量口径，只保证两件事：**循环会停**，以及**停了以后有版本可导出**。

事故：33 轮审片 0 通过、1436 次模型调用、4112 万 tokens、83 分钟没出片，
8 镜转人工。当时 `budget` 已经记着 1242 steps / 1232 tool_calls，但
`budget_limits` 五项全是 null —— 有计量、无上限；`reviews/ladder.py` 已经数出
`review:science` 在 s1 连 4 轮、s5 连 6 轮，却只把提示升级到 level 2，循环照跑；
`accept_with_issues` 要求候选版本「已审片且技术通过」，s2/s7 两镜 15 版里合格
候选为 0，于是返回 None 直接转人工，整片连一版可导出的源码都没留住。

这里全部是纯函数（除 `mark_churn_handoff` 写会话），便于用真实 33 轮会话回放，
不联网、不调模型。对应 `tests/test_convergence.py` 与 `tests/test.md` 第 11 节。
"""

from __future__ import annotations

import time
import hashlib
import re

from .common import repair_priority


def runnable_shots(shot_ids, state):
    """A handoff pauses one shot even while the other shots can still work."""
    reviews = state.get("shot_reviews") or {}
    waiting = state.get("handoff") or {}
    from ...reviews.policy import review_passed

    return [
        sid
        for sid in dict.fromkeys(shot_ids)
        if sid not in waiting or review_passed(reviews.get(sid), allow_admin=True)
    ]


def begin_repair_cycle(state, shot_id, reason):
    """New explicit direction buys an attempt; retain usage and historical evidence."""
    old = (state.get("repair_cycles") or {}).get(shot_id) or {}
    version_base = len((state.get("versions") or {}).get(shot_id) or [])
    state.setdefault("repair_cycles", {})[shot_id] = {
        "n": old.get("n", 0) + 1,
        "version_base": version_base,
        "at": time.time(),
        "reason": reason,
    }
    state.setdefault("run_version_base", {})[shot_id] = version_base
    state.get("handoff", {}).pop(shot_id, None)
    for key in (
        "ladder",
        "finding_progress",
        "technical_failures",
        "stuck_shots",
        "repeated_renders",
        "unchanged_writes",
        "auto_budget",
        "layout_progress",
        "render_timeout_attempts",
    ):
        state.get(key, {}).pop(shot_id, None)


def exhausted_preview_timeout(state, shot_id, identity):
    attempts = (
        state.get("render_timeout_attempts", {}).get(shot_id, {}).get(identity, 0)
    )
    if attempts >= 2:
        return (
            f"Preview {identity[:12]} for {shot_id} timed out twice; the retry for this version is exhausted. "
            "Inspect renderer load and the per-frame drawing work. Submit a revised source, "
            "or reopen an explicit repair cycle after resolving the renderer problem."
        )
    return None


def technical_failure_row(previous, identity, kinds, issues):
    """Count repeat causes across distinct revisions when the renderer identifies them."""
    from ...checks.findings import REVIEW_REQUIRED

    keys = set()
    structured = False
    for issue in issues:
        kind = issue.get("kind", "layout")
        if kind in REVIEW_REQUIRED:
            continue
        if issue.get("requirement_id"):
            structured = True
            keys.add(
                ":".join(
                    filter(
                        None, (kind, issue["requirement_id"], issue.get("problem_code"))
                    )
                )
            )
        else:
            keys.add(kind)
    keys.update(
        set(kinds) - {i.get("kind", "layout") for i in issues} - REVIEW_REQUIRED
    )
    row = {
        "count": previous["count"] + 1,
        "last_kinds": kinds,
        "identities": (previous["identities"] + [identity])[-TECHNICAL_FAILURE_LIMIT:],
    }
    if keys and (structured or previous.get("cause_streaks")):
        prior = previous.get("cause_streaks") or {}
        row["cause_streaks"] = {key: prior.get(key, 0) + 1 for key in sorted(keys)}
        row["count"] = max(row["cause_streaks"].values())
    return row


def observe_findings(state, shot_id, identity, blockers, prior=None):
    """Track a concrete recurring finding, not two unrelated science errors.

    Explicit finding IDs win. A carried-over prior index retains its ID; older
    verdicts fall back to normalized evidence. Unmatched paraphrases still hit
    the independent version/usage caps, never get silently marked resolved.
    """
    old = (state.get("finding_progress") or {}).get(shot_id) or {}
    if old.get("identity") == identity:
        return
    previous = old.get("items") or []
    items = []
    for row in blockers or []:
        key = row.get("finding_id")
        index = row.get("prior_index")
        if not key and row.get("carried_over") and isinstance(index, int):
            if prior is not None and 0 <= index < len(prior):
                key = prior[index].get("finding_id")
            elif prior is None and 0 <= index < len(previous):
                key = previous[index]["id"]
        if not key:
            evidence = re.sub(r"\s+", "", str(row.get("evidence") or ""))
            key = hashlib.sha256(
                (str(row.get("rule")) + "|" + evidence).encode()
            ).hexdigest()[:20]
        previous_item = next((x for x in previous if x["id"] == key), {})
        row["finding_id"] = key
        items.append(
            {
                "id": key,
                "rule": row.get("rule"),
                "count": previous_item.get("count", 0) + 1,
            }
        )
    state.setdefault("finding_progress", {})[shot_id] = {
        "identity": identity,
        "items": items,
    }


# 生产链路的累计上限。0/None 表示不设限（调用方可显式覆盖）。
# 数值按「一部 9 镜的片子正常应在此之内完成」校准；续跑会自动抬到已消耗之上。
DEFAULT_LIMITS = {
    "max_steps": 500,
    "max_tool_calls": 500,
    "max_tokens": 12_000_000,
    "max_credits": 40_000_000,
    "timeout": 0,
}

_USED_KEYS = {
    "max_steps": "steps",
    "max_tool_calls": "tool_calls",
    "max_tokens": "tokens",
    "max_credits": "credits",
}
_KEYS = tuple(DEFAULT_LIMITS)

# Same schedule as the diagnosis/restructure feedback; do not stop on entry to diagnosis.
from ...core.repair import STOP  # noqa: E402

REVIEW_STREAK_LIMIT = STOP
TECHNICAL_FAILURE_LIMIT = STOP
VERSION_CAP = 15

HANDOFF_HINTS = {
    "budget": "本片累计调用/耗时已达硬预算，停止自动迭代；建议按当前版本取舍，不要重新排队",
    "same_review_rule": "当前修复周期同一问题经过局部修复、诊断与结构重排仍未解决，停止自动修改；请核对当前帧与修改方向后再决定",
    "technical_failures": "程序断言经过局部修复、诊断与结构重排仍不通过，保留问题候选并停止",
    "version_cap": "这一镜已改到版本上限，止损停机；建议完整观看成片后统一取舍",
    "contract_revision": "字幕修订机会已用尽且仍存在合同/主张问题；请回合同阶段修订，不要继续重画来修字幕",
    "reopened_review_unresolved": "整片指出的问题在限额返工后仍未解决，且没有未被高层否决的可恢复版本；停止自动改写，保留镜头与整片意见供人工取舍",
}


def production_limits(state=None, overrides=None):
    """合并默认上限、续跑抬升与调用方显式值。

    11-16 事故：给续跑传 max_steps=400 而该片已消耗 728 步，所有 worker 第一步
    就 BudgetExceeded。所以默认上限必须大于历史消耗。显式传 0 仍表示「不限」，
    不能被默认值悄悄覆盖。
    """
    used = (state or {}).get("budget") or {}
    limits = dict(DEFAULT_LIMITS)
    for cap, used_key in _USED_KEYS.items():
        consumed = used.get(used_key) or 0
        if consumed and limits.get(cap) and limits[cap] <= consumed:
            limits[cap] = int(consumed * 1.5)
    for key, value in (overrides or {}).items():
        if key in _KEYS:
            limits[key] = value
    return limits


def churn_reason(state, shot_id, limits=None):
    """该镜是否该停止迭代，返回原因字符串；健康镜头返回 None。

    优先级：累计预算 > 有限修复周期 > 技术失败 > 总版本数。
    诊断和结构重排各有一次可执行机会；重复渲染不消耗或刷新周期。
    """
    state = state or {}
    used = state.get("budget") or {}
    recorded = state.get("budget_limits")
    if recorded is None:
        # 还没进过 visual.run：用默认上限判断本次是否已烧穿。
        caps = DEFAULT_LIMITS if limits is None else production_limits(state, limits)
    elif any(recorded.get(key) for key in _USED_KEYS):
        # 本次运行实际生效的上限（visual.run 落盘），拿它判定最准。
        caps = recorded
    else:
        # 事故现场：五项全是 null，说明当时压根没有上限。不要事后谎报
        # 「预算到点」，交给下面的同主题 / 技术失败 / 版本闸门接管。
        caps = {}
    for cap, used_key in _USED_KEYS.items():
        cap_value = caps.get(cap)
        if cap_value and (used.get(used_key) or 0) >= cap_value:
            return "budget"

    ladder_row = (state.get("ladder") or {}).get(shot_id) or {}
    streaks = {
        **(ladder_row.get("streak") or {}),
        **(ladder_row.get("review_streak") or {}),
    }
    tracked = (state.get("finding_progress") or {}).get(shot_id)
    if tracked is not None:
        if any(
            x.get("count", 0) >= REVIEW_STREAK_LIMIT for x in tracked.get("items") or []
        ):
            return "same_review_rule"
        # New reviews have concrete finding tracking. Keep the broad ladder for
        # diagnostics and legacy records, not as a second category-based stop.
        streaks = {k: v for k, v in streaks.items() if not str(k).startswith("review:")}
    for key, count in streaks.items():
        threshold = (
            REVIEW_STREAK_LIMIT
            if str(key).startswith("review:")
            else TECHNICAL_FAILURE_LIMIT
        )
        if (count or 0) >= threshold:
            return "same_review_rule"

    failures = (state.get("technical_failures") or {}).get(shot_id) or {}
    if (failures.get("count") or 0) >= TECHNICAL_FAILURE_LIMIT:
        return "technical_failures"

    base = ((state.get("repair_cycles") or {}).get(shot_id) or {}).get(
        "version_base", 0
    )
    if len((state.get("versions") or {}).get(shot_id) or []) - base >= VERSION_CAP:
        return "version_cap"
    return None


def checkpoint_environment(session):
    """A dead shared execution environment cannot be repaired by authoring."""
    if session.state.get("environment_failure"):
        from agent_core.runtime.budget import CancelledByCaller

        raise CancelledByCaller(
            "执行环境已失效，停止本轮全部工具/模型调用；恢复环境后从已保存状态继续"
        )


def checkpoint_shot(session, shot_id, budget=None):
    """Run before the next author call/tool, using live shared usage."""
    checkpoint_environment(session)
    if budget is not None:
        session.state["budget"] = budget.snapshot()
    if not runnable_shots([shot_id], session.state):
        return ((session.state.get("handoff") or {}).get(shot_id) or {}).get(
            "stop_reason"
        ) or "handoff"
    review = (session.state.get("shot_reviews") or {}).get(shot_id) or {}
    # Passed shots may still have historical ladder failures.
    versions = (session.state.get("versions") or {}).get(shot_id) or []
    current_identity = (versions[-1] if versions else {}).get("identity")
    from ...reviews.policy import review_passed

    if review_passed(review, allow_admin=True) and (
        not current_identity or review.get("identity") == current_identity
    ):
        return None
    reason = churn_reason(session.state, shot_id)
    if reason:
        mark_churn_handoff(session, shot_id, reason)
    return reason


def observe_tool_failure(session, shot_id, name, error):
    """An unavailable edit path is a routing decision, not an invitation to retry."""
    if re.search(
        r"_brokerprotocolerror|execution capability|execution attempt.*(?:不存在|已关闭|closed|expired)",
        str(error),
        re.I,
    ):
        session.state["environment_failure"] = {
            "at": time.time(),
            "what": "execution environment unavailable",
            "tool": name,
            "shot_id": shot_id,
            "detail": str(error)[:300],
        }
        session.persist()
        return
    if name == "correct_captions" and "subtitle corrections" in str(error):
        mark_churn_handoff(session, shot_id, "contract_revision")
        session.state["handoff"][shot_id]["owner"] = "contract"
        session.persist()


def ranked_versions(state, shot_id):
    """可用于出片的版本，按「技术通过优先 → 阻塞少 → 版本新」排序。

    与 `accept_with_issues` 原来的筛选不同：**不要求** reviewed / 审片 history。
    大量版本卡在程序断言与 render_preview 上，压根没进审片；拿「没审过」当
    不能出片的理由，会让整部片连一版源码都留不下。
    """
    rows = (state.get("versions") or {}).get(shot_id) or []
    with_dir = [row for row in rows if row.get("directory")]
    passing = [row for row in with_dir if row.get("technical_pass")]
    pool = passing or with_dir
    return sorted(
        pool,
        key=lambda row: (row.get("review_blockers", 99), -(row.get("n") or 0)),
    )


def fallback_candidates(state, shot_id):
    """给 `accept_with_issues` 的兜底候选列表。"""
    return ranked_versions(state, shot_id)


def best_available_version(state, shot_id):
    rows = ranked_versions(state, shot_id)
    return rows[0] if rows else None


def repeat_preview(state, shot_id, identity):
    """同一源码指纹已经渲染过 → 再渲染一次不会带来新信息，立即停。"""
    row = (state.get("technical_failures") or {}).get(shot_id) or {}
    return bool(identity) and identity in (row.get("identities") or [])


def mark_churn_handoff(session, shot_id, reason):
    """把早停镜头交给管理员，结构与 `common.handoff_shot` 一致，附停机原因。

    不抛错给 agent（那正是 1518 次空转的来源）：写完会话后由
    `parallel.should_stop_for_handoff` 做确定性收尾。
    """
    state = session.state
    handoff = state.setdefault("handoff", {})
    if shot_id in handoff:
        return False
    review = (state.get("shot_reviews") or {}).get(shot_id) or {}
    versions = (state.get("versions") or {}).get(shot_id) or []
    latest = versions[-1] if versions else {}
    current = latest.get("identity")
    blockers = (
        list(review.get("blockers") or [])
        if not current or review.get("identity") in (None, current)
        else []
    )
    # A shot may never reach image review. Preserve current renderer evidence
    # instead of handing over an empty issue list or stale content judgement.
    director = getattr(session, "director", None)
    preview = ((getattr(director, "state", {}) or {}).get("previews") or {}).get(
        shot_id
    ) or {}
    if (
        preview.get("technical_pass") is False
        and preview.get("identity")
        and (not current or preview["identity"] == current)
    ):
        issues = [
            issue
            for issue in preview.get("layout_issues") or []
            if isinstance(issue, dict)
        ]
        for issue in sorted(issues, key=repair_priority):
            evidence = str(issue.get("evidence") or issue.get("kind") or "")
            if evidence and not any(
                str(b.get("evidence")) == evidence for b in blockers
            ):
                blockers.append(
                    {
                        "rule": "technical:" + str(issue.get("kind") or "layout"),
                        "evidence": evidence,
                    }
                )
    render_error = (state.get("last_render_error") or {}).get(shot_id)
    if render_error and not blockers:
        blockers.append({"rule": "technical:render", "evidence": str(render_error)})
    if not blockers and latest.get("technical_pass") is False and latest.get("kinds"):
        blockers = [
            {
                "rule": "technical:" + str(kind),
                "evidence": "最近预演未通过：" + str(kind),
            }
            for kind in latest["kinds"]
        ]
    handoff[shot_id] = {
        "shot_id": shot_id,
        "version": latest.get("n"),
        "identity": latest.get("identity") or review.get("identity"),
        "at": time.time(),
        "blockers": [
            {
                "rule": b.get("rule"),
                "evidence": str(b.get("evidence") or "")[:300],
            }
            for b in blockers[:4]
        ],
        # 管理员要看得懂「为什么停」。真实事故里 8 条 handoff 的 blockers /
        # suggestion 全是空数组，等于让人对着一片空白做取舍。
        "suggestion": [str(b.get("evidence") or "") for b in blockers[:3]]
        or [HANDOFF_HINTS.get(reason, "迭代已达上限，请直接取舍这一版")],
        "options": ["按审片意见手工改这一镜", "简化这一镜的要求", "明确接受这一版"],
        "stop_reason": reason,
    }
    if hasattr(session, "log"):
        session.log("churn_handoff", shot_id=shot_id, reason=reason)
    session.persist()
    return True
