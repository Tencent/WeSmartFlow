"""The drawing-stage tools, one module per kind of work (source, preview, review, board, captions, film).

build_registry() assembles them for one session exactly as stages.visual.registry() did before the split
(11-04): the same names, descriptions, schemas and phase rules. Each module's build(c) receives the shared
context `c` (session, director, reviewer llm, capture/calibrate/export functions) and the functions built
before it (film_frozen, write, critique, ...).
"""

from __future__ import annotations

from types import SimpleNamespace

from .common import compact_attention, compact_issues, review_summary
from ..editorial import EditorialTool, aesthetic  # noqa: F401
from ...render.canvas import capture
from ..... import VideoError
from .....common import calibrate
from . import source, preview, review, board, captions, film, calculation
from ...core.context import read_course_card


def build_registry(
    session,
    llm,
    *,
    capture_fn=None,
    calibrate_fn=None,
    export_fn=None,
    second_llm=None,
    sound_llm=None,
    board_only=False,
):
    from agent_core.tool.registry import ToolRegistry

    tools = ToolRegistry()
    director = session.director
    capture_fn = capture_fn or capture
    calibrate_fn = calibrate_fn or calibrate

    def add(name, description, properties, required, fn, hint=None):
        tools.register(
            EditorialTool(name, description, properties, required, fn, session, hint)
        )

    def _hint():
        # 循环守护停住时给"下一步做什么"的一句话；只读工具重复调用时也用它。
        from ..visual import next_action_hint

        return next_action_hint(session)

    c = SimpleNamespace(
        session=session,
        director=director,
        llm=llm,
        second_llm=second_llm,
        sound_llm=sound_llm,
        capture_fn=capture_fn,
        calibrate_fn=calibrate_fn,
        export_fn=export_fn,
    )
    for module in (source, preview, review, board, captions, film, calculation):
        for name, fn in module.build(c).items():
            setattr(c, name, fn)
    (
        write,
        patch,
        preview_,
        review_,
        style,
        review_board,
        correct_captions,
        film_review,
        submit_film,
    ) = (
        c.write,
        c.patch,
        c.preview,
        c.review,
        c.style,
        c.review_board,
        c.correct_captions,
        c.film_review,
        c.submit_film,
    )

    def _inspect_payload(session, director, shots=None, full=False):
        from ..editorial import aesthetic as _aesthetic
        from ...render.calculation import GUIDE

        planning = board_only or (
            session.state.get("pilot_parallel")
            and session.state.get("phase") not in ("canvas", "film")
        )
        if planning and not full:
            pending = [
                row
                for row in (session.state.get("drawing_plan_evidence") or {}).values()
                if row.get("status") == "pending"
            ]
            review = session.state.get("storyboard_review") or {}
            findings = list(review.get("blockers") or []) + list(
                review.get("contract_followups") or []
            )
            affected = list(
                dict.fromkeys(
                    row["shot_id"]
                    for row in [*pending, *findings]
                    if row.get("shot_id")
                )
            )
            if pending or affected:
                story = director.effective_story()
                contracts = {shot["id"]: shot for shot in story["shots"]}
                wanted = list(
                    dict.fromkeys(
                        shots or [sid for sid in affected if sid in contracts]
                    )
                )
                unknown = [sid for sid in wanted if sid not in contracts]
                if unknown:
                    raise VideoError(f"unknown shot id(s): {', '.join(unknown)}")
                return {
                    "storyboard_key": session.storyboard_key()[:16],
                    "theme": (session.state.get("storyboard") or {}).get("theme"),
                    "shot_ids": list(contracts),
                    "affected_shots": [sid for sid in affected if sid in contracts],
                    "shots": {
                        sid: {
                            "contract": {
                                key: contracts[sid][key]
                                for key in (
                                    "id",
                                    "duration",
                                    "beats",
                                    "action_timeline",
                                    "must_see",
                                    "scientific_boundary",
                                    "education",
                                    "captions",
                                    "teaching_contract",
                                )
                                if key in contracts[sid]
                            },
                            "storyboard": session.storyboard_entry(sid),
                        }
                        for sid in wanted
                    },
                    "drawing_plan_evidence": [
                        {
                            key: row[key]
                            for key in (
                                "key",
                                "shot_id",
                                "identity",
                                "requirements",
                                "reason",
                                "status",
                            )
                            if key in row
                        }
                        for row in pending
                        if row.get("shot_id") in wanted
                    ],
                    "open_findings": [
                        row
                        for row in findings
                        if row.get("shot_id") is None or row.get("shot_id") in wanted
                    ],
                    "note": "用当前 storyboard_key 和相应镜头的完整 storyboard 条目调用 patch_storyboard，之后 review_storyboard。"
                    "传 shots 查看其他镜头，或用 full=true 读取完整稿与原始测量。",
                }

        # Per-shot view (11-13): the whole-film payload is large, so the author kept trying to read one shot
        # with inspect_visual(shots=["s1"]) and the zero-argument tool raised TypeError six times in a row.
        # Asking for specific shots is a reasonable request; answer it instead of failing.
        if shots:
            wanted = [str(s).strip() for s in shots if str(s).strip()]
            known = [shot["id"] for shot in director.effective_story()["shots"]]
            unknown = [s for s in wanted if s not in known]
            if unknown:
                raise VideoError(
                    f"unknown shot id(s): {', '.join(unknown)}; this film has: {', '.join(known)}"
                )
            previews = director.state.get("previews") or {}
            attention = session.state.get("admin_attention") or []
            return {
                "shots": {
                    sid: {
                        "contract": director.shot(sid),
                        "storyboard": session.storyboard_entry(sid),
                        "source": (director.state["components"].get(sid) or {}).get(
                            "source"
                        )
                        or "",
                        "preview": {
                            key: (previews.get(sid) or {}).get(key)
                            for key in ("identity", "technical_pass")
                        }
                        | {
                            "layout_issues": compact_issues(
                                (previews.get(sid) or {}).get("layout_issues") or [], 8
                            )
                        },
                        "review": review_summary(
                            session.state["shot_reviews"].get(sid) or {}
                        ),
                        "versions": (session.state.get("versions") or {}).get(sid, [])[
                            -3:
                        ],
                        "admin_notes": compact_attention(
                            [a for a in attention if a.get("shot_id") == sid]
                        ),
                    }
                    for sid in wanted
                },
                "note": (
                    "This is the per-shot view: current source, preview, last review, recent versions and any "
                    "admin note, for the shots you asked for. Call inspect_visual with no arguments for the "
                    "whole film (story, aesthetic, every shot)."
                ),
            }

        out = {
            "story": director.effective_story(),
            "calculation_guide": GUIDE,
            "caption_corrections": director.state.get("caption_corrections") or {},
            "aesthetic": _aesthetic(),
            "selected": session.state["selected"],
            "prototype_evidence": session.state.get("prototype_evidence"),
            "drawing_plan_evidence": session.state.get("drawing_plan_evidence"),
            "components": {
                sid: {
                    "identity": c.get("identity"),
                    "source_chars": len(c.get("source") or ""),
                }
                for sid, c in director.state["components"].items()
            },
            "source_note": "Shot sources are not repeated here; your last write_canvas holds the current source of a shot.",
            "previews": {
                sid: {key: p.get(key) for key in ("identity", "technical_pass")}
                | {"layout_issues": compact_issues(p.get("layout_issues") or [], 8)}
                for sid, p in director.state["previews"].items()
            },
            "shot_reviews": {
                sid: review_summary(r)
                for sid, r in session.state["shot_reviews"].items()
            },
            "style_reviews": session.state["style_reviews"],
            "storyboard": session.state.get("storyboard"),
            "storyboard_key": session.storyboard_key()[:16]
            if session.state.get("storyboard")
            else None,
            "storyboard_review": session.state.get("storyboard_review"),
            # 还开着的意见，按"该谁改"分开：画面问题在这一镜一并解决；字幕问题走 correct_captions。
            # 分镜段也能看到这份清单，这样它不会去改自己改不了的字幕（11-12 四场分镜审查全在这一点上空转）。
            "open_findings": {
                "board": compact_attention(
                    session.state.get("storyboard_attention")
                    or (session.state.get("storyboard_review") or {}).get("blockers")
                    or []
                ),
                "captions": session.state.get("contract_followups") or [],
                "how_to_use": (
                    "board: 画面层面的开放意见，绘制这一镜时一并解决。"
                    "captions: 字幕原文或 must_see 的问题，用 correct_captions 改（会过独立科学核查）；"
                    "不要在画面上加字去替字幕解释，也不要改 must_see。"
                ),
            },
        }
        if session.state.get("review_again_after_migration"):
            # 规则在分镜审查之后改过：旧结论是用旧尺子量的，必须重审一次，不能直接收尾。
            out["next_action"] = (
                "分镜审查规则在本轮之后改过（意见现在按 owner 分流：只能改字幕的那些不再挡分镜）。"
                "这块分镜必须在当前规则下重审一次：调用 review_storyboard——同一块板子允许重审，且不占预算。"
                "不要直接 finish_board，那等于沿用旧规则的结论。"
            )
        return out

    add(
        "inspect_visual",
        '读取已审稿、分镜与审查。分镜回交时默认读取待修镜头和相关测量，传 full=true 查看完整稿。传 shots（如 ["s1"]）查看指定镜头。',
        {
            "shots": {
                "type": "array",
                "items": {"type": "string"},
                "description": "查看指定镜头（可选）。",
            },
            "full": {
                "type": "boolean",
                "description": "分镜回交时获取完整稿与原始测量（可选）。",
            },
        },
        [],
        lambda shots=None, full=False: _inspect_payload(session, director, shots, full),
        hint=_hint,
    )
    sid = {"shot_id": {"type": "string"}}
    if getattr(session, "course_materials", None):
        add(
            "read_course_card",
            "按卡片索引读取每日课程原文、公式和配图标识。",
            {"index": {"type": "integer", "minimum": 1}},
            ["index"],
            lambda index: read_course_card(session.course_materials, index),
        )
    add(
        "write_calculation",
        "先执行共同数值模型；保存后绘图用A.calculation()取同一模型，改变计算撤销旧预演。",
        {
            "shot_id": {"type": "string"},
            "source": {
                "type": "string",
                "description": "function buildModel(t,d,A) { return A.model(...); }；只定义数值依赖，不画图、不联网。",
            },
            "times": {
                "type": "array",
                "items": {"type": "number"},
                "description": "可选1–36个秒数；默认覆盖开始/中间/结束与内部关系时间窗",
            },
        },
        ["shot_id", "source"],
        c.write_calculation,
    )
    add(
        "read_calculation_evidence",
        "读取 write_calculation 保存的一个变量的精确采样值和依赖。一次最多三个时刻。",
        sid
        | {
            "evidence_id": {"type": "string"},
            "node": {"type": "string"},
            "sample_offset": {"type": "integer", "minimum": 0},
            "element_offset": {"type": "integer", "minimum": 0},
            "element_path": {
                "type": "array",
                "items": {"type": "integer", "minimum": 0},
                "description": "Indices of nested arrays, such as [0, 2].",
            },
        },
        ["shot_id", "evidence_id", "node"],
        c.read_calculation_evidence,
    )
    add(
        "write_canvas",
        "写镜头完整draw(ctx,t,d,A)源码（制作全片时可写任一镜头）。修改使旧预演与审查失效。",
        sid
        | {
            "source": {"type": "string"},
            "layout_plan": {
                "type": "string",
                "maxLength": 4000,
                "description": "布局重构时简述每拍主角、同时阅读的信息组、标签归属与独立区域、退出的旧说明；计划本身不表示验收通过",
            },
        },
        ["shot_id", "source"],
        write,
    )
    add(
        "patch_canvas",
        '对镜头当前源码做小改动（移动标签、改字号/坐标/时间），不必重发整段源码：edits 为 [{"old": 当前源码中恰好出现一次的原文, "new": 替换文本}]，按顺序应用后与 write_canvas 一样检查并保存。大改仍用 write_canvas。',
        sid
        | {
            "edits": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "old": {"type": "string"},
                        "new": {"type": "string"},
                    },
                    "required": ["old", "new"],
                },
            }
        },
        ["shot_id", "edits"],
        patch,
    )
    add(
        "render_preview",
        "真实离线worker渲染、扫描字幕与标签版面，返回实际失败证据。",
        sid,
        ["shot_id"],
        preview_,
    )
    add(
        "review_preview",
        "独立图审：只按本镜合同（must_see、字幕时段、科学边界、硬性失败）看实际帧；blocker须引用规则，其余为minor；先复查上次blocker；同版本复用原结论；每镜有审查预算。",
        sid,
        ["shot_id"],
        review_,
    )
    add(
        "correct_captions",
        "Use only when an approved subtitle is scientifically wrong or contradicts the facts/frames (e.g. a shot review says the caption claims something false). Give the full corrected captions list for that shot and the reason. An independent science check against the verified facts must approve it; then only this shot needs a new preview and review. At most 2 corrections per shot; wording or style changes are not allowed.",
        {
            "shot_id": {"type": "string"},
            "captions": {"type": "array", "items": {"type": "object"}},
            "reason": {"type": "string"},
        },
        ["shot_id", "captions", "reason"],
        correct_captions,
    )
    # A board-only replan can resume from a saved canvas or film session.
    phase = None if board_only else session.state.get("phase")
    if phase == "film":
        add(
            "film_status",
            "列出全片每个镜头：是否有源码、是否已预演、是否通过、未解决的审核员意见与 blocker。",
            {},
            [],
            session.film_status,
            hint=_hint,
        )
        add(
            "review_film",
            "全部镜头通过后审全片：跨镜一致性，加一位独立“观众”逐镜写出看完会相信什么并对照已核实事实；观众结论错误或缺必要条件的镜头必须改。",
            {},
            [],
            film_review,
        )
        add(
            "submit_film",
            "全片跨镜审查通过后导出成片并生成关键帧审核包；之后停止。",
            {},
            [],
            submit_film,
        )
    elif phase != "canvas":
        from ..storyboard import SCHEMA as BOARD

        add(
            "write_storyboard",
            "画任何镜头之前，先写整片分镜：全片主题 theme（light 浅色纸面或 dark 深色背景，按题材自己选并写 theme_reason），以及每镜一条：标题、区域布局、公式、按时间的出场顺序、公式与图形的同色对应、实时数值及其单位、关键帧。首次或全局改版提交完整分镜；局部返工用 patch_storyboard 保留其他镜头。",
            {
                "theme": BOARD["properties"]["theme"],
                "theme_reason": BOARD["properties"]["theme_reason"],
                "shots": BOARD["properties"]["shots"],
            },
            ["theme", "theme_reason", "shots"],
            session.set_storyboard,
        )
        add(
            "patch_storyboard",
            "按当前 storyboard_key 只替换有问题镜头的完整分镜条目；其余镜头、主题和顺序保持，整片仍须独立重审。",
            {
                "shots": BOARD["properties"]["shots"],
                "expected_key": {
                    "type": "string",
                    "description": "最近 write_storyboard/inspect_visual 返回的 storyboard_key",
                },
            },
            ["shots", "expected_key"],
            c.patch_board,
        )
        add(
            "review_storyboard",
            "独立分镜编辑一次审完整片分镜：可行性、科学、覆盖与时序、讲解节奏、公式与图形对应、版面、跨镜一致。通过后才能写镜头源码。",
            {},
            [],
            review_board,
        )
        add(
            "select_style_shots",
            "自己选择2–3个代表镜头，含剧本hero_shot_id；说明不同视觉难点。",
            {
                "shots": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "shot_id": {"type": "string"},
                            "reason": {"type": "string"},
                        },
                        "required": ["shot_id", "reason"],
                        "additionalProperties": False,
                    },
                }
            },
            ["shots"],
            session.select,
        )
        if not session.state.get("pilot_parallel"):
            add(
                "review_style",
                "比较代表镜头真实联系表，只审跨镜一致性（consistency或硬性失败才是blocker）；失败由agent修改源码。",
                {},
                [],
                style,
            )
        add(
            "submit_visual",
            (
                "分镜通过、选好 2–3 个先行镜头（pilot，含 hero）后提交；之后全部镜头由并行的镜头 agent 绘制，先行镜头最先画，并在通过后接受跨镜风格审查。"
                if session.state.get("pilot_parallel")
                else "当前代表镜头及跨镜审查全部通过后提交；不生成整片。"
            ),
            {},
            [],
            session.submit,
        )
    if phase in ("canvas", "film"):
        # The coordinator's style gate (not a worker tool).
        add("review_style", "比较先行镜头真实联系表，只审跨镜一致性。", {}, [], style)
        # The coordinator's last resort for a shot whose render budget ran out twice (not a worker tool).
        add(
            "handoff_shot",
            "保留问题最少的版本，审一次后交管理员。",
            sid,
            ["shot_id"],
            c.handoff,
        )
        add(
            "restore_passed_shot",
            "换回本镜最近一次通过审查的版本（协调员用）。",
            sid,
            ["shot_id"],
            c.restore_passed_shot,
        )
        add(
            "keep_least_bad_shot",
            "重新保留问题最少的已审版本（协调员用）。",
            sid,
            ["shot_id"],
            c.keep_least_bad_shot,
        )
    if session.state.get("pilot_parallel") and phase not in ("canvas", "film"):
        # Planning only: drawing tools belong to the parallel shot workers.
        for name in (
            "write_calculation",
            "read_calculation_evidence",
            "write_canvas",
            "patch_canvas",
            "render_preview",
            "review_preview",
            "correct_captions",
        ):
            tools.unregister(name)
    if board_only:
        # 数据段：只写分镜、只审分镜。画布、审片、选代表镜头这些工具不出现——"这一段只做这一件事"
        # 是工具集的事实，不是提示词里的请求（与研究段同一个做法）。
        keep = {
            "inspect_visual",
            "write_storyboard",
            "patch_storyboard",
            "review_storyboard",
            "read_course_card",
        }
        for tool in tools.list_tools():
            if tool.name not in keep:
                tools.unregister(tool.name)
        add(
            "finish_board",
            "分镜过审后调用：程序复核每镜的 data 声明（数独行列宫、分项合计、表格合计），"
            "通过则保存数据段产物并停止；不通过会逐条列出哪一镜的哪个数不自洽。",
            {},
            [],
            session.finish_board,
        )
    elif session.storyboard_ready() or session.state.get("prototype_scope"):
        # 绘制段：分镜已定（过审，或预算用尽被冻结）。这一段只按它画。
        # 重写分镜会让已审的分镜失效，而收尾工具 finish_board 只在数据段存在——
        # 11-12 soap2/amgm 就是这样转的：改分镜被冻结 → 提示"调 finish_board" → 绘制段没有那个工具
        # → 模型判定"本段已结束"，两条线各烧了 30 分钟。段边界必须是工具集，不是提示词。
        for name in ("write_storyboard", "patch_storyboard", "review_storyboard"):
            tools.unregister(name)
    if session.state.get("prototype_scope"):
        for name in (
            "submit_film",
            "review_film",
            "submit_visual",
            "review_style",
            "select_style_shots",
            "correct_captions",
        ):
            tools.unregister(name)
    return tools
