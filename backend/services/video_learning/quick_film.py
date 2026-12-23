"""两阶段多镜精讲快片引擎（45–65 秒、3–4 镜头，约 2–4 分钟、~¥0.3–0.5）。

架构源自经跨学科实测验证的微动画两阶段引擎：
- Stage 1（`reasoning_effort="low"`，纯分镜/数学/因果定稿，不写 JS）：
  1 次调用规划 3–4 个递进镜头、统一视觉色板与符号约定、完整双语字幕时间轴与每镜 `visual_plan`；
- Stage 2（并发逐镜 `reasoning_effort="none"` 写码 + 隔离沙箱预演 + 3.5s AI 视觉看图自修）：
  3–4 镜并发跑真实 Chromium 确定性预演、防穿字/几何硬门禁与最多 3 轮看图修补；
- Stage 3（24fps 逐镜编码 + FFmpeg 无损拼接 + 轻配乐混音 + 双语 SRT + 封面图）：
  完全支持「先确认剧本（confirm_script）」「修改剧本（revise_script）」「单镜改一下（revise_shot）」
  与细粒度实时进度上报（0% → 100%）。
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import subprocess
import threading
import time
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Optional

from services.explainer_video import VideoError, ffmpeg as ff
from services.explainer_video.common import (
    _complete,
    _save,
    export_subtitles,
    get_llm,
    image_message,
    parse_json,
)
from services.explainer_video.lab.director.core import tenant
from services.explainer_video.lab.director.render import canvas as render_canvas

from . import concept_modeler, humanities_grounder, micro, problem_solver

logger = logging.getLogger(__name__)

MAX_SHOT_ROUNDS = 5
DEFAULT_SHOT_CONCURRENCY = 4
MIN_QUICK_SHOTS = 3

DEFAULT_ABLATION_FLAGS: dict[str, Any] = {
    "enable_story_first": True,
    "enable_python_grounding": True,
    "enable_humanities_grounding": True,
    "enable_layout_guardrails": True,
    "enable_vision_reflection": True,
    "audience_level": "auto",
}

AUDIENCE_LEVEL_SPECS: dict[str, dict[str, str]] = {
    "general": {
        "label": "通识直觉优先（General / Intuitive）",
        "arc_rule": (
            "以零门槛认知吸引力和不可遗忘的物理/生活直觉为第一目标：前 2–3 镜（s1/s2 及常规 s3）必须完全停留在具象现象、核心矛盾与思想实验，"
            "严禁提前抛出抽象坐标系或繁复代数；全片最多只允许 1 个后半程镜头使用轻量几何/数学可视化（纯定性或文史主题可为 0 镜），"
            "尾镜（s4/s5）必须回到现实印证与一句能记住的直觉顿悟，绝不做公式堆砌。"
        ),
        "symbol_policy": (
            "严禁无铺垫引入坐标系变换矩阵、偏导或希腊字母符号墙；核心公式最多出现 1 个作为直觉水到渠成的视觉点睛，"
            "字幕一律用自然中文讲清因果，把数学符号转化为肉眼可见的长度、速度、路径与对比。"
        ),
    },
    "standard": {
        "label": "平衡认知进阶（Standard / Balanced）",
        "arc_rule": (
            "严格遵循人类共通的四步认知阶梯「真实矛盾（s1）→ 具象思想实验（s2）→ 水到渠成的抽象工具与核心不变量（s3–s4）→ 现实印证与收束（尾镜）」："
            "s1 与 s2 必须完全不依赖抽象坐标系，先用具体现象与思想实验把“为什么直觉会撞墙、机制为何必然成立”演活；"
            "到 s3–s4 才正式引入数学/几何/时空模型作为化繁为简的武器，尾镜回到现实印证并闭环回扣开场冲突。"
        ),
        "symbol_policy": (
            "前 2 镜聚焦具象机制与最小直觉关系（如勾股斜边、光速不变），严禁抢跑抽象坐标；"
            "后半程清晰呈现 1–2 个核心方程/不变量及其几何对应，每个符号都必须在画面上指明物理含义。"
        ),
    },
    "advanced": {
        "label": "专业严谨推导（Advanced / Rigorous）",
        "arc_rule": (
            "即使面向专业背景观众，第 1 镜（s1）依然必须先亮出本学科真实的物理/理论张力与核心动机（不跳前提、不直接甩坐标），"
            "随后从第 2 镜起高效切入严谨几何构造、核心变换、不变量证明、极限退化/边界条件与结构推广。"
        ),
        "symbol_policy": (
            "s1 聚焦核心理论冲突与问题动机；s2 起可使用精确数学定义、坐标变换、不变量与极限检验，"
            "但每个公式仍必须与动态几何/因果视觉严格绑定，拒绝纯黑板抄公式。"
        ),
    },
}


def resolve_ablation_flags(
    ablation_flags: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """合并并归一化消融实验开关（生产调用默认全开，科研消融可按项精准关闭）。"""
    merged = dict(DEFAULT_ABLATION_FLAGS)
    if isinstance(ablation_flags, dict):
        for k in (
            "enable_story_first",
            "enable_python_grounding",
            "enable_humanities_grounding",
            "enable_layout_guardrails",
            "enable_vision_reflection",
        ):
            if k in ablation_flags and ablation_flags[k] is not None:
                merged[k] = bool(ablation_flags[k])
        if ablation_flags.get("audience_level"):
            lvl = str(ablation_flags["audience_level"]).strip().lower()
            if lvl in ("auto", "general", "standard", "advanced"):
                merged["audience_level"] = lvl
    return merged


def resolve_audience_level(
    lesson: dict[str, Any],
    ablation_flags: Optional[dict[str, Any]] = None,
) -> str:
    """解析最终生效的受众层级：general（通识直觉）| standard（平衡进阶）| advanced（专业推导）。

    优先级：
    1. 显式非 auto 的 ablation_flags["audience_level"]；
    2. lesson["style"]（intuitive -> general, rigorous -> advanced）；
    3. learner_profile["audience_level"] 或画像文本信号；
    4. 默认 standard（兼顾故事直觉引入与后半程严谨核心机制）。
    """
    flags = resolve_ablation_flags(ablation_flags)
    if flags["audience_level"] in ("general", "standard", "advanced"):
        return str(flags["audience_level"])

    style = str(lesson.get("style") or "").strip().lower()
    if style == "intuitive":
        return "general"
    if style == "rigorous":
        return "advanced"

    profile = lesson.get("learner_profile") or {}
    prof_lvl = str(profile.get("audience_level") or "").strip().lower()
    if prof_lvl in ("general", "standard", "advanced"):
        return prof_lvl

    hint_text = " ".join(
        str(profile.get(k) or "") for k in ("audience_prior", "preferred_style")
    ).lower()
    if any(
        tok in hint_text
        for tok in (
            "硬核推导",
            "严谨推导",
            "博士",
            "研究生",
            "stem_advanced",
            "rigorous",
        )
    ) and not any(tok in hint_text for tok in ("通识", "零基础", "小白", "中学")):
        return "advanced"
    if any(
        tok in hint_text
        for tok in ("零基础", "小白", "中学生", "通识科普", "直观类比优先", "少公式")
    ):
        return "general"
    return "standard"


_NARRATIVE_ARC_SYSTEM_PROMPT = """你是一位精通认知科学与跨学科纪录片叙事的 WeSmartFlow「故事弧线总架构师」（Stage 0.2）。
你的任务是**在任何数学建模与分镜脚本之前**，先把“如何让人从第 1 秒就被牢牢抓住、顺着人的真实认知顺序恍然大悟”的叙事弧线定下来（**严禁写 JS 代码，严禁先抛具体坐标点或方程推导细节**）。

只输出一个紧凑合法的 JSON 对象：
{
  "narrative_mode": "intuition_story | rigorous_derivation | spatio_temporal",
  "central_tension": "一句话点出本学科真实的认知矛盾/悬念张力（必须源于真实物理/数学/历史/现实冲突，严禁胡编无关情景剧，严禁开场甩公式！）",
  "concrete_experiment": "不用抽象坐标系就能让观众一眼看懂的具象现象、思想实验或历史切片（如：高速列车里的光子钟上下反弹 vs 站台看到的斜线路径；或救生员沙滩跑步与海里游泳的最短时间权衡）",
  "abstraction_relief": "为什么到了后半程必须引入抽象工具/几何模型/概念框架——它究竟一键简化或统一了前面什么难题？（若通识/文史无需抽象数学工具则说明收束方式）",
  "beat_outline": [
    {
      "shot": "s1",
      "role": "hook_tension | intuitive_experiment | abstraction_bridge | formal_mechanism | real_world_echo",
      "needs_math_model": false,
      "visual_focus": "本镜核心画面主体（具体画什么对象在动，非数学镜头严禁写坐标轴/网格/参数方程）",
      "summary": "本镜一句话认知推进目标（15–45字）"
    }
  ],
  "math_model_scope": "仅针对 beat_outline 中标记 needs_math_model=true 的后半程镜头，说明 Python 沙箱需要验算的几何/物理对象（如『仅为 s3–s4 验算闵可夫斯基双曲线与三维光锥』；若全片全部 needs_math_model=false，则为空字符串）"
}

核心设计铁律：
1. **绝不跳步直给抽象坐标，也绝不胡编廉价情景剧**：开场第 1 镜（`s1`）的 `needs_math_model` 永远必须是 `false`！必须用本学科最真实的矛盾/现象/对象直击好奇心。
2. **逐镜因果钩子**：上一镜结尾留下的“为什么/怎么统一”必须正好是下一镜开场要回答的问题，拒绝各自独立的 PPT 切片。
3. **文史/地理/社科/制度演进主题**：`narrative_mode` 选 `"spatio_temporal"`，全部镜头的 `needs_math_model` 设为 `false`，`math_model_scope` 留空。**严禁前 3 镜重复铺背景、也严禁 5 镜全部死钉在同一张静态地图上！必须做到「宏大地图推演（`A.map`）↔ 关键人物/朝堂/诗境切镜（`A.drama`）↔ 典籍高亮（`A.excerpt`）」的电影级景别交替！** 5 镜纪录片均衡结构：
   - `s1`（`hook_tension`）：真实初始格局/意境立起核心之问（战争/地缘用全宽 `A.map` 展开初始版图；诗词/哲学直接用 `A.drama` 如 `moon_river`/`agora` 入境）；
   - `s2`（`intuitive_experiment`）：顶层战略/思想冲突破局（地图推演首战缺口，或 `A.drama` + `A.excerpt` 展开首轮人物冲突/主客问答）；
   - `s3`（`abstraction_bridge`）：**人物戏剧切镜与生死/思想转折高潮**（战争史务必**跳出地图切入 `A.drama` 朝堂/沙场人物剧场**——刻画反间计贿赂除将、请兵博弈、君臣激辩等鲜活人物对抗；诗词/哲学进入核心顿悟转折；经济史进入制度悖论博弈）；
   - `s4`（`formal_mechanism`）：**全局连锁推演与大势收束**（切回全宽 `A.map` 演完版图翻色合拢，或用清晰因果机制图收束制度/经济链条）；
   - `s5`（`real_world_echo`）：**典籍高亮定格与历史遗产**（全统一版图或回扣意境 + `A.excerpt` 原典荧光笔高亮 + 结构性总结回扣开场之问）。
   （理科 `intuition_story` 主题亦可在 `s1`/`s2` 思想实验镜按需调用 `A.drama(ctx, "full", { backdrop: "lab" })` 刻画双观察者/科学家视角冲突！）
4. **严格遵守受众层级（`audience_level`）的抽象深度与数学占比约束**：
   - `general`：前 2–3 镜纯具象直觉，全片最多 1 镜（或 0 镜）开启 `needs_math_model`，尾镜必为 `real_world_echo`；
   - `standard`：前 2 镜（`s1` 真实冲突 + `s2` 具象思想实验）必须 `needs_math_model=false`，`s3` 起才水到渠成引入抽象几何/数学工具，尾镜回到现实印证；
   - `advanced`：`s1` 仍须用 1 镜立住真实的理论/物理冲突（`needs_math_model=false`），`s2` 起迅速切入严谨几何构造、变换、不变量与边界极限。
"""


def _normalize_story_arc(
    raw: Any,
    *,
    target_shots: Optional[tuple[int, int]] = None,
    audience_level: str = "standard",
) -> dict[str, Any]:
    """将 Stage 0.2 叙事弧线规划归一化，并强制执行受众分层的直觉前置硬约束。"""
    if not isinstance(raw, dict):
        raise VideoError("叙事弧线规划返回格式不是 JSON 对象")
    min_s, max_s = target_shots or (MIN_QUICK_SHOTS, 4)
    raw_beats = raw.get("beat_outline")
    if not isinstance(raw_beats, list) or len(raw_beats) < min_s:
        raise VideoError(
            f"叙事弧线 beat_outline 至少需要 {min_s} 镜（当前 {len(raw_beats) if isinstance(raw_beats, list) else 0} 镜）"
        )

    mode = str(raw.get("narrative_mode") or "intuition_story").strip().lower()
    if mode not in ("intuition_story", "rigorous_derivation", "spatio_temporal"):
        mode = (
            "rigorous_derivation" if audience_level == "advanced" else "intuition_story"
        )

    allowed_roles = {
        "hook_tension",
        "intuitive_experiment",
        "abstraction_bridge",
        "formal_mechanism",
        "real_world_echo",
    }
    beats: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_beats[:max_s], start=1):
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or "").strip().lower()
        if role not in allowed_roles:
            role = (
                "hook_tension"
                if idx == 1
                else "intuitive_experiment"
                if idx == 2
                else "real_world_echo"
                if idx == min(len(raw_beats), max_s)
                else "formal_mechanism"
            )
        beats.append(
            {
                "shot": f"s{idx}",
                "role": role,
                "needs_math_model": bool(item.get("needs_math_model", False)),
                "visual_focus": str(item.get("visual_focus") or "").strip()[:180],
                "summary": str(item.get("summary") or "").strip()[:160],
            }
        )
    if len(beats) < min_s:
        raise VideoError(f"叙事弧线有效镜头不足 {min_s} 镜")

    # 强制执行受众与学科硬护栏（防 LLM 在前置镜偷跑坐标系）
    beats[0]["needs_math_model"] = False
    if mode == "spatio_temporal":
        for b in beats:
            b["needs_math_model"] = False
    elif audience_level == "general":
        if len(beats) >= 3:
            beats[1]["needs_math_model"] = False
        if len(beats) >= 4:
            beats[-1]["needs_math_model"] = False
        math_indices = [i for i, b in enumerate(beats) if b["needs_math_model"]]
        if len(math_indices) > 1:
            # 通识层全片最多保留 1 个中后段视觉化数学镜，其余全回归具象直觉
            keep_idx = math_indices[-1]
            for i in math_indices:
                if i != keep_idx:
                    beats[i]["needs_math_model"] = False
    elif audience_level == "standard":
        if len(beats) >= 4:
            beats[1]["needs_math_model"] = False

    math_shots = [b["shot"] for b in beats if b["needs_math_model"]]
    math_scope = (
        str(raw.get("math_model_scope") or "").strip()[:400] if math_shots else ""
    )
    return {
        "narrative_mode": mode,
        "audience_level": audience_level,
        "central_tension": str(raw.get("central_tension") or "").strip()[:220],
        "concrete_experiment": str(raw.get("concrete_experiment") or "").strip()[:240],
        "abstraction_relief": str(raw.get("abstraction_relief") or "").strip()[:220],
        "beat_outline": beats,
        "math_model_shots": math_shots,
        "math_model_scope": math_scope,
    }


async def plan_narrative_arc(
    *,
    topic: str,
    profile: dict[str, Any],
    audience_level: str,
    llm: Any,
    workdir: Path,
    target_shots: Optional[tuple[int, int]] = None,
    user_script_feedback: str = "",
    record_credits: Optional[Callable[[Any, Any], None]] = None,
    report: Optional[Callable[[str, float, str], None]] = None,
) -> Optional[dict[str, Any]]:
    """Stage 0.2：故事弧线与受众分层前置架构器（先定认知推进与直觉实验，再决定哪几镜需要 Python 数学建模）。"""
    arc_path = workdir / "story-arc.json"
    if not user_script_feedback.strip():
        cached = _read_json(arc_path)
        if (
            cached
            and cached.get("audience_level") == audience_level
            and isinstance(cached.get("beat_outline"), list)
            and cached.get("beat_outline")
        ):
            return cached

    min_s, max_s = target_shots or (MIN_QUICK_SHOTS, 4)
    shot_cnt_label = f"{min_s}" if min_s == max_s else f"{min_s}–{max_s}"
    spec = AUDIENCE_LEVEL_SPECS.get(audience_level) or AUDIENCE_LEVEL_SPECS["standard"]
    if report:
        report("agent_story", 0.04, f"正在构思故事弧线与直觉引入（{spec['label']}）")

    bg = str(
        profile.get("background_summary") or profile.get("custom_background") or ""
    ).strip()
    user_parts = [
        f"## 主题\n{topic.strip()}",
        f"## 目标镜数\n共 {shot_cnt_label} 镜（id 依次为 s1..s{max_s}）",
        f"## 目标受众层级：`{audience_level}` — {spec['label']}\n- 叙事弧线规则：{spec['arc_rule']}\n- 符号与抽象尺度：{spec['symbol_policy']}",
        f"## 学习者画像先验\n{profile.get('audience_prior') or '通用学习者'}",
    ]
    if bg:
        user_parts.append(f"## 配套课程脉络 / 补充背景\n{bg[:1200]}")
    if user_script_feedback.strip():
        user_parts.append(f"## 用户特别要求\n{user_script_feedback.strip()}")
    user_parts.append(
        "请直接输出完整合法的叙事弧线 JSON 对象（不要写 JS 代码或具体坐标）。"
    )

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": _NARRATIVE_ARC_SYSTEM_PROMPT},
        {"role": "user", "content": "\n\n".join(user_parts)},
    ]

    for attempt, effort in enumerate(("low", "none"), start=1):
        try:
            resp = await _complete(
                llm,
                messages,
                {
                    "temperature": 0.25,
                    "max_tokens": 2800,
                    "reasoning_effort": effort,
                },
            )
            if record_credits is not None:
                record_credits(resp, llm)
            content = getattr(resp, "content", "") or ""
            if getattr(resp, "is_error", False) or not content.strip():
                continue
            parsed = parse_json(content)
            arc = _normalize_story_arc(
                parsed,
                target_shots=target_shots,
                audience_level=audience_level,
            )
            _save(arc_path, arc)
            logger.info(
                "Stage 0.2 叙事弧线规划完成 topic=%s level=%s mode=%s math_shots=%s",
                topic[:30],
                audience_level,
                arc["narrative_mode"],
                arc["math_model_shots"],
            )
            return arc
        except Exception as exc:  # pylint: disable=broad-except
            logger.info(
                "Stage 0.2 叙事弧线规划第 %d 轮未通过（%s），准备重试或降级",
                attempt,
                exc,
            )
            messages.append(
                {
                    "role": "user",
                    "content": f"校验未通过：{exc}。请修正 beat_outline 镜数与字段后直接输出合法 JSON。",
                }
            )
    return None


@lru_cache(maxsize=1)
def _current_git_commit() -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(Path(__file__).resolve().parents[3]),
            stderr=subprocess.DEVNULL,
            timeout=3,
        ).decode()
        return out.strip()
    except Exception:  # pylint: disable=broad-except
        return "unknown"


_QUICK_PLAN_SYSTEM_PROMPT = """你是一位精通数学、科学、工程直觉可视化的 WeSmartFlow「精讲快片」总导演。
你的任务是**只做 3–4 镜连贯剧本与视觉/数学方案定稿**（**严禁写任何 JavaScript/Canvas 代码**），不要反复纠结备选方案，选定最清晰的一条因果推进主线后立刻输出一个紧凑合法的 JSON 对象：
{
  "title": "精炼片名（6–18字）",
  "logline": "一句话概括整片讲透的核心机制（15–45字）",
  "theme": "dark",
  "shared_visual_grammar": "全片统一的视觉符号与配色约定（例如：蓝色=平面π₁/基频、珊瑚红=平面π₂/大步长、青色=交线l/收敛、金色=交点P,Q,R/目标）",
  "learning_goals": [
    {"id": "g1", "question": "观众看完能回答的核心问题", "takeaway": "一句话顿悟结论"}
  ],
  "shots": [
    {
      "id": "s1",
      "title": "第1镜短标题（4–12字）",
      "duration": 15,
      "new_understanding": "本镜建立的直觉或机制",
      "time_window": {"start_year": 1671, "end_year": 1671, "label": "1671 年", "mode": "forward | flashback | synthesis"},
      "captions": [
        {"start": 0.4, "end": 4.8, "zh": "第一句中文字幕（<=18字）", "en": "Short English subtitle"},
        {"start": 5.2, "end": 9.8, "zh": "第二句中文字幕（<=18字）", "en": "Second beat subtitle"},
        {"start": 10.2, "end": 14.6, "zh": "第三句总结字幕（<=18字）", "en": "Third beat subtitle"}
      ],
      "visual_plan": {
        "stage_layout": "明确 1280×720 舞台（主画面区 x∈[80,1200], y∈[145,535]）分区，保证留白与同屏短标签 ≤6 处",
        "math_spec": "本镜核心视觉/物理或数学对象与组件（纯直觉/现象/历史镜写具象装置、过程或时空脉络；仅标记 needs_math_model=true 的数学镜写精确坐标/定义域与 A.scene3d / A.axes / A.bars）",
        "causal_links": "字幕提到的每个因果/投影/映射关系对应的可见射线、虚线或箭头",
        "beat1": "0–5s 画什么",
        "beat2": "5–10s 怎么连续动出来",
        "beat3": "10–结束高亮什么不变量/结论",
        "key_frames": [[2.6, "第1拍说明"], [7.6, "第2拍说明"], [12.4, "第3拍说明"]]
      }
    }
  ]
}
全片硬要求：
1. **按目标规格排布镜头**（默认 3–4 镜，若用户提示指定 5 镜等长镜头则严格按目标镜数排布），id 依次为 `s1`、`s2`、`s3`…，确保每镜承担独立推进任务。
2. **开场第 1 镜（`s1`）先把研究对象与核心问题阐述清楚（不编多余情景剧，也不跳过前提直接开讲！）**：
   - 观众刚打开视频时还不清楚本片讨论的对象是什么——**严禁跳过对象定义直接开始推导或堆砌结论，也不要为了“生动”硬编无关故事**！
   - `s1` 必须干净、无歧义地走稳 **「对象 → 现象/约束 → 核心问题」三拍**：
     - **Beat 1（清晰界定对象）**：先把今天讨论的对象是谁、处于什么系统/空间、输入输出或基本设定是什么摆上舞台；
     - **Beat 2（展示对象上的具体现象或瓶颈）**：用连续动画直观演示在这个对象上观察到的关键现象、约束或旧做法碰到的瓶颈；
     - **Beat 3（明确核心问题）**：清清楚楚标出本片要回答的精确问题，自然衔接到 `s2` 的原理拆解！
   - 后续镜头递进不重复：`s2` 展开核心几何/数学/系统机制（让机制“自己动出来”）；`s3`（及 `s4`）揭示关键对照、缩放/衰减规律或边界情形；尾镜汇总不变量、量化对比或顿悟结论。
3. 数学/几何/物理/AI/概率统计优先 `theme: "dark"`；社科/流程科普可用 `"light"`；全片保持同一 `theme` 与一致的配色语义。
4. **按学科自然选 3D、2D 或「2D → 3D 升维拓展」（不强行 3D，善用升维高潮）**：
   - 凡涉及**三维空间结构**（天文行星/轨道、DNA 双螺旋/分子结构、晶体晶格、物理光锥/电磁场、三维曲面/双平面/向量），使用 **`A.scene3d(ctx, { box, up: "z", yaw, pitch, fov: 8.5, bounds })`**（支持 `S.surface`、`S.revolve`、`S.plane`、`S.curve`、`S.arrow`、`S.point`）；
   - **鼓励「2D → 3D 升维拓展」高光镜头**：当主题在 2D 平面最易剖析（如圆锥曲线光学反射、旋转体微积分、2D 等高线梯度、单位圆复指数、彩虹 42° 折射），可在前几镜用 **等比例 `A.axes(..., { equal: true })`** 讲透 2D 几何，而在收尾镜（如 `s4`/`s5`）用 **`A.scene3d` + `S.revolve(pts2d, { axis, progress })` 或动态 `pitch` 从俯视 `1.52` 平滑抬升至 `0.36`** 将 2D 曲线/截面实时升维成 3D 抛物面天线、椭球聚音室、双曲面镜、3D 曲面或 3D 螺旋，给观众留下深刻印象！
   - 凡涉及**历史地理推演、王朝疆域、战争路线、贸易走廊、典籍文学与制度演变**主题，优先采用 **「全宽电影级浮雕地图 `A.map(ctx, "full", { fullBleed: true })` ↔ 人物戏剧/水墨意境切镜 `A.drama(ctx, "full", { backdrop })` ↔ 悬浮磨砂典籍高亮 `A.excerpt`」三原语交替剪辑**：战争/地缘片绝不 5 镜全停在地图页，至少安排 1–2 镜切入 `A.drama`（`palace` 朝堂权谋 / `battlefield` 兵力将领对峙）刻画关键人物抉择；诗词/哲学片以 `A.drama`（`moon_river` / `agora`）搭档 `A.excerpt` 逐句高亮；理科思想实验亦可按需借用 `A.drama`（`lab`）刻画双观察者冲突！
   - 凡涉及**金融经济、系统架构、算法计算图**等非三维空间主题，**不要强行套 3D**，优先用清晰的 2D 因果流图（`A.card`、`A.container`、`A.arrow`、`A.timeline`、`A.axes`、`A.plot`、`A.bars`）：
     - **纯流程图 / 因果汇总 / 概念对比 / 一维数轴镜头严禁误画 `A.axes` 网格**（更不可编造无物理意义、无轴标签的 `0..10` 假高斯示意坐标轴！）；只有存在真实可量化横纵轴（如序列长度 vs 显存、步数 vs 误差）时才用 `A.axes`，且坐标轴必须**随首条数据曲线同拍渐显，严禁在开头前几秒裸露空坐标轴**；
     - **开场第 1 镜（`s1`）拒绝静态 PPT 堆卡片**：前 2 秒内就要进入有动态推进感的主视觉（如数据块流动、状态链展开、结构对比拆解），不要上半屏挂两张纯文字框、下半屏干晾一个空坐标轴；
     - **卡片与坐标轴必须严格互斥分区**（例如上卡片 `y∈[155,295]` + 下图表 `A.axes(ctx,[130,345,1150,505],...)`，或左右双图 `[110,190,575,495]` 与 `[695,190,1170,495]`，注意 `A.axes` / `A.bars` 的 box 是四角坐标 `[x0,y0,x1,y1]` 而非 `[x,y,w,h]`），且所有文字/胶囊标注一律放在空白区，**绝不压在箭头、虚线或曲线上**；
     - 分类柱状图请直接用 `A.bars(ctx, [x0,y0,x1,y1], data, { max, unit })` 或给 `A.axes` 设 `xTicks: 0`，避免分类名与数字刻度相撞；所有 `A.text` 字号一律 `>= 18`。
5. 每镜每句中文字幕 `<=18` 字，`key_frames` 必须落在对应 caption 的 `[start+0.4, end-0.4]` 区间内。
"""


_PROBLEM_PLAN_SYSTEM_PROMPT = """你是一位精通数学竞赛与量化面试解题可视化的 WeSmartFlow「悬念破局式题目讲解」总导演。
你的任务是把已经由 Stage 0 验算定稿的题目（智力题 / 概率论 / 博弈论 / 组合逻辑 / 竞赛题）编排成 **引人入胜、先立悬念再破局的连贯多镜剧本**（**严禁写任何 JavaScript/Canvas 代码**），立刻输出一个紧凑合法的 JSON 对象：
{
  "title": "吸引人的解题片名（6–18字，严禁在标题剧透答案！）",
  "logline": "一句话概括这道题的认知反差与破局思路（15–45字）",
  "theme": "dark",
  "shared_visual_grammar": "全片统一的视觉符号与配色约定（如：金色=目标对象/破局关键、珊瑚红=直觉陷阱/淘汰分支、青色=正确策略/不变量、蓝色=基准状态）",
  "learning_goals": [
    {"id": "g1", "question": "这道题最容易踩的直觉坑与破局抓手是什么", "takeaway": "可迁移到同类题的一招通解"}
  ],
  "shots": [
    {
      "id": "s1",
      "title": "第1镜短标题（4–12字，绝不剧透答案）",
      "duration": 20,
      "new_understanding": "本镜建立的悬念/直觉冲突/破局洞见",
      "captions": [
        {"start": 0.4, "end": 4.8, "zh": "第一句中文字幕（<=18字）", "en": "Short English subtitle"}
      ],
      "visual_plan": {
        "stage_layout": "明确 1280×720 舞台分区（主区 x∈[80,1200], y∈[145,535]），严格区分卡片与图表区域，留足留白",
        "math_spec": "明确使用的精确验算数据（必须与 Stage 0 verified_facts 完全一致！）及选用的组件（A.tree / A.grid / A.bars / A.axes / A.card / A.scene3d）",
        "causal_links": "标明箭头、高亮分支、剪枝置灰、计数变化等因果连线",
        "beat1": "第1拍画什么",
        "beat2": "第2拍怎么连续动出来",
        "beat3": "第3拍怎么推进/反差/高亮",
        "key_frames": [[2.6, "第1拍说明"], [8.0, "第2拍说明"], [14.0, "第3拍说明"]]
      }
    }
  ]
}
解题片专属红线（每一条都决定观众是否听懂并拍案叫绝！）：
1. **五幕清晰解题弧线（若是 3–4 镜则自然合并 s4/s5）**：
   - `s1` **清晰阐述题目对象、规则与所求（不编多余情景剧，严禁混入解题构造！）**：
     - **Beat 1（界定对象与已知条件）**：直接、清晰、无歧义地摆出原始题目对象、符号与前提假设（例如：一枚公平硬币，每次独立出现 H 或 T；或黑板上写着 n 个正整数），**不需要强行编造赌场/面试厅等情景戏**；
     - **Beat 2（仅用原始对象演示一遍题意 — `rule_demo`）**：用最简具体例子直观演一遍“什么叫一次合法操作”或“什么时候停止、统计的数值是什么”（例如真实抛出一串 `T, H, H, T` 在第 4 步凑齐 `HHT` 停止、记本轮次数 `N=4`；或 `[6, 10]` 擦掉换成 `[2, 30]`），让观众 100% 明白题面本身；**⚠️ 即使片名或参考资料里提到解题工具（如鞅、赌徒下注、状态机、染色、抽屉原理），`s1` 绝对禁止把这些解题构造当成题面提前讲出来！**
     - **Beat 3（明确精确所求）**：把题目究竟要求什么/证明什么清清楚楚标在屏幕上（如“求首次出现 HTH 与 HHT 的平均抛掷次数 E[N]，两者相等吗？”），**严禁篡改题意，严禁在 `s1` 剧透答案或解题方法**！
   - `s2` **直觉辨析与小规模试探**：把多数人第一眼会想的直觉判断/常见误区画出来（珊瑚红警示），亲眼演示它为什么不成立或不够优，建立真正的问题张力；
   - `s3` **破局构造（Aha! 视角转换）**：此时才正式引入整道题最精妙的解题视角或构造（如公平赌徒鞅、状态机、素因子指数排序、海盗逆向归纳、对称性），说明为何它等价于原问题；
   - `s4` **严格推演与数据验算**：使用 Stage 0 锁死的 `verified_facts` 精确展开每一步分支、状态转移、递推表或概率收敛，所有数字必须 100% 精准无误差；
   - `s5` **答案揭晓 & 一招通解**：清晰定格唯一精确答案（大字高亮），把这道题升华成可迁移到同类题的通用方法。
2. **解题专属组件选型（绝不乱套 3D，也绝不把流程图塞进坐标轴）**：
   - **概率分支 / 条件概率 / 称重决策 / 逆向博弈树**：优先指定 **`A.tree(ctx, [x0, y0, x1, y1], root, { direction: "right"|"down", progress })`**（自动无重叠排布叶子 + 边权胶囊 + 支持 `dim: true` 剪枝置灰与 `highlight: true` 点亮正确路径）；
   - **棋盘染色 / 座位表 / 100 层楼格 / 二维样本空间**：优先指定 **`A.grid(ctx, [x0, y0, x1, y1], { rows, cols, checker, cellFn, progress })`**；
   - **纯规则/角色/状态流转**：用 `A.card` + `A.arrow` + `A.token` + `A.timeline`，严禁误画空 `A.axes`；
   - **量化分布/收敛/最优步数对比**：用 `A.axes`（四角 `[x0, y0, x1, y1]`！）或 `A.bars`（若配 `A.axes` 必设 `xTicks: 0`）；
   - **空间几何/三维状态空间题**：用 `A.scene3d`。
3. 严禁把 `A.card` 压在 `A.axes`/`A.grid`/`A.tree` 上，所有文字字号 `>= 18`；每镜每句中文字幕 `<= 18` 字，`key_frames` 必须落在对应 caption 的 `[start+0.4, end-0.4]` 内。
"""


_LLM_EVOLUTION_PLAN_SYSTEM_PROMPT = """你是一位精通大语言模型架构与前沿工程史可视化的 WeSmartFlow「LLM 技术演进深度精讲」总导演。
你的任务是将一篇主流大厂官方技术报告编排成 **7–8 镜、从时代痛点自然生长出技术突破** 的连贯动画分镜剧本（**严禁写任何 JavaScript/Canvas 代码**），立刻输出一个紧凑合法的 JSON 对象：
{
  "title": "精炼片名（8–20字）",
  "logline": "一句话概括前代死穴与本报告的破局主线（18–55字）",
  "theme": "dark",
  "shared_visual_grammar": "全片统一的视觉色板（珊瑚红=前代瓶颈/高开销、青色=新机制/压缩通道、金色=核心增益/不变量、蓝色=基础数据流）",
  "learning_goals": [
    {"id": "g1", "question": "前代模型卡在什么工程死穴？本报告如何破局？", "takeaway": "一句话核心机制与量化结论"}
  ],
  "shots": [
    {
      "id": "s1",
      "title": "第1镜短标题（4–12字，严禁超过14字）",
      "duration": 24,
      "new_understanding": "本镜建立的背景痛点或核心机制",
      "captions": [
        {"start": 0.4, "end": 5.0, "zh": "第一句中文字幕（<=18字，不写下划线代码名）", "en": "Short English subtitle"}
      ],
      "visual_plan": {
        "stage_layout": "明确 1280×720 舞台（主区 x∈[80,1200], y∈[145,535]）分区，卡片与柱图严格互斥，留白充足",
        "math_spec": "报告中的真实参数/维度/显存/成本对比量级及所用组件（A.container / A.card / A.arrow / A.bars / A.timeline）",
        "causal_links": "标明数据流向、瓶颈标红、压缩通道或路由偏置等可见箭头与高亮",
        "beat1": "第1拍画什么（开场先铺情境/基线）",
        "beat2": "第2拍怎么连续动出来（动态演示痛点增长或结构流转）",
        "beat3": "第3拍怎么推进/高亮/抛出悬念或结论",
        "key_frames": [[2.8, "第1拍说明"], [10.0, "第2拍说明"], [18.0, "第3拍说明"]]
      }
    }
  ]
}

LLM 技术演进长片专属叙事红线（核心原则：先把要改进的技术对象本身和它面临的具体问题讲透，再展开新架构！）：
1. **7–8 镜完整演进弧线（第 1 镜先把对象与问题讲明白，不喊空泛口号、不急着抛新模块名！）**：
   - `s1` **界定核心对象与前代瓶颈（先把对象和问题说透）**：
     - **Beat 1（清晰交代对象与位置）**：不喊“大赛开打”类空口号，直接把本次讨论的核心对象摆上舞台——它在大模型推理或训练的哪一层、输入输出和存储结构是什么（例如“自回归模型每生成一词，注意力层需缓存前面全部词的键与值，即 KV Cache”）；
     - **Beat 2（展示该对象在规模化下的具体瓶颈）**：用真实量级把前代主流做法在这个对象上的硬约束演出来（例如上下文从 4K 拉到 128K，这份缓存线性涨至上百 GB 占满显存；或 PPO 需额外维护同尺寸价值网络导致显存翻倍）；
     - **Beat 3（明确本报告要解决的核心问题）**：把工程目标清清楚楚标出来（如“如何在尽量不损表达力的前提下，把 KV 缓存压缩十倍以上？”），**严禁在 `s1` 提前展开新架构细节**！
   - `s2` **旧修补的极限与破局灵感**：先用 1 拍点出简单妥协（如直接砍头数/降精度/加辅助损失）为何顾此失彼，再点亮本报告“换维破局”的一句话核心直觉；
   - `s3`、`s4`、`s5` **核心架构与训练机制逐层拆解**：每镜只讲透一个真实模块（如低秩联合投影、矩阵吸收、无辅助损失路由、组相对优势归一化、FP8 细粒度量化），必须用动态数据块流转或矩阵维度变化演出来；
   - `s6` **论文真实量化对比**：用报告真实数字/压缩比/吞吐/成本对比前代基线（分类柱图用 `A.bars`，严禁编造无物理单位的假坐标轴）；
   - `s7`（及 `s8`）**工程取舍边界与演进影响**：讲清这套设计的工程代价、适用边界，以及它在近几年 LLM 技术演进脉络中开启了什么新范式。
2. **视觉与排版铁律**：
   - 每镜 `title` 严格控制在 **4–12 字**（避免顶部标题过长挤压）；每一镜必须完整填写 `visual_plan`（含 `stage_layout`、`math_spec`、`causal_links`、`beat1`、`beat2`、`beat3`、`key_frames`）；
   - 默认 `theme: "dark"`，全片统一视觉色板；
   - **纯架构/数据流镜头严禁误画 `A.axes` 空坐标轴**；优先使用 `A.container`、`A.card`、`A.arrow`、`A.bars`、`A.timeline`；
   - `A.card` 与 `A.bars`/`A.axes` 必须严格互斥分区，严禁叠框；字幕与普通文本中**严禁裸写下划线代码标识符**（如 `W_UK`/`c_t`/`d_c` 改写为自然中文“上投影矩阵”“潜向量”“512 维”或在画面用 `A.math` 排版）；
   - 所有 `A.text` 字号 `>= 18`，每句中文字幕 `<= 18` 字，`key_frames` 必须落在对应 caption 的 `[start+0.4, end-0.4]` 内。
"""


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _build_plan_user_prompt(
    *,
    topic: str,
    profile: dict[str, Any],
    user_script_feedback: str = "",
    previous_plan: Optional[dict[str, Any]] = None,
    target_shots: Optional[tuple[int, int]] = None,
    shot_dur_range: Optional[tuple[int, int]] = None,
    genre: str = "concept",
    series_kind: str = "",
    problem_solution: Optional[dict[str, Any]] = None,
    concept_model: Optional[dict[str, Any]] = None,
    humanities_ledger: Optional[dict[str, Any]] = None,
    story_arc: Optional[dict[str, Any]] = None,
    audience_level: str = "standard",
) -> str:
    min_s, max_s = target_shots or (MIN_QUICK_SHOTS, 4)
    min_d, max_d = shot_dur_range or (12, 18)
    total_lo, total_hi = min_s * min_d, max_s * max_d
    shot_cnt_label = f"{min_s} 个" if min_s == max_s else f"{min_s}–{max_s} 个"
    cap_hint = (
        "每镜 4–5 句中英双语字幕与 4–5 个 KEY_FRAMES（长镜头需完整展开因果推进）"
        if max_d >= 20
        else "每镜 3 句中英双语字幕与 3–4 个 KEY_FRAMES"
    )
    resolved_series = (series_kind or profile.get("series_kind") or "").strip().lower()
    mode_tag = (
        "LLM 技术演进深度精讲片"
        if resolved_series == "llm_evolution"
        else "题目讲解长片"
        if genre == "problem" and (max_s > 4 or max_d >= 20)
        else "题目精讲片"
        if genre == "problem"
        else "长镜头精讲片"
        if max_s > 4 or max_d >= 20
        else "精讲快片"
    )
    aud_spec = (
        AUDIENCE_LEVEL_SPECS.get(audience_level) or AUDIENCE_LEVEL_SPECS["standard"]
    )
    parts = [
        f"## 主题：{topic}",
        f"## 目标规格：{mode_tag}（{shot_cnt_label}连贯镜头，单镜时长 {min_d}–{max_d} 秒，全片总时长 {total_lo}–{total_hi} 秒；{cap_hint}）",
        f"## 目标受众分层：`{audience_level}` — {aud_spec['label']}\n- 叙事弧线要求：{aud_spec['arc_rule']}\n- 数学/符号尺度：{aud_spec['symbol_policy']}",
        f"## 学习者画像先验\n{profile.get('audience_prior') or '通用学习者'}",
        f"## 讲解风格偏好\n{profile.get('preferred_style') or 'WeSmartFlow 直觉优先、几何与机制严谨'}",
    ]
    if resolved_series == "llm_evolution":
        parts.append(
            "## ⚠️ 开场第 1 镜（s1）对象界定与问题阐述要求（LLM 技术演进专题）\n"
            "- s1 不喊空泛口号、不提前讲新架构模块名！先把讨论的核心技术对象讲清楚（它处在大模型推理/训练的哪一步、输入输出与结构是什么），"
            "再演示该对象在规模化下的真实瓶颈量级，最后明确本报告要解决的核心问题。"
        )
    elif resolved_series == "quant_greenbook":
        parts.append(
            "## ⚠️ 开场第 1 镜（s1）对象与题意阐述要求（量化绿皮书专题）\n"
            "- s1 不编花哨情景剧，**绝对禁止提前引入解题构造（如鞅、赌徒下注、状态机）**！\n"
            "- 必须干净、无歧义地把原始研究对象、概率前提、停止/操作规则与精确所求阐述清楚，并仅用原始对象走一遍 `rule_demo` 最小例子（让观众彻底看清统计的是什么量），再抛出精确问题。"
        )
    elif resolved_series == "math_problem" or genre == "problem":
        parts.append(
            "## ⚠️ 开场第 1 镜（s1）对象与题意阐述要求（每日一题 / 解题模式）\n"
            "- s1 不编多余故事、**绝对禁止提前引入解题工具（如素因子、染色、不变量、赌徒构造）**！\n"
            "- 必须先把原始题目对象、已知条件与合法操作规则交代清楚，仅用原始对象演示一遍 `rule_demo` 最小例子，最后明确写出“要证明/求什么”，严禁剧透答案或解法。"
        )
    elif resolved_series == "ai_math":
        parts.append(
            "## ⚠️ 开场第 1 镜（s1）对象与问题阐述要求（AI 里的数学专题）\n"
            "- s1 先把讨论的数学对象及其在 AI 模型里的具体位置和输入输出交代清楚，再展示在这个对象上遇到的问题，最后明确本片要证明或解释的核心性质。"
        )
    elif story_arc:
        intuitive_ids = [
            b["shot"]
            for b in (story_arc.get("beat_outline") or [])
            if not b.get("needs_math_model")
        ]
        math_ids = [
            b["shot"]
            for b in (story_arc.get("beat_outline") or [])
            if b.get("needs_math_model")
        ]
        parts.append(
            "## Stage 0.2 叙事弧线与逐镜分工定稿（全片必须严格按此认知顺序推进！）\n"
            f"- 叙事模式：`{story_arc.get('narrative_mode', 'intuition_story')}`\n"
            f"- 开场核心认知张力：{story_arc.get('central_tension', '')}\n"
            f"- 具象思想实验 / 现象演示：{story_arc.get('concrete_experiment', '')}\n"
            f"- 抽象工具引入动机：{story_arc.get('abstraction_relief', '')}\n"
            f"- **纯直觉/具象镜头（严禁搬运 Stage 0.5 抽象坐标系与方程参数！）**：`{', '.join(intuitive_ids) or 's1'}`\n"
            + (
                f"- **精确数学/几何模型镜头（可引用 Stage 0.5 坐标）**：`{', '.join(math_ids)}`\n"
                if math_ids
                else "- **本片全片以具象直觉/时空叙事推进，不引入抽象坐标系墙**\n"
            )
            + f"```json\n{json.dumps(story_arc.get('beat_outline') or [], ensure_ascii=False, indent=2)}\n```\n"
            "⚠️ 强约束：\n"
            "1. 上表标为 `needs_math_model: false` 的镜头，其 `visual_plan.math_spec` 必须写具象物理/现象/装置/现实场景动画（如列车光钟、双时钟走速对比、卫星轨道），**严禁把抽象坐标点或 Stage 0.5 JSON 塞进这些镜头的画面设计里**！\n"
            "2. 上一镜尾拍必须用自然的问题/悬念钩子衔接到下一镜（如 s1 结尾提出“光速不变会逼出什么后果？”→ s2 立刻用列车光钟演示答案），杜绝各镜割裂。"
        )
    else:
        parts.append(
            "## ⚠️ 开场第 1 镜（s1）对象与问题阐述要求\n"
            "- s1 不编无关情景、也不跳过前提直接抛结论！先清晰界定本片讨论的对象与基本设定，再展示在这个对象上观察到的关键现象或约束，结尾明确抛出核心问题。"
        )
    if genre != "problem" and humanities_ledger and humanities_ledger.get("events"):
        v_era = str(humanities_ledger.get("visual_era") or "ancient_cn")
        era_rules = {
            "ancient_cn": '文明时代已锁定为 `ancient_cn`（中国古代）：`A.drama` 布景仅限 `"palace_cn" | "study_cn" | "moon_river" | "battlefield"`（书斋/日记/聊斋/红楼美学优先用 `"study_cn"`），人物 `role` 仅限 `"cn_emperor" | "cn_general" | "cn_minister" | "cn_scholar" | "cn_lady"`（古代女性如王熙凤/刘姥姥/王氏必用！）`| "cn_peasant"`（乡民/驿卒/茶客必用！）`| "army"`。',
            "modern_intl": '文明时代已锁定为 `modern_intl`（近现代中外政经/哲学/职场/AI 伦理）：`A.drama` 布景**必须**用 `"conference_hall" | "war_room" | "city_morning"`（清晨/早高峰写字楼外，严禁用夜月！）`| "city_night"`（深夜格子间）`| "lab"`，人物 `role` **必须**用 `"statesman" | "economist" | "modern_thinker"`（哲学家/思想家）`| "modern_youth"`（无眼镜现代青年/打工人，与哲学家外貌区分）`| "scientist" | "citizen"`，**严禁使用中式宫殿 `palace` 或中国古代帝王/官帽！**',
            "classical_west": '文明时代已锁定为 `classical_west`（古典/近代西方）：`A.drama` 布景用 `"agora" | "battlefield"`，人物 `role` 仅限 `"philosopher" | "west_monarch" | "west_general" | "west_colonist"`（16–18世纪欧洲总督/种植园主）。',
            "global_mixed": '文明时代已锁定为 `global_mixed`（跨文明大航海/全球贸易）：`A.drama` 设 `era: "global_mixed"`，并给每位角色显式指定其所属文明 `era` 与 `role`（中国海商/士人用 `era:"ancient_cn", role:"cn_scholar"|"cn_peasant"`，西班牙总督/欧洲种植园主**必须**用 `era:"classical_west", role:"west_colonist"`，**严禁给西方总督戴中国皇帝冕旒！**）。',
            "stem": '文明时代已锁定为 `stem`（科学思想实验）：`A.drama` 布景用 `"lab"`，人物 `role` 仅限 `"scientist" | "observer"`。',
        }.get(v_era, "")
        ledger_brief = {
            "domain": humanities_ledger.get("domain"),
            "visual_era": v_era,
            "needs_map": humanities_ledger.get("needs_map"),
            "map_preset": humanities_ledger.get("map_preset"),
            "era_span": humanities_ledger.get("era_span"),
            "theme_recommendation": humanities_ledger.get("theme_recommendation"),
            "core_thesis": humanities_ledger.get("core_thesis"),
            "cast_blocking": humanities_ledger.get("cast_blocking") or [],
            "factions": humanities_ledger.get("factions"),
            **(
                {
                    "territory_state_by_year": humanities_ledger[
                        "territory_state_by_year"
                    ]
                }
                if humanities_ledger.get("territory_state_by_year")
                else {}
            ),
            "places": humanities_ledger.get("places"),
            "events": humanities_ledger.get("events"),
            "primary_sources": humanities_ledger.get("primary_sources"),
        }
        map_hint = (
            f"- **全片时空连续性圣经（必须 100% 严格遵守，底层渲染器会做硬检测！）**：\n"
            f"  1) **{era_rules}**\n"
            "  2) **一镜一时空锚点 + 时间轴严谨标注（严禁倒序串时、严禁单镜塞两场跨洲硬切！）**：\n"
            "     - **一镜只守一个时空舞台（One Shot = One Space-Time Stage）**：严禁在一个 20s 镜头里硬塞两个跨越数十年或两大洲的场景（例如把 1571 马尼拉港和 1640 加勒比蔗园挤在一镜，或把川湘地图和大西洋地图挤在一镜），不同年代/大洲必须分拆到相邻镜头！\n"
            '     - 每镜在 JSON 里注明 `time_window: {start_year, end_year, label, mode}`（`mode` 默认 `"forward"`；若系跨时代哲学/文学对读必须回溯更早时代，须显式写 `mode: "flashback"` 或 `"synthesis"`；若尾镜切入现代生活如深夜写字楼/早高峰地铁，**必须**将 `time_window` 写为 `{"start_year": 2024, "end_year": 2024, "label": "当代 · 现实回扣", "mode": "synthesis"}`，严禁把“1508年贵阳”贴在现代写字楼上！）；\n'
            "  3) **180° 跨镜站位锁定 + 声画/坐标系极性自洽**：\n"
            "     - 把 `cast_blocking` 中每位主角的 `home_slot` 与 `color` 写入 `shared_visual_grammar` 全片贯彻，所有人物必须由 `A.drama` `D.actor` 呈现（严禁手绘火柴人！）；\n"
            "     - 若某镜使用四象限或分层图，必须逐项核对台词与坐标极性完全一致（如横轴左=繁奢、右=清淡，纵轴上=仪式、下=本味，则繁奢+仪式必在**左上**而非右上；口播说“上下层”必须画上下分层而非左右栏；口播说“清晨”必须用 `city_morning` 而非夜月！）。\n"
            f'  4) **景别交替与地理表现力**：全宽电影级浮雕地图 `A.map(ctx, "full", {{ preset: "{humanities_ledger.get("map_preset")}", fullBleed: true, fitPlaces: [...], showGeoNames: true }})` ↔ 槽位防碰撞剧场 `A.drama(ctx, "full", {{ era: "{v_era}", backdrop, layout: "duel"|"trio"|"left_panel" }})` ↔ 悬浮典籍 `A.excerpt` / 双栏对照 `A.compare` 交替剪辑！\n'
            "     - **流放/贬谪/出使/贸易资金路线**（如汴京→黄州、欧美黄金美元流）务必指定用 **`M.journey([起点, 终点], { label, showDistance: true })`** + `fitPlaces` 自动构图 + `M.city` 标清起终点与沿途山川水系（保留历史时期真实地名如“汴京”而非“大梁”），讲清空间尺度与因果张力；\n"
            '     - **极简清场构图**：`A.drama` 镜头绝不允许把 `A.timeline`、柱状图、多张小 `A.card` 和人物叠在同一区域！需「左戏右文/左人右图」时必须指定 `layout: "left_panel"`（人物锁左半场，右侧 `D.panelBox` 放唯一 `A.excerpt` 或数据对比）；做哲学/双方案对比时指定 `A.compare`，严禁在深色夜江上画亮白色大矩形！\n'
            "     - **战争疆域推演**：战国七雄/三国省略 `color` 自动分色，兼并时传 `annexProgress` 并在后续/收尾镜保持 `annexProgress: 1` 统一色，避免“唯一门户”等绝对化表述。"
            if humanities_ledger.get("needs_map")
            else f'- **全片时空连续性圣经（必须 100% 严格遵守！）**：\n  1) **{era_rules}**\n  2) **一镜一时空 + 严谨 `time_window`**：每镜注明 `time_window: {{start_year, end_year, label, mode}}`（跨代对读显式标 `mode: "flashback" | "synthesis"`，现代场景标 `"当代"` 绝不贴古代年份）；严禁单镜强塞两场跨时代硬切；\n  3) 严格遵循 `cast_blocking` 的全片 180° 固定站位与颜色；所有人物一律使用 `A.drama` `D.actor`（严禁退化为火柴人/圆头简笔画！）；\n  4) 以 `A.drama`（槽位布局 `duel`/`left_panel`）+ `A.excerpt` 原典荧光高亮（高度 `h>=220`）+ `A.compare` 深色双栏思辨对照为核心骨架；任何四象限/分层图/昼夜场景必须确保台词方位词与画面坐标 100% 一致（左繁奢右清淡→繁奢在左；说“上下层”画上下层；说“清晨”用 `city_morning` 禁夜月）！'
        )
        parts.append(
            "## Stage 0.3 已校验文史时空连续性圣经（年代·地名坐标·文明服饰·人物 180° 固定站位·一手文献已全部锁定，全片必须严格以此为准！）\n"
            + map_hint
            + '\n- 推荐主题：`theme: "'
            + str(humanities_ledger.get("theme_recommendation") or "dark")
            + '"`；严禁编造账本外的虚假年份或错误地理位置，且**绝不画无意义的 `A.axes` 假折线图**。\n'
            + f"```json\n{json.dumps(ledger_brief, ensure_ascii=False, indent=2)}\n```"
        )
    if genre != "problem" and concept_model and concept_model.get("verified_model"):
        cam_cfg = (
            concept_model.get("camera")
            if isinstance(concept_model.get("camera"), dict)
            else None
        )
        cam_line = (
            f'- 推荐 3D 相机设置：`up: "{cam_cfg.get("up", "z")}", yaw: {cam_cfg.get("yaw", 0.65)}, pitch: {cam_cfg.get("pitch", 0.34)}`（请全片保持统一朝向与正面可见视角，绝不侧视截平面成一条线）\n'
            if cam_cfg
            else ""
        )
        math_ids_for_cm = (
            [
                b["shot"]
                for b in (story_arc.get("beat_outline") or [])
                if b.get("needs_math_model")
            ]
            if story_arc
            else []
        )
        cm_scope_banner = (
            f"（⚠️ 仅限 `needs_math_model: true` 的镜头 {', '.join(math_ids_for_cm)} 使用以下坐标与模型；前置直觉镜头严禁提前使用！）"
            if math_ids_for_cm
            else "（所有镜头的空间构图、交点、平面、曲线与数值必须严格以此为准！）"
        )
        parts.append(
            f"## Stage 0.5 Python 沙箱已验算共享教学模型{cm_scope_banner}\n"
            f"- 模型类型：{concept_model.get('model_type', '')}\n"
            + cam_line
            + f"- 构图与视角建议：{concept_model.get('visual_summary', '')}\n"
            + (
                "- 画面必须肉眼成立的不变量：\n"
                + "\n".join(
                    f"  - {inv}" for inv in (concept_model.get("invariants") or [])
                )
                + "\n"
                if concept_model.get("invariants")
                else ""
            )
            + f"```json\n{concept_model.get('verified_model')}\n```"
        )
    if genre == "problem" and problem_solution:
        sol_brief = {
            "problem_object": problem_solution.get("problem_object")
            or problem_solution.get("scene_hook"),
            "problem_statement": problem_solution.get("problem_statement"),
            "rule_demo": problem_solution.get("rule_demo")
            or problem_solution.get("toy_example"),
            "problem_type": problem_solution.get("problem_type"),
            "intuition_trap": problem_solution.get("intuition_trap"),
            "aha_insight": problem_solution.get("aha_insight"),
            "step_by_step": problem_solution.get("step_by_step"),
            "final_answer": problem_solution.get("final_answer"),
            "general_takeaway": problem_solution.get("general_takeaway"),
            "python_verified": problem_solution.get("python_verified"),
            "verified_facts": problem_solution.get("verified_facts"),
        }
        parts.append(
            "## Stage 0 已验算解题定稿（全部数值必须严格以此为准；s1 只能用 problem_object + problem_statement + rule_demo 干净阐述原始题意，严禁混入解法构造或剧透 final_answer！）\n"
            f"```json\n{json.dumps(sol_brief, ensure_ascii=False, indent=2)}\n```"
        )
    bg = str(
        profile.get("background_summary") or profile.get("custom_background") or ""
    ).strip()
    if bg:
        parts.append(
            f"## 学习背景与配套课程卡片脉络（后半程推导请忠实承接卡片中的递推/方程/核心结论，不要丢弃关键步骤）\n{bg[:2800]}"
        )
    if previous_plan and user_script_feedback.strip():
        parts.append(
            "## 上一版待修订剧本\n"
            f"```json\n{json.dumps(previous_plan, ensure_ascii=False)[:4000]}\n```\n\n"
            f"## 用户修改意见（请针对性调整，其余优秀镜头保留）\n{user_script_feedback.strip()}"
        )
    elif user_script_feedback.strip():
        parts.append(f"## 用户补充要求\n{user_script_feedback.strip()}")
    parts.append("请直接输出完整合法 JSON 对象（只输出 JSON，不要写任何 JS 代码）。")
    return "\n\n".join(parts)


def _normalize_quick_story(
    raw: Any,
    topic: str,
    *,
    target_shots: Optional[tuple[int, int]] = None,
    shot_dur_range: Optional[tuple[int, int]] = None,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """将 Stage 1 规划输出归一化为标准 story + 每镜 visual_plan 映射。"""
    if not isinstance(raw, dict):
        raise VideoError("精讲快片分镜规划返回格式不是 JSON 对象")
    raw_shots = raw.get("shots")
    if not isinstance(raw_shots, list) or not raw_shots:
        raise VideoError("精讲快片分镜规划缺少 shots 列表")

    min_shots, max_shots = target_shots or (MIN_QUICK_SHOTS, 4)
    min_dur, max_dur = shot_dur_range or (12, 18)
    dur_lo = max(8.0, float(min_dur) - 2.0)
    dur_hi = min(30.0, float(max_dur) + 4.0)

    title = str(raw.get("title") or topic).strip()[:60] or topic
    logline = str(raw.get("logline") or "").strip()[:180]
    raw_theme = str(raw.get("theme") or "dark").strip().lower()
    theme = "light" if raw_theme == "light" else "dark"
    grammar = str(raw.get("shared_visual_grammar") or "").strip()[:400]

    shots: list[dict[str, Any]] = []
    plans: dict[str, dict[str, Any]] = {}
    for idx, item in enumerate(raw_shots[:max_shots], start=1):
        if not isinstance(item, dict):
            continue
        sid = f"s{idx}"
        stitle = str(item.get("title") or f"镜头 {idx}").strip()[:40]
        try:
            dur = round(float(item.get("duration") or ((min_dur + max_dur) / 2)), 1)
        except (TypeError, ValueError):
            dur = float((min_dur + max_dur) / 2)
        dur = max(dur_lo, min(dur_hi, dur))
        nu = str(item.get("new_understanding") or stitle).strip()[:180]

        caps: list[dict[str, Any]] = []
        for cap in (item.get("captions") or [])[:8]:
            if not isinstance(cap, dict):
                continue
            zh = str(cap.get("zh") or "").strip()
            en = str(cap.get("en") or "").strip()
            if not zh:
                continue
            try:
                st = max(0.2, min(dur - 1.0, float(cap.get("start", 0.4))))
                ed = max(st + 0.8, min(dur - 0.2, float(cap.get("end", st + 3.5))))
            except (TypeError, ValueError):
                continue
            caps.append(
                {
                    "start": round(st, 2),
                    "end": round(ed, 2),
                    "zh": zh[:40],
                    "en": en[:80],
                }
            )
        if not caps:
            caps = [
                {
                    "start": 0.4,
                    "end": round(dur - 0.4, 2),
                    "zh": stitle[:22],
                    "en": stitle[:40],
                }
            ]
        caps.sort(key=lambda c: c["start"])
        for i in range(1, len(caps)):
            if caps[i]["start"] < caps[i - 1]["end"] + 0.15:
                caps[i - 1]["end"] = round(
                    max(caps[i - 1]["start"] + 0.6, caps[i]["start"] - 0.15), 2
                )

        tw = item.get("time_window")
        shot_entry: dict[str, Any] = {
            "id": sid,
            "title": stitle,
            "duration": dur,
            "new_understanding": nu,
            "captions": caps,
            "theme": theme,
        }
        if isinstance(tw, dict):
            shot_entry["time_window"] = tw
        shots.append(shot_entry)
        vp = item.get("visual_plan")
        plans[sid] = vp if isinstance(vp, dict) else {"summary": str(vp or nu)}

    if len(shots) < min_shots:
        raise VideoError(
            f"精讲快片分镜规划必须包含 {min_shots}–{max_shots} 个完整镜头（当前仅解析出 {len(shots)} 镜），请不要截断，完整输出 {min_shots}–{max_shots} 镜 JSON"
        )

    raw_goals = raw.get("learning_goals")
    goals: list[dict[str, Any]] = []
    if isinstance(raw_goals, list):
        for idx, g in enumerate(raw_goals[:4], start=1):
            if isinstance(g, dict):
                goals.append(
                    {
                        "id": str(g.get("id") or f"g{idx}"),
                        "question": str(g.get("question") or topic)[:160],
                        "takeaway": str(g.get("takeaway") or logline or title)[:200],
                    }
                )
    if not goals:
        goals = [{"id": "g1", "question": topic, "takeaway": logline or title}]

    story = {
        "title": title,
        "logline": logline,
        "theme": theme,
        "shared_visual_grammar": grammar,
        "narrative_design": {"central_question": topic},
        "learning_goals": goals,
        "shots": shots,
    }
    return story, plans


def _record_credits_helper(
    *,
    task_path: Path,
    lock: threading.Lock,
    totals: dict[str, int],
    default_llm: Any,
    response: Any,
    llm_obj: Any = None,
) -> None:
    usage = getattr(response, "usage", None)
    if not usage:
        return
    try:
        from services.pricing import calc_llm_credits

        target_llm = llm_obj or default_llm
        meta = getattr(response, "metadata", None) or {}
        model_name = (
            (meta.get("model") if isinstance(meta, dict) else None)
            or getattr(target_llm, "model_name", None)
            or getattr(target_llm, "model", None)
            or "deepseek-v4-flash"
        )
        added = int(calc_llm_credits(str(model_name), usage) or 0)
        if added <= 0:
            return
        with lock:
            totals["credits"] += added
            tdata = _read_json(task_path)
            tdata["credits_spent"] = int(tdata.get("credits_spent") or 0) + added
            _save(task_path, tdata)
    except Exception:  # pylint: disable=broad-except
        logger.debug("记录精讲快片积分跳过", exc_info=True)


async def plan_quick_story(
    *,
    lesson: dict[str, Any],
    workdir: Path,
    user_script_feedback: str = "",
    report: Optional[Callable[[str, float, str], None]] = None,
    llm: Any = None,
    max_credits: int = 0,
    target_shots: Optional[tuple[int, int]] = None,
    shot_dur_range: Optional[tuple[int, int]] = None,
    genre: str = "",
    enable_concept_model: Optional[bool] = None,
    ablation_flags: Optional[dict[str, Any]] = None,
    skip_export: bool = False,
) -> dict[str, Any]:
    """执行 Stage 0（解题模式先验算）+ Stage 1（low 思考全局分镜定稿），产出 quick-plan.json 与 draft.json。"""
    del max_credits
    flags = resolve_ablation_flags(ablation_flags)
    user_id = lesson["user_id"]
    topic = lesson["topic"]
    profile = lesson.get("learner_profile") or {}
    resolved_genre = (
        (genre or lesson.get("genre") or profile.get("genre") or "concept")
        .strip()
        .lower()
    )
    if resolved_genre not in ("concept", "problem"):
        resolved_genre = "concept"

    workdir.mkdir(parents=True, exist_ok=True)
    task_path = workdir / "quick-task.json"
    plan_path = workdir / "quick-plan.json"
    previous_plan = _read_json(plan_path) if plan_path.is_file() else None
    min_s, max_s = target_shots or (MIN_QUICK_SHOTS, 4)

    model = llm or get_llm()
    lock = threading.Lock()
    totals = {"credits": int(_read_json(task_path).get("credits_spent") or 0)}

    def _rec(resp: Any, llm_obj: Any = None) -> None:
        _record_credits_helper(
            task_path=task_path,
            lock=lock,
            totals=totals,
            default_llm=model,
            response=resp,
            llm_obj=llm_obj,
        )

    problem_sol: Optional[dict[str, Any]] = None
    concept_mod: Optional[dict[str, Any]] = None
    humanities_led: Optional[dict[str, Any]] = None
    story_arc: Optional[dict[str, Any]] = None
    audience_level = resolve_audience_level(lesson, flags)
    resolved_series = (
        str(lesson.get("series_kind") or profile.get("series_kind") or "")
        .strip()
        .lower()
    )
    bg = str(
        profile.get("background_summary") or profile.get("custom_background") or ""
    ).strip()
    if resolved_genre == "problem":
        if flags["enable_python_grounding"]:
            problem_sol = await problem_solver.solve_and_verify_problem(
                topic=topic,
                llm=model,
                workdir=workdir,
                extra_context=bg,
                record_credits=_rec,
                report=report,
            )
    else:
        if flags["enable_story_first"] and resolved_series != "llm_evolution":
            story_arc = await plan_narrative_arc(
                topic=topic,
                profile=profile,
                audience_level=audience_level,
                llm=model,
                workdir=workdir,
                target_shots=target_shots,
                user_script_feedback=user_script_feedback,
                record_credits=_rec,
                report=report,
            )

        run_cm = (
            (llm is None)
            if enable_concept_model is None
            else bool(enable_concept_model)
        )
        if (
            run_cm
            and flags["enable_humanities_grounding"]
            and resolved_series != "llm_evolution"
            and humanities_grounder.needs_humanities_ledger(topic, story_arc)
        ):
            humanities_led = await humanities_grounder.build_and_verify_ledger(
                topic=topic,
                llm=model,
                workdir=workdir,
                extra_context=bg,
                story_arc=story_arc,
                record_credits=_rec,
                report=report,
            )

        math_shot_ids = (
            [
                b["shot"]
                for b in (story_arc.get("beat_outline") or [])
                if b.get("needs_math_model")
            ]
            if story_arc
            else None
        )
        needs_cm_for_arc = (
            False
            if humanities_led is not None
            else (True if math_shot_ids is None else bool(math_shot_ids))
        )
        if run_cm and flags["enable_python_grounding"] and needs_cm_for_arc:
            cm_context = bg
            if story_arc and math_shot_ids:
                scope_note = (
                    f"【仅需为后半程数学/几何镜头 {', '.join(math_shot_ids)} 建立精确共享坐标模型；前置直觉镜头无需坐标】\n"
                    f"{story_arc.get('math_model_scope') or ''}"
                ).strip()
                cm_context = f"{scope_note}\n\n{bg}".strip() if bg else scope_note
            concept_mod = await concept_modeler.build_and_verify_concept_model(
                topic=topic,
                llm=model,
                workdir=workdir,
                extra_context=cm_context,
                record_credits=_rec,
                report=report,
            )

    if report:
        shot_span = f"{min_s} 镜" if min_s == max_s else f"{min_s}–{max_s} 镜"
        stage_desc = (
            f"正在设计 {shot_span}悬念破局式解题分镜与可视化方案"
            if resolved_genre == "problem"
            else f"正在结合你的画像设计 {shot_span}连贯剧本与视觉方案"
        )
        report("agent_story", 0.28, stage_desc)

    plan_system_prompt = (
        _LLM_EVOLUTION_PLAN_SYSTEM_PROMPT
        if resolved_series == "llm_evolution"
        else _PROBLEM_PLAN_SYSTEM_PROMPT
        if resolved_genre == "problem"
        else _QUICK_PLAN_SYSTEM_PROMPT
    )
    plan_messages: list[dict[str, Any]] = [
        {
            "role": "system",
            "content": plan_system_prompt,
        },
        {
            "role": "user",
            "content": _build_plan_user_prompt(
                topic=topic,
                profile=profile,
                user_script_feedback=user_script_feedback,
                previous_plan=previous_plan,
                target_shots=target_shots,
                shot_dur_range=shot_dur_range,
                genre=resolved_genre,
                series_kind=resolved_series,
                problem_solution=problem_sol,
                concept_model=concept_mod,
                humanities_ledger=humanities_led,
                story_arc=story_arc,
                audience_level=audience_level,
            ),
        },
    ]

    last_error = ""
    story: Optional[dict[str, Any]] = None
    plans: dict[str, dict[str, Any]] = {}
    for effort in ("low", "none", "none"):
        resp = await _complete(
            model,
            plan_messages,
            {
                "temperature": 0.3,
                "max_tokens": 12000 if effort == "low" else 8000,
                "reasoning_effort": effort,
            },
        )
        _record_credits_helper(
            task_path=task_path,
            lock=lock,
            totals=totals,
            default_llm=model,
            response=resp,
        )
        content = getattr(resp, "content", "") or ""
        finish_reason = getattr(resp, "finish_reason", None)
        if getattr(resp, "is_error", False) or not content.strip():
            meta = getattr(resp, "metadata", None) or {}
            last_error = str(meta.get("error_message") or finish_reason or "空响应")
            if finish_reason == "length" and effort == "low":
                continue
            continue
        try:
            parsed = parse_json(content)
            story, plans = _normalize_quick_story(
                parsed,
                topic,
                target_shots=target_shots,
                shot_dur_range=shot_dur_range,
            )
            await tenant.guard_story_output(story, user_id=user_id, explicit=True)
            break
        except VideoError as exc:
            last_error = str(exc)
            plan_messages.append({"role": "assistant", "content": content[:3000]})
            plan_messages.append(
                {
                    "role": "user",
                    "content": f"剧本校验未通过：{last_error}。请修正后直接输出完整 JSON。",
                }
            )

    if story is None:
        raise VideoError(f"精讲快片分镜规划失败：{last_error[:240] or '请重试'}")

    if story_arc:
        story["narrative_design"] = {
            **(story.get("narrative_design") or {}),
            "narrative_mode": story_arc.get("narrative_mode"),
            "audience_level": audience_level,
            "central_tension": story_arc.get("central_tension"),
            "concrete_experiment": story_arc.get("concrete_experiment"),
            "abstraction_relief": story_arc.get("abstraction_relief"),
        }

    plan_doc = {
        "generator": "quick_film",
        "genre": resolved_genre,
        "audience_level": audience_level,
        "story": story,
        "visual_plans": plans,
        **({"story_arc": story_arc} if story_arc else {}),
        **({"problem_solution": problem_sol} if problem_sol else {}),
        **({"concept_model": concept_mod} if concept_mod else {}),
        **({"humanities_ledger": humanities_led} if humanities_led else {}),
    }
    _save(plan_path, plan_doc)
    _save(workdir / "draft.json", story)
    if report:
        report(
            "agent_story",
            0.95,
            f"分镜剧本已定稿（{len(story['shots'])} 镜 · 共 {round(sum(s['duration'] for s in story['shots']), 1)} 秒）",
        )
    return plan_doc


async def _author_single_shot(
    *,
    story: dict[str, Any],
    shot: dict[str, Any],
    shot_index: int,
    shot_total: int,
    visual_plan: dict[str, Any],
    visual_dir: Path,
    topic: str,
    user_id: str,
    model: Any,
    v_model: Any,
    is_mock_llm: bool,
    record_credits: Callable[[Any, Any], None],
    on_tick: Callable[[str], None],
    previous_source: str = "",
    revision_note: str = "",
    max_credits: int = 0,
    totals: dict[str, int],
    genre: str = "concept",
    problem_solution: Optional[dict[str, Any]] = None,
    concept_model: Optional[dict[str, Any]] = None,
    humanities_ledger: Optional[dict[str, Any]] = None,
    shot_beat: Optional[dict[str, Any]] = None,
    audience_level: str = "standard",
    ablation_flags: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """对单个镜头执行 Stage 2（reasoning_effort='none' 写码 + 沙箱预演 + 视觉看图自修）。"""
    flags = resolve_ablation_flags(ablation_flags)
    sid = shot["id"]
    grammar = story.get("shared_visual_grammar") or ""
    aud_spec = (
        AUDIENCE_LEVEL_SPECS.get(audience_level) or AUDIENCE_LEVEL_SPECS["standard"]
    )
    shot_brief = {
        "film_title": story.get("title"),
        "shot_position": f"第 {shot_index}/{shot_total} 镜",
        "audience_level": audience_level,
        "shared_visual_grammar": grammar,
        "theme": shot.get("theme") or story.get("theme") or "dark",
        "shot": shot,
        "visual_plan": visual_plan,
    }
    user_parts = [
        "## 已定稿单镜分镜与视觉方案（严格按此实现，保持全片统一色板与符号体系）",
        f"```json\n{json.dumps(shot_brief, ensure_ascii=False, indent=2)}\n```",
    ]
    is_intuitive_only_shot = bool(
        flags["enable_story_first"]
        and genre != "problem"
        and isinstance(shot_beat, dict)
        and shot_beat.get("needs_math_model") is False
    )
    if genre == "problem" and problem_solution:
        no_spoiler = (
            "⚠️ 本镜是第 1 镜「原始对象与题意阐述」：只画原始题目对象、`rule_demo` 最简题意实例与精确所求；绝对禁止提前画出解题构造（如赌徒/鞅/染色/抽屉）或泄露最终答案！"
            if shot_index == 1
            else ""
        )
        facts_str = str(problem_solution.get("verified_facts") or "").strip()
        obj_str = str(
            problem_solution.get("problem_object")
            or problem_solution.get("scene_hook")
            or ""
        ).strip()
        demo_str = str(
            problem_solution.get("rule_demo")
            or problem_solution.get("toy_example")
            or ""
        ).strip()
        user_parts.append(
            "## 题目讲解数值锁定（Stage 0 Python 沙箱已验算，画面中所有数字/概率/节点严禁偏离！）\n"
            + (f"- 研究对象与前提：{obj_str}\n" if obj_str and shot_index == 1 else "")
            + f"- 原始题面：{problem_solution.get('problem_statement', '')}\n"
            + (
                f"- 第 1 镜纯题意小实例：{demo_str}\n"
                if demo_str and shot_index == 1
                else ""
            )
            + (
                f"- 最终答案（仅限后半程揭晓）：{problem_solution.get('final_answer', '')}\n"
                if shot_index > 1
                else ""
            )
            + (f"- 验算数据包：{facts_str[:1000]}\n" if facts_str else "")
            + (f"- {no_spoiler}\n" if no_spoiler else "")
        )
    elif is_intuitive_only_shot and isinstance(shot_beat, dict):
        user_parts.append(
            f"## 叙事直觉镜头聚焦（本镜角色：`{shot_beat.get('role', 'intuitive')}` · 受众层级：`{audience_level}` {aud_spec['label']}）\n"
            f"- 画面主体聚焦：{shot_beat.get('visual_focus') or shot.get('new_understanding') or ''}\n"
            f"- 本镜叙事目标：{shot_beat.get('summary') or shot.get('new_understanding') or ''}\n"
            f"- 符号尺度约束：{aud_spec['symbol_policy']}\n"
            "- ⚠️ **严禁抢跑抽象坐标**：本镜为具象现象/思想实验/现实印证镜，请用生动可感的物理装置、对比运动、同步时钟、光脉冲或现实场景动画把直觉演透，"
            "**绝对禁止**擅自塞入未要求的抽象时空坐标系、无意义空 `A.axes` 网格或大段公式墙！"
        )
    elif shot_index == 1:
        user_parts.append(
            "## ⚠️ 第 1 镜对象界定与问题阐述聚焦\n"
            "- 本镜核心职责是清晰界定本片讨论的对象（是什么、在系统哪一层、基本条件）与具体要回答的核心问题；\n"
            "- 不编多余情景剧，也严禁把后半程的新架构/解法结论提前堆进第 1 镜。"
        )
    if genre != "problem" and humanities_ledger and humanities_ledger.get("events"):
        v_era = str(humanities_ledger.get("visual_era") or "ancient_cn")
        cast_b = humanities_ledger.get("cast_blocking") or []
        ledger_for_shot = {
            "visual_era": v_era,
            "map_preset": humanities_ledger.get("map_preset"),
            "needs_map": humanities_ledger.get("needs_map"),
            "era_span": humanities_ledger.get("era_span"),
            "cast_blocking": cast_b,
            "factions": humanities_ledger.get("factions"),
            **(
                {
                    "territory_state_by_year": humanities_ledger[
                        "territory_state_by_year"
                    ]
                }
                if humanities_ledger.get("territory_state_by_year")
                else {}
            ),
            "places": humanities_ledger.get("places"),
            "events": humanities_ledger.get("events"),
            "primary_sources": humanities_ledger.get("primary_sources"),
        }
        era_strict_line = {
            "ancient_cn": '文明时代=`ancient_cn`：`A.drama` 仅限 `backdrop: "palace_cn"|"study_cn"|"moon_river"|"battlefield"`（书斋/日记/聊斋/红楼美学优先 `"study_cn"`），`role` 仅限 `"cn_emperor"|"cn_general"|"cn_minister"|"cn_scholar"|"cn_lady"|"cn_peasant"|"army"`（女性角色如王熙凤/刘姥姥/王氏必用 `"cn_lady"`，乡民/驿卒必用 `"cn_peasant"`）。',
            "modern_intl": '文明时代=`modern_intl`：`A.drama` **必须**用 `backdrop: "conference_hall"|"war_room"|"city_morning"|"city_night"|"lab"`（清晨/白天必用 `"city_morning"` 严禁画夜月！），`role` **必须**用 `"statesman"|"economist"|"modern_thinker"|"modern_youth"|"scientist"|"citizen"`（哲学家与现代青年/打工人请分别用 `"modern_thinker"` 与 `"modern_youth"` 区分外貌，**严禁使用 `palace`/`emperor`/`minister`！**）。',
            "classical_west": '文明时代=`classical_west`：`A.drama` 用 `backdrop: "agora"|"battlefield"`，`role` 用 `"philosopher"|"west_monarch"|"west_general"|"west_colonist"`。',
            "global_mixed": '文明时代=`global_mixed`（跨文明大航海/贸易）：`A.drama` 设 `era: "global_mixed"`，中国人物传 `era: "ancient_cn", role: "cn_scholar"|"cn_peasant"`，欧洲总督/种植园主**必须**传 `era: "classical_west", role: "west_colonist"`，**严禁西方人物戴中式冕旒！**',
            "stem": '文明时代=`stem`：`A.drama` 用 `backdrop: "lab"`，`role` 用 `"scientist"|"observer"`。',
        }.get(v_era, "")
        user_parts.append(
            "## ⚠️ 文史时空连续性圣经（Stage 0.3 已校验并已将全部 places 自动注入地图引擎 — 渲染器会对时代串戏、站位反转、人物重叠、漏画地名做硬门禁拦截！）\n"
            f"```json\n{json.dumps(ledger_for_shot, ensure_ascii=False, indent=2)}\n```\n"
            "文史地图、剧场与连续性铁律：\n"
            f"1. **文明时代铁律**：{era_strict_line}\n"
            "2. **180° 固定站位、禁火柴人、禁道具叠穿人物与时间角标一致（硬拦截 `actor_overlap` / `actor_ui_overlap` / `actor_graphics_overlap` / `raw_actor_id` / `canvas_date_drift` / `blocking_violation`）**：\n"
            '   - **凡人物必用 `D.actor`**：严禁用 `ctx.arc`/`A.dot`/`ctx.lineTo` 手绘火柴人或圆头简笔画小人（如驿卒李自成、塞尔、朱庆馀、现代打工人一律走 `D.actor`！）；无名路人必须写 `name: "路人"` 或 `name: ""`，严禁留空/误印裸编号 `"g1"`；\n'
            '   - **严禁在 `D.actor` 头部/躯干上叠画手绘道具、帐篷、长矛、箭头或边框**（引擎会直接以 `actor_graphics_overlap` 硬阻断！）；`A.map` 的 `year` 与 `A.drama` 的 `banner` 请直接传 `"auto"` 或与本镜 `shot.time_window.label` 一致（严禁硬编码冲突年份触发 `canvas_date_drift`！）；\n'
            '   - `A.drama` **优先传 `layout: "duel" | "trio" | "left_panel"` 并直接按槽位名放人**：`D.actor("id", "left"|"center"|"right", { role, name, title, color, spotlight })`，**严格遵守 `cast_blocking` 中每人的 `home_slot` 与 `color`**；同屏需要人物 + 右侧引文/数据时**必须设 `layout: "left_panel"`** 并把面板画在 `D.panelBox`（`[676, 152, 1230, 514]`）内；\n'
            "   - `A.excerpt` 卡片高度必须 `>= 220px`（避免正文截断触发 `excerpt_truncated`！）；字幕提到的所有出场角色与方位（左屏/右屏、上层/下层、四象限极性）必须肉眼真实存在且完全对齐！\n"
            "3. **全宽地图自动构图与鲜活路线（硬拦截 `missing_map_place` / `empty_map_frame`）**：\n"
            '   - 凡展示贬谪/出使/迁徙/跨洋物种贸易流动，直接写 `const M = A.map(ctx, "full", { preset: "'
            + str(humanities_ledger.get("map_preset") or "china_central")
            + '", fullBleed: true, fitPlaces: ["起点","终点"], showGeoNames: true, year: "...", eraSub: "..." })` + **`M.journey(["起点","终点"], { color: "sun", label: "...", progress })`** + `M.city(...)` 标出所有关键城邑；凡展示气候寒潮、疫病蔓延或作物扩散，直接用 **`M.spread("核心地", { radiusKm: 650, color: "blue"|"coral"|"sun", label: "...", progress })`**；\n'
            '   - 战争疆域推演：若账本含 `territory_state_by_year`，每镜先调 **`M.applyState(本镜起始年疆域快照)`** 完整保留前镜已归属疆域（绝不漏画前镜已统一版图！），再演本镜新兼并与 `M.route([...], { style: "war" })`，同屏 `M.city` ≤ 4 处，**地图镜内严禁叠加杂乱柱状图压住城名**；\n'
            "4. **悬浮磨砂 `A.excerpt` 与深色双栏 `A.compare`**：引用一手文献用 `A.excerpt(ctx, D.panelBox 或 [820,152,1230,510], ...)`（绝不压住左上角标/左下年代条！）；做双视角思辨/方案对比（如变与不变、班柯 vs 双挂钩）直接调用 **`A.compare(ctx, [100, 206, 1180, 518], { left, right, bridge, progress })`**，**严禁在深色夜江上用 `ctx.fillRect` 手画刺眼的浅白/米色大矩形！**"
        )
    if (
        genre != "problem"
        and not is_intuitive_only_shot
        and concept_model
        and concept_model.get("verified_model")
    ):
        invs = "\n".join(f"- {inv}" for inv in (concept_model.get("invariants") or []))
        cam_cfg = (
            concept_model.get("camera")
            if isinstance(concept_model.get("camera"), dict)
            else None
        )
        cam_hint = (
            f'- **推荐 3D 相机参数**：在 `A.scene3d(ctx, {{ ..., up: "{cam_cfg.get("up", "z")}", yaw: {cam_cfg.get("yaw", 0.65)}, pitch: {cam_cfg.get("pitch", 0.34)} }})` 中务必传入 `up: "{cam_cfg.get("up", "z")}"`，让竖直 Z 轴（圆锥中轴/磁场/重力）真正竖直朝上、截平面与交线正面清晰展开（绝不侧视成一条细线）！\n'
            if cam_cfg
            else ""
        )
        sym_reg = concept_model.get("symbol_registry") or []
        sym_hint = (
            "- **全片 STEM 符号与配色连续性圣经（所有镜头必须沿用一致色系与左右位置，亦可调用 `A.symbolColor(sym)` 与 `A.verifiedModel()`）**：\n"
            + f"```json\n{json.dumps(sym_reg, ensure_ascii=False)}\n```\n"
            if sym_reg
            else ""
        )
        user_parts.append(
            "## ⚠️ 全片共享已验算几何/物理模型（Python 沙箱 assert 通过 — 必须直接复制使用，严禁自己口算编造新坐标！）\n"
            + cam_hint
            + sym_hint
            + f"- 构图要点：{concept_model.get('visual_summary', '')}\n"
            + (f"- 必须肉眼成立的不变量：\n{invs}\n" if invs else "")
            + f"```json\n{concept_model.get('verified_model')}\n```\n"
            "硬性要求：\n"
            "1. 凡字幕提到的点/交点/平面/曲线/切线/法线，必须直接复用上面 Python 验算过的精确坐标与线段端点（如 `tangent_seg`、`normal_seg`，绝不可自己拼 `T ± len*T` 导致切线偏离切点 `P`！）；光滑曲线用验证公式以 `>= 60` 点采样（或 `A.plot`），**凡 ODE/混沌/动力系统/天体轨线，绝不可只连 JSON 里 10 来个稀疏折线点，必须直接按方程参数在 JS 中做 RK4 / 解析密采样（`>= 400–1200` 点）**；切线/法线/等势线/延长线务必用 `width >= 2.2` 与高对比色；\n"
            '2. **2D 保角保形与防压线标注铁律**：凡 2D 几何、光学反射、圆、切线法线垂直、角度平分图，调用 `A.axes` 时**必须传 `equal: true`**；标注曲线/点/矢量/焦点/极值一律优先用 `A.label(ctx, "P", x, y, { color, side })`（自动 8 方向避让与防压线胶囊，杜绝 `text_over_graphics`）；二维水波干涉/电势/密度连续场请直接用 `A.heatmap(ctx, ax, (x,y)=>val, { palette: "wave"|"diverging" })`；\n'
            '3. **2D → 3D 升维拓展与奇点防护**：若模型为 `hybrid_2d_to_3d` 或分镜要求升维，可用 `A.scene3d` + `S.revolve(pts2d, { axis: "x"|"z", progress })` 把 2D 曲线实时扫掠成 3D 旋转曲面，或把 `pitch` 从 `1.52` 平滑过渡到 `0.34` 完成 2D 俯视到 3D 立体的升维镜头；含 `1/r` 奇点的 3D 势场曲面务必软化分母 `Math.sqrt(r*r + 0.12)` 或传 `S.surface(..., { zClamp: [-2.2, 2.2] })` 避免冲顶削平；\n'
            "4. `S.fit(pts)` 只传入核心密采样 3D 主体几何点，**严禁把远端辅助图例或空大包围盒塞进 `S.fit`**；`draw(ctx, t, d, A)` 中严禁把几何顶点变量命名为 `A`（请命名为 `pA`/`vA`/`A1`）；\n"
            "5. 所有 `Math.asin(v)`/`Math.acos(v)` 务必写成 `Math.asin(A.clamp(v, -1, 1))`，所有 `Math.sqrt(v)` 务必写成 `Math.sqrt(Math.max(0, v))`，绝不出现 `NaN`；切勿用 `globalAlpha < 1` 调暗次要文字（请用 `A.C.muted` 保持 `globalAlpha = 1`）。"
        )
    if previous_source and revision_note.strip():
        user_parts.append(
            "## 需要按用户意见修改的上一版镜头源码\n"
            f"```js\n{previous_source[:4500]}\n```\n\n"
            f"## 用户修改意见（务必针对性落实，保持其余优点）\n{revision_note.strip()}"
        )
    user_parts.append(
        "## ⚠️ 全幅构图与防碰撞硬红线（每镜必守）\n"
        "1. **1280×720 全幅均衡**：画布中心在 `x = 640`，主视觉区域必须合理分布在 `x ∈ [90, 1190], y ∈ [150, 540]`，**严禁把图元全部挤在左半边 `x < 750` 造成右半边大片黑屏**！\n"
        "2. **`A.card` 高度与容器安全区**：`A.card` 是封闭文案卡片，**绝对禁止**在 `A.card` 内部再画子框/节点/额外文字；2 行短卡请用 `{ title, sub }` 且 `h >= 76`（多行 `lines` 卡片需 `h >= 135`），竖向相邻卡片间距 `>= 20px`；凡需在框内画神经网络、子模块或公式，必须改用 `A.container(ctx, x, y, w, h, { label })`，且框内所有节点/图形的顶部坐标必须满足 `y_top >= container.y + 50`，严禁圆点或线条盖住顶部标题！\n"
        '3. **箭头、网格与公式零穿刺**：箭头起止点必须贴在模块外边缘外侧（留 8px 间距），箭头加标注一律直接传 `A.arrow(..., { label: "..." })` 或 `A.connect(..., { label: "..." })`（严禁把 `A.text` 直接画在箭头中点压线！）；`A.text`/`A.card` 中严禁出现原始下划线或尖号公式如 `d_c=512`、`W_UK`（必须改用 `A.math` 排版或写成自然中文如 `512 维`、`下投影矩阵`）；高亮 `A.grid` 单元格请用 `cellFn` 的 `highlight: true` 或 `G.cell(r, c)`，若需在格子中间放圆点/棋子请传 `labelPos: "top-left"` 把格子编号放左上角避让，**严禁手猜 `gridY + 40` 硬画 `strokeRect`**；双坐标图并排时严禁跨图连线穿过右侧 y 轴刻度数字，底部总结文案须与坐标轴底边保持 `>= 24px` 间距。\n'
        "4. **拒绝纯静态文字 PPT**：严禁用两张大文字框凑完整镜时长，必须有真实的机制流动、状态转移、数值变化或结构拆解动画。\n\n"
        "请严格按照上述分镜、时长、字幕时间轴与 `visual_plan` 编写本镜的确定性 Canvas 动画源码，"
        '只输出一个合法 JSON 对象（至少包含 `"source"` 字段；如需微调本镜字幕可同时给出 `"captions"`）。'
    )

    base_messages: list[dict[str, Any]] = [
        {"role": "system", "content": micro._MICRO_SYSTEM_PROMPT},
        {"role": "user", "content": "\n\n".join(user_parts)},
    ]
    messages: list[dict[str, Any]] = list(base_messages)

    best: Optional[
        tuple[
            tuple[int, int, int, int],
            dict[str, Any],
            str,
            list[str],
            dict[str, Any],
            dict[str, Any],
        ]
    ] = None
    last_error = ""
    last_needs_thinking = False

    for attempt in range(1, MAX_SHOT_ROUNDS + 1):
        if attempt > 1 and max_credits > 0 and totals["credits"] >= max_credits:
            logger.info("精讲快片达到预算上限，提前结束 %s 修复循环", sid)
            break
        use_low = attempt >= 3 and last_needs_thinking
        on_tick(
            f"{sid} 编写源码（第 {attempt}/{MAX_SHOT_ROUNDS} 轮{'·深度排版' if use_low else ''}）"
        )
        response = await _complete(
            model,
            messages,
            {
                "temperature": 0.25 if attempt == 1 else 0.12,
                "max_tokens": 12000,
                "reasoning_effort": "low" if use_low else "none",
            },
        )
        record_credits(response, None)
        content = getattr(response, "content", "") or ""
        if getattr(response, "is_error", False) or not content.strip():
            meta = getattr(response, "metadata", None) or {}
            reason = (
                meta.get("error_message")
                or getattr(response, "finish_reason", None)
                or "空响应"
            )
            last_error = f"{sid} 生成失败：{content[:160] or reason}"
            last_needs_thinking = False
            messages = list(base_messages) + [
                {
                    "role": "user",
                    "content": f"上次调用失败（{last_error}），请重新输出完整 JSON。",
                }
            ]
            continue

        try:
            parsed = parse_json(content)
            if not isinstance(parsed, dict):
                raise VideoError("返回格式不是 JSON 对象")
            source = str(parsed.get("source") or "").strip()
            if not source:
                raise VideoError("返回缺少 source 源码")
            cur_shot = dict(shot)
            if humanities_ledger and isinstance(humanities_ledger, dict):
                if humanities_ledger.get("places"):
                    cur_shot["extra_places"] = humanities_ledger["places"]
                cur_shot["continuity"] = {
                    "visual_era": humanities_ledger.get("visual_era") or "ancient_cn",
                    "cast_blocking": humanities_ledger.get("cast_blocking") or [],
                    **(
                        {"time_window": cur_shot["time_window"]}
                        if isinstance(cur_shot.get("time_window"), dict)
                        else {}
                    ),
                }
            elif concept_model and isinstance(concept_model, dict):
                if concept_model.get("verified_model"):
                    cur_shot["verified_model"] = concept_model["verified_model"]
                if concept_model.get("symbol_registry"):
                    cur_shot["continuity"] = {
                        "visual_era": "stem",
                        "symbol_registry": concept_model["symbol_registry"],
                    }
            if isinstance(parsed.get("captions"), list) and parsed["captions"]:
                tmp_story, _ = micro._normalize_payload(
                    {
                        "title": cur_shot["title"],
                        "duration": cur_shot["duration"],
                        "theme": cur_shot.get("theme") or "dark",
                        "captions": parsed["captions"],
                        "source": source,
                    },
                    topic,
                    int(round(float(cur_shot["duration"]))),
                )
                cur_shot["captions"] = tmp_story["shots"][0]["captions"]
                await tenant.guard_story_output(
                    tmp_story, user_id=user_id, explicit=True
                )
            await asyncio.to_thread(render_canvas.validate_source, source)
        except VideoError as exc:
            last_error = str(exc)
            messages.append({"role": "assistant", "content": content[:4000]})
            messages.append(
                {
                    "role": "user",
                    "content": f"静态/安全检查未通过：{last_error}\n请修复后重新输出完整 JSON（只输出 JSON）。",
                }
            )
            continue

        on_tick(f"{sid} 沙箱预演与防穿字检测（第 {attempt}/{MAX_SHOT_ROUNDS} 轮）")
        try:
            preview = await asyncio.to_thread(
                render_canvas.capture, visual_dir, cur_shot, source, video=False
            )
        except Exception as exc:  # pylint: disable=broad-except
            last_error = str(exc)
            last_needs_thinking = True
            if attempt >= 2:
                messages = list(base_messages) + [
                    {
                        "role": "user",
                        "content": (
                            f"⚠️ 上一轮源码触发 JS 运行时报错：`{last_error[:320]}`。\n"
                            "请检查变量声明顺序（例如 `const D = A.drama(...)` 必须在所有 `D.actor(...)` 之前声明，切勿在未初始化前访问），"
                            "从头输出一份干净无报错的完整 JSON（只输出 JSON）。"
                        ),
                    }
                ]
            else:
                messages.append({"role": "assistant", "content": content[:4000]})
                messages.append(
                    {
                        "role": "user",
                        "content": f"沙箱渲染执行报错：{last_error[:400]}\n请定位并修复报错行（检查变量是否在声明前被访问），重新输出完整 JSON。",
                    }
                )
            continue

        issues = micro._collect_preview_issues(preview)
        effective_issues = issues if flags["enable_layout_guardrails"] else []
        vision_res: dict[str, Any] = {
            "checked": False,
            "pass": False,
            "score": 0,
            "issues": [],
        }
        should_vision = (
            flags["enable_vision_reflection"]
            and v_model is not None
            and (not effective_issues or len(effective_issues) <= 8 or attempt >= 2)
        )
        if should_vision:
            on_tick(f"{sid} AI 视觉看图核验（第 {attempt}/{MAX_SHOT_ROUNDS} 轮）")
            contact_path = Path(preview["directory"]) / "contact.jpg"
            single_story = {
                "title": cur_shot["title"],
                "logline": cur_shot.get("new_understanding")
                or story.get("logline")
                or "",
                "shots": [cur_shot],
            }
            vision_res, v_resp = await micro._vision_review_contact(
                v_model, contact_path, single_story, f"{topic} — {cur_shot['title']}"
            )
            if v_resp is not None:
                record_credits(v_resp, v_model)

        # 修复排序（RC-1 根治）：严禁未审片(checked=False)反杀已审片候选！
        # 梯队：0=审片通过(>=4分) > 1=审片3分 > 2=审片2分 > 3=未审片(checked=False) > 4=审片1分
        v_score = int(vision_res.get("score") or 0)
        v_tier = (
            0
            if (vision_res.get("checked") and vision_res.get("pass"))
            else 1
            if (vision_res.get("checked") and v_score >= 3)
            else 2
            if (vision_res.get("checked") and v_score == 2)
            else 3
            if not vision_res.get("checked")
            else 4
        )
        rank = (
            len(effective_issues),
            v_tier,
            -v_score if vision_res.get("checked") else 0,
            len(vision_res.get("issues") or []),
        )
        if best is None or rank < best[0]:
            best = (rank, cur_shot, source, issues, preview, vision_res)

        vision_cleared = (
            not flags["enable_vision_reflection"]
            or v_model is None
            or (vision_res.get("checked") and vision_res.get("pass"))
        )
        if not effective_issues and vision_cleared:
            break

        last_needs_thinking = bool(issues) or (
            vision_res.get("checked") and v_score <= 2
        )
        feedback_blocks: list[str] = []
        if issues:
            feedback_blocks.append(
                "【程序预演问题（必须全部清零，尤其是任何文字重叠/压线/压卡片/道具穿人/角标年份错位）】\n- "
                + "\n- ".join(issues[:8])
            )
        if vision_res.get("checked") and not vision_res.get("pass"):
            v_issues = vision_res.get("issues") or ["画面存在文字/图形重叠或清晰度不足"]
            feedback_blocks.append(
                f"【AI 视觉审片看图反馈（当前评分 {vision_res.get('score')}/5，必须彻底修干净）】\n- "
                + "\n- ".join(v_issues[:5])
            )
        if not feedback_blocks:
            feedback_blocks.append(
                "【请优化画面清晰度与零重叠留白】删掉冗余装饰线/圆环，确保所有文字与图形零重叠。"
            )

        last_error = "；".join((issues[:2] + (vision_res.get("issues") or [])[:2])[:3])
        # 第 4 轮若仍未通过，启动「干净重写逃生舱（Clean-Slate Rewrite）」：
        # 不再把卡死在局部最优的脏源码放回上下文，直接基于初始需求 + 失败缺陷清单用标准原语重构！
        clean_slate = attempt == 3 and (
            bool(effective_issues) or (vision_res.get("checked") and v_score <= 2)
        )
        if clean_slate:
            messages = list(base_messages) + [
                {
                    "role": "user",
                    "content": (
                        "⚠️ 前几轮局部修补仍未通过质检，请**彻底抛弃旧版拥挤/手绘草图布局，从零干净重构本镜源码**！\n"
                        "重构硬要求：\n"
                        '1) 凡涉及人物一律改用 `A.drama(ctx, "full", { layout: "duel"|"left_panel", banner: "auto" })` + `D.actor(...)`，严禁手绘火柴人或在人物身上叠画线条/框；\n'
                        "2) 凡涉及卡片/公式/框内布局一律用 `A.container` / `A.compare` / `A.excerpt`（`h>=220`），确保宽敞留白与 0 文字重叠；\n"
                        "3) 彻底根除下列已检出问题，直接输出完整合法 JSON：\n\n"
                        + "\n\n".join(feedback_blocks)
                    ),
                }
            ]
            continue

        # 只保留初始需求 + 最新一版源码 + 最新反馈，避免历史多轮脏稿把上下文撑乱
        messages = list(base_messages) + [
            {"role": "assistant", "content": content[:5500]}
        ]
        contact_img = Path(preview["directory"]) / "contact.jpg"
        attached = False
        if not is_mock_llm and contact_img.is_file():
            try:
                from services.explainer_video.lab.director.robust.models import (
                    shot_sees_frames,
                )

                author_name = getattr(model, "model_name", None) or getattr(
                    model, "model", None
                )
                if shot_sees_frames(author_name):
                    repair_with_img = (
                        "附图是本镜上一轮真实渲染出来的关键帧。请对照画面与下列问题，直接删掉造成遮挡的冗余装饰、"
                        "用 A.container 替代带叠字的 A.card、把所有碰线/重叠文字移到宽敞空白处，重新输出完整 JSON：\n\n"
                        + "\n\n".join(feedback_blocks)
                    )
                    messages.append(
                        image_message(repair_with_img, [contact_img], jpeg_quality=80)[
                            0
                        ]
                    )
                    attached = True
            except Exception as exc:  # pylint: disable=broad-except
                logger.warning(
                    "精讲快片 %s 附加关键帧失败，降级纯文本反馈: %s", sid, exc
                )
        if not attached:
            messages.append(
                {
                    "role": "user",
                    "content": "请对照下列问题，直接删掉造成遮挡的冗余装饰、用 A.container 替代带叠字的 A.card、把所有重叠文字彻底修干净，重新输出完整 JSON：\n\n"
                    + "\n\n".join(feedback_blocks),
                }
            )

    if best is None:
        raise VideoError(f"镜头 {sid} 未能通过渲染校验：{last_error[:200] or '请重试'}")

    _rank, best_shot, best_source, best_issues, best_preview, best_vision = best
    # 兜底：若最佳候选仍未经过 Vision 核验（checked=False），补做 1 次强制复审，杜绝盲放行
    if (
        flags["enable_vision_reflection"]
        and v_model is not None
        and not best_vision.get("checked")
    ):
        contact_path = Path(best_preview["directory"]) / "contact.jpg"
        single_story = {
            "title": best_shot["title"],
            "logline": best_shot.get("new_understanding") or story.get("logline") or "",
            "shots": [best_shot],
        }
        v_final, v_resp = await micro._vision_review_contact(
            v_model, contact_path, single_story, f"{topic} — {best_shot['title']}"
        )
        if v_resp is not None:
            record_credits(v_resp, v_model)
        if v_final.get("checked"):
            best_vision = v_final
    return {
        "shot_id": sid,
        "shot": best_shot,
        "source": best_source,
        "issues": best_issues,
        "vision_review": best_vision,
        "actors_summary": (best_preview.get("worker") or {}).get("actors_summary")
        or [],
        "contact": str(Path(best_preview["directory"]) / "contact.jpg"),
    }


def audit_film_continuity(
    shot_results: dict[str, dict[str, Any]],
    shots: list[dict[str, Any]],
    humanities_ledger: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """跨镜头时空连续性确定性审计（180°轴线站位 + 文明时代一致 + 地理零丢弃 + 舞台零重叠 + 时间轴单调）。"""
    ordered_ids = [s["id"] for s in shots]
    all_msgs = [
        (sid, str(msg))
        for sid in ordered_ids
        for msg in ((shot_results.get(sid) or {}).get("issues") or [])
    ]

    def count_tag(*tags: str) -> int:
        return sum(1 for _, m in all_msgs if any(t in m for t in tags))

    # Cross-shot 180-degree actor side consistency across shots
    actor_sides: dict[str, list[tuple[str, str, int]]] = {}
    for sid in ordered_ids:
        for act in (shot_results.get(sid) or {}).get("actors_summary") or []:
            if not isinstance(act, dict):
                continue
            key = str(act.get("name") or act.get("id") or "").strip()
            if not key:
                continue
            x_val = int(act.get("x") or 640)
            side = "left" if x_val < 600 else ("right" if x_val > 680 else "center")
            actor_sides.setdefault(key, []).append((sid, side, x_val))
    cast_flips: list[dict[str, Any]] = []
    for name, entries in actor_sides.items():
        lr = [(sid, sd, xv) for sid, sd, xv in entries if sd in ("left", "right")]
        if len({sd for _, sd, _ in lr}) > 1:
            cast_flips.append({"actor": name, "appearances": lr})

    # Temporal monotonicity across shot time_windows
    temporal_inversions: list[dict[str, Any]] = []
    prev_yr: Optional[int] = None
    prev_sid: Optional[str] = None
    for s in shots:
        tw = s.get("time_window")
        if not isinstance(tw, dict):
            continue
        mode = str(tw.get("mode") or "forward").lower()
        if mode in ("flashback", "synthesis", "recap"):
            continue
        try:
            sy = int(float(tw.get("start_year")))
        except (TypeError, ValueError):
            continue
        if prev_yr is not None and sy < prev_yr:
            temporal_inversions.append(
                {
                    "from_shot": prev_sid,
                    "from_year": prev_yr,
                    "to_shot": s["id"],
                    "to_year": sy,
                }
            )
        prev_yr, prev_sid = sy, s["id"]

    era_anachronisms = count_tag("[era_anachronism]")
    blocking_violations = count_tag("[blocking_violation]")
    missing_map_places = count_tag("[missing_map_place]")
    empty_map_frames = count_tag("[empty_map_frame]")
    raw_actor_ids = count_tag("[raw_actor_id]")
    date_drifts = count_tag("[canvas_date_drift]")
    stage_overlaps = count_tag(
        "[actor_overlap]",
        "[actor_ui_overlap]",
        "[actor_text_overlap]",
        "[actor_graphics_overlap]",
        "[badge_overlap]",
        "[actor_clipped]",
        "[map_label_overlap]",
        "[text_collision]",
        "[excerpt_truncated]",
    )
    return {
        "visual_era": (humanities_ledger or {}).get("visual_era")
        if isinstance(humanities_ledger, dict)
        else None,
        "era_anachronisms": era_anachronisms,
        "blocking_violations": blocking_violations,
        "cross_shot_cast_flips": len(cast_flips),
        "cast_flip_details": cast_flips,
        "missing_map_places": missing_map_places,
        "empty_map_frames": empty_map_frames,
        "raw_actor_ids": raw_actor_ids,
        "canvas_date_drifts": date_drifts,
        "stage_overlaps": stage_overlaps,
        "temporal_inversions": len(temporal_inversions),
        "temporal_inversion_details": temporal_inversions,
        "continuity_pass": (
            era_anachronisms == 0
            and blocking_violations == 0
            and len(cast_flips) == 0
            and missing_map_places == 0
            and empty_map_frames == 0
            and raw_actor_ids == 0
            and date_drifts == 0
            and stage_overlaps == 0
            and len(temporal_inversions) == 0
        ),
    }


def _stitch_and_mux(
    *,
    shot_dirs: list[Path],
    story: dict[str, Any],
    workdir: Path,
) -> dict[str, Any]:
    """将多镜 picture.mp4 无损拼接，合成全片轻配乐、Wesmartflow 品牌片头片尾、双语字幕与封面图。"""
    dest = workdir / "agent" / "visual" / "candidate"
    dest.mkdir(parents=True, exist_ok=True)
    listing = dest / "segments.txt"
    listing.write_text(
        "".join(
            "file '" + str((d / "picture.mp4").resolve()).replace("'", "'\\''") + "'\n"
            for d in shot_dirs
        ),
        encoding="utf-8",
    )
    stitched_pic = dest / "picture.mp4"
    ff.run(
        [
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(listing),
            "-c",
            "copy",
            str(stitched_pic),
        ]
    )

    total_dur = sum(float(s.get("duration") or 15.0) for s in story["shots"])
    audio_path = workdir / "agent" / "visual" / "quick-ambient.wav"
    audio_path.parent.mkdir(parents=True, exist_ok=True)
    used_score = False
    try:
        from services.explainer_video.lab.director.sound.compose import soundtrack

        sound_record = soundtrack(story, audio_path, None)
        used_score = audio_path.is_file() and audio_path.stat().st_size > 1000
        if used_score and isinstance(sound_record, dict):
            # 让品牌片头片尾的 ident 与正片配乐保持同一调式
            _save(dest / "sound-score.json", sound_record)
    except Exception:  # pylint: disable=broad-except
        used_score = False
    if not used_score:
        # 兜底生成与片头片尾一致的 48kHz 立体声静音音轨（修复原本调用不存在的 micro._synthesize_ambient_wav 崩溃）
        ff.run(
            [
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=48000:cl=stereo",
                "-t",
                f"{max(1.0, float(total_dur)):.3f}",
                "-c:a",
                "pcm_s16le",
                str(audio_path),
            ]
        )

    # 先将正片导出至 candidate/film.mp4（48kHz 立体声，与品牌片头片尾音轨规格完全一致）
    candidate_film = dest / "film.mp4"
    ff.run(
        [
            "-i",
            str(stitched_pic),
            "-i",
            str(audio_path),
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-shortest",
            "-movflags",
            "+faststart",
            str(candidate_film),
        ]
    )

    # 封面与片头标题卡底图：优先取第 1 或第 2 镜中段高清帧
    cover_hero: Path | None = None
    cover_candidates = []
    for d in shot_dirs[:2]:
        for fname in ("frame-02.jpg", "frame-01.jpg", "frame-00.jpg"):
            cover_candidates.append(d / fname)
    for cand in cover_candidates:
        if cand.is_file():
            cover_hero = cand
            shutil.copyfile(cand, workdir / "cover.jpg")
            break

    # 附加 Wesmartflow 品牌片头（Logo 汇聚引入 + 主题卡）与品牌片尾（Logo 淡出致谢）
    intro_meta: dict[str, Any] | None = None
    intro_offset = 0.0
    outro_dur = 0.0
    try:
        from services.explainer_video.lab.director.stages import intro as brand_intro

        intro_meta = brand_intro.attach(
            dest,
            story,
            hero=cover_hero,
        )
        intro_offset = float(intro_meta.get("duration") or 0.0)
        outro_dur = float(intro_meta.get("outro_duration") or 0.0)
    except Exception as exc:  # pylint: disable=broad-except
        logger.warning("品牌片头片尾合成跳过（保留正片导出）：%s", exc)
        intro_meta = None

    final_mp4 = workdir / "final.mp4"
    shutil.copyfile(candidate_film, final_mp4)

    subs = export_subtitles(story, workdir, offset=intro_offset)
    bilingual_srt = subs.get("bilingual") or subs.get("zh")
    if bilingual_srt and Path(bilingual_srt).is_file():
        shutil.copyfile(bilingual_srt, workdir / "final.srt")

    # 写入兼容 admin 与前端分镜关键帧预览的 review-package.json
    visual_root = (workdir / "agent" / "visual").resolve()
    pkg_shots = []
    for shot, sdir in zip(story.get("shots") or [], shot_dirs):
        sid = str(shot.get("id") or "")
        sdir_resolved = sdir.resolve()
        frames_meta = []
        for idx, fpath in enumerate(sorted(sdir_resolved.glob("frame-*.jpg"))):
            try:
                rel = str(fpath.relative_to(visual_root))
            except ValueError:
                continue
            frames_meta.append({"index": idx, "image": rel})
        contact_rel = ""
        contact_file = sdir_resolved / "contact.jpg"
        if contact_file.is_file():
            try:
                contact_rel = str(contact_file.relative_to(visual_root))
            except ValueError:
                contact_rel = ""
        pkg_shots.append(
            {
                "id": sid,
                "shot_id": sid,
                "title": shot.get("title") or sid,
                "duration": float(shot.get("duration") or 0),
                "status": "ready" if frames_meta else "pending",
                "issues": [],
                "contact": contact_rel,
                "frames": frames_meta,
            }
        )
    full_duration = round(total_dur + intro_offset + outro_dur, 1)
    intro_pkg = (
        {
            "duration": intro_offset,
            "outro_duration": outro_dur,
            "still": f"candidate/{intro_meta['still']}"
            if intro_meta.get("still")
            else None,
            "outro_still": (
                f"candidate/{intro_meta['outro_still']}"
                if intro_meta.get("outro_still")
                else None
            ),
            "title": story.get("title") or "",
        }
        if intro_meta
        else None
    )
    _save(
        dest / "review-package.json",
        {
            "schema": 1,
            "generator": "quick_film",
            "title": story.get("title") or "",
            "duration": full_duration,
            "film_version": 1,
            "intro": intro_pkg,
            "shots": pkg_shots,
        },
    )
    return {
        "duration": full_duration,
        "intro_offset": intro_offset,
        "outro_duration": outro_dur,
        "intro": intro_pkg,
    }


async def run_quick_film(
    *,
    lesson: dict[str, Any],
    workdir: Path,
    user_script_feedback: str = "",
    revision_shot_id: str = "",
    revision_note: str = "",
    report: Optional[Callable[[str, float, str], None]] = None,
    llm: Any = None,
    vision_llm: Any = None,
    max_credits: int = 0,
    target_shots: Optional[tuple[int, int]] = None,
    shot_dur_range: Optional[tuple[int, int]] = None,
    genre: str = "",
    enable_concept_model: Optional[bool] = None,
    ablation_flags: Optional[dict[str, Any]] = None,
    skip_export: bool = False,
) -> dict[str, Any]:
    """执行两阶段多镜精讲快片（含题目讲解模式）全链路生成或单镜局部修订。"""
    run_started = time.monotonic()
    flags = resolve_ablation_flags(ablation_flags)
    user_id = lesson["user_id"]
    topic = lesson["topic"]
    profile = lesson.get("learner_profile") or {}
    resolved_genre = (
        (genre or lesson.get("genre") or profile.get("genre") or "concept")
        .strip()
        .lower()
    )
    if resolved_genre not in ("concept", "problem"):
        resolved_genre = "concept"
    workdir.mkdir(parents=True, exist_ok=True)
    visual_dir = workdir / "agent" / "visual"
    visual_dir.mkdir(parents=True, exist_ok=True)
    task_path = workdir / "quick-task.json"
    plan_path = workdir / "quick-plan.json"
    sources_path = workdir / "quick-sources.json"

    def emit(stage: str, frac: float, note: str) -> None:
        if report:
            report(stage, frac, note)

    model = llm or get_llm()
    v_model = vision_llm
    if v_model is None and llm is None:
        try:
            from services.explainer_video.lab.director.stages.visual import (
                get_vision_llm,
            )

            v_model = get_vision_llm()
        except Exception:  # pylint: disable=broad-except
            v_model = None

    credit_lock = threading.Lock()
    totals = {"credits": int(_read_json(task_path).get("credits_spent") or 0)}

    def record_credits(resp: Any, llm_obj: Any = None) -> None:
        _record_credits_helper(
            task_path=task_path,
            lock=credit_lock,
            totals=totals,
            default_llm=model,
            response=resp,
            llm_obj=llm_obj,
        )

    is_shot_revision = bool(
        revision_shot_id and revision_note.strip() and plan_path.is_file()
    )
    if is_shot_revision:
        plan_doc = _read_json(plan_path)
    elif plan_path.is_file() and not user_script_feedback.strip():
        plan_doc = _read_json(plan_path)
        if not (plan_doc.get("story") or {}).get("shots"):
            plan_doc = await plan_quick_story(
                lesson=lesson,
                workdir=workdir,
                user_script_feedback=user_script_feedback,
                report=report,
                llm=model,
                max_credits=max_credits,
                target_shots=target_shots,
                shot_dur_range=shot_dur_range,
                genre=resolved_genre,
                enable_concept_model=enable_concept_model,
                ablation_flags=flags,
            )
    else:
        plan_doc = await plan_quick_story(
            lesson=lesson,
            workdir=workdir,
            user_script_feedback=user_script_feedback,
            report=report,
            llm=model,
            max_credits=max_credits,
            target_shots=target_shots,
            shot_dur_range=shot_dur_range,
            genre=resolved_genre,
            enable_concept_model=(
                (llm is None)
                if enable_concept_model is None
                else bool(enable_concept_model)
            ),
            ablation_flags=flags,
        )

    story = plan_doc["story"]
    visual_plans = plan_doc.get("visual_plans") or {}
    problem_sol = plan_doc.get("problem_solution")
    concept_mod = plan_doc.get("concept_model")
    humanities_led = plan_doc.get("humanities_ledger")
    story_arc = plan_doc.get("story_arc")
    active_audience_level = str(
        plan_doc.get("audience_level") or resolve_audience_level(lesson, flags)
    )
    beat_map: dict[str, dict[str, Any]] = {
        str(b.get("shot") or ""): b
        for b in ((story_arc or {}).get("beat_outline") or [])
        if isinstance(b, dict) and b.get("shot")
    }
    active_genre = str(plan_doc.get("genre") or resolved_genre)
    shots = story["shots"]
    total_shots = len(shots)

    saved_sources = _read_json(sources_path)
    shot_results: dict[str, dict[str, Any]] = dict(saved_sources.get("shots") or {})

    if is_shot_revision:
        target_ids = [s["id"] for s in shots if s["id"] == revision_shot_id]
        if not target_ids:
            raise VideoError(f"未找到可修订的镜头：{revision_shot_id}")
        target_set = set(target_ids)
    else:
        target_set = {
            s["id"]
            for s in shots
            if not (shot_results.get(s["id"]) or {}).get("source")
        }

    stage_name = "agent_revision" if is_shot_revision else "agent_film"
    done_lock = threading.Lock()
    done_ids = {s["id"] for s in shots if s["id"] not in target_set}

    def emit_shot_tick(detail: str) -> None:
        with done_lock:
            done_n = len(done_ids)
        frac = min(0.95, 0.12 + 0.80 * (done_n / max(1, total_shots)))
        prefix = (
            f"正在按意见重做镜头 {revision_shot_id}"
            if is_shot_revision
            else f"并发逐镜生成与看图自修（已完成 {done_n}/{total_shots} 镜）"
        )
        emit(stage_name, frac, f"{prefix} · {detail}")

    sem = asyncio.Semaphore(DEFAULT_SHOT_CONCURRENCY)

    async def _worker(idx: int, shot_item: dict[str, Any]) -> None:
        sid = shot_item["id"]
        async with sem:
            prev_src = str((shot_results.get(sid) or {}).get("source") or "")
            res = await _author_single_shot(
                story=story,
                shot=shot_item,
                shot_index=idx,
                shot_total=total_shots,
                visual_plan=visual_plans.get(sid) or {},
                visual_dir=visual_dir,
                topic=topic,
                user_id=user_id,
                model=model,
                v_model=v_model,
                is_mock_llm=llm is not None,
                record_credits=record_credits,
                on_tick=emit_shot_tick,
                previous_source=prev_src if is_shot_revision else "",
                revision_note=revision_note if is_shot_revision else "",
                max_credits=max_credits,
                totals=totals,
                genre=active_genre,
                problem_solution=problem_sol,
                concept_model=concept_mod,
                humanities_ledger=humanities_led,
                shot_beat=beat_map.get(sid),
                audience_level=active_audience_level,
                ablation_flags=flags,
            )
            with done_lock:
                shot_results[sid] = res
                done_ids.add(sid)
                _save(sources_path, {"shots": shot_results})
            emit_shot_tick(f"已完成 {sid}")

    tasks = [
        asyncio.create_task(_worker(idx, s))
        for idx, s in enumerate(shots, start=1)
        if s["id"] in target_set
    ]
    if tasks:
        emit_shot_tick(f"启动 {len(tasks)} 镜并发制作")
        await asyncio.gather(*tasks)

    # 更新 story 中被单镜微调过的字幕
    updated_shots: list[dict[str, Any]] = []
    for s in shots:
        sid = s["id"]
        sr = shot_results.get(sid)
        if not sr or not sr.get("source"):
            raise VideoError(f"镜头 {sid} 缺少可用源码，无法导出成片")
        updated_shots.append(sr.get("shot") or s)
    story["shots"] = updated_shots
    _save(
        plan_path,
        {
            "generator": "quick_film",
            "genre": active_genre,
            "audience_level": active_audience_level,
            "story": story,
            "visual_plans": visual_plans,
            **({"story_arc": story_arc} if story_arc else {}),
            **({"problem_solution": problem_sol} if problem_sol else {}),
            **({"concept_model": concept_mod} if concept_mod else {}),
            **({"humanities_ledger": humanities_led} if humanities_led else {}),
        },
    )

    if skip_export:
        wall_time_s = round(time.monotonic() - run_started, 2)
        emit("done", 1.0, "分镜与全部镜头源码制作完成（已跳过视频编码）")
        return {
            "video": "",
            "title": story["title"],
            "shots": len(updated_shots),
            "credits_spent": totals["credits"],
            "wall_time_s": wall_time_s,
            "sources_path": str(sources_path),
            "plan_path": str(plan_path),
        }

    # Stage 3：并发 24fps 编码（已有相同 identity 的未改动镜头直接复用缓存 picture.mp4；跳过 Stage 2 已验过的重复布局扫描，3× 提速！）
    encode_sem = asyncio.Semaphore(min(3, max(1, total_shots)))
    encoded_dirs: dict[str, Path] = {}
    encoded_done = 0

    async def _encode_one(idx: int, s: dict[str, Any]) -> None:
        nonlocal encoded_done
        sid = s["id"]
        src = shot_results[sid]["source"]
        key = render_canvas.identity(s, src)
        cached_dir = visual_dir / "shots" / sid / key[:16]
        cached_mp4 = cached_dir / "picture.mp4"
        if cached_mp4.is_file() and cached_mp4.stat().st_size > 1000:
            encoded_dirs[sid] = cached_dir
            encoded_done += 1
            return
        async with encode_sem:
            emit(
                "export",
                0.08 + 0.65 * (encoded_done / max(1, total_shots)),
                f"正在并发 24fps 编码镜头 {sid}（{encoded_done + 1}/{total_shots}）",
            )
            encoded = await asyncio.to_thread(
                render_canvas.capture,
                visual_dir,
                s,
                src,
                video=True,
                skip_checks=True,
            )
            sdir = Path(encoded["directory"])
            if not (sdir / "picture.mp4").is_file():
                raise VideoError(f"镜头 {sid} 编码未产出 picture.mp4")
            encoded_dirs[sid] = sdir
            encoded_done += 1

    await asyncio.gather(
        *(_encode_one(idx, s) for idx, s in enumerate(updated_shots, start=1))
    )
    shot_dirs = [encoded_dirs[s["id"]] for s in updated_shots]

    emit("export", 0.80, "正在拼接多镜画面、合成 Wesmartflow 品牌片头片尾与配乐字幕")
    stitch_info = await asyncio.to_thread(
        _stitch_and_mux, shot_dirs=shot_dirs, story=story, workdir=workdir
    )

    all_issues = {sid: (shot_results[sid].get("issues") or []) for sid in shot_results}
    all_vision = {
        sid: (shot_results[sid].get("vision_review") or {}) for sid in shot_results
    }
    total_program_issues = sum(len(v) for v in all_issues.values())
    export_findings = [
        {"shot_id": sid, "severity": "warning", "detail": str(msg)[:240]}
        for sid, msgs in all_issues.items()
        for msg in (msgs or [])
    ]
    continuity_audit = audit_film_continuity(
        shot_results, updated_shots, humanities_led
    )
    _save(
        workdir / "quality.json",
        {
            "generator": "quick_film",
            "status": "passed",
            "export_findings": export_findings,
            "shot_issues": all_issues,
            "shot_vision_reviews": all_vision,
            "continuity_audit": continuity_audit,
        },
    )
    _save(
        workdir / "draft.json",
        {
            **story,
            "generator": "quick_film",
            "story": story,
            "sources": {sid: shot_results[sid]["source"] for sid in shot_results},
            "shot_issues": all_issues,
            "shot_vision_reviews": all_vision,
            "continuity_audit": continuity_audit,
        },
    )

    wall_time_s = round(time.monotonic() - run_started, 2)
    hard_overlap_count = sum(
        1
        for msgs in all_issues.values()
        for msg in (msgs or [])
        if any(
            tag in str(msg)
            for tag in (
                "[card_overlap]",
                "[text_on_card]",
                "[container_overlap]",
                "[actor_overlap]",
                "[actor_ui_overlap]",
                "[actor_text_overlap]",
                "[actor_graphics_overlap]",
                "[badge_overlap]",
                "[actor_clipped]",
                "[diagram_card_overlap]",
                "[map_label_overlap]",
                "[text_collision]",
            )
        )
    )
    v_scores = [
        int(v.get("score") or 0)
        for v in all_vision.values()
        if isinstance(v, dict) and v.get("checked") and int(v.get("score") or 0) > 0
    ]
    model_name = str(
        getattr(model, "model_name", None) or getattr(model, "model", None) or "unknown"
    )
    v_model_name = str(
        getattr(v_model, "model_name", None)
        or getattr(v_model, "model", None)
        or ("disabled" if not flags["enable_vision_reflection"] else "none")
    )
    final_duration = stitch_info.get("duration") or round(
        sum(float(s["duration"]) for s in updated_shots), 1
    )
    git_commit = await asyncio.to_thread(_current_git_commit)
    _save(
        workdir / "run_manifest.json",
        {
            "schema": 1,
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "git_commit": git_commit,
            "generator": "quick_film",
            "topic": topic,
            "title": story["title"],
            "genre": active_genre,
            "series_kind": str(
                lesson.get("series_kind") or profile.get("series_kind") or ""
            ),
            "target_shots": list(target_shots)
            if target_shots
            else [MIN_QUICK_SHOTS, 4],
            "shot_dur_range": list(shot_dur_range) if shot_dur_range else [12, 18],
            "ablation_flags": flags,
            "audience_level": active_audience_level,
            "story_arc": (
                {
                    "narrative_mode": story_arc.get("narrative_mode"),
                    "central_tension": story_arc.get("central_tension"),
                    "math_model_shots": story_arc.get("math_model_shots") or [],
                }
                if isinstance(story_arc, dict)
                else None
            ),
            "humanities_ledger": (
                {
                    "domain": humanities_led.get("domain"),
                    "needs_map": humanities_led.get("needs_map"),
                    "map_preset": humanities_led.get("map_preset"),
                    "verification": humanities_led.get("verification"),
                }
                if isinstance(humanities_led, dict)
                else None
            ),
            "models": {
                "planner_author": model_name,
                "vision_reviewer": v_model_name,
            },
            "metrics": {
                "wall_time_s": wall_time_s,
                "credits_spent": totals["credits"],
                "yuan_cost": round(totals["credits"] / 1_000_000.0, 4),
                "shots": len(updated_shots),
                "duration_s": final_duration,
                "program_issue_count": total_program_issues,
                "hard_overlap_count": hard_overlap_count,
                "avg_vision_score": (
                    round(sum(v_scores) / len(v_scores), 2) if v_scores else None
                ),
            },
        },
    )

    emit("done", 1.0, "长镜头精讲片已就绪" if total_shots >= 5 else "精讲快片已就绪")
    return {
        "video": str(workdir / "final.mp4"),
        "cover": str(workdir / "cover.jpg"),
        "subtitles": str(workdir / "final.srt"),
        "title": story["title"],
        "shots": len(updated_shots),
        "duration": stitch_info.get("duration")
        or round(sum(float(s["duration"]) for s in updated_shots), 1),
        "intro": stitch_info.get("intro"),
        "credits_spent": totals["credits"],
        "export_findings": export_findings,
        "shot_issues": all_issues,
        "shot_vision_reviews": all_vision,
        "contacts": [
            {
                "shot_id": s["id"],
                "title": s["title"],
                "contact": shot_results[s["id"]].get("contact", ""),
            }
            for s in updated_shots
        ],
        "genre": active_genre,
        "problem_solution": problem_sol,
        "review_draft": total_program_issues > 0,
    }
