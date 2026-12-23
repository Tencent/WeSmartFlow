"""Persist two comparable reviews of complete, technically checked cuts."""

import json
import time
from pathlib import Path

from .... import VideoError
from ....common import _save
from .editorial import aesthetic

MAX_ROUNDS = 2
DIRECTOR_ROWS = (
    "components",
    "previews",
    "caption_corrections",
    "calculation_contracts",
)


def snapshot(session):
    director = session.director
    return {
        "key": session.film_key(),
        "drawing": {name: director.state.get(name, {}) for name in DIRECTOR_ROWS},
    }


def restore(session, cut, shots=None):
    director = session.director
    for name, rows in cut["drawing"].items():
        if shots is None:
            director.state[name] = rows
            continue
        current = director.state.setdefault(name, {})
        for sid in shots:
            if sid in rows:
                current[sid] = rows[sid]
            else:
                current.pop(sid, None)
    director.persist()


def rank(review):
    content = sum(
        issue["rule"] in ("science", "must_see") for issue in review["blockers"]
    )
    return (
        content,
        len(review["blockers"]),
        -review["explanation"],
        -review["aesthetics"],
    )


def normalize(raw, shot_ids):
    if not isinstance(raw, dict):
        raise VideoError("combined review needs a JSON object")
    observations = raw.get("observations")
    if (
        not isinstance(observations, dict)
        or set(observations) != set(shot_ids)
        or not all(
            isinstance(value, str) and value.strip() for value in observations.values()
        )
    ):
        raise VideoError(
            "combined review needs one concrete frame observation per shot"
        )
    for field in ("explanation", "aesthetics"):
        if type(raw.get(field)) is not int or not 1 <= raw[field] <= 5:
            raise VideoError("combined review scores must be integers from 1 to 5")
    issues = raw.get("blockers")
    if not isinstance(issues, list):
        raise VideoError("combined review needs a blockers array")
    blockers = []
    for issue in issues:
        if (
            not isinstance(issue, dict)
            or issue.get("shot_id") not in shot_ids
            or issue.get("rule") not in ("science", "must_see", "visual")
            or not isinstance(issue.get("evidence"), str)
            or not issue["evidence"].strip()
        ):
            raise VideoError(
                "combined review blockers need shot_id, rule and frame evidence"
            )
        blockers.append({k: issue[k] for k in ("shot_id", "rule", "evidence")})
    return {**raw, "blockers": blockers, "pass": not blockers}


async def review_cut(session, critique):
    key = session.film_key()
    reviews = session.state.setdefault("film_reviews", {})
    if key in reviews:
        return reviews[key]
    ledger = session.state.setdefault("film_review_ledger", [])
    if len(ledger) >= MAX_ROUNDS:
        raise VideoError("the two combined film reviews have already been used")
    story = session.director.effective_story()
    shot_ids = [shot["id"] for shot in story["shots"]]
    previews = {sid: session.current_preview(sid) for sid in shot_ids}
    fact_ids = dict.fromkeys(
        fid
        for shot in story["shots"]
        for fid in shot.get("fact_ids", [])
        if fid in session.facts
    )
    measured_findings = {}
    for sid, preview in previews.items():
        findings = {}
        for row in preview.get("layout_issues") or []:
            if row.get("severity") != "review_required":
                continue
            kind = row["kind"]
            finding_key = (kind, row.get("requirement_id"))
            findings.setdefault(
                finding_key,
                {
                    "kind": kind,
                    "seconds": row.get("seconds", row.get("worst_seconds")),
                    "evidence": str(row.get("evidence") or "")[:450],
                },
            )
        if findings:
            measured_findings[sid] = list(findings.values())[:12]
    prompt = (
        "程序提示提供核查线索。示意图可以采用非等比例绘制；比例承载结论或会误导观众时才拦。"
        "你是本片唯一的成片审查员。按顺序看每镜实际帧和字幕，一次核对科学事实、解释是否看得懂、"
        "图文对应、构图和跨镜风格。只对会误导观众、缺失关键推导、或实际画面严重妨碍理解的问题给 blocker。"
        "只保留具体可复现的问题，颜色、留白、节奏等可选润色只影响美学评分。"
        "第二轮先核对原问题，只新增会影响理解的实质问题。全片评分标准两轮一致。"
        "旧意见仅说明需要复查的位置。每个阻塞都须指出当前候选中可见的问题。"
        "若本版全帧区域扫描完成，且未测到字幕带越界，只有在本版某张实际画面上能指出图形与字幕所在区域相交时才保留越界意见。"
        "每镜的 fact_ids 指向共享事实表。按引用核对事实和适用条件。"
        '\n输出 JSON {"observations":{"镜头ID":"实际帧上看到了什么"},'
        '"blockers":[{"shot_id":"镜头ID","rule":"science|must_see|visual","evidence":"画面秒数、现象与最小修法"}],'
        '"explanation":1到5的整数,"aesthetics":1到5的整数}。每个镜头必须有一条观察。'
        "\n制作资料："
        + json.dumps(
            {
                "shots": [
                    {
                        "id": shot["id"],
                        "captions": shot.get("captions", []),
                        "fact_ids": [
                            fid for fid in shot.get("fact_ids", []) if fid in fact_ids
                        ],
                    }
                    for shot in story["shots"]
                ],
                "facts": {fid: session.facts[fid] for fid in fact_ids},
                "required_visuals": {
                    shot["id"]: shot.get("must_see") for shot in story["shots"]
                },
                "measured_findings": measured_findings,
                "current_frame_checks": {
                    sid: {
                        "region_frames": (preview.get("worker") or {}).get(
                            "region_frames"
                        ),
                        "caption_band_intrusion": any(
                            row.get("kind") == "graphics_in_caption_band"
                            for row in preview.get("layout_issues") or []
                        ),
                    }
                    for sid, preview in previews.items()
                },
                "prior": ledger[-1]["blockers"] if ledger else [],
                "admin_notes": [
                    {
                        "shot_id": n["shot_id"],
                        "seconds": n["seconds"],
                        "note": n["note"],
                    }
                    for n in session.open_feedback()
                ],
                "aesthetic": aesthetic().get("composition"),
            },
            ensure_ascii=False,
        )
    )
    paths = []
    for sid in shot_ids:
        preview = previews[sid]
        paths.append(Path(preview["contact"]))
        if preview.get("motion_strip"):
            paths.append(Path(preview["motion_strip"]))
    review = normalize(await critique(prompt, paths), shot_ids)
    review.update(round=len(ledger) + 1, reviewer_model=session.reviewer_model)
    ledger.append(
        {
            "key": key,
            "round": review["round"],
            "pass": review["pass"],
            "blockers": review["blockers"],
            "at": time.time(),
        }
    )
    reviews[key] = review
    session.persist()
    return review


def record_selection(session, key):
    review = session.state["film_reviews"][key]
    blockers = {}
    for issue in review["blockers"]:
        blockers.setdefault(issue["shot_id"], []).append(issue)
    for shot in session.director.effective_story()["shots"]:
        sid = shot["id"]
        issues = blockers.get(sid, [])
        session.state["shot_reviews"][sid] = {
            "identity": session.current_preview(sid)["identity"],
            "reviewer_model": review["reviewer_model"],
            "observed": [review["observations"][sid]],
            "pass": not issues,
            "blockers": issues,
        }
        if not issues:
            for note in session.open_feedback(sid):
                note.update(
                    status="resolved",
                    resolved_identity=session.current_preview(sid)["identity"],
                )
    session.state["selected_film_review_key"] = key
    session.persist()


def baseline_path(session):
    cycle = session.state.get("combined_review_cycle", 0)
    return session.folder / f"combined-review-first-cut-{cycle}.json"


def reset_for_feedback(session):
    session.state.setdefault("combined_previous_reviews", []).append(
        {
            "ledger": session.state.pop("film_review_ledger"),
            "reviews": session.state.pop("film_reviews", {}),
            "selected": session.state.pop("selected_film_review_key", None),
        }
    )
    session.state.pop("combined_repair_complete", None)
    session.state["combined_review_cycle"] = (
        session.state.get("combined_review_cycle", 0) + 1
    )


def save_baseline(session):
    path = baseline_path(session)
    if not path.exists():
        _save(path, snapshot(session))
    return json.loads(path.read_text())
