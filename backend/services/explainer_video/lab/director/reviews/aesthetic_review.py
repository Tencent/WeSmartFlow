"""Aesthetic gate for one shot: a checklist judged against reference frames, not one overall score.

Calibrated on hand-made good/bad reference frames and on frames the agent produced in the
first benchmark round (see .runtime/v31/aesthetic_calibrate.py and the development log).
The reviewer gives an overall score willingly but compresses it (bad frames still get 6–8),
so the gate is decided by concrete yes/no findings, each with evidence, plus a comparison
with the reference frames.
"""

import json
from pathlib import Path

from services.explainer_video import VideoError
from ..paths import DOCS

HERE = Path(__file__).resolve().parent
REFERENCE = DOCS / "reference"
from ..core.repair import STOP  # noqa: E402

# A failing fourth review stops; the first three return local/diagnosis/restructure feedback.
MAX_AESTHETIC_ROUNDS = STOP - 1
# One round was not enough: half the shots in the 11-08/11-09 batches spent their single round and were then waved
# through with the findings recorded but never read (pigeon s2 shipped with two rows of text pressed together).
# v4 audit (11-05): with 2 rounds, 21 of 31 shots were blocked twice and 44–64% of all renders came after the first
# aesthetic block, while the reviewer's own comparison rarely improved (mostly slightly_worse before and after).

CHECKS = {
    "text_crowded": "文字拥挤：虽然不一定像素重叠，但多组说明/标签密集相邻、重复堆放、没有清楚的阅读顺序；观众难以判断先看哪句，明显影响理解。必须指出当前帧的具体文字组，不能按总字数机械判断；可读表格/坐标刻度不自动算拥挤。",
    "line_tangle": "连线纠缠：多个解释连接跨过主体、标签或彼此交叉，难以辨认对象归属与方向；必须给出哪组对象/哪一帧，曲线/网格本身不因多线而自动失败。",
    "hero_missing": "没有一个明确的主角：画面里没有一个明显比其他元素大、占据舞台中心的主物体（或紧凑的一组）。",
    "hero_small": "主物体太小：主物体（或要讲的那件东西）只占舞台一小块，周围大片空着；或者画得像细线和小点。",
    "hollow": "主物体是空的：最大的元素是一个框、盒子或容器，里面几乎没有内容。",
    "concept_not_drawn": "概念没画出来：合同要求本镜展示的变化、关系或机制缺少可见证据。逐条引用缺失的画面承诺和对应时段。需要展示过程时，卡片或文字淡入、整体平移和镜头推近仍不足以展示机制。允许简洁回扣前镜讲清的机制。静态空间关系或同尺度对比足以解释主张时，可以静态呈现。",
    "text_does_the_work": "文字代替画面：画面主要靠几行文字、读数或公式来解释，图形只是点缀。",
    "scattered": "分散：多个同等分量的元素散在各处，或者连线互相交叉，视线不知道先看哪里。",
    "crude": "粗糙：对象身份难辨、比例失调、边缘/对齐/线宽不统一，或本应表达方向的连接没有可辨方向。简单几何形状、克制的线条和抽象示意本身不算粗糙；不要要求靠增加纹理、图标和装饰获得精致感。",
    "contact_wrong": "空间关系错：要抓/托/连接的东西没真正接触（抓的部件停在空中、离物体很远），或一个物体的部件穿过另一个物体的身体（杆件横穿被抓的物体、箭头穿过卡片），或物体悬空、叠在不该叠的地方。",
    "duplicated": "重复或残留：同一个元素（卡片、标签、词元、物体）同时画了两份以上、上一阶段的旧副本没清掉，或一个放大的弹出框压住了它要说明的内容。",
    "empty_area": "失衡的空白：主要教学对象明显过小、内容挤在一角，空白使关系难读或尺度无法比较。必须说明实际损害与对象；空白比例只作线索，不能仅凭超过某个比例判失败。用于分组、阅读或下一步动作的留白有作用，不要求添字添框填满。",
    "off_palette": "配色失控：出现主题之外的饱和颜色，或同时有三种以上颜色在抢强调，网格/装饰比数据还显眼。",
    "decorative_readouts": "装饰性读数：侧栏或角落的数字、标签不解释任何东西，或重复图上已有的信息。",
}

# Soft quality score (11-05, admin: "多维度打分 + 限制迭代次数 + 选最好的一版"). Scored 1–5 against the reference frames in
# the same call as the checklist (no extra call). It never overrides correctness (hard gate, shot_review); it decides
# whether one polish round is worth it, tells the author which dimensions are weakest, and picks between versions.
QUALITY = {
    # 讲解
    "concept_visible": (
        "讲解",
        "概念可视化",
        "要讲的机制或关系由图形本身演示出来，而不是靠文字、读数或图标“代表”",
    ),
    "step_clarity": (
        "讲解",
        "步骤清楚",
        "每一步推导或过程都有对应的画面变化，观众能一步步跟上，没有跳步",
    ),
    "text_picture_link": (
        "讲解",
        "图文对应",
        "公式、标签、读数和它们所指的图形一一对应（同色、相邻、引线清楚）",
    ),
    "focus": (
        "讲解",
        "视觉焦点",
        "每个时刻观众都知道该看哪里（高亮、出场顺序、明暗引导），没有多个元素抢注意力",
    ),
    # 版面
    "hierarchy": (
        "版面",
        "主次层级",
        "主体最大最醒目，次要元素明显收敛，字号与粗细有清楚的层级",
    ),
    "composition": (
        "版面",
        "构图平衡",
        "充分利用舞台，元素对齐、留白均衡，不挤在一边或一角",
    ),
    "readability": (
        "版面",
        "文字可读",
        "字号够大、对比够高，文字不压线、不被遮挡、不拥挤（参考程序测得的文字问题）",
    ),
    "density": ("版面", "信息密度", "同一时刻的信息量适中：不过载，也不空洞"),
    # 美感
    "color": (
        "美感",
        "配色",
        "颜色克制并符合本片调色板，强调色只用在要强调的地方，颜色的含义前后一致",
    ),
    "craft": (
        "美感",
        "精致度",
        "线条、形状、比例和细节完成度高，像设计师做的成品而不是草图",
    ),
    "style_consistency": (
        "美感",
        "风格统一",
        "画面内部风格统一：同一物体在各帧造型不变，线宽、字体、圆角、配色语义一致，没有混搭的画风",
    ),
    # 动态
    "motion": (
        "动态",
        "动作与节奏",
        "本镜需要展示过程时，同一对象发生有教学含义的状态变化，因果/变换/对照可追踪；文字卡片依次淡入、无目的漂移和推近不算机制演示。建立、变化、结果各有读时；静态关系已足够的镜头不强加运动（看动作过程图）",
    ),
    "continuity": (
        "动态",
        "物体连续",
        "对象通过移动、变形来变化，观众能追踪同一个物体，而不是消失后在别处重画（看动作过程图）",
    ),
    # 吸引力
    "engagement": ("吸引力", "吸引力", "有让人想看下去的瞬间：悬念、对比、揭晓、惊喜"),
}
# Calibration 11-05 (.runtime/v5/review-replay/calib_quality.py, 89 v4 frames, two looks each): mean 4.03, sd 0.33,
# judge-to-judge correlation 0.81 (median gap 0.14). Below 3.5: 9 of 89; a dimension at or below 2: 9 of 89.
QUALITY_FLOOR = 3.5
QUALITY_MARGIN = 0.3  # calibration sd 0.33, judge-to-judge median gap 0.14
DIM_FLOOR = 2.0  # a dimension both judges scored this low or lower
SCALE = "5 = 达到或超过范例帧；4 = 接近范例，只有小瑕疵；3 = 可以接受，但明显不如范例；2 = 有明显问题，影响观看或理解；1 = 接近反例帧"


def quality(scores):
    """Summary of {dim: score}: mean, per-group means and the three weakest dimensions (None when too few were scored)."""
    valid = {
        k: float(v)
        for k, v in (scores or {}).items()
        if k in QUALITY and isinstance(v, (int, float))
    }
    if len(valid) < len(QUALITY) * 0.7:
        return None
    groups = {}
    for k, v in valid.items():
        groups.setdefault(QUALITY[k][0], []).append(v)
    return {
        "mean": round(sum(valid.values()) / len(valid), 2),
        "scores": {k: round(v, 2) for k, v in valid.items()},
        "groups": {g: round(sum(v) / len(v), 2) for g, v in groups.items()},
        "weakest": sorted(valid, key=lambda k: (valid[k], list(QUALITY).index(k)))[:3],
    }


def quality_fails(q):
    """Worth one polish round: a low mean, or a dimension the judges agree is clearly bad."""
    return bool(q) and (
        q["mean"] < QUALITY_FLOOR or min(q["scores"].values()) <= DIM_FLOOR
    )


def clearly_low(q):
    """Is the score far enough below the floor to hold the film back?

    11-14 (admin): 3.43 against a 3.5 floor kept soap2 from publishing. The floor's own calibration (89 frames,
    sd 0.33, judge-to-judge median gap 0.14) says a tenth of a point is noise, so a score inside the margin is
    still worth a polish round but is not a reason to keep a finished film unpublishable; a dimension at 2 or
    below, or a mean a margin under the floor, still is.
    """
    if not q:
        return False
    return (
        q["mean"] < QUALITY_FLOOR - QUALITY_MARGIN
        or min(q["scores"].values()) <= DIM_FLOOR
    )


def quality_blocker(q, reasons):
    weak = [
        k
        for k in sorted(q["scores"], key=q["scores"].get)
        if q["scores"][k] <= DIM_FLOOR
    ] or q["weakest"]
    parts = [
        f"{QUALITY[k][1]} {q['scores'][k]:g}/5：{QUALITY[k][2]}"
        + (f"（看到的：{reasons[k]}）" if reasons.get(k) else "")
        for k in weak[:3]
    ]
    return {
        "rule": "aesthetic",
        "check": "quality",
        "seconds": None,
        "evidence": f"软质量平均 {q['mean']:g}/5（及格线 {QUALITY_FLOOR:g}）。最需要提升的维度："
        + "；".join(parts),
    }


# A single finding among these fails the shot; the others fail only in combination.
SEVERE = (
    "text_crowded",
    "line_tangle",
    "hero_missing",
    "hero_small",
    "hollow",
    "concept_not_drawn",
    "text_does_the_work",
    "off_palette",
    "empty_area",
    "contact_wrong",
    "duplicated",
)


def prompt(shot, storyboard=None):
    captions = " / ".join(str(c.get("zh") or "") for c in shot.get("captions") or [])
    lines = [
        "你是讲解视频的美术指导，只评画面的视觉表达，不评科学正确性（另有审查员负责）。",
        "第一张图是范例帧（绿条）：本片要达到的水准。第二张图是反例帧（红条）：常见的失败。第三张图是待评镜头的关键帧（一张或几张拼在一起）；如果有第四张，是整个镜头等间隔取的 8 帧（动作过程，左上到右下按时间）。",
        f"待评镜头 {shot.get('id')} 的字幕：{captions}",
    ]
    if shot.get("must_see"):
        lines.append(f"本镜必须看到：{shot['must_see']}")
    if shot.get("scientific_boundary"):
        lines.append(f"本镜的科学约束：{shot['scientific_boundary']}")
    if shot.get("beats"):
        lines.append(
            "本镜各节拍的已审画面与条件："
            + json.dumps(
                [
                    {
                        k: beat[k]
                        for k in ("start", "end", "see", "invariant")
                        if k in beat
                    }
                    for beat in shot["beats"]
                ],
                ensure_ascii=False,
            )
        )
    elif shot.get("action_timeline"):
        lines.append(
            "本镜已审动作：" + json.dumps(shot["action_timeline"], ensure_ascii=False)
        )
    lines.append(
        "用已审画面承诺、动作和时段判定 concept_not_drawn。字幕补充适用条件、边界情况或反事实时，"
        "若合同未要求把这项补充画出来，允许用字幕交代。字幕明确描述正在发生的动作，或合同要求实际演示该情况时，须核对实际帧。"
        "如果同一对象在后续节拍才构造，按分镜 sequence 核对出场时间。提前建立的坐标、目标或投影可先独立呈现。"
        "建议增强可辨识度时，保留图形的实际位置与归属。先核对 geometry、model_relations 与 invariant；若与 see 中的画法冲突，以关系为准。"
        "修改意见须保留已审动作与终态，也须保留已声明的验收区间。"
    )
    # v4 audit Q5: an aesthetic fix asked to thicken a bar that the correctness review required at true scale.
    lines.append(
        "合同优先：按真实比例画的比较（柱高、长度、面积）、合同要求出现的元素和数值，是正确性要求。不要因为“看不清、不好看”要求改变比例、数值或删掉它们；"
        "想让小的量看得见，可以建议加放大镜、标注或旁注，但比例本身不能改。"
    )
    lines.append(
        "高级感按可观察的完成度判断：视觉中心、排版层级、标签归属、对齐/间距、颜色语义、运动节制和对象连续。"
        "不要把元素更多、铺得更满、黑金背景、粒子或复杂纹理等同于更高级。"
        "评价 motion 时在理由里指出具体时刻、哪个对象怎样变化、这项变化证明什么；只有淡入/切卡片时如实说明。"
        "标签写着“满/相等/更大”与作者返回的状态都不证明关系成立，须核对实际图形。"
    )
    if storyboard:
        lines.append(
            "分镜："
            + json.dumps(
                {
                    k: storyboard.get(k)
                    for k in (
                        "layout",
                        "subject",
                        "stage",
                        "side",
                        "sequence",
                        "visual_states",
                        "geometry",
                        "model_relations",
                    )
                    if storyboard.get(k)
                },
                ensure_ascii=False,
            )
        )
    lines.append(
        "逐项判断待评镜头的关键帧是否有下列问题（任一关键帧有明显问题就算；最后一帧最重要）。要严格：范例帧是及格线，不是上限。每项给 true/false，true 时写出在哪一帧、什么位置、看到了什么："
    )
    lines += [f"- {key}：{text}" for key, text in CHECKS.items()]
    lines.append(
        '然后与范例帧比较：compare 取 "as_good"（达到范例水准）、"slightly_worse"、"clearly_worse"（明显不如范例，接近反例）之一。'
    )
    lines.append(
        "再按下列维度逐项打分（1–5 的整数，对照范例帧和反例帧，"
        + SCALE
        + "）。每项写一句理由，指出在哪一帧、什么位置："
    )
    lines += [
        f"- {key}（{group}·{name}）：{text}"
        for key, (group, name, text) in QUALITY.items()
    ]
    lines.append("打分要拉开：不要都给 3–4，好的就给 5，有明显问题就给 2 或 1。")
    lines.append(
        "注意：如果你在修改意见里想写“让抓的部件真正包住物体”“删掉重复的卡片”这类话，说明对应的问题存在，contact_wrong / duplicated 必须判 true。"
    )
    lines.append(
        "最后给出最多 3 条具体的修改意见（fixes），优先针对得分最低的维度：改哪个元素、改成什么样（例如“把主图形放大到舞台左侧 60%，标签移到它右侧”），不要泛泛地说“更精致”，也不要写代码、变量名或像素级数值。"
    )
    lines.append(
        '只输出 JSON：{"findings": {"hero_missing": {"present": true/false, "evidence": "..."}, ...每一项...}, '
        '"scores": {"concept_visible": {"score": 1-5, "reason": "..."}, ...每一个维度...}, "compare": "...", "compare_reason": "...", "fixes": ["..."]}'
    )
    return "\n".join(lines)


def images(candidate, motion=None):
    out = [REFERENCE / "good-frames.jpg", REFERENCE / "bad-frames.jpg", Path(candidate)]
    if motion and Path(motion).exists():
        out.append(Path(motion))
    return out


def compare_prompt(shot):
    """Side by side, blind: two versions of the same shot that both passed correctness. Which one is better to watch?"""
    captions = " / ".join(str(c.get("zh") or "") for c in shot.get("captions") or [])
    return "\n".join(
        [
            "你是讲解视频的美术指导。下面是同一个镜头的两个版本，科学正确性都已经审过，不用再判断对错。请比较哪一版更好看、讲得更清楚。",
            "第一张图是版本 A 的关键帧，第二张是版本 A 的动作过程（如有）；之后是版本 B 的关键帧和动作过程（如有）。图的顺序是随机的，不代表先后。",
            f"镜头 {shot.get('id')} 的字幕：{captions}",
            "逐个维度比较（A 更好 / B 更好 / 差不多）："
            + "；".join(f"{k}（{name}）" for k, (_, name, _) in QUALITY.items()),
            "最后给出总体判断：哪一版更值得放进成片。只有在大多数重要维度上明显更好时才选它，否则写 same。",
            '只输出 JSON：{"by_dimension": {"concept_visible": "A|B|same", ...}, "better": "A|B|same", "reason": "..."}',
        ]
    )


def compare_result(raw, a_is):
    """Map a blind A/B answer back to version labels. a_is: which version was shown as A."""
    if not isinstance(raw, dict) or raw.get("better") not in ("A", "B", "same"):
        raise VideoError('comparison must return {"better": "A|B|same", ...}')
    other = {"A": a_is, "B": "other" if a_is == "current" else "current"}
    dims = raw.get("by_dimension") if isinstance(raw.get("by_dimension"), dict) else {}
    wins = {}
    for k, v in dims.items():
        if k in QUALITY and v in ("A", "B"):
            wins[other[v]] = wins.get(other[v], 0) + 1
    return {
        "better": other.get(raw["better"], "same"),
        "wins": wins,
        "reason": str(raw.get("reason") or ""),
    }


def normalize(raw):
    if not isinstance(raw, dict) or not isinstance(raw.get("findings"), dict):
        raise VideoError(
            'aesthetic review must return {"findings": {...}, "compare": ..., "fixes": [...]}'
        )
    findings = {}
    for key in CHECKS:
        row = raw["findings"].get(key)
        if not isinstance(row, dict) or not isinstance(row.get("present"), bool):
            raise VideoError(
                f"aesthetic review is missing the finding {key!r} (present true/false and evidence)"
            )
        evidence = str(row.get("evidence") or "").strip()
        findings[key] = {
            "present": row["present"] and len(evidence) >= 4,
            "evidence": evidence,
        }
    compare = (
        raw.get("compare")
        if raw.get("compare") in ("as_good", "slightly_worse", "clearly_worse")
        else "slightly_worse"
    )
    present = [k for k, v in findings.items() if v["present"]]
    severe = [k for k in present if k in SEVERE]
    failed = bool(severe) or len(present) >= 2 or compare == "clearly_worse"
    fixes = [str(f).strip() for f in raw.get("fixes") or [] if str(f).strip()][:3]
    blockers = []
    if failed:
        for key in severe or present or ["compare"]:
            evidence = (
                findings[key]["evidence"]
                if key in findings
                else str(raw.get("compare_reason") or "")
            )
            blockers.append(
                {
                    "rule": "aesthetic",
                    "check": key,
                    "seconds": None,
                    "evidence": f"{CHECKS.get(key, '明显不如范例帧。')} 看到的：{evidence}",
                }
            )
        if fixes:
            blockers.append(
                {
                    "rule": "aesthetic",
                    "check": "fixes",
                    "seconds": None,
                    "evidence": "修改意见：" + " / ".join(fixes),
                }
            )
    scores, reasons = {}, {}
    for key, row in (
        (raw.get("scores") or {}).items() if isinstance(raw.get("scores"), dict) else []
    ):
        value = row.get("score") if isinstance(row, dict) else row
        if key in QUALITY and isinstance(value, (int, float)) and 1 <= value <= 5:
            scores[key] = float(value)
            reasons[key] = (
                str(row.get("reason") or "").strip() if isinstance(row, dict) else ""
            )
    return {
        "pass": not failed,
        "present": present,
        "severe": severe,
        "compare": compare,
        "compare_reason": str(raw.get("compare_reason") or ""),
        "findings": findings,
        "fixes": fixes,
        "blockers": blockers,
        "scores": scores,
        "reasons": reasons,
        "quality": quality(scores),
    }


ORDER = {"as_good": 0, "slightly_worse": 1, "clearly_worse": 2}


def merge(looks):
    """Blind jury of normalized looks (replay 11-05: one luna look flipped pass/fail 21% of the time; per finding the two
    looks agreed 89% on hollow but 20% on hero_small and contact_wrong). A finding counts only when every judge raised it;
    the shot fails on a shared severe finding, two or more shared findings, or when all judges call it clearly worse.
    Findings only one judge raised are kept as disputed notes."""
    if len(looks) == 1:
        return looks[0]
    shared = [k for k in CHECKS if all(lx["findings"][k]["present"] for lx in looks)]
    severe = [k for k in shared if k in SEVERE]
    compare = min(
        (lx["compare"] for lx in looks), key=ORDER.get
    )  # the milder comparison
    failed = bool(severe) or len(shared) >= 2 or compare == "clearly_worse"
    first = looks[0]
    findings = {
        k: {
            "present": k in shared,
            "evidence": first["findings"][k]["evidence"]
            if k in shared
            else next(
                (
                    lx["findings"][k]["evidence"]
                    for lx in looks
                    if lx["findings"][k]["present"]
                ),
                first["findings"][k]["evidence"],
            ),
        }
        for k in CHECKS
    }
    fixes = (
        next((lx["fixes"] for lx in looks if not lx["pass"]), first["fixes"])
        if failed
        else []
    )
    disputed = sorted({k for lx in looks for k in lx["present"]} - set(shared))
    blockers = []
    if failed:
        # When the vote failed but no finding is shared, name what the judges did raise between them, so the author is
        # not told "something is wrong" without a target.
        for key in severe or shared or disputed or ["compare"]:
            evidence = (
                findings[key]["evidence"]
                if key in findings
                else str(first.get("compare_reason") or "")
            )
            blockers.append(
                {
                    "rule": "aesthetic",
                    "check": key,
                    "seconds": None,
                    "evidence": f"{CHECKS.get(key, '明显不如范例帧。')} 看到的：{evidence}",
                }
            )
        if fixes:
            blockers.append(
                {
                    "rule": "aesthetic",
                    "check": "fixes",
                    "seconds": None,
                    "evidence": "修改意见：" + " / ".join(fixes),
                }
            )
    scored = [lx for lx in looks if lx.get("quality")]
    scores = {
        k: sum(lx["scores"][k] for lx in scored if k in lx["scores"])
        / max(1, sum(k in lx["scores"] for lx in scored))
        for k in QUALITY
        if any(k in lx["scores"] for lx in scored)
    }
    reasons = {
        k: next(
            (
                lx["reasons"].get(k)
                for lx in sorted(scored, key=lambda lx: lx["scores"].get(k, 9))
                if lx["reasons"].get(k)
            ),
            "",
        )
        for k in scores
    }
    return {
        "pass": not failed,
        "present": shared,
        "severe": severe,
        "compare": compare,
        "compare_reason": first.get("compare_reason", ""),
        "findings": findings,
        "fixes": fixes,
        "blockers": blockers,
        "scores": scores,
        "reasons": reasons,
        "quality": quality(scores),
        "jury": {
            "size": len(looks),
            "judges_pass": [lx["pass"] for lx in looks],
            "disputed": disputed,
            "judge_means": [(lx.get("quality") or {}).get("mean") for lx in looks],
        },
    }
