"""合同段的验收报告：brief、节拍、读速、覆盖与审稿轮次，落到 contract-report.json。

研究段有 research-report.json（证据清单），合同段对应一份"这份稿子能不能拿去画"的清单：
每个 must_cover 由哪个镜头讲、每镜几拍、最快的字幕每秒多少字、审了几轮、几次提交才过。
管理员按段验收时，看这一份就够，不用翻 session。
"""

from __future__ import annotations

import json
import time

from .production import limits as production_limits


def _events(folder, since=None, name="editorial-events.jsonl"):
    path = folder / name
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text().splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if since and float(row.get("at") or 0) < since:
            continue
        rows.append(row)
    return rows


def _attempts(events):
    """每次工具调用成功/失败几次：合同段最该看的是"交了几次稿才过"。"""
    counts = {}
    for row in events:
        tool = row.get("tool")
        if not tool:
            continue
        slot = counts.setdefault(tool, {"ok": 0, "failed": 0})
        if row.get("kind") == "tool_error":
            slot["failed"] += 1
        elif row.get("kind") == "tool_result":
            slot["ok"] += 1
    return counts


def _pace(shots, z_target, z_cap, e_target, e_cap):
    from .session import reading_units

    worst = None
    slow = []
    for shot in shots:
        for index, cap in enumerate(shot.get("captions") or []):
            span = float(cap["end"]) - float(cap["start"])
            if span <= 0:
                continue
            zh = reading_units(cap.get("zh", "")) / span
            en = len(str(cap.get("en", "")).split()) / span
            ratio = max(zh / z_cap, en / e_cap)
            row = {
                "shot": shot.get("id"),
                "caption": index,
                "zh_per_s": round(zh, 2),
                "en_per_s": round(en, 2),
                "ratio_of_cap": round(ratio, 2),
            }
            if ratio > 0.95:
                slow.append(row)
            if worst is None or ratio > worst["ratio_of_cap"]:
                worst = row
    return worst, slow


def contract_report(session, since=None):
    """since：只看这个时刻之后的事件（一段重跑过几次时，工具成败要按本轮算）。"""
    state = session.state
    story = state.get("story") or {}
    shots = story.get("shots") or []
    limits = production_limits(state)
    low, high = limits["film_seconds"]
    total = sum(float(shot.get("duration") or 0) for shot in shots)

    from .session import (  # 读速口径只有一处定义
        EN_TARGET,
        READ_SLACK,
        ZH_TARGET,
    )

    worst, slow = _pace(
        shots,
        ZH_TARGET,
        ZH_TARGET * READ_SLACK,
        EN_TARGET,
        EN_TARGET * READ_SLACK,
    )
    coverage = story.get("coverage") or {}
    brief = state.get("brief") or {}
    points = []
    for row in brief.get("must_cover") or []:
        taught = [
            shot.get("id")
            for shot in shots
            if shot.get("id") in set(coverage.get(row.get("id")) or [])
        ]
        points.append(
            {
                "id": row.get("id"),
                "point": str(row.get("point") or row.get("summary") or "")[:120],
                "facts": row.get("fact_ids") or [],
                "shots": taught,
            }
        )

    ledger = state.get("review_ledger") or []
    rounds = [
        {
            "round": row.get("round"),
            "science": {
                "pass": (row.get("science") or {}).get("pass"),
                "issues": len((row.get("science") or {}).get("issues") or []),
            },
            "story": {
                "pass": (row.get("story") or {}).get("pass"),
                "issues": [
                    str(issue.get("target_id"))
                    for issue in (row.get("story") or {}).get("issues") or []
                ],
            },
        }
        for row in ledger
    ]
    beats = {shot.get("id"): len(shot.get("beats") or []) for shot in shots}
    sample = [
        {
            "shot": shot.get("id"),
            "duration": shot.get("duration"),
            "beats": [beat.get("see") for beat in (shot.get("beats") or [])],
            "captions": [cap.get("zh") for cap in (shot.get("captions") or [])],
        }
        for shot in shots[:2]
    ]
    return {
        "segment": "contract",
        "topic": state.get("topic"),
        "at": time.time(),
        "ok": True,
        "title": story.get("title"),
        "logline": story.get("logline"),
        "film_seconds": round(total, 1),
        "target_seconds": [low, high],
        "shots": len(shots),
        "beats_per_shot": beats,
        "captions": sum(len(shot.get("captions") or []) for shot in shots),
        "pace": {
            "target": {"zh_per_s": ZH_TARGET, "en_per_s": EN_TARGET},
            "cap": {
                "zh_per_s": round(ZH_TARGET * READ_SLACK, 2),
                "en_per_s": round(EN_TARGET * READ_SLACK, 2),
            },
            "worst": worst,
            "near_the_cap": slow,
        },
        "brief": {
            "core_question": brief.get("core_question"),
            "genre": brief.get("genre"),
            "audience": brief.get("audience"),
            "must_cover": points,
            "out_of_scope": brief.get("out_of_scope"),
            "reviews": len(state.get("brief_reviews") or []),
            "approved": session.brief_approved() if state.get("brief") else None,
        },
        "reviews": {"rounds": rounds, "used": len(rounds)},
        "attempts": _attempts(
            _events(
                session.folder,
                since or session.state.get("contract_attempt_started_at"),
            )
        ),
        "model_calls": state.get("model_calls"),
        "tool_calls": state.get("tool_calls"),
        "sample": sample,
        "next": "合同段到此为止。数据段（每镜的 data 声明）与绘制段用同一个目录继续。",
    }


def canvas_report(session):
    """绘制段的验收报告：代表镜头画到什么程度、卡在什么规则上、签字接受了什么。"""
    state = session.state
    director = session.director.state
    pilots = state.get("selected") or {}
    reviews = state.get("shot_reviews") or {}
    previews = director.get("previews") or {}
    components = director.get("components") or {}
    rows = []
    for sid in sorted(set(pilots) | set(reviews)):
        review = reviews.get(sid) or {}
        preview = previews.get(sid) or {}
        rows.append(
            {
                "shot_id": sid,
                "selected": sid in pilots,
                "reason": (pilots.get(sid) or {}).get("reason")
                if isinstance(pilots.get(sid), dict)
                else None,
                "has_source": bool((components.get(sid) or {}).get("source")),
                "technical_pass": preview.get("technical_pass"),
                "layout_issue_kinds": sorted(
                    {
                        str(issue.get("kind"))
                        for issue in preview.get("layout_issues") or []
                        if issue.get("kind")
                    }
                ),
                "review_pass": review.get("pass"),
                "blockers": [
                    {
                        "rule": blocker.get("rule"),
                        "evidence": str(blocker.get("evidence") or "")[:200],
                    }
                    for blocker in review.get("blockers") or []
                ],
                "accepted_issues": review.get("accepted_issues") or [],
                "accepted_with_issues": bool(review.get("accepted_with_issues")),
                # 审稿预算用尽后，内容类阻塞项会被记成"带着问题接受"：这一镜算过了，但问题还在。
                # 段验收要把它们单独列出来，否则"这一段过了"会盖住"它是带着未解决的 must_see 过的"。
                "unresolved": [
                    {
                        "rule": item.get("rule"),
                        "evidence": str(item.get("evidence") or "")[:200],
                    }
                    for item in review.get("unresolved_blockers") or []
                    if item.get("rule") and not item.get("status")
                ],
            }
        )
    style = list((state.get("style_reviews") or {}).values())
    latest_style = max(style, key=lambda row: row.get("at") or 0) if style else {}
    blocked_rules = {}
    for row in rows:
        for blocker in row["blockers"]:
            rule = str(blocker.get("rule") or "").split(":")[0]
            blocked_rules[rule] = blocked_rules.get(rule, 0) + 1
    return {
        "segment": "canvas",
        "topic": getattr(session, "topic", None),
        "at": time.time(),
        "ok": bool(rows)
        and all(row["review_pass"] for row in rows)
        and not any(row["unresolved"] for row in rows),
        "phase": state.get("phase", "style"),
        "pilots": sorted(pilots),
        "shots": rows,
        "blocked_rules": dict(sorted(blocked_rules.items(), key=lambda kv: -kv[1])),
        "accepted_issues": sum(len(row["accepted_issues"]) for row in rows),
        "unresolved": sum(len(row["unresolved"]) for row in rows),
        "style_review": {
            "pass": latest_style.get("pass"),
            "issues": [
                str(issue.get("evidence") or "")[:200]
                for issue in latest_style.get("issues") or []
            ],
            "rounds": len(style),
        },
        "attempts": _attempts(_events(session.folder, name="visual-events.jsonl")),
        "model_calls": state.get("model_calls"),
        "next": "绘制段到此为止。整片绘制、跨镜审查与拼接是 cut 段。",
    }


def cut_report(session):
    """整片段的验收报告：发布判定、逐镜状态、成片时长与花费。

    这一段的"闸门"就是 publishability：可发布是唯一通过条件，其余都是解释它为什么不可发布。
    """
    state = session.state
    folder = session.folder / "candidate"
    package = {}
    if (folder / "review-package.json").is_file():
        try:
            package = json.loads((folder / "review-package.json").read_text())
        except ValueError:
            package = {}
    publish = package.get("publish") or {}
    rows = []
    for sid, review in sorted((state.get("shot_reviews") or {}).items()):
        unresolved = [
            item
            for item in review.get("unresolved_blockers") or []
            if item.get("rule") and not item.get("status")
        ]
        rows.append(
            {
                "shot_id": sid,
                "pass": review.get("pass"),
                "accepted_with_issues": bool(review.get("accepted_with_issues")),
                "unresolved": [str(i.get("rule")) for i in unresolved],
            }
        )
    film = folder / "film.mp4"
    return {
        "segment": "cut",
        "topic": getattr(session, "topic", None),
        "at": time.time(),
        "ok": bool(publish.get("publishable")),
        "film": str(film) if film.is_file() else None,
        "shots": rows,
        "publish": {
            "publishable": publish.get("publishable"),
            "blocking": [
                {
                    "rule": item.get("rule"),
                    "evidence": str(item.get("evidence") or "")[:240],
                }
                for item in publish.get("blocking") or []
            ],
            "accepted_with_issues": package.get("accepted_with_issues") or [],
        },
        "admin_attention": package.get("admin_attention") or [],
        "model_calls": state.get("model_calls"),
        "next": "成片与发布判定都在这里；可发布才进入人类复审与发布。",
    }
