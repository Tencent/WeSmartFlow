"""Contract-scoped visual review.

Design (see README): programmatic checks own layout; the image reviewer judges
only what this shot promised, on its real frames. Every blocker must cite a
rule; anything else is minor and cannot block. The reviewer first re-checks its
own previous blockers, so the target does not move between versions. No
absolute taste scores gate approval. Each shot has a fresh-review budget; when
it runs out the shot stops for a human decision instead of looping.
"""

from __future__ import annotations

import json
import re

import os as _os
import re as _re

from .... import VideoError

PROTOCOL = "shot-contract-review-v5"
PERCEPTION = ("light_sources", "shadows", "rays_and_arrows", "contacts_and_scale")

# 11-05 (admin: cap the iterations): v4 + smoke, 37 shots: 92% first passed correctness by the 5th review; 53% of all
# reviews came after the first pass. EXPLAINER_MAX_REVIEWS overrides.
MAX_FRESH_REVIEWS = int(_os.getenv("EXPLAINER_MAX_REVIEWS", "5"))
# Composition is scored, not blocked (11-06, admin): v6 bench kept 19 shots with issues, and "subject too small / large
# empty area / loose alignment" (hard_failure 7, 13, 15 as worded then) was the most frequent unresolved blocker. Those parts
# were removed from the clauses (indexes kept: stored reviews name rules by index); the aesthetic gate scores them
# (hierarchy, composition, density) and the quality score decides a polish round. A blocker that still argues composition
# is downgraded to a minor note (COMPOSITION_ONLY).
COMPOSITION_NOTE = (
    "主体大小、留白、空白区域、对齐、构图松紧不是硬性失败，不要写 blocker（可写 minor）：它们由美术审查的软质量分"
    "（构图平衡、主次层级、信息密度）判断，低分会让镜头打磨一轮。"
)

COMPOSITION_ONLY = _re.compile(
    r"(主体|主物体|图形|内容|元素|画面).{0,12}(偏小|太小|过小|明显小于|缩在|挤在|集中在)|(大片|大块|大面积|大半).{0,6}(空白|空着|留白|空置)|没有对齐|未对齐|构图松散|占.{0,6}舞台.{0,6}(不到|仅|只)"
)
# Added to the aesthetic standard's hard failures for shot review (indexes follow it).
EXTRA_HARD_FAILURES = [
    "成对记号画错：成对符号的左右或开闭方向反了、成对符号没有完整包住它界定的内容、符号笔画缺失或错位。",
    "主画面出现空的占位框或画到一半的元素，并持续 2 秒以上。",
    "一次性堆出：同一时刻（1 秒内）出现两个以上尚未讲到的新量标签或新公式，观众无法分辨各自的含义。",
    "动态过程中画面标出的量（坐标、长度、角度、面积等）只给符号不给当前数值，或数值不随图形实时变化、与图形不一致。",
    "公式与图形之间的引线绕远、交叉或穿过其他元素，或公式中的量与图形对应物颜色不一致，导致无法对应。",
    "文字的底块、描边、光晕或阴影盖住了线条或图形，使线条在文字处断开或图形被遮挡。",
    "公式排版错误：指数、下标或分式与主体分离（漂浮），或画面中出现 ^、_、\\frac 等程序写法。",
    "说明或结论与它说明的对象相隔太远或中间隔着别的元素，观众看不出它说的是哪个对象。",
    "动作过程（第二张图：整个镜头的等间隔帧）中：移动的物体没有落到它应到达的位置或容器内、标签或文字框与它标注的对象分离或怪异漂移、元素穿过标题或其他文字，或出现无动机的跳变。",
    "侧栏读数只是装饰：数值不对应画面里任何可见的变化或量。",
    "数量与算术自洽硬检查：画面元素的实际个数（线条数、打勾数、网格数、步骤条数）必须与画面读数和字幕完全一致（如画 5 条线不得标“4 条”、5 项全打勾不得标“4/5”）；画面出现的显式算式必须算术正确（不得出现加减乘除算错或同帧读数自相矛盾）；人数/规模/概率等量不得出现违背常识的符号或量级错误（如负人数）。",
    "箭头与因果方向核对：所有过程、流向与映射箭头必须与标注的因果或时间方向一致（例如 x_T→x_0 的逆过程箭头必须指向 x_0，不得画成反向箭头）。",
    "对照画面真实差异：左右/上下对比（如浅水与深水、改前与改后、两种方法对照）必须在所声明的对比维度上呈现肉眼可见的实质差异，不得把两个对比对象画得几乎相同。",
]
RULE = re.compile(r"^(must_see:\d+|hard_failure:\d+|science|timing)$")
STYLE_RULE = re.compile(r"^(hard_failure:\d+|consistency|repetition)$")


def _windows(items):
    from ..stages.session import WINDOW

    out = []
    for item in items:
        m = WINDOW.match(item)
        out.append([float(m.group(1)), float(m.group(2))] if m else None)
    return out if any(out) else None


def beat_frames(spec, states):
    """For each timed must_see item, the sampled seconds that fall inside its window."""
    windows = spec.get("must_see_windows") or []
    seconds = [
        st.get("seconds")
        for st in states or []
        if isinstance((st or {}).get("seconds"), (int, float))
    ]
    return [
        None if w is None else [t for t in seconds if w[0] - 0.05 <= t <= w[1] + 0.05]
        for w in windows
    ]


MAX_CONTRACT_ITEMS = 12

WINDOW_PREFIX = re.compile(
    r"^\s*(\d+(?:\.\d+)?)\s*[–\-~]\s*(\d+(?:\.\d+)?)\s*s?\s*[：:]\s*"
)
QUOTE_CHARS = "'’‘\"“”「」『』"


def _comma_parts(body):
    """Split on ，but never inside a quoted on-screen string ('…') — those commas are part of the text to draw."""
    out, buf, quote = [], "", ""
    for char in body:
        if quote:
            buf += char
            if char == quote:
                quote = ""
        elif char in QUOTE_CHARS:
            quote = char
            buf += char
        elif char == "，":
            if buf.strip():
                out.append(buf.strip())
            buf = ""
        else:
            buf += char
    if buf.strip():
        out.append(buf.strip())
    return out


def split_items(item, min_len=14, split_over=34):
    """One checkable requirement per must_see item.

    11-14 (admin: why do shots take 5–8 reviews): a beat sentence packs a whole picture into one item
    ("曲线旁一个小表…N=1到6时N³=…，2^N=…"), and the protocol asks the reviewer to answer every item but it only
    reports about two blockers a round. Measured over four topics: 8–26 sub-requirements per shot. Long items
    are split on their commas (quoted on-screen text stays whole, short fragments stay with the clause before
    them); every part keeps its "a–bs：" window, so timed judging is unchanged.
    """
    if len(item) < split_over:
        return [item]
    match = WINDOW_PREFIX.match(item)
    head = item[: match.end()] if match else ""
    body = item[match.end() :] if match else item
    parts = []
    for part in _comma_parts(body):
        if parts and len(part) < min_len:
            parts[-1] += "，" + part
        else:
            parts.append(part)
    return [head + part for part in parts]


def contract(shot, story, standard, facts=None):
    """Only what this shot promises. Other shots' jobs are named, not required."""
    items = [
        sub
        for part in re.split(r"[；;]", shot.get("must_see") or "")
        if part.strip()
        for sub in split_items(part.strip())
    ]
    # 11-16 rainbow2: thirteen items made the reviewer's JSON run past max_tokens, the answer came back
    # truncated ("length"), and the run was filed as a provider outage. Keep one review's checklist bounded:
    # past this many, the tail joins the last item instead of adding another row.
    if len(items) > MAX_CONTRACT_ITEMS:
        items = items[: MAX_CONTRACT_ITEMS - 1] + [
            "，".join(items[MAX_CONTRACT_ITEMS - 1 :])
        ]
    if not items:
        raise VideoError(
            "shot has no must_see; the story must state what this shot shows"
        )
    others = [
        {"shot_id": row["id"], "new_understanding": row.get("new_understanding", "")}
        for row in story["shots"]
        if row["id"] != shot["id"]
    ]
    bible = story.get("visual_bible", {})
    position = next(
        (i for i, row in enumerate(story["shots"]) if row["id"] == shot["id"]), 0
    )
    preceding = [
        {
            "shot_id": row["id"],
            "captions": [
                {k: c[k] for k in ("start", "end", "zh", "en") if k in c}
                for c in row.get("captions", [])[:8]
            ],
        }
        for row in story["shots"][max(0, position - 3) : position]
    ]
    return {
        "shot_id": shot["id"],
        "duration": shot["duration"],
        "story_function": shot.get("story_function"),
        "start_image": shot.get("start_image"),
        "end_image": shot.get("end_image"),
        "must_see": items,
        "reveal_at": shot.get("reveal_at"),
        "captions": shot.get("captions", []),
        # Timed beats (11-10): item i holds only in its window; None for contracts written before beats.
        "must_see_windows": _windows(items),
        "scientific_boundary": shot.get("scientific_boundary"),
        # What this shot is meant to teach and how the picture should show it (the learner check, v4 audit Q6).
        "teaches": {
            k: (shot.get("education") or {}).get(k)
            for k in ("explanation", "visual_evidence")
        }
        if (shot.get("education") or {}).get("explanation")
        else None,
        "visual_identity": {
            key: bible.get(key) for key in ("palette", "recurring_objects")
        },
        "hard_failures": list(standard["hard_failures"]) + EXTRA_HARD_FAILURES,
        "covered_by_other_shots": others,
        "preceding_visible_context": {
            "shots": preceding,
            "scope": "preceding visible script for continuity, not proof the earlier shots were rendered correctly; cross-shot validation remains required",
        },
        "verified_facts": [
            {
                "id": fid,
                "claim": (facts or {}).get(fid, {}).get("claim"),
                "limitations": (facts or {}).get(fid, {}).get("limitations"),
            }
            for fid in shot.get("fact_ids") or []
            if fid in (facts or {})
        ],
        # The rest of the film's verified facts: a caption often rests on a fact the script linked to another shot
        # (vla 11-05: 44 science blockers, several "verified_facts is empty / does not support" while another shot's fact did).
        "other_verified_facts": [
            {"id": fid, "claim": f.get("claim"), "limitations": f.get("limitations")}
            for fid, f in (facts or {}).items()
            if fid not in (shot.get("fact_ids") or []) and isinstance(f, dict)
        ],
    }


def text_by_frame(states):
    """What the renderer actually drew as text at each sampled frame.

    Readers misread small captions in contact sheets; caption timing is a
    recorded fact, so it is given rather than inferred from pixels.
    """
    rows = []
    for state in states or []:
        labels = state.get("labels") or []
        fading = [
            lx
            for lx in labels
            if lx.get("role") == "caption" and 0 < lx.get("alpha", 1) < 0.15
        ]
        rows.append(
            {
                "seconds": state.get("seconds"),
                "caption": " / ".join(
                    lx["text"]
                    for lx in labels
                    if lx.get("role") == "caption" and lx.get("alpha", 1) >= 0.15
                )
                or None,
                "scene_labels": [
                    lx["text"]
                    for lx in labels
                    if lx.get("role") != "caption" and lx.get("alpha", 1) >= 0.15
                ],
            }
        )
        if fading:
            # Sampled just after its start: still fading in, so it is on schedule.
            rows[-1]["caption_fading_in"] = " / ".join(lx["text"] for lx in fading)
        if state.get("key_frame"):
            rows[-1]["key_frame"] = state["key_frame"]
    return rows


def prompt(spec, previous_blockers, states, held=None):
    lines = [
        "先看图、后判断：先在 perception 里只描述画面里实际看到的东西（位置用左/中/右、上/下），不要根据合同或数值推测画面。然后再按合同判断。",
        "输出必须包含非空的 observations 字符串数组。逐条写出实际帧的秒数及可见对象、动作或读数。即使 perception 已填写，也要单独填写 observations。",
        "你是这一镜的独立视觉审片。只看附图（按时间排列的实际帧）与下面的镜头合同。版面重叠、越界、字号、半透明文字已由程序检查，除非严重影响理解，不必重复。",
        "只按本镜合同判断：must_see 是否在画面中真正可见、时间是否对；画面有无科学错误；字幕所说的可见现象在其字幕时段内是否真的出现；是否出现美学硬性失败。",
        "不要要求本镜展示属于其他镜头的内容（见 covered_by_other_shots）。开场或提问镜头不需要解释机制。",
        "必须单独回答物理与空间一致性：光源方向与影子方位是否相符（影子落在背离光源的一侧并连着投影物体）、光线/箭头的起点终点是否合理、物体是否落在支撑面上、比较对象是否同尺度。"
        # Replay 11-05: a line-drawn robot arm pushed into a cup was passed as "示意图" (vla s8); judge by what is drawn, not how.
        "按画的是什么来判断，不按画风：画面里有占据体积、能与其他物体接触的实体，哪怕只是线稿或扁平图标，看得出来的接触、穿透、悬空、尺度不一致都是 science blocker。"
        "只有没有实体、仅承载信息的示意元素之间的小间隙、贴边、箭头擦过别的元素不是科学错误（至多 minor）；整镜只有这类元素时写“示意图，不适用”并判 consistent:true。只有比较对象明确标为同尺度却明显不同尺度才算。成片里看不出来的差别（约 12 px 以内的间隙或重叠）一律不算。",
        "必须单独回答观众结论（viewer_takeaway）：只依据字幕与画面（观众看不到 scientific_boundary、事实卡等幕后说明），写出观众看完本镜会相信什么，再对照 verified_facts、other_verified_facts（全片其他已核实事实）及其 limitations 判断是否正确。若观众结论是错的、夸大的，或漏掉了使它成立的必要条件（例如只在特定定义/运算/条件下才成立却未在画面或字幕中交代），就判 correct:false，这是 science blocker。幕后说明里写了不算交代。",
        "不把每条limitations都机械变成每镜必填字幕：先判断该限制是否适用于当前可见例子、遗漏是否会改变观众结论，并说明具体误解。"
        "preceding_visible_context是前镜可见字幕的计划上下文，已在前文建立的条件可延续，不要求每镜重复讲解；"
        "前镜尚未实际渲染时不能据此宣称全片已有可见证据，应把待跨镜核实的事项明确记录，不将隐藏备注或未来镜头当作已解释。"
        "若仍缺必要条件，指出应在何处一次交代，不为每镜堆长限定语。",
        # 11-09: a subtitle fix reasoned "per f1: fx is the slope in the x=a plane", reversing what f1 itself said, and the
        # science check then restated the reversal as evidence. Quoting, not paraphrasing, keeps that from passing.
        "引用事实卡时必须逐字复制 claim 与 limitations 的原文，不要改写、不要用你自己的话复述定义。若你认为事实卡本身与画面或字幕矛盾，写“事实卡与画面冲突：<卡 id> 原文是……，而画面是……”，把它当 blocker；不要替事实卡下新结论，也不要按你的理解把事实卡改说一遍。",
        "必须单独回答新手能否跟上（learner）：设想一位第一次学这个主题、只看这一镜画面和字幕的观众。合同 teaches 写了本镜要讲的那一步：他能不能跟上这一步？"
        "如果关键的那一步只写在字幕、公式或读数里，画面没有演示它（例如数字在变而图形没变、直接给出结果而没有画出得到结果的过程），判 can_follow:false，并写出缺的是哪一步、画面应该演示什么。合同没有 teaches（开场、提问、结尾镜头）时判 true。",
        # Smoke v5 11-05: s3 was blocked twice as science for not showing the expansion step that teaches asks for.
        COMPOSITION_NOTE,
        "science 只用于内容本身错了：画面或字幕里的科学错误、夸大、数字不自洽、观众会得到错误结论。画面没有演示出 teaches 要求的某一步（跳步、只给结果、缺少中间过程），写在 learner 里（can_follow:false），不要记成 science。",
        "每条问题必须给 severity：blocker 或 minor。blocker 必须给 rule，只能是 must_see:<序号>、hard_failure:<序号>、science、timing 之一，并写出当前帧中可见的证据与秒数。其余一切（构图偏好、层级、润色、额外解释）都是 minor，不能阻塞。",
        "每条 blocker 还要写 fix_in：picture（要改画面）或 captions（问题出在字幕措辞、字幕里的数字或事实本身，改画面解决不了）。",
        # Replay 11-05: kakeya s4's animated "重叠长度 358 单位" was blocked 7 times for having no fact card.
        "硬性失败中“数量没有来源”只针对关于现实世界的数字（年份、百分比、基准成绩、价格、人数、参数量等），“来源”指已核实的事实卡（verified_facts、other_verified_facts）：这类数字与某张事实卡一致即视为有来源，不要求在画面上写出处、日期或机构；与事实卡不一致或找不到对应事实卡才算。"
        "图形自己的演示量（按动画算出的坐标、长度、面积、格数、示意单位、例子里的数值）不需要事实卡，只要求与图形一致。",
        # Replay 11-05: harness s1 passed once with 3.5k / 292k / 70× because 70× matched its fact card.
        "同屏或同一字幕里的数字之间的倍数、差值、百分比、总和必须自洽（例如两个数实际相差 5 倍，就不能写 4×）；即使每个数字都与事实卡一致也要核算。不自洽是 science blocker，fix_in 为 captions。",
        "逐帧核对三类高发硬错：(1) 实际数清画面里的元素个数（线、点、格、打勾、卡片数），核对是否与标注计数/字幕一致，并亲手复算画面上出现的显式算式与同屏读数（加减乘除、百分比、正负号）；(2) 检查所有过程/流向箭头的实际指向是否与文字/公式方向一致（不得画反）；(3) 若画面做左右/上下对照，确认两个对比对象在被对比的维度上确实画出了可见差异。以上任意一项不符均为 blocker，rule 一律写 science。",
        "镜头合同：" + json.dumps(spec, ensure_ascii=False),
        f"must_see 共 {len(spec['must_see'])} 条，必须逐条各回答一次（index 0 到 {len(spec['must_see']) - 1}），不要合并："
        + "；".join(f"{i}. {item}" for i, item in enumerate(spec["must_see"])),
        *(
            [
                (
                    "本镜合同是按时间排开的画面节拍（一镜是几个画面，不是一张图）。每条 must_see 开头的“a–bs”是它的时段：只用落在这个时段里的帧判它的 visible，"
                    "它在别的时段看不到不算缺失，别的时段的画面也不能拿来否定它；start_image 就是第 0 条、end_image 就是最后一条，不要另外再判一次。各条可用的帧（秒）："
                    + "；".join(
                        f"{i}: {fr if fr else '该时段没有抽样帧——按最接近的帧与动作条判断，并在 evidence 里写明“该时段无抽样帧”'}"
                        for i, fr in enumerate(beat_frames(spec, states))
                        if fr is not None
                    )
                    + "。一条 must_see 的 blocker 必须给出它时段内的秒数作为证据。"
                )
            ]
            if spec.get("must_see_windows")
            else []
        ),
        "程序记录的每个抽样帧实际绘制的文字（字幕与标签是否在屏，以此为准，不要从缩略图猜字幕）："
        + json.dumps(text_by_frame(states), ensure_ascii=False),
        *(
            [
                "附图每一帧都是作者在源码中声明的关键时刻，key_frame 写明这一刻应完整呈现什么（程序已确认这些时刻没有处于淡入淡出中的文字）。逐帧核对画面是否真的呈现了所声明的内容；声明与画面不符时，按对应的 must_see 或 timing 判断。"
            ]
            if any((st or {}).get("key_frame") for st in states or [])
            else []
        ),
        "字幕由系统绘制，开始时约 0.2 秒淡入、结束时淡出：抽样帧落在字幕开始后 0.5 秒内时字幕可能还很淡（见 caption_fading_in），这是按时出现，不是 timing 问题；只有字幕开始 0.5 秒后仍不在屏才算 timing 问题。",
        "绘图实际状态（抽样，仅作参考；几何以画面为准）："
        + json.dumps(
            [
                {k: v for k, v in (st or {}).items() if k != "labels"}
                for st in (states or [])
            ],
            ensure_ascii=False,
        )[:6000],
    ]
    if spec.get("storyboard"):
        lines.append(
            "本镜按已审分镜（合同中的 storyboard）实现。若节拍有 invariant，教学验收以其生成的 must_see 为准，see 中无教学含义的左右摆放或围圈造型可调整；科学关系、数量和必要条件不可删。若有 visual_states，必须看其 complete_at 后的实际帧：承诺的关系是否完整可见、clear 中的旧图是否已退出、focus 是否可追踪；只写计划不能证明完成。画面与分镜明显不符并影响理解时，按对应 must_see 或 timing 判 blocker；细节上的合理调整不算。无需公式或实时数值的镜头不要额外要求它们。"
        )
        lines.append(
            "如果分镜用可见轨迹解释物体运动，对照动作帧和完成帧，确认每条路径的起点、终点和方向分别对应同一个物体的实际位置。"
            "比例通过只验证长度。轨迹落在其他位置或指向其他物体时，按对应 must_see 报 blocker，并标出哪一帧、哪条路径与哪个物体对不上。"
        )
    if previous_blockers:
        lines.append(
            "需要复查的 blocker（按序号；rule 为 admin 的来自人工审核员对成片的逐帧意见，其余是你上一次提出的）："
            + json.dumps(previous_blockers, ensure_ascii=False)
        )
        lines.append(
            "人工审核员的意见必须在当前画面中确认已经改正才能判 fixed；无法确认时判 still_present。"
        )
        lines.append(
            "先逐条判断它们在当前版本是 fixed 还是 still_present，并给出当前帧证据；若上次的判断与程序记录或当前画面不符，应判为 fixed 并说明上次看错。只有当新问题是这次修改造成的、或属于 science / 硬性失败时，才可以新增 blocker。"
        )
    held = [row for row in (held or []) if row.get("evidence")][:8]
    if held:
        # 11-14: a fixed requirement dropped out of the next review, so fixing B silently broke A and nobody
        # saw it for several versions (pnp2 s5: the third flow box came back after being fixed, six versions on).
        lines.append(
            "上一版已经做到、这一版必须仍然成立的条目（回归 = 同一个问题又出现，按它原来的 rule 记 blocker，"
            "不要降成 minor）：" + json.dumps(held, ensure_ascii=False)
        )
    lines.append(
        '只返回 JSON：{"perception":{"light_sources":"光源在哪里、朝哪个方向","shadows":"影子在哪里、相对投影物体和光源在哪一侧、是否连着物体","rays_and_arrows":"每条光线/箭头从哪里到哪里","contacts_and_scale":"物体是否落在支撑面上、比较对象是否同尺度；抓取/夹持/连接时，抓的部件（手、末端、钩、连线端点）是否真的接触并包住被抓物体（不是停在旁边或空处）；有没有一个物体的部件穿过另一个物体的身体"},"observations":["逐条写实际帧的秒数与可见画面证据"],"physical_consistency":{"consistent":true/false,"evidence":"逐项说明光源、影子、光线箭头、接触与尺度。抓的部件没碰到它要抓的物体、或一个物体的部件穿过另一个物体本体，都判 consistent=false"},"viewer_takeaway":{"belief":"观众只看画面与字幕会相信什么","correct":true/false,"evidence":"对照哪条事实、缺了什么条件","fix_in":"correct 为 false 时写 captions（字幕措辞或事实要改）或 picture（画面让人误解）"},"learner":{"can_follow":true/false,"missing_step":"缺哪一步、画面该演示什么（can_follow 为 true 时写“无”）"},"must_see":[{"index":序号,"visible":true/false,"seconds":"出现时段","evidence":"..."}],"accepted_issues":[{"kind":"程序放行的问题类型（只在这些问题存在时必填）","why":"为什么在图上可以接受"}],'
        '"previous_blockers":[{"index":序号,"status":"fixed|still_present","evidence":"..."}],'
        '"issues":[{"severity":"blocker|minor","rule":"must_see:0|hard_failure:1|science|timing","fix_in":"picture|captions","seconds":"...","evidence":"..."}],"pass":true/false}'
    )
    return "\n".join(lines)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def normalize(verdict, spec, previous_blockers, waived=None):
    """Validate shape, then derive pass from rules instead of trusting the flag.

    Blockers that cite no valid rule are kept as minor notes (recorded as
    downgraded) rather than causing a re-review.
    """
    if not isinstance(verdict, dict):
        raise VideoError("shot review must be a JSON object")
    perception = verdict.get("perception")
    if not isinstance(perception, dict) or not all(
        _text(perception.get(key)) for key in PERCEPTION
    ):
        raise VideoError(
            "shot review must first describe perception: " + ", ".join(PERCEPTION)
        )
    observations = verdict.get("observations")
    if (
        not isinstance(observations, list)
        or not observations
        or not all(_text(x) for x in observations)
    ):
        raise VideoError("shot review needs concrete image observations")
    physics = verdict.get("physical_consistency")
    if (
        not isinstance(physics, dict)
        or type(physics.get("consistent")) is not bool
        or not _text(physics.get("evidence"))
    ):
        raise VideoError("shot review must answer physical_consistency with evidence")
    takeaway = verdict.get("viewer_takeaway")
    if (
        not isinstance(takeaway, dict)
        or type(takeaway.get("correct")) is not bool
        or not _text(takeaway.get("belief"))
        or not _text(takeaway.get("evidence"))
    ):
        raise VideoError(
            "shot review must answer viewer_takeaway {belief, correct, evidence}"
        )
    rows = {}
    for row in verdict.get("must_see") or []:
        if (
            isinstance(row, dict)
            and isinstance(row.get("index"), int)
            and type(row.get("visible")) is bool
        ):
            rows[row["index"]] = row
    if set(rows) != set(range(len(spec["must_see"]))):
        raise VideoError("shot review must answer every must_see item by index")
    status = {}
    for row in verdict.get("previous_blockers") or []:
        if (
            isinstance(row, dict)
            and isinstance(row.get("index"), int)
            and row.get("status") in ("fixed", "still_present")
        ):
            status[row["index"]] = row
    # 11-16: a reviewer that answers with an index that does not exist (it invented 9 for a 3-item list) used to
    # fall into the mismatch branch and then crash at previous_blockers[index] -> IndexError -> "reviewer
    # unavailable". Drop out-of-range answers first; they carry no information either way.
    status = {
        index: row
        for index, row in status.items()
        if 0 <= index < len(previous_blockers)
    }
    if set(status) != set(range(len(previous_blockers))):
        # 11-15 average: the reviewer answered 9 of 10 items, normalize refused, review_preview retried the same
        # call six times and the run died on a bookkeeping gap. A missing answer is not a pass: treat it as
        # "still_present" (the shot stays blocked, the note stays open) and record that it went unanswered.
        missing = [i for i in range(len(previous_blockers)) if i not in status]
        for index in missing:
            status[index] = {
                "index": index,
                "status": "still_present",
                "evidence": "the reviewer did not answer this item; counted as not confirmed",
            }
        verdict["previous_blockers_unanswered"] = missing
    blockers, minor, downgraded = [], [], []
    for row in verdict.get("issues") or []:
        if not isinstance(row, dict) or not _text(row.get("evidence")):
            continue
        item = {
            "rule": row.get("rule"),
            "seconds": row.get("seconds"),
            "evidence": row["evidence"].strip(),
        }
        if row.get("fix_in") in ("picture", "captions"):
            item["fix_in"] = row["fix_in"]
        if row.get("severity") == "blocker":
            rule = str(row.get("rule") or "")
            valid = bool(RULE.match(rule))
            if valid and ":" in rule:
                kind, index = rule.split(":")
                limit = (
                    len(spec["must_see"])
                    if kind == "must_see"
                    else len(spec["hard_failures"])
                )
                valid = int(index) < limit
            if (
                valid
                and rule.startswith("hard_failure:")
                and COMPOSITION_ONLY.search(item["evidence"])
                and not _re.search(
                    r"遮|重叠|盖住|穿过|错|不一致|没有来源", item["evidence"]
                )
            ):
                item["to_quality"] = True
                valid = False
            (blockers if valid else downgraded).append(item)
        else:
            minor.append(item)
    # A science blocker that is really "the step teaches asks for is not shown" goes to the learner check, which blocks once
    # per shot (stages/tools/review.py) instead of on every review.
    learner_in = (
        verdict.get("learner") if isinstance(verdict.get("learner"), dict) else {}
    )
    moved = [
        b
        for b in blockers
        if b["rule"] == "science" and "teaches" in b["evidence"] and takeaway["correct"]
    ]
    if moved:
        blockers = [b for b in blockers if b not in moved]
        verdict = {
            **verdict,
            "learner": {
                "can_follow": False,
                "missing_step": "；".join(
                    filter(
                        None,
                        [
                            str(learner_in.get("missing_step") or "").strip()
                            if learner_in.get("can_follow") is False
                            else ""
                        ]
                        + [b["evidence"] for b in moved],
                    )
                ),
            },
        }
    if not physics["consistent"] and not any(b["rule"] == "science" for b in blockers):
        blockers.append(
            {
                "rule": "science",
                "seconds": None,
                "physics": True,
                "fix_in": "picture",
                "evidence": physics["evidence"].strip(),
            }
        )
    if not takeaway["correct"] and not any(
        b["rule"] == "science" and b.get("viewer") for b in blockers
    ):
        item = {
            "rule": "science",
            "seconds": None,
            "viewer": True,
            "evidence": (
                "观众会相信："
                + takeaway["belief"].strip()
                + "——"
                + takeaway["evidence"].strip()
            ),
        }
        if takeaway.get("fix_in") in ("picture", "captions"):
            item["fix_in"] = takeaway["fix_in"]
        blockers.append(item)
    for index, row in rows.items():
        if not row["visible"] and not any(
            b["rule"] == f"must_see:{index}" for b in blockers
        ):
            blockers.append(
                {
                    "rule": f"must_see:{index}",
                    "seconds": row.get("seconds"),
                    "evidence": (row.get("evidence") or "Not visible.").strip(),
                }
            )
    for index, row in status.items():
        if row["status"] == "still_present":
            prior = previous_blockers[index]
            # The reviewer may also restate it as a new issue; keep one copy.
            if any(
                b["rule"] == prior.get("rule") and not b.get("carried_over")
                for b in blockers
            ):
                continue
            blockers.append(
                {
                    "rule": prior.get("rule"),
                    "seconds": row.get("seconds"),
                    "carried_over": True,
                    "prior_index": index,
                    "evidence": (
                        row.get("evidence") or prior.get("evidence", "")
                    ).strip(),
                }
            )
    learner = (
        verdict.get("learner")
        if isinstance(verdict.get("learner"), dict)
        and type(verdict["learner"].get("can_follow")) is bool
        else None
    )
    derived = not blockers
    # 11-11（管理员）: 程序把某些版面问题放行时，结论必须逐条说明"为什么可以接受"，否则等于默认通过。
    # 统计：1138 次放行里审片员一次都没否决过，成片里字被线压住、图压进字幕带都是这么出去的。
    accepted = []
    wanted = {str(k) for k in (waived or []) if k}
    if wanted:
        rows_in = verdict.get("accepted_issues")
        for row in rows_in if isinstance(rows_in, list) else []:
            if (
                isinstance(row, dict)
                and str(row.get("kind")) in wanted
                and _text(row.get("why"))
            ):
                accepted.append({"kind": str(row["kind"]), "why": row["why"]})
        missing = wanted - {row["kind"] for row in accepted}
        if derived and missing:
            raise VideoError(
                "程序放行了这些版面问题，你的结论必须逐条说明为什么可以接受"
                "（accepted_issues: [{kind, why}]），或者把它写成 blocker 否决："
                + "、".join(sorted(missing))
            )
    return {
        "protocol": PROTOCOL,
        "pass": derived,
        "learner": learner,
        "reviewer_pass_claim": verdict.get("pass"),
        "perception": {key: perception[key] for key in PERCEPTION},
        "observations": observations,
        "physical_consistency": physics,
        "viewer_takeaway": takeaway,
        "must_see": [rows[i] for i in sorted(rows)],
        "previous_blockers": [status[i] for i in sorted(status)],
        "previous_blockers_unanswered": verdict.get("previous_blockers_unanswered")
        or [],
        "blockers": blockers,
        "minor": minor + downgraded,
        "downgraded_blockers": len(downgraded),
        **({"rerouted_to_learner": len(moved)} if moved else {}),
        **({"accepted_issues": accepted} if wanted else {}),
    }


# ── Blind jury (replay 11-05: the same request reviewed twice flipped pass/fail 18% of the time) ──
# Independent judges review the same request without seeing each other. Pass/fail is the judges' majority; two judges
# who disagree get a third. Rule names are not compared for the decision: judges often file one problem under different
# rules (vla s1: "cards missing at 1 s" as timing by one judge, must_see:0 by another). When the majority fails, the
# failing judges' blockers are kept (each category once, with how many judges raised it); when it passes, the dissent
# is kept as disputed minor notes for the author and the admin.


def jury_size():
    import os

    return max(1, int(os.getenv("EXPLAINER_REVIEW_JURY", "1")))


def _key(b):
    if b.get("carried_over") and b.get("prior_index") is not None:
        return f"prior:{b['prior_index']}"
    rule = str(b.get("rule") or "other")
    return "science:viewer" if rule == "science" and b.get("viewer") else rule


def needs_tiebreak(verdicts, spec=None):
    """Two judges with opposite outcomes: a third decides."""
    return len(verdicts) == 2 and verdicts[0]["pass"] != verdicts[1]["pass"]


def merge(verdicts, spec, previous_blockers):
    """One verdict from several normalized ones (same protocol)."""
    if len(verdicts) == 1:
        return verdicts[0]
    import collections

    failing = [v for v in verdicts if not v["pass"]]
    passing = [v for v in verdicts if v["pass"]]
    failed = len(failing) > len(passing)
    votes = collections.Counter(
        k for v in verdicts for k in {_key(b) for b in v.get("blockers") or []}
    )
    blockers = []
    if failed:
        seen = set()
        for v in failing:
            for b in v.get("blockers") or []:
                k = _key(b)
                if k in seen:
                    continue
                seen.add(k)
                blockers.append({**b, "votes": votes[k]})
        blockers.sort(key=lambda b: -b["votes"])
    disputed = (
        []
        if failed
        else [
            {**b, "disputed": True, "votes": votes[_key(b)]}
            for v in failing
            for b in (v.get("blockers") or [])[:3]
        ]
    )
    keys = {_key(b) for b in blockers}
    side = failing if failed else passing
    status = []
    for i in range(len(previous_blockers)):
        still = f"prior:{i}" in keys or (
            failed
            and any(
                r.get("index") == i and r["status"] == "still_present"
                for v in failing
                for r in v["previous_blockers"]
            )
        )
        row = next(
            (
                r
                for v in verdicts
                for r in v["previous_blockers"]
                if r.get("index") == i and (r["status"] == "still_present") == still
            ),
            {"index": i, "evidence": ""},
        )
        status.append({**row, "status": "still_present" if still else "fixed"})
    must = []
    for i in range(len(spec["must_see"])):
        hidden = f"must_see:{i}" in keys
        must.append(
            next(
                (
                    r
                    for v in verdicts
                    for r in v["must_see"]
                    if r["index"] == i and r["visible"] == (not hidden)
                ),
                next(r for r in side[0]["must_see"] if r["index"] == i),
            )
        )

    def majority(field, flag, bad):
        n = sum((v.get(field) or {}).get(flag) is bad for v in verdicts)
        decided = n * 2 > len(verdicts)
        return next(
            (
                v.get(field)
                for v in verdicts
                if ((v.get(field) or {}).get(flag) is bad) == decided
            ),
            verdicts[0].get(field),
        )

    first = side[0]
    # Each passing judge has signed the renderer's soft findings in normalize.
    # Keep those signatures when merging; dropping them loses the reason for
    # accepting the preview and makes a cached pass fail its own waiver check.
    accepted = {}
    for index, judge in enumerate(verdicts):
        if not judge.get("pass"):
            continue
        for issue in judge.get("accepted_issues") or []:
            kind = issue["kind"]
            row = accepted.setdefault(
                kind, {"kind": kind, "why": issue["why"], "judges": []}
            )
            row["judges"].append(index)
    return {
        "protocol": PROTOCOL,
        "pass": not failed,
        "learner": majority("learner", "can_follow", False)
        if any(v.get("learner") for v in verdicts)
        else None,
        "reviewer_pass_claim": [v.get("reviewer_pass_claim") for v in verdicts],
        "perception": first["perception"],
        "observations": first["observations"],
        "physical_consistency": majority("physical_consistency", "consistent", False),
        "viewer_takeaway": majority("viewer_takeaway", "correct", False),
        "must_see": must,
        "previous_blockers": status,
        "blockers": blockers,
        "accepted_issues": list(accepted.values()),
        "minor": list(first.get("minor") or []) + disputed,
        "downgraded_blockers": sum(v.get("downgraded_blockers", 0) for v in verdicts),
        "jury": {
            "size": len(verdicts),
            "judges_pass": [v["pass"] for v in verdicts],
            "votes": dict(votes),
            "unanimous": len(failing) in (0, len(verdicts)),
        },
    }


def style_prompt(standard, story, selected):
    return "\n".join(
        [
            "独立跨镜一致性审核。附图是代表镜头的实际联系表，顺序见下。只判断跨镜是否一致：配色语义、字体层级、线宽、同一物体/角色的造型与比例、空间方位，以及贯穿全片的例子（同一组数值、同一个对象）是否在某一镜无故换成别的数值（字幕没有交代换了例子）。不要重审单镜内容。",
            "每条问题给 severity。blocker 的 rule 只能是 consistency 或 hard_failure:<序号>，并指出哪个镜头、哪里不一致。其余为 minor。",
            "硬性失败：" + json.dumps(standard["hard_failures"], ensure_ascii=False),
            "“数量没有来源”只针对现实世界的数字，指与已核实事实卡不一致或找不到对应事实卡；不要求画面写出处或日期；图形自己的演示量不需要事实卡。单镜内容已经逐镜审过，跨镜审查不要重复单镜问题。",
            "视觉圣经："
            + json.dumps(story.get("visual_bible", {}), ensure_ascii=False),
            "联系表顺序：" + json.dumps(selected, ensure_ascii=False),
            *(
                [
                    "整片还要检查重复：两个或更多镜头用了几乎相同的构图和物体（同一组物体摆成同样的关系、同一组卡片），而后一镜没有在画面上带来新信息（新的对象、新的关系、新的变化）。"
                    '这种情况记为 rule "repetition" 的 blocker，指出是哪几镜、后一镜应该画什么新东西。'
                ]
                if len(selected) > 3
                else []
            ),
            '只返回 JSON：{"observations":[...],"issues":[{"shot_id":"...","severity":"blocker|minor","rule":"consistency|hard_failure:0","evidence":"..."}],"pass":true/false}',
        ]
    )


def normalize_style(verdict, selected, standard):
    if not isinstance(verdict, dict):
        raise VideoError("style review must be a JSON object")
    observations = verdict.get("observations")
    if (
        not isinstance(observations, list)
        or not observations
        or not all(_text(x) for x in observations)
    ):
        raise VideoError("style review needs concrete cross-shot observations")
    blockers, minor = [], []
    for row in verdict.get("issues") or []:
        if not isinstance(row, dict) or not _text(row.get("evidence")):
            continue
        item = {
            "shot_id": row.get("shot_id"),
            "rule": row.get("rule"),
            "evidence": row["evidence"].strip(),
        }
        rule = str(row.get("rule") or "")
        valid = (
            row.get("severity") == "blocker"
            and row.get("shot_id") in selected
            and bool(STYLE_RULE.match(rule))
        )
        if valid and rule.startswith("hard_failure:"):
            valid = int(rule.split(":")[1]) < len(standard["hard_failures"])
        (blockers if valid else minor).append(item)
    return {
        "protocol": PROTOCOL,
        "pass": not blockers,
        "reviewer_pass_claim": verdict.get("pass"),
        "observations": observations,
        "blockers": blockers,
        "minor": minor,
    }


def check_style(review):
    if (
        not isinstance(review, dict)
        or review.get("protocol") != PROTOCOL
        or type(review.get("pass")) is not bool
    ):
        raise VideoError("cross-shot review missing or from an older protocol")
    if review["pass"] and review.get("blockers"):
        raise VideoError("cross-shot review cannot pass with blockers")
    return review


STATED_POINTS = ("definition", "status")


def explained_shots(story, point_types=None):
    """Shots that teach a must_cover claim: there the viewer must also see why it holds.
    Definition and status/history points (as classified by the script's learner test) are
    stated, not derived, so the shots that only teach those are not asked for a why."""
    types = point_types or {}
    return sorted(
        {
            sid
            for pid, ids in (story.get("coverage") or {}).items()
            if isinstance(ids, list) and types.get(pid) not in STATED_POINTS
            for sid in ids
        }
    )


def viewer_prompt(story, facts, point_types=None):
    """Whole-film viewer test: what will someone believe after watching, and do they know why?"""
    shots = [
        {
            "shot_id": row["id"],
            "captions": [c.get("zh") for c in row.get("captions", [])],
            "facts": [
                {
                    "claim": facts.get(f, {}).get("claim"),
                    "limitations": facts.get(f, {}).get("limitations"),
                }
                for f in row.get("fact_ids") or []
                if f in facts
            ],
        }
        for row in story["shots"]
    ]
    return "\n".join(
        [
            "你是一位第一次看这部科普短片的观众兼科学编辑。附图是全片各镜头按顺序的实际联系表；下面是每镜的字幕与该镜依据的已核实事实（含限制条件）。",
            "只依据画面与字幕（观众看不到任何幕后说明），逐镜写出观众会形成的结论，再判断它是否正确：错误、夸大、或漏掉使其成立的必要条件，都算不正确。",
            "只把“会让观众得到错误认识”的问题判为 blocker；措辞、节奏、美观都不算。",
            "科普需要简化：片中没有说成“总是/一定/唯一”的常见情形（例如“通常从随机解开始”“换种子结果可能不同”）、用一个代表性例子说明一般机制，都不算错误；"
            "只有观众会据此得出与事实相反的结论，或片中把有条件成立的事说成无条件成立时，才判 blocker。开场设问、引出问题的镜头不要求说明“为什么”。",
            "对讲授核心知识点的镜头（"
            + json.dumps(explained_shots(story, point_types), ensure_ascii=False)
            + "）还要回答：观众只看画面与字幕，能说出“为什么”吗？写出观众会给的理由（reason）；"
            "若只能复述结论、只能说“因为片子这么说”，或推理跳了一步（符号与图形没对上、一个例子就宣布普遍成立），判 why_shown:false。",
            "镜头与事实：" + json.dumps(shots, ensure_ascii=False),
            '只返回 JSON：{"takeaways":[{"shot_id":"...","belief":"观众会相信什么","correct":true/false,"reason":"观众会说出的理由（没有就写“无”）","why_shown":true/false,"evidence":"对照哪条事实、缺了什么"}],"pass":true/false}',
        ]
    )


def normalize_viewer(verdict, shot_ids, explain=()):
    if not isinstance(verdict, dict) or not isinstance(verdict.get("takeaways"), list):
        raise VideoError("viewer review must return takeaways for every shot")
    rows = {
        row.get("shot_id"): row for row in verdict["takeaways"] if isinstance(row, dict)
    }
    missing = [sid for sid in shot_ids if sid not in rows]
    if missing:
        raise VideoError(
            "viewer review must give a takeaway for every shot; missing: "
            + ", ".join(missing)
        )
    for sid in shot_ids:
        row = rows[sid]
        if type(row.get("correct")) is not bool or not _text(row.get("belief")):
            raise VideoError(
                f"viewer review takeaway for {sid} needs belief and boolean correct"
            )
    blockers = [
        {
            "shot_id": sid,
            "rule": "viewer",
            "evidence": "观众会相信："
            + rows[sid]["belief"].strip()
            + "——"
            + str(rows[sid].get("evidence") or "").strip(),
        }
        for sid in shot_ids
        if not rows[sid]["correct"]
    ]
    # A core point stated without a visible reason is an explanation gap, not a pass.
    blockers += [
        {
            "shot_id": sid,
            "rule": "why",
            "evidence": "观众说不出为什么："
            + rows[sid]["belief"].strip()
            + "——观众的理由："
            + str(rows[sid].get("reason") or "无").strip()
            + "；"
            + str(rows[sid].get("evidence") or "").strip(),
        }
        for sid in shot_ids
        if sid in set(explain)
        and rows[sid]["correct"]
        and rows[sid].get("why_shown") is False
    ]
    return {
        "pass": not blockers,
        "takeaways": [rows[sid] for sid in shot_ids],
        "blockers": blockers,
    }
