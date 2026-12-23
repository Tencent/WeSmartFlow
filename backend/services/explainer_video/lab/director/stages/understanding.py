"""Does the film make the viewer understand WHY? Structured checks with rule-derived verdicts.

Prose instructions ("check that the reason is shown") were ticked off by the
editors while scripts stated a relation and confirmed it on one example. Here
the reviewer has to produce the learner's own explanation, the steps seen on
screen (cited by shot) and an answer to a new case; the program decides.
"""

from __future__ import annotations

import json

from .... import VideoError

# Genres where a point must be reasoned, not just told and illustrated.
REASONED_GENRES = (
    "math",
    "physics",
    "chemistry",
    "biology",
    "earth_space",
    "daily_life",
)
WHY_KINDS = (
    "derivation",
    "mechanism",
    "causal_chain",
    "definition",
    "status",
    "setup",
    "application",
    "example_check",
    "restatement",
)
WEAK_WHY = ("example_check", "restatement")
STRONG_WHY = ("derivation", "mechanism", "causal_chain")
# setup / application: a point that introduces or applies a relation another must_cover point derives (determinant
# 11-05: "show ad−bc next to the parallelogram" before the shear derivation, and "triangle = ½|det|" after it were
# refused four times as example_check although the derivation was mc2). They must name that point in relies_on.
LEANING_WHY = ("setup", "application")


def applies(brief) -> bool:
    return bool(brief) and brief.get("genre") in REASONED_GENRES


# ---------- brief: is each "why" a real chain of reasoning? ----------


def brief_prompt_part(brief) -> str:
    if not applies(brief):
        return ""
    return (
        "\n另外，逐个 must_cover 判断它的 why 属于哪一类，填入 why_check："
        "derivation（从观众已知出发、一步步推出，每步可在画面上做出来）；mechanism（物理/化学/生物的因果机制链）；causal_chain（其他因果链）；"
        "definition（定义类要点：精确陈述全部条件，配一个最小例子说明各条件的含义——定义不需要推导，这是合格的）；"
        "status（现状/时间线类要点：谁、何时、证明了什么、是否证实——合格）；"
        "setup（铺垫：先让观众看到要讲的对应关系，真正的推导由另一条 must_cover 完成）；application（应用：把另一条 must_cover 已推出的结论用到新情形）——"
        "setup 与 application 必须在 relies_on 里写出完成推导的那条 must_cover 的 id，那一条必须是 derivation/mechanism/causal_chain；"
        "example_check（用一个或几个例子核验已讲关系，例如“算出来数值相等”）：若另一个要点实际推导了这个关系，"
        "用relies_on引用该derivation/mechanism/causal_chain，它是合格的验证；若无这样的推导，它不能证明一般结论。"
        "restatement（把结论换个说法或只说“展示/说明”）。"
        "公式与几何“数值对照相等”属于 example_check，不是 derivation。"
        '\nJSON 中加入 "why_check":[{"id":"must_cover id","kind":"derivation|mechanism|causal_chain|definition|status|setup|application|example_check|restatement","relies_on":"setup/application 时填推导它的 must_cover id，否则省略","evidence":"为什么这样归类；若薄弱，缺的推理是哪几步"}]'
    )


def brief_issues(verdict, brief) -> list:
    """Weak 'why' plans become issues; a missing classification is a reviewer format error."""
    if not applies(brief):
        return []
    rows = {
        r.get("id"): r for r in verdict.get("why_check") or [] if isinstance(r, dict)
    }
    missing = [
        p["id"]
        for p in brief["must_cover"]
        if rows.get(p["id"], {}).get("kind") not in WHY_KINDS
    ]
    if missing:
        raise VideoError(
            "brief review must classify every must_cover why; missing: "
            + ", ".join(missing)
        )
    out = [
        {
            "evidence": f"{pid}: why is only {rows[pid]['kind']} — {rows[pid].get('evidence', '')}".strip(),
            "target_id": pid,
            "rule": "why",
        }
        for pid in (p["id"] for p in brief["must_cover"])
        if rows[pid]["kind"] in WEAK_WHY
        and not (
            rows[pid]["kind"] == "example_check"
            and rows.get(rows[pid].get("relies_on"), {}).get("kind") in STRONG_WHY
        )
    ]
    for pid in (p["id"] for p in brief["must_cover"]):
        if rows[pid]["kind"] in LEANING_WHY:
            base = rows.get(rows[pid].get("relies_on"), {})
            if base.get("kind") not in STRONG_WHY:
                out.append(
                    {
                        "evidence": f"{pid}: {rows[pid]['kind']} must rely on a must_cover point that derives it (relies_on), "
                        f"but {rows[pid].get('relies_on')!r} is {base.get('kind') or 'not a must_cover id'}",
                        "target_id": pid,
                        "rule": "why",
                    }
                )
    return out


# ---------- script: a learner explains each point from what is on screen ----------


def on_screen(story) -> list:
    """Only what a viewer sees and reads: no intentions, coverage map or boundaries."""
    return [
        {
            "shot_id": s["id"],
            "seconds": s.get("duration"),
            "captions": [c.get("zh") for c in s.get("captions", [])],
            "picture": {
                "beats": s.get("beats"),
                "start": s.get("start_image"),
                "end": s.get("end_image"),
                "must_see": s.get("must_see"),
                "actions": [
                    a.get("action")
                    for a in s.get("action_timeline", [])
                    if isinstance(a, dict)
                ],
            },
        }
        for s in story.get("shots", [])
    ]


def learner_prompt(story, brief) -> list:
    points = [
        {key: p[key] for key in ("id", "point", "why") if key in p}
        for p in brief["must_cover"]
    ]
    return [
        {
            "role": "system",
            "content": "你是这部短片的目标观众（"
            + str(brief.get("audience"))
            + "）。你只能看到画面和字幕，看不到任何制作说明。你认真、诚实，不替影片补全它没讲的东西。"
            + "\n已声明的观众先验："
            + str(
                (story.get("narrative_design") or {}).get("audience_prior")
                or "未声明；不得自行补充"
            )
            + "。这可作为理解起点，但不能据此认定片中已经教会本片承诺的新结论；也不要要求短片重新证明明确已知的基础知识。",
        },
        {
            "role": "user",
            "content": "\n".join(
                [
                    "影片逐镜（字幕与画面计划，这是你能看到的全部）："
                    + json.dumps(on_screen(story), ensure_ascii=False),
                    "影片要你学会的知识点，以及约定的解释深度。why 只是评估目标，其中提到的推理必须在影片里实际找到才算学到。"
                    + json.dumps(points, ensure_ascii=False),
                    "对每个知识点：",
                    "0) point_type：definition（定义：讲清它是什么即可）、status（现状、历史、进展：谁何时做了什么）、claim（需要理由的关系、结论、机制或猜想之外的论断）。猜想本身的陈述算 definition。",
                    "1) answer：只用你在片中看到的内容，用自己的话解释它为什么成立（不是复述结论）。",
                    "2) steps：你的解释依赖的每一步，各写出它出现在哪一镜（shot_id）以及该镜字幕或画面里实际出现的内容；片中没出现的步骤不要写进来，而是写进 gap。",
                    "铺垫与应用允许依赖前面镜头已经演示的机制：引用那一镜的实际步骤，不要求每条要点从头重复推导。换数字的练习用于检验已有关系，不能冒充新的推广或一般证明。",
                    "如果画面解释了可迁移的机制，并能据此解决新情形，就按约定的解释深度判断。只有目标本身承诺一般性推导时，才要求完整推导。",
                    "3) kind：reasoned（片中一步步给出了理由或机制，你能顺着走下来）、example_only（只看到一个或几个例子验证结论，没看到为什么一般成立）、asserted（片子只是说了结论）。",
                    "4) transfer：自己出一个片中没出现过的新情形，只用片中学到的道理回答；can_answer 表示你能否只凭影片可靠地回答。",
                    "5) gap：要真正理解还缺哪一步（没有就写空字符串）。",
                    '只返回 JSON：{"points":[{"id":"...","point_type":"definition|status|claim","answer":"...","steps":[{"shot_id":"...","seen":"..."}],"kind":"reasoned|example_only|asserted",'
                    '"transfer":{"question":"...","answer":"...","can_answer":true/false},"gap":"..."}]}',
                ]
            ),
        },
    ]


def learner_issues(verdict, story, brief) -> tuple[list, dict]:
    """Rule-derived blockers for claims: not reasoned, no cited on-screen step, or no transfer. Definitions and status points are stated, not derived."""
    if not isinstance(verdict, dict) or not isinstance(verdict.get("points"), list):
        raise VideoError("learner test must return points")
    shots = {s["id"] for s in story.get("shots", [])}
    rows = {r.get("id"): r for r in verdict["points"] if isinstance(r, dict)}
    missing = [p["id"] for p in brief["must_cover"] if p["id"] not in rows]
    if missing:
        raise VideoError(
            "learner test must answer every must_cover point; missing: "
            + ", ".join(missing)
        )
    issues, record = [], []
    for point in brief["must_cover"]:
        row = rows[point["id"]]
        steps = [
            s
            for s in row.get("steps") or []
            if isinstance(s, dict)
            and s.get("shot_id") in shots
            and str(s.get("seen") or "").strip()
        ]
        transfer = row.get("transfer") if isinstance(row.get("transfer"), dict) else {}
        problems = []
        if row.get("point_type") in ("definition", "status"):
            # A definition or a status/history point is stated, not derived; the why standard is for claims.
            record.append(
                {
                    "id": point["id"],
                    "point_type": row.get("point_type"),
                    "kind": row.get("kind"),
                    "steps": len(steps),
                    "can_transfer": transfer.get("can_answer"),
                    "answer": str(row.get("answer") or "")[:300],
                    "gap": str(row.get("gap") or "")[:300],
                }
            )
            continue
        if row.get("kind") != "reasoned":
            problems.append(
                "观众只得到"
                + {"example_only": "例子验证", "asserted": "结论断言"}.get(
                    row.get("kind"), "不明确的解释"
                )
            )
        if not steps:
            problems.append("片中找不到支撑这个解释的可见步骤")
        if transfer.get("can_answer") is not True:
            problems.append(
                "观众无法把道理用到新情形「"
                + str(transfer.get("question") or "")[:80]
                + "」"
            )
        record.append(
            {
                "id": point["id"],
                "point_type": row.get("point_type"),
                "kind": row.get("kind"),
                "steps": len(steps),
                "can_transfer": transfer.get("can_answer"),
                "answer": str(row.get("answer") or "")[:300],
                "gap": str(row.get("gap") or "")[:300],
            }
        )
        if problems:
            issues.append(
                {
                    "target_id": point["id"],
                    "route": "story",
                    "severity": "blocker",
                    "rule": "learner",
                    "evidence": "学习者测试："
                    + "；".join(problems)
                    + "。观众的解释："
                    + str(row.get("answer") or "无")[:200]
                    + (
                        "。缺的一步：" + str(row.get("gap"))[:200]
                        if str(row.get("gap") or "").strip()
                        else ""
                    ),
                }
            )
    return issues, {"points": record}
