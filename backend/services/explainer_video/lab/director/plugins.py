"""The director's plugins: what each module is for, which files it owns, which identity they belong to.

Every functional unit (a stage, a check, a review, a perceiver, the renderer, a robustness layer, the
documents agents read) is listed once here. Identities are derived from this registry instead of
hand-written file lists (rule 7 in README): a file that decides what gets approved is declared by
the plugin that owns it, and adding a plugin with `identities=(...)` puts its files into them.

Identity names
- 'editorial': the accepted script stays valid while these are unchanged.
- 'visual':    an approved visual run (storyboard, shot reviews) stays valid while these are unchanged.
- 'render':    a rendered preview stays valid while these are unchanged (see render/canvas.py identity()).
- 'sound':     recorded with each soundtrack (sound-design.json); changing it never invalidates pictures or reviews.

Decisions: plugins that pass/fail/escalate something call record_decision(); the rows go to
<stage folder>/decisions.jsonl and are shown by trace.py (rule 10 in README).
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from .paths import ROOT


@dataclass(frozen=True)
class Plugin:
    name: str  # package.module, e.g. 'checks.factcheck'
    kind: str  # core | stage | check | review | perceive | render | robust | docs | tool | legacy
    summary: str
    files: tuple = ()  # (identity key, path relative to the director root)
    identities: tuple = ()  # which identities the files belong to
    stages: tuple = field(
        default=()
    )  # where it runs: editorial / storyboard / draw / film / run


def _f(*pairs):
    return tuple(pairs)


REGISTRY = (
    Plugin(
        "stages.teaching_model",
        "stage",
        "复用brief目标，共享量/条件与剧本前计算并贯通到实际绘图",
        _f(("teaching_model.py", "stages/teaching_model.py")),
        ("editorial", "visual"),
        ("editorial", "draw"),
    ),
    Plugin(
        "workflow",
        "stage",
        "业务、开发与分段入口共用的阶段推进和责任回交",
        _f(("workflow.py", "workflow.py")),
        ("editorial", "visual"),
        ("run",),
    ),
    Plugin(
        "stages.tools.calculation",
        "tool",
        "共同数值计算先执行，同一源码贯通实际绘图",
        _f(("tools/calculation.py", "stages/tools/calculation.py")),
        ("visual",),
        ("draw",),
    ),
    Plugin(
        "render.calculation",
        "render",
        "隔离限时数值模型预演，复用实际宿主依赖引擎",
        _f(
            ("calculation.py", "render/calculation.py"),
            ("calculation.cjs", "render/calculation.cjs"),
        ),
        ("editorial", "visual", "render"),
        ("editorial", "draw"),
    ),
    Plugin(
        "stages.prototype",
        "stage",
        "按当前合同逐镜隔离试画，保留开放设计问题且不能批准整片",
        _f(("prototype.py", "stages/prototype.py")),
        ("visual",),
        ("storyboard", "draw"),
    ),
    Plugin(
        "core.relation_progress",
        "core",
        "逐版重测稳定关系并保留先前成立证据与退步",
        _f(("relation_progress.py", "core/relation_progress.py")),
        ("visual",),
        ("draw", "film"),
    ),
    Plugin(
        "checks.model_relations",
        "check",
        "实际绘图消耗的共同模型数值与关系核验",
        _f(("model_relations.py", "checks/model_relations.py")),
        ("editorial", "visual", "render"),
        ("editorial", "storyboard", "draw", "film"),
    ),
    Plugin(
        "render.data_model",
        "render",
        "通用有限数值依赖模型与不可伪造引用",
        _f(("data_model.js", "render/data_model.js")),
        ("editorial", "render"),
        ("editorial", "draw", "film"),
    ),
    # ---- stages: the pipeline -------------------------------------------------------------
    Plugin(
        "core.repair",
        "core",
        "统一局部修复、诊断、结构重排与停机次数",
        _f(("repair.py", "core/repair.py")),
        ("visual",),
        ("draw", "film"),
    ),
    Plugin(
        "checks.scene_geometry",
        "check",
        "实际绘制的稳定对象ID与包含/凸性关系校验",
        _f(("scene_geometry.py", "checks/scene_geometry.py")),
        ("visual", "render"),
        ("storyboard", "draw", "film"),
    ),
    Plugin(
        "checks.findings",
        "check",
        "统一测量问题名称、证据与严重级别",
        _f(("findings.py", "checks/findings.py")),
        ("visual", "render"),
        ("draw", "film"),
    ),
    Plugin(
        "stages.editorial",
        "stage",
        "研究与剧本：搜索、读来源、记事实卡、聚焦大纲、写剧本、剧本审查与提交",
        _f(("editorial.py", "stages/editorial.py")),
        ("editorial",),
        ("editorial",),
    ),
    Plugin(
        "stages.contract_return",
        "stage",
        "将绑定当前版本的视觉合同疑问交回编剧，保留历史并重新双审",
        _f(("contract_return.py", "stages/contract_return.py")),
        ("editorial",),
        ("editorial", "storyboard"),
    ),
    Plugin(
        "stages.understanding",
        "stage",
        "剧本的讲解结构（知识点、理解目标）",
        _f(("understanding.py", "stages/understanding.py")),
        ("editorial",),
        ("editorial",),
    ),
    Plugin(
        "stages.session",
        "stage",
        "镜头状态：剧本、组件源码、预演、审查与绑定",
        _f(("session.py", "stages/session.py")),
        ("editorial",),
        ("draw",),
    ),
    Plugin("stages.quotes", "stage", "引文与来源原文的匹配", (), (), ("editorial",)),
    Plugin(
        "stages.produce",
        "stage",
        "剧本时长、读速与制作限制（story_feedback、timing_plan）",
        (),
        (),
        ("editorial",),
    ),
    Plugin(
        "stages.report",
        "stage",
        "按段验收报告：研究段的事实清单、合同段的覆盖与读速余量",
        (),
        (),
        ("run",),
    ),
    Plugin(
        "stages.segments",
        "stage",
        "按段推进：一次只跑一段（EXPLAINER_UNTIL），到段尾给出该段的完成状态",
        (),
        (),
        ("run",),
    ),
    Plugin(
        "stages.production",
        "stage",
        "片长与镜头数限制（环境变量）",
        (),
        (),
        ("editorial",),
    ),
    Plugin(
        "stages.revise_story",
        "stage",
        "剧本局部修改（patch_story）",
        (),
        (),
        ("editorial",),
    ),
    Plugin(
        "stages.storyboard",
        "stage",
        "整片分镜：结构校验与分镜审查提示",
        _f(("storyboard.py", "stages/storyboard.py")),
        ("visual",),
        ("storyboard",),
    ),
    Plugin(
        "stages.visual",
        "stage",
        "画面阶段的会话、工具（写源码、预演、审片、整片审查、导出）",
        _f(("visual.py", "stages/visual.py")),
        ("visual",),
        ("storyboard", "draw", "film"),
    ),
    Plugin(
        "stages.tools",
        "stage",
        "画面工具的组装（名字、说明、参数、按阶段增减）",
        (),
        (),
        ("storyboard", "draw", "film"),
    ),
    Plugin(
        "stages.tools.common",
        "stage",
        "画面工具共用的上限与小函数（问题分组、卡住提示、审查台账）",
        _f(("tools/common.py", "stages/tools/common.py")),
        ("visual",),
        ("draw", "film"),
    ),
    Plugin(
        "stages.tools.convergence",
        "stage",
        "确定性收敛闸门：累计预算、同主题连败早停、可导出版本兜底、重复渲染停机",
        _f(("tools/convergence.py", "stages/tools/convergence.py")),
        ("visual",),
        ("draw", "film"),
    ),
    Plugin(
        "stages.tools.source",
        "stage",
        "write_canvas / patch_canvas：源码风控、KEY_FRAMES、未改动提示、整片冻结",
        _f(("tools/source.py", "stages/tools/source.py")),
        ("visual",),
        ("draw", "film"),
    ),
    Plugin(
        "stages.tools.colours", "check", "源码颜色参数校验", (), (), ("draw", "film")
    ),
    Plugin(
        "stages.tools.preview",
        "stage",
        "render_preview：真实渲染、测量/送审分离与统一修复周期",
        _f(("tools/preview.py", "stages/tools/preview.py")),
        ("visual",),
        ("draw",),
    ),
    Plugin(
        "stages.tools.review",
        "stage",
        "review_preview：正确性审片 → 美术关卡；风格审查",
        _f(("tools/review.py", "stages/tools/review.py")),
        ("visual",),
        ("draw", "film"),
    ),
    Plugin(
        "stages.tools.board",
        "stage",
        "patch_storyboard / review_storyboard：局部修订与整片分镜审查",
        _f(
            ("tools/board.py", "stages/tools/board.py"),
            ("tools/__init__.py", "stages/tools/__init__.py"),
        ),
        ("visual",),
        ("storyboard",),
    ),
    Plugin(
        "stages.tools.captions",
        "stage",
        "correct_captions：经科学审查的字幕修正",
        (),
        (),
        ("draw", "film"),
    ),
    Plugin(
        "stages.tools.film",
        "stage",
        "review_film / submit_film：整片审查轮次、导出与审核包",
        (),
        (),
        ("film",),
    ),
    Plugin(
        "stages.parallel",
        "stage",
        "并行镜头 worker 的编排：先行镜头、风格关卡、每镜对话",
        (),
        (),
        ("draw",),
    ),
    Plugin("stages.export", "stage", "逐镜编码与成片拼接", (), (), ("film",)),
    Plugin(
        "stages.candidate", "stage", "停止后的候选快照与未通过预览片", (), (), ("film",)
    ),
    Plugin(
        "checks.readability",
        "check",
        "可读性、文字拥挤与返修退步证据",
        (),
        (),
        ("draw", "film"),
    ),
    Plugin("stages.intro", "stage", "片头片尾", (), (), ("film",)),
    Plugin("stages.keyframes", "stage", "关键帧页", (), (), ("film",)),
    Plugin(
        "stages.review_package",
        "stage",
        "统一质量汇总与人工审片包",
        _f(("review_package.py", "stages/review_package.py")),
        ("visual",),
        ("film",),
    ),
    # ---- checks: programmatic, run on source / frames / text ------------------------------
    Plugin(
        "checks.factcheck",
        "check",
        "年份、百分比、量级数字必须出自事实卡引用的来源",
        (),
        (),
        ("editorial", "draw"),
    ),
    Plugin(
        "checks.layout",
        "check",
        "文字版面：碰撞、越界、压图、遮挡、字小、对比度、标题带、容器；在渲染 worker 里运行",
        _f(("layout.py", "checks/layout.py")),
        ("render",),
        ("draw",),
    ),
    Plugin(
        "checks.relations",
        "check",
        "画面记录里的空间关系（点在框里/贴着、重叠），以及与前一版、最好一版相比丢失的关系（建议，不拦）",
        _f(("relations.py", "checks/relations.py")),
        ("visual",),
        ("draw",),
    ),
    Plugin(
        "checks.data",
        "check",
        "画面数据的声明式校验：数独行列宫唯一与答案、分项合计、表格合计；与怎么画无关",
        _f(("data.py", "checks/data.py")),
        ("render",),
        ("draw",),
    ),
    Plugin(
        "checks.geometry",
        "check",
        "显式几何关系与实际构图测量",
        _f(("geometry.py", "checks/geometry.py")),
        ("render",),
        ("draw",),
    ),
    Plugin(
        "checks.contract",
        "check",
        "节拍（合同）与画面的一致性：节拍里写到的符号（x₀、fₓ、¬B）必须在画面标签或字幕里出现",
        _f(("contract.py", "checks/contract.py")),
        ("render",),
        ("draw",),
    ),
    Plugin(
        "checks.composition",
        "check",
        "构图：主物体大小、舞台空白/稀疏、空盒子、孤立符号、未知组件、重复标签；在渲染 worker 里运行",
        _f(("composition.py", "checks/composition.py")),
        ("render",),
        ("draw",),
    ),
    # ---- reviews: model judgements ---------------------------------------------------------
    Plugin(
        "reviews.policy",
        "review",
        "审片政策键与通用检查项",
        _f(("policy.py", "reviews/policy.py")),
        ("visual",),
        ("draw",),
    ),
    Plugin(
        "reviews.shot_review",
        "review",
        "正确性审片：镜头契约、must_see、物理一致性、观众结论；风格与整片审查",
        _f(("shot_review.py", "reviews/shot_review.py")),
        ("visual",),
        ("draw", "film"),
    ),
    Plugin(
        "reviews.aesthetic_review",
        "review",
        "美术审查：逐项清单 + 与范例/反例对比",
        _f(("aesthetic_review.py", "reviews/aesthetic_review.py")),
        ("visual",),
        ("draw",),
    ),
    Plugin(
        "reviews.gate",
        "review",
        "美术质量闸门：有限修订后保留问题转人工，停止不等于通过",
        _f(("gate.py", "reviews/gate.py")),
        ("visual",),
        ("draw",),
    ),
    Plugin(
        "reviews.ladder",
        "review",
        "升级梯子：同类问题连续失败 → 带证据包的双模型诊断 → 要求改结构并对照最好一版 → 交给人",
        _f(("ladder.py", "reviews/ladder.py")),
        ("visual",),
        ("draw",),
    ),
    # ---- perceive: giving a blind author eyes ----------------------------------------------
    Plugin(
        "perceive.frames",
        "perceive",
        "给能看图的作者附上自己的关键帧与范例/反例图（只发最新一张）",
        (),
        (),
        ("draw",),
    ),
    Plugin(
        "perceive.evidence",
        "perceive",
        "证据包：带行号的源码 + 画面记录，附给审片、美术审查和看图助手",
        _f(("evidence.py", "perceive/evidence.py")),
        ("visual",),
        ("draw",),
    ),
    Plugin(
        "perceive.eyes",
        "perceive",
        "看图助手：替看不见画面的作者看本版关键帧，写带坐标的描述与改法",
        (),
        (),
        ("draw",),
    ),
    # ---- render ----------------------------------------------------------------------------
    Plugin(
        "render.canvas",
        "render",
        "源码校验、隔离渲染、渲染身份",
        _f(("canvas.py", "render/canvas.py")),
        ("render",),
        ("draw",),
    ),
    Plugin(
        "render.worker",
        "render",
        "离线浏览器 worker：关键帧、动作条带、版面采样",
        _f(("worker.py", "render/worker.py")),
        ("render",),
        ("draw",),
    ),
    Plugin(
        "render.host",
        "render",
        "canvas_host.js：组件库、标签引擎、墨迹测量",
        _f(("canvas_host.js", "render/canvas_host.js")),
        ("render",),
        ("draw",),
    ),
    Plugin(
        "render.source_check",
        "render",
        "源码静态检查（acorn）",
        _f(("source_check.cjs", "render/source_check.cjs")),
        ("render",),
        ("draw",),
    ),
    Plugin(
        "render.sandbox",
        "render",
        "子进程最小权限与可选 Docker OS 级渲染/计算沙箱隔离",
        _f(("sandbox.py", "render/sandbox.py")),
        (),
        ("editorial", "draw"),
    ),
    Plugin(
        "core.tenant",
        "core",
        "多租户用户归属透传、积分硬预算与内容安全审核",
        _f(("tenant.py", "core/tenant.py")),
        (),
        ("run",),
    ),
    # ---- docs: what agents and reviewers read ----------------------------------------------
    Plugin(
        "docs.story",
        "docs",
        "编剧委托与题材说明",
        _f(
            ("story_commission.md", "docs/story_commission.md"),
            ("genres.md", "docs/genres.md"),
        ),
        ("editorial",),
        ("editorial",),
    ),
    Plugin(
        "docs.aesthetic",
        "docs",
        "美学标准（主题、版式、硬性失败）",
        _f(("aesthetic.json", "docs/aesthetic.json")),
        ("editorial", "visual", "render"),
        ("editorial", "draw"),
    ),
    Plugin(
        "docs.visual",
        "docs",
        "画面委托与组件接口",
        _f(
            ("visual_commission.md", "docs/visual_commission.md"),
            ("film_commission.md", "docs/film_commission.md"),
            ("component_api.md", "docs/component_api.md"),
        ),
        ("visual",),
        ("storyboard", "draw"),
    ),
    Plugin(
        "docs.reference",
        "docs",
        "范例帧与反例帧",
        _f(
            ("reference/good-frames.jpg", "docs/reference/good-frames.jpg"),
            ("reference/bad-frames.jpg", "docs/reference/bad-frames.jpg"),
        ),
        ("visual",),
        ("draw",),
    ),
    # ---- core: shared by the stages ----------------------------------------------------------
    Plugin(
        "core.versions",
        "core",
        "每镜版本号、每次写入改了多少、最好的一版、审查意见针对第几版",
        (),
        (),
        ("draw", "film"),
    ),
    Plugin(
        "core.memory",
        "core",
        "对话记忆：两次压缩之间只追加（前缀缓存），超限时一次压缩成摘要 + 当前源码；实时状态放在末尾消息里",
        (),
        (),
        ("editorial", "storyboard", "draw", "film"),
    ),
    # ---- sound: written by the agent after the pictures are final (identity 'sound': never re-renders pictures) ----
    Plugin("sound", "sound", "声音插件包", (), (), ("film",)),
    Plugin(
        "sound.score",
        "sound",
        "乐谱：调性、速度、每镜和声与能量、主旋律 theme、贴着可见事件的音效；提示只给取值范围、不给可抄的示例",
        _f(("sound/score.py", "sound/score.py")),
        ("sound",),
        ("film",),
    ),
    Plugin(
        "docs.sound_style",
        "docs",
        "本系列配乐风格（管理员 11-05：轻松愉快的轻音乐）：允许的调式、速度范围、旋律与律动的最低占比",
        _f(("sound_style.json", "docs/sound_style.json")),
        ("sound",),
        ("film",),
    ),
    Plugin(
        "sound.synth",
        "sound",
        "确定性本地合成（电钢琴、马林巴旋律、拨弦、低音、沙锤、底鼓；统一拍点网格），无采样、无人声；片头片尾奏主旋律",
        _f(("sound/synth.py", "sound/synth.py")),
        ("sound",),
        ("film",),
    ),
    Plugin(
        "sound.checks",
        "sound",
        "响度、贴顶、镜头衔接处音量突变、音效密度",
        _f(("sound/checks.py", "sound/checks.py")),
        ("sound",),
        ("film",),
    ),
    Plugin(
        "sound.compose",
        "sound",
        "作曲步骤：写乐谱 → 校验 → 合成测量 → 回改（最多 3 轮，不拦成片）；重配旧片的命令行",
        (),
        (),
        ("film",),
    ),
    # ---- robustness ------------------------------------------------------------------------
    Plugin(
        "robust.models",
        "robust",
        "模型客户端、调用期限与对冲、镜头/看图模型选择",
        _f(),
        (),
        ("run",),
    ),
    Plugin("robust.gateway", "robust", "网关 WAF 拒绝后的恢复", (), (), ("run",)),
    Plugin(
        "robust.waf",
        "robust",
        "WAF 风险写法检查与请求清理（源码里的风险写法会被拒绝，所以属于画面身份）",
        _f(("waf.py", "robust/waf.py")),
        ("visual",),
        ("run", "draw"),
    ),
    Plugin(
        "robust.webtext",
        "robust",
        "来源正文抓取：Wikipedia / StackExchange 走机器接口（网页对通用 HTTP 客户端返回 403）",
        (),
        (),
        ("editorial",),
    ),
    Plugin("robust.transient", "robust", "瞬时错误重试", (), (), ("run",)),
    Plugin("robust.health", "robust", "启动前等待模型可用", (), (), ("run",)),
    Plugin(
        "robust.fsutil",
        "robust",
        "受限文件环境下的移动、删除与建目录",
        (),
        (),
        ("run",),
    ),
    # ---- tools (entry points) --------------------------------------------------------------
    Plugin("develop", "tool", "一次运行的入口（编剧 → 画面 → 成片）", (), (), ("run",)),
    Plugin(
        "supervise",
        "tool",
        "守护进程：续跑、故障等待、定时刷新 trace",
        (),
        (),
        ("run",),
    ),
    Plugin(
        "trace",
        "tool",
        "可展开日志 trace.html（逐层花费、耗时、缓存）",
        (),
        (),
        ("run",),
    ),
    Plugin("timeline", "tool", "旧版单层时间线", (), (), ("run",)),
    Plugin("benchmark", "tool", "基准题集与指标表", (), (), ("run",)),
)


def plugin(name: str) -> Plugin:
    return next(p for p in REGISTRY if p.name == name)


def identity_files(identity: str) -> dict:
    """{identity key: absolute path} of every file a plugin puts into this identity (keys are stable names)."""
    out = {}
    for p in REGISTRY:
        if identity in p.identities:
            for key, rel in p.files:
                out[key] = ROOT / rel
    return out


def identity_file_digest(identity: str) -> dict:
    """{stable name: digest} —— 每个进身份的文件各算一份，用来判断"这次改动动了哪几个"。"""
    from ...common import rule_digest

    return {
        key: rule_digest(path)
        for key, path in sorted(identity_files(identity).items())
        if path.exists()
    }


def identity_digest(identity: str) -> str:
    from ...common import digest, rule_digest

    files = identity_files(identity)
    missing = [str(path) for path in files.values() if not path.exists()]
    if missing:
        raise FileNotFoundError("identity files missing: " + ", ".join(missing))
    return digest({key: rule_digest(path) for key, path in sorted(files.items())})


def record_decision(folder, plugin_name: str, **fields) -> dict:
    """One structured decision row (which plugin, which shot/version, what it measured, what it decided and why)."""
    row = {"at": time.time(), "plugin": plugin_name, **fields}
    try:
        with open(Path(folder) / "decisions.jsonl", "a") as handle:
            handle.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
    except OSError:
        pass
    return row
