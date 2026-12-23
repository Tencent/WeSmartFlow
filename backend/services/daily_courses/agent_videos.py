"""Daily-course videos made by the research → visual video agent.

The agent works in <video folder>/agent/{editorial,visual}. Its exported film,
subtitles, a cover and a key-frame review package are published under the
file names the admin page already serves. Reviewer notes tied to a shot and a
time reopen only those shots; a background revision redraws them, re-reviews,
re-exports and returns the video to review.
"""

from __future__ import annotations

import json
import asyncio
import logging
import os
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

from services.explainer_video import VideoError, ffmpeg as ff
from services.explainer_video.lab.director.robust.fsutil import tolerate_existing_dirs

# The lab entry point (develop.py) restores standard mkdir(exist_ok=True) semantics on hosts whose file shim breaks
# them; the backend path into the same agent must do the same, or re-exporting a revised film fails on candidate/.
tolerate_existing_dirs()

LABELS = {
    "agent_story": "研究与编剧（科学/故事双审）",
    "agent_style": "代表镜头制作与审片",
    "agent_film": "全片逐镜制作与审片",
    "agent_revision": "按审核意见修改镜头",
    "done": "完成",
}
_SPANS = {
    "agent_story": (0.0, 0.3),
    "agent_style": (0.3, 0.55),
    "agent_film": (0.55, 0.98),
    "agent_revision": (0.05, 0.98),
}
GATES = ("story", "shots", "film_review", "encoded")
logger = logging.getLogger(__name__)
# Files of a run that the admin report pages link to (trace.html links every model call's saved input/response).
REPORT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".jsonl": "text/plain; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".js": "text/plain; charset=utf-8",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
}
REPORT_PAGES = {"trace": "trace.html", "key_frames": "visual/candidate/key-frames.html"}


def progress(stage: str, fraction: float) -> float:
    if stage == "done":
        return 1.0
    start, end = _SPANS.get(stage, (0.0, 0.0))
    return round(min(0.999, start + (end - start) * max(0.0, min(1.0, fraction))), 4)


def folder(root: Path, video_id: str) -> Path:
    return Path(root) / video_id / "agent"


def _session(base: Path):
    from services.explainer_video.lab.director.stages.visual import VisualSession

    try:
        return VisualSession(base / "visual", base / "editorial")
    except VideoError as error:
        if "inputs changed" in str(error):
            raise VideoError(
                "视频制作程序已更新，旧版本不能按意见局部修改；请重新生成"
            ) from error
        raise


def _stuck(base: Path) -> str:
    """Name shots the agent stopped on after repeated programmatic failures."""
    try:
        state = json.loads((base / "visual" / "visual-session.json").read_text())
    except (OSError, ValueError):
        return ""
    rows = state.get("stuck_shots") or {}
    if not rows:
        return ""
    return "；以下镜头多次未通过程序检查已停止：" + "、".join(
        f"{sid}（{row.get('count')} 个版本，{'/'.join(row.get('last_kinds') or [])}）"
        for sid, row in rows.items()
    )


def _phase(base: Path) -> str:
    try:
        return (
            json.loads((base / "visual" / "visual-session.json").read_text()).get(
                "phase"
            )
            or "style"
        )
    except (OSError, ValueError):
        return "style"


async def _restartable(base: Path, name: str, step, report, stage: str):
    """Run one stage; when its saved state was made by older code and cannot be continued, set it aside and restart it.

    A run continues from its saved state (facts, accepted story, shots that already passed). The agent refuses to
    continue unfinished work whose code identity has changed, so that reviews made under old rules cannot pass as
    reviews under new ones. Here that refusal restarts only the affected stage: an accepted story survives a code
    change, so a visual restart keeps the research and the reviewed script.
    """
    try:
        return await step()
    except VideoError as error:
        from services.explainer_video.lab.director.workflow import archive_stale_inputs

        kept = archive_stale_inputs(base, name, error)
        if kept is None:
            raise
        logger.warning(
            "视频续跑：%s 阶段由旧版程序生成且未完成，已移到 %s 后重新开始",
            name,
            kept.name,
        )
        report(
            stage,
            0,
            f"制作程序已更新，{'研究与编剧' if name == 'editorial' else '画面制作'}阶段从头开始（旧进度已保留备查）",
        )
        return await step()


class GenerationDeadlineExceeded(VideoError):
    def __init__(self):
        super().__init__("视频生成达到调用方设置的时限，可从已有进度手动续跑")


def _production_remaining(deadline: float | None) -> float | None:
    if deadline is not None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise GenerationDeadlineExceeded()
        return remaining
    return None


async def _verify_final_film(movie: Path, deadline: float | None) -> None:
    from services.explainer_video.ffmpeg import ffmpeg_exe

    _production_remaining(deadline)
    process = await asyncio.create_subprocess_exec(
        ffmpeg_exe(),
        "-hide_banner",
        "-v",
        "error",
        "-xerror",
        "-i",
        str(movie),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0",
        "-f",
        "null",
        "-",
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    communication = asyncio.create_task(process.communicate())
    try:
        remaining = _production_remaining(deadline)
        _, stderr = await asyncio.wait_for(
            asyncio.shield(communication),
            min(90, remaining) if remaining is not None else 90,
        )
    except asyncio.TimeoutError as error:
        _production_remaining(deadline)
        raise VideoError("最终成片完整解码超时") from error
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
        await asyncio.shield(communication)
    _production_remaining(deadline)
    if process.returncode:
        detail = stderr.decode(errors="replace").strip()[-500:]
        raise VideoError(f"最终成片完整解码失败：{detail}")


class _CardImages(HTMLParser):
    def __init__(self):
        super().__init__()
        self.sources = []

    def handle_starttag(self, tag, attrs):
        if tag == "img":
            self.sources.append(dict(attrs).get("src") or "")


def _snapshot_card_images(
    base: Path, cards_dir: Path, doc_id: str, index: int
) -> list[str]:
    from PIL import Image, ImageOps

    if not doc_id or Path(doc_id).name != doc_id or doc_id in (".", ".."):
        return []
    card_dir = (cards_dir / doc_id).resolve()
    if not card_dir.is_relative_to(cards_dir.resolve()):
        return []
    parser = _CardImages()
    try:
        parser.feed(
            (card_dir / "card.html").read_text(encoding="utf-8", errors="replace")
        )
    except OSError:
        return []
    prefix = f"/api/documents/{doc_id}/asset/"
    images = []
    seen = set()
    for src in parser.sources:
        try:
            url = urlsplit(src)
        except ValueError:
            continue
        if url.scheme or url.netloc:
            continue
        relative = unquote(url.path).removeprefix(prefix)
        if not relative.startswith("images/"):
            continue
        asset = (card_dir / relative).resolve()
        if not asset.is_relative_to(card_dir / "images") or asset in seen:
            continue
        seen.add(asset)
        try:
            with Image.open(asset) as original:
                image = ImageOps.exif_transpose(original).convert("RGB")
                image.thumbnail((960, 960))
                name = f"course-card-{index}-{len(images) + 1}.jpg"
                image.save(base / name, "JPEG", quality=82)
        except (OSError, ValueError, Image.DecompressionBombError):
            continue
        images.append(name)
    return images


def _course_video_topic(base: Path, topic: str) -> str:
    """Save the selection context before the first editorial run and reuse it on resume."""
    from services.explainer_video.common import _save

    task = base / "course-video-task.json"
    for path in (
        base / "workflow-session.json",
        base / "editorial" / "editorial-session.json",
        task,
    ):
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))["topic"]
    materials = base.parent / "materials.json"
    data = (
        json.loads(materials.read_text(encoding="utf-8")) if materials.is_file() else {}
    )
    if data.get("title") != topic:
        data = {}
    from .pipeline import CARDS_DIR

    cards = []
    for index, card in enumerate(data.get("cards") or [], 1):
        doc_id = str(card.get("doc_id") or "")
        item = {
            **{key: value for key, value in card.items() if key != "doc_id"},
            "id": doc_id,
            "title": str(card.get("title") or ""),
            "text": str(card.get("text") or ""),
        }
        if images := _snapshot_card_images(base, CARDS_DIR, doc_id, index):
            item["images"] = images
        cards.append(item)
    _save(
        task,
        {
            "topic": topic,
            "knowledge_point": str(data.get("knowledge_point") or ""),
            "summary": str(data.get("summary") or ""),
            "outline": data.get("outline") or [],
            **(
                {"math_problem": data["math_problem"]}
                if data.get("math_problem")
                else {}
            ),
            "cards": cards,
            "sources": data.get("sources") or [],
        },
    )
    return topic


class EditorialStalled(VideoError):
    """A stopped editorial loop with a fingerprint of its remaining work."""

    def __init__(self, key: str, detail: str):
        self.key = key
        super().__init__(f"编剧阶段未完成：{detail}")


def _editorial_stall(base: Path, result: dict) -> EditorialStalled | None:
    final = result.get("final") or {}
    if result.get("stage") != "editorial" or (
        result.get("status") != "needs_agent_work" or final.get("reason") != "stuck"
    ):
        return None
    from services.explainer_video.common import digest

    directory = base / "editorial"
    state = _read_checkpoint(directory / "editorial-session.json")
    if state.get("provider_failure") or state.get("environment_failure"):
        return None
    draft = _read_checkpoint(directory / "editorial-draft.json")
    key = digest(draft)
    validation = state.get("draft_validation") or {}
    issues = validation.get("issues") if validation.get("key") == key else []
    detail = str(final.get("detail") or "编剧工具连续失败")
    if issues:
        detail = "\n".join(str(issue) for issue in issues[:4])[:680]
    tools = state.get("tool_failure_streak") or {}
    # Pick the tool that stopped the loop, not an unrelated older failure.
    stopped = re.match(r"stopped:\s+([\w-]+)\s+failed\b", detail)
    failed_tool = stopped.group(1) if stopped else None
    row = tools.get(failed_tool) or {}
    if not issues and row:
        original = row.get("error")
        if not original and (row.get("sig") or "").startswith(f"{failed_tool}|"):
            original = row["sig"].split("|", 1)[1]  # legacy checkpoint
        if original:
            detail = f"{failed_tool}：{original}"[:680]
    # Counts and timestamps are not progress; a changed model or draft is.
    failure = {name: item.get("sig") for name, item in tools.items()}
    basis = [key, state.get("facts"), state.get("brief"), issues or failure]
    if model_key := state.get("teaching_model_key"):
        basis.append(model_key)
    return EditorialStalled(digest(basis), detail)


def _read_checkpoint(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _looks_like_scratchpad(text: str) -> bool:
    """检测上游模型误把自我否定/试错草稿写进 solution 字段的脏文本。"""
    s = str(text or "")
    if not s:
        return False
    hits = sum(
        1
        for marker in ("矛盾", "？不对", "不对，", "需仔细", "矛盾根源", "？但已知")
        if marker in s
    )
    return hits >= 2


def _quick_long_lesson_from_materials(
    video_id: str, topic: str, materials: dict
) -> dict:
    """将每日课程 materials.json 映射为 quick_film 长镜头精讲片所需的 lesson 结构。"""
    category = str(materials.get("category") or "").strip()
    is_llm_evo = category == "llm_evolution"
    is_quant = category == "quant_greenbook"
    is_math_prob = category == "math_problem"
    is_ai_math = category == "ai_math"
    title = str(materials.get("title") or topic or "").strip()
    summary = str(materials.get("summary") or "").strip()
    kp = str(materials.get("knowledge_point") or "").strip()
    outline = materials.get("outline") or []
    cards = materials.get("cards") or []
    sources = materials.get("sources") or []
    math_prob = (
        materials.get("math_problem")
        if isinstance(materials.get("math_problem"), dict)
        else {}
    )
    outline_limit = 6 if is_llm_evo else 5
    card_limit = 6 if is_llm_evo else 5
    outline_lines = []
    for idx, item in enumerate(outline[:outline_limit], 1):
        if isinstance(item, dict):
            ot = str(item.get("title") or "").strip()
            og = str(item.get("goal") or "").strip()
            if ot or og:
                outline_lines.append(f"{idx}. {ot}" + (f"（{og}）" if og else ""))
    # 每张卡片保留足够长度（含递推方程、状态转移与通解公式），严禁截断扔掉后半段核心推导
    per_card_chars = 650
    card_snippets = []
    for idx, c in enumerate(cards[:card_limit], 1):
        if isinstance(c, dict):
            ct = str(c.get("title") or "").strip()
            txt = re.sub(r"\s+", " ", str(c.get("text") or "")).strip()[:per_card_chars]
            if ct or txt:
                card_snippets.append(f"【卡片{idx}·{ct}】{txt}" if ct else txt)
    source_titles = [
        str(s.get("title") or s.get("source_name") or "").strip()
        for s in sources[:2]
        if isinstance(s, dict) and (s.get("title") or s.get("source_name"))
    ]

    if is_llm_evo:
        prior_parts = [
            "面向对大语言模型架构与前沿工程有浓厚兴趣的技术学习者，基于主流大厂官方技术报告做深度精讲。"
            "开场第 1 镜不喊口号、不急着抛新模块名，而是先把讨论的技术对象本身讲清楚（它处在大模型推理/训练的哪一层、输入输出是什么），"
            "再展示该对象在规模拉大时的具体瓶颈（如 KV Cache 显存线性暴涨、PPO 价值网络显存翻倍），最后明确本报告要解决的核心问题；"
            "从第 2 镜起再逐层拆解新架构与训练机制。"
        ]
        preferred_style = (
            "七至八镜大厂技术报告深度精讲动画（第1镜清晰界定核心技术对象与瓶颈问题，随后逐层拆解真实架构拓扑/数据量级/训练机制，"
            "Apple Keynote 级现代极简质感，每一镜有动态数据流或结构演进，零意外重叠）"
        )
    elif is_quant:
        prior_parts = [
            "面向学习量化金融与概率数学的读者（绿皮书经典题解）。"
            "开场第 1 镜不编花哨情景剧、绝对不要把解题工具（如鞅/赌徒下注/状态机）提前混进题面，而是干净准确地把原始研究对象、概率假设、停止/操作规则与精确所求阐述清楚，"
            "并用仅涉及原始对象的一个最小具体样例演示题意本身（让观众彻底明白“在算什么”），再从第 2 镜起忠实承接课程卡片里的状态机/递推方程与核心推导。"
        ]
        preferred_style = "五镜清晰严谨的动态数学题解动画（第1镜干净阐明对象、条件与所求，第2镜辨析直觉误区，随后完整承接卡片中的状态机递推/破局构造与精确验算，Apple Keynote 极简质感，零重叠）"
    elif is_math_prob:
        prior_parts = [
            "面向喜欢数学思维的读者（「每日一题」经典/竞赛数学专题）。"
            "开场第 1 镜不编多余故事、不提前引入证明工具（如素因子/染色/不变量），而是先把题目对象、已知条件与合法操作规则清晰交代明白，"
            "用仅涉及原始题面的一个最简具体数字例子走一遍操作并明确“要证明/求什么”，再忠实承接课程卡片中的核心推导与完整证明。"
        ]
        preferred_style = "五镜清晰严谨的数学题解动画（第1镜精准阐明题目对象、操作规则与所求，第2镜小规模探索与直觉辨析，随后完整呈现卡片中的关键洞见与严谨证明，零重叠）"
    elif is_ai_math:
        prior_parts = [
            "面向具备高中或基础大学数学背景的读者（「AI 里的数学」专题）。"
            "开场第 1 镜先把讨论的数学对象及其在 AI 模型中的具体位置和作用交代清楚，明确要回答的数学问题，再展开推导与几何直觉。"
        ]
        preferred_style = "五镜 AI 数学原理精讲动画（第1镜清晰界定数学对象与所解决的问题，善用 2D/3D 几何直觉与精确公式，Apple Keynote 极简质感，零重叠）"
    else:
        prior_parts = [
            "面向对科技、经济、科学与前沿热点有好奇心的泛学科学习者，开场先把讨论的核心对象、基本概念与要回答的问题阐述清楚，再拆解真实机制。"
        ]
        preferred_style = "五镜长镜头精讲动画（第1镜清晰阐述研究对象与核心问题，Apple Keynote 级现代极简质感、零意外重叠、善用 3D/图表/卡片拆解真实机制）"

    if source_titles:
        prior_parts.append("来源背景：" + " / ".join(source_titles) + "。")
    if summary:
        prior_parts.append(f"课程背景摘要：{summary[:280]}。")
    if kp:
        prior_parts.append(f"核心知识点：{kp}。")
    if outline_lines:
        prior_parts.append("课程大纲参考：" + "；".join(outline_lines) + "。")

    # 为 Stage 0 (problem_solver)、Stage 0.5 (concept_modeler) 与 Stage 1 分镜提供完整且干净的课程卡片上下文
    bg_parts: list[str] = []
    if source_titles:
        bg_parts.append("出处：" + " / ".join(source_titles))
    if math_prob.get("statement"):
        bg_parts.append(f"完整题面：{str(math_prob['statement']).strip()}")
    elif summary:
        bg_parts.append(f"背景摘要：{summary}")
    if kp and kp != str(math_prob.get("statement") or "").strip():
        bg_parts.append(f"核心知识点：{kp}")
    if card_snippets:
        bg_parts.append(
            "配套课程卡片完整脉络（请务必在后半程镜头中忠实承接每张卡片的核心递推、方程与通解，不要丢失后半段推导；同时 s1 严禁提前剧透解法）：\n"
            + "\n".join(card_snippets)
        )
    raw_sol = str(math_prob.get("solution") or "").strip()
    if raw_sol and not _looks_like_scratchpad(raw_sol) and not card_snippets:
        bg_parts.append(
            f"参考解答（仅供 Stage 0 核验正确性，s1 严禁剧透）：{raw_sol[:700]}"
        )
    background_summary = "\n".join(bg_parts)[:3000]

    genre = (
        "problem"
        if str(materials.get("genre") or "").strip().lower() == "problem"
        else "concept"
    )
    return {
        "id": video_id,
        "user_id": "daily-course",
        "topic": title or topic,
        "mode": "long",
        "style": "auto",
        "genre": genre,
        "series_kind": category,
        "learner_profile": {
            "audience_prior": " ".join(prior_parts),
            "preferred_style": preferred_style,
            "background_summary": background_summary,
            "genre": genre,
            "series_kind": category,
        },
    }


def _evaluate_quick_long_auto_review(workdir: Path, res: dict) -> dict:
    """根据 quick_film 视觉审片得分与硬伤检查给出自动审核结论（宽松放行，拦截明显硬伤）。"""
    vision_map = res.get("shot_vision_reviews") or {}
    if not isinstance(vision_map, dict):
        vision_map = {}
    scored: list[tuple[str, int]] = []
    for sid, item in vision_map.items():
        if not isinstance(item, dict) or not item.get("checked"):
            continue
        try:
            s = int(item.get("score") or 0)
        except (TypeError, ValueError):
            s = 0
        if 1 <= s <= 5:
            scored.append((str(sid), s))
    avg_score = round(sum(s for _, s in scored) / len(scored), 2) if scored else 0.0
    min_score = min((s for _, s in scored), default=0)
    shot_count = int(res.get("shots") or len(vision_map) or 0)

    hard_issues: list[str] = []
    final_mp4 = workdir / "final.mp4"
    if not final_mp4.is_file() or final_mp4.stat().st_size < 100_000:
        hard_issues.append("成片文件缺失或体积异常偏小")

    findings = res.get("export_findings") or []
    severe_markers = (
        "占位",
        "placeholder",
        "严重越界",
        ">1000px",
        "syntaxerror",
        "referenceerror",
        "全黑",
        "空白画布",
    )
    for finding in findings:
        detail = str(
            finding.get("detail") if isinstance(finding, dict) else finding
        ).strip()
        low = detail.lower()
        if any(m in low for m in severe_markers):
            sid = finding.get("shot_id", "") if isinstance(finding, dict) else ""
            hard_issues.append(f"{sid + ' ' if sid else ''}{detail[:80]}")
            if len(hard_issues) >= 4:
                break

    # 统计程序几何检测捕获的卡片互压 / 文字叠卡片 / 压线碰撞（视觉模型看缩略图易漏判）
    shot_issues = res.get("shot_issues") or {}
    card_box_overlaps: list[str] = []
    card_overlaps: list[str] = []
    line_overlaps: list[str] = []
    if isinstance(shot_issues, dict):
        for sid, msgs in shot_issues.items():
            for msg in msgs or []:
                s = str(msg)
                if "[card_overlap]" in s:
                    card_box_overlaps.append(str(sid))
                elif "[text_on_card]" in s:
                    card_overlaps.append(str(sid))
                elif "[text_over_graphics]" in s:
                    line_overlaps.append(str(sid))
    if card_box_overlaps:
        bad_sids = sorted(set(card_box_overlaps))
        hard_issues.append(
            f"镜头 {'、'.join(bad_sids)} 存在 {len(card_box_overlaps)} 处卡片互相重叠（card_overlap）"
        )
    if len(card_overlaps) >= 2:
        bad_sids = sorted(set(card_overlaps))
        hard_issues.append(
            f"镜头 {'、'.join(bad_sids)} 存在 {len(card_overlaps)} 处文字叠画在卡片内部（text_on_card）"
        )
    if len(line_overlaps) >= 4:
        bad_sids = sorted(set(line_overlaps))
        hard_issues.append(
            f"镜头 {'、'.join(bad_sids)} 存在 {len(line_overlaps)} 处文字与线条/图形碰撞（text_over_graphics）"
        )
    if (
        card_box_overlaps or len(card_overlaps) >= 2 or len(line_overlaps) >= 4
    ) and avg_score > 2.5:
        # 存在明显程序实锤碰撞时，修正视觉均分避免“虚高 4/5”误导
        avg_score = round(min(avg_score, 2.5), 2)

    if scored:
        if min_score <= 1:
            bad = [sid for sid, s in scored if s <= 1]
            hard_issues.append(
                f"镜头 {'、'.join(bad)} 视觉审片严重低分（{min_score}/5）"
            )
        if avg_score < 2.8:
            hard_issues.append(f"全片视觉审片均分偏低（{avg_score:.2f}/5 < 2.8）")
        low_shots = [sid for sid, s in scored if s <= 2]
        if len(low_shots) >= 2 and len(low_shots) * 2 >= len(scored):
            hard_issues.append(
                f"过多镜头画面评分偏低（{'、'.join(low_shots)} 均 ≤2/5）"
            )

    passed = len(hard_issues) == 0
    if passed:
        if scored:
            summary = f"自动审片通过（视觉均分 {avg_score:.2f}/5，最低 {min_score}/5，共 {shot_count} 镜）"
        else:
            summary = f"自动审片通过（无硬伤，共 {shot_count} 镜）"
    else:
        summary = "自动审片拦截：" + "；".join(hard_issues[:3])

    return {
        "passed": passed,
        "avg_score": avg_score,
        "min_score": min_score,
        "scored_shots": len(scored),
        "shot_count": shot_count,
        "hard_issues": hard_issues,
        "summary": summary,
    }


def has_checkpoint(root: Path, video_id: str) -> bool:
    """Return True if either classic editorial director OR quick_long engine has resumable progress on disk."""
    base = folder(root, video_id)
    if (base / "editorial" / "editorial-session.json").is_file():
        return True
    workdir = Path(root) / video_id
    return any(
        (workdir / name).is_file()
        for name in ("quick-plan.json", "quick-sources.json", "quick-task.json")
    )


async def _produce_quick_long(
    root: Path,
    video_id: str,
    topic: str,
    materials: dict,
    report,
    *,
    revision_shot_id: str = "",
    revision_note: str = "",
    deadline: float | None = None,
) -> dict:
    from services.explainer_video.common import _save
    from services.video_learning import quick_film

    workdir = Path(root) / video_id
    workdir.mkdir(parents=True, exist_ok=True)
    lesson = _quick_long_lesson_from_materials(video_id, topic, materials)
    category = str(materials.get("category") or "").strip()
    if category == "llm_evolution":
        target_shots = (7, 8)
        shot_dur_range = (22, 26)
    else:
        target_shots = (5, 5)
        shot_dur_range = (20, 24)
    remaining = _production_remaining(deadline)
    coro = quick_film.run_quick_film(
        lesson=lesson,
        workdir=workdir,
        report=report or (lambda *a: None),
        target_shots=target_shots,
        shot_dur_range=shot_dur_range,
        genre=lesson["genre"],
        revision_shot_id=revision_shot_id,
        revision_note=revision_note,
    )
    if remaining is not None:
        try:
            res = await asyncio.wait_for(coro, timeout=remaining)
        except asyncio.TimeoutError as exc:
            raise VideoError(f"视频生成超时（>{int(remaining)}s）") from exc
    else:
        res = await coro
    prev_q = _read_checkpoint(workdir / "quality.json")
    film_ver = int(prev_q.get("film_version") or 0) + 1
    auto_review = _evaluate_quick_long_auto_review(workdir, res)
    _save(
        workdir / "quality.json",
        {
            "generator": "agent",
            "engine": "quick_long",
            "version": "quick-long-2",
            "status": "passed",
            "film_ready": True,
            "gates": {gate: "passed" for gate in GATES},
            "blocking_issues": [],
            "export_findings": res.get("export_findings") or [],
            "shot_vision_reviews": res.get("shot_vision_reviews") or {},
            "review_score": auto_review["avg_score"],
            "min_shot_score": auto_review["min_score"],
            "auto_review": auto_review,
            "film_version": film_ver,
            "notes": [
                f"长镜头精讲片（{res.get('shots', target_shots[0])} 镜 {res.get('duration', 0)}s，两阶段并发 + AI 看图自修）：{auto_review['summary']}"
            ],
        },
    )
    return {
        "title": res.get("title") or topic,
        "duration": res.get("duration") or 0,
        "width": 1280,
        "height": 720,
        "generator": "agent",
        "engine": "quick_long",
        "film_version": film_ver,
        "credits_spent": int(res.get("credits_spent") or 0),
        "review_score": auto_review["avg_score"],
        "auto_review_passed": auto_review["passed"],
    }


async def produce(
    root: Path, video_id: str, topic: str, report, *, deadline: float | None = None
) -> dict:
    """Business output adapter; routes quick_long daily courses to fast 5-shot engine, else director.workflow."""
    from services.explainer_video.lab.director import workflow
    from services.explainer_video.lab.director.stages.export import ShotExportError

    ff.ffprobe_exe()
    base = folder(root, video_id)
    base.mkdir(parents=True, exist_ok=True)
    materials_path = Path(root) / video_id / "materials.json"
    materials = _read_checkpoint(materials_path) if materials_path.is_file() else {}
    has_legacy_editorial = (base / "editorial" / "editorial-session.json").is_file()
    if materials.get("engine") == "quick_long" and not has_legacy_editorial:
        return await _produce_quick_long(
            root, video_id, topic, materials, report, deadline=deadline
        )
    topic = await asyncio.to_thread(_course_video_topic, base, topic)
    remaining = _production_remaining(deadline)
    options = {"report": report}
    if remaining is not None:
        options["limits"] = {"total": {"timeout": remaining}}
    try:
        result = await workflow.run(base, topic, **options)
    except ShotExportError as error:
        _production_remaining(deadline)
        return await _automatic_review_draft(
            root, video_id, report, "agent_film", str(error)
        )
    _production_remaining(deadline)
    status = result["status"]
    if status == "film_ready_for_human_review":
        await _verify_final_film(base / "visual" / "candidate" / "film.mp4", deadline)
        return publish(root, video_id, deadline=deadline)
    if status in ("needs_agent_work", "needs_human_visual_judgement") and result.get(
        "stage"
    ) in ("canvas", "film"):
        reason = result.get("reason") or _stuck(base) or status
        return await _automatic_review_draft(
            root, video_id, report, "agent_film", reason
        )
    if stall := _editorial_stall(base, result):
        raise stall
    detail = (
        result.get("reason")
        or (result.get("final") or {}).get("detail")
        or _stuck(base)
    )
    raise VideoError(f"视频阶段未完成（{status}）" + (f"：{detail}" if detail else ""))


async def _automatic_review_draft(root, video_id, report, stage, reason):
    from services.explainer_video.lab.director.stages.layout_adjustment import shots

    if not shots(folder(root, video_id) / "visual"):
        raise VideoError(f"视频制作未完成（{reason}），目前没有带画面源码的镜头")
    report(stage, 0.9, "正在自动导出审核片")
    try:
        return await asyncio.to_thread(review_draft, root, video_id, inspection=True)
    except (VideoError, subprocess.SubprocessError) as error:
        raise VideoError(
            f"视频制作未完成（{reason}），自动导出审核片失败（{error}）"
        ) from error


def internal_states(root: Path, video_id: str) -> dict:
    """页面、队列和重试共用的制作现场快照；文件不存在就表示尚未走到该阶段。"""
    base = folder(root, video_id)
    out = {"editorial": {}, "visual": {}}
    for phase in ("editorial", "visual"):
        try:
            out[phase] = json.loads(
                (base / phase / f"{phase}-session.json").read_text(encoding="utf-8")
            )
        except (OSError, ValueError):
            pass
    return out


def _shot_diagnostics(state: dict) -> list[dict]:
    """把一镜的当前问题、修改历史与转人工原因合并成一份可读诊断。"""
    from collections import Counter
    from .video_state import active_handoff

    handoff = {row["shot_id"]: row for row in active_handoff(state)}
    rows = []
    for sid, review in (state.get("shot_reviews") or {}).items():
        held = handoff.get(sid)
        if review.get("pass") is not False and not held:
            continue
        ledger = (state.get("review_ledger") or {}).get(sid) or []
        rule_counts = Counter()
        for verdict in ledger:
            for issue in verdict.get("issues") or []:
                text = (
                    f"{issue.get('rule') or ''} {issue.get('evidence') or ''}"
                    if isinstance(issue, dict)
                    else str(issue)
                )
                # 有些账本只存问题句子；按可核对的关键词归并主题，才能看出反复踩的是同一个坑。
                themes = (
                    ("推近动画未生效", ("推近", "zoom")),
                    ("标题或标签出现时机", ("眉题", "早于合同", "出现时机")),
                    (
                        "科学表述的适用范围",
                        ("适用范围", "泛化", "无条件结论", "事实卡"),
                    ),
                    ("数字或文字互相重叠", ("重叠", "叠压", "挤在一起", "难以辨读")),
                    ("内部状态的方框与文字", ("内部状态", "方框")),
                    ("数字聚合动作不清楚", ("聚合", "汇聚", "空圆", "空的彩色")),
                    (
                        "特征名称或标签缺失",
                        ("没有名称", "未标名", "标名色块", "补上标签"),
                    ),
                    ("元素位置不符合分镜", ("画面下方", "位置不符合", "右侧中上部")),
                )
                theme = next(
                    (name for name, words in themes if any(w in text for w in words)),
                    None,
                )
                if theme is None:
                    theme = (
                        str(issue.get("rule") or "未分类")
                        if isinstance(issue, dict)
                        else "其他画面问题"
                    )
                rule_counts[theme] += 1
        repeated = [
            {"rule": rule, "count": count}
            for rule, count in rule_counts.most_common()
            if count >= 2
        ][:4]
        issues = [
            {
                "rule": str(b.get("rule") or "未分类"),
                "evidence": str(b.get("evidence") or "")[:300],
            }
            for b in (review.get("blockers") or [])[:5]
        ]
        versions = len((state.get("versions") or {}).get(sid) or [])
        if held:
            status = "needs_admin"
            situation = (
                f"已自动修改 {versions} 版、审片 {len(ledger)} 轮，仍未通过；"
                "系统已停止自动重试，需要管理员决定下一步。"
            )
        else:
            status = "unpassed"
            situation = f"已修改 {versions} 版、审片 {len(ledger)} 轮，当前仍未过审。"
        suggestion = list((held or {}).get("suggestion") or [])
        if not suggestion:
            suggestion = [row["evidence"] for row in issues[:3]]
        rows.append(
            {
                "shot_id": sid,
                "status": status,
                "status_label": "需要人工处理" if held else "尚未过审",
                "versions": versions,
                "review_rounds": len(ledger),
                "situation": situation,
                "issues": issues,
                "repeated": repeated,
                "suggestion": suggestion,
                "options": list((held or {}).get("options") or []),
            }
        )
    return sorted(
        rows, key=lambda row: (row["status"] != "needs_admin", row["shot_id"])
    )


def diagnosis(root: Path, video_id: str) -> dict:
    """给管理员看的"到底怎么了"：整片阻塞、单镜未过、provider/环境故障，一句话说清。

    11-16（管理员）：失败时只显示"全片制作未完成（needs_agent_work）"，看不出是内容问题还是服务问题。
    这里直接读制作会话，把具体镜头、具体证据摆出来；与 reviews.ladder 的判定无关，只读不改。
    """
    base = folder(root, video_id)
    try:
        state = json.loads((base / "visual" / "visual-session.json").read_text())
    except (OSError, ValueError):
        return {"summary": "", "items": []}
    items = []
    for verdict in (state.get("film_reviews") or {}).values():
        for b in verdict.get("blockers") or []:
            items.append(
                {
                    "scope": "film",
                    "shot_id": b.get("shot_id"),
                    "rule": b.get("rule"),
                    "evidence": str(b.get("evidence") or "")[:220],
                }
            )
    for sid, review in (state.get("shot_reviews") or {}).items():
        if review.get("pass") is False:
            first = (review.get("blockers") or [{}])[0]
            items.append(
                {
                    "scope": "shot",
                    "shot_id": sid,
                    "rule": first.get("rule"),
                    "evidence": str(first.get("evidence") or "")[:220],
                }
            )
    from .video_state import active_handoff

    handoff = active_handoff(state)
    shot_diagnostics = _shot_diagnostics(state)
    provider = state.get("provider_failure")
    environment = state.get("environment_failure")
    if handoff:
        names = "、".join(row["shot_id"] for row in handoff)
        summary = f"{names} 需要人工处理：自动修改已停止。下方按镜头列出当前问题、修改中反复出现的障碍和处理建议。"
    else:
        parts = [
            f"{i['shot_id']}（{i['rule']}）：{i['evidence'][:90]}" for i in items[:3]
        ]
        summary = "；".join(parts)
    if environment:
        summary = "环境故障（沙箱执行能力过期，需重试，非画面问题）" + (
            "；" + summary if summary else ""
        )
    elif provider:
        summary = f"审片服务故障（{provider.get('detail')}，非画面问题）" + (
            "；" + summary if summary else ""
        )
    return {
        "summary": summary,
        "items": items[:8],
        "provider_failure": provider,
        "environment_failure": environment,
        "needs_admin": bool(handoff),
        "handoff": handoff,
        "shot_diagnostics": shot_diagnostics,
        "phase": state.get("phase"),
        "steps": (state.get("budget") or {}).get("steps"),
    }


def _handoff_row(session, shot_id: str) -> dict:
    from .video_state import active_handoff

    row = next(
        (row for row in active_handoff(session.state) if row.get("shot_id") == shot_id),
        None,
    )
    if not row:
        raise VideoError(f"{shot_id} 当前不在转人工状态，可能已处理或已经修改过版本")
    return row


def resolve_handoff(
    root: Path, video_id: str, shot_id: str, action: str, note: str
) -> dict:
    """管理员接受/简化当前镜头：豁免绑定当前 identity，重画后必须重新决定。"""
    from services.explainer_video.lab.director.stages.review_package import (
        content_blocker,
    )
    from .video_state import active_handoff

    why = (note or "").strip()
    if not why:
        raise VideoError("请填写接受理由或简化后的要求")
    if action not in ("accept", "simplify"):
        raise VideoError("不支持的转人工处理方式")
    session = _session(folder(root, video_id))
    _handoff_row(session, shot_id)
    review = (session.state.get("shot_reviews") or {}).get(shot_id) or {}
    blockers = list(review.get("blockers") or [])
    waivable = [
        b for b in blockers if content_blocker(b) or b.get("rule") == "aesthetic"
    ]
    if waivable:
        session.waive(
            [
                {"shot_id": shot_id, "rule": b.get("rule"), "reason": why}
                for b in waivable
            ],
            reviewer="admin",
            reason=why,
        )
    accepted = {
        **review,
        "pass": True,
        # shot_gate 不再按这些已接受项判回归；发布判定仍从 unresolved_blockers 留痕。
        "blockers": [],
        "accepted_with_issues": True,
        "accepted_reason": why,
        "accepted_action": action,
        "unresolved_blockers": blockers,
    }
    session.state["shot_reviews"][shot_id] = accepted
    session.director.state.setdefault("reviews", {})[shot_id] = accepted
    preview = session.director.state.get("previews", {}).get(shot_id)
    if preview and not preview.get("technical_pass"):
        preview["original_technical_pass"] = False
        preview["waived_issues"] = list(preview.get("layout_issues") or [])
        preview["technical_pass"] = True
        preview["admin_accepted"] = True
    session.state.get("handoff", {}).pop(shot_id, None)
    resolutions = session.state.setdefault("handoff_resolutions", [])
    resolutions.append(
        {
            "shot_id": shot_id,
            "action": action,
            "reason": why,
            "identity": accepted.get("identity"),
            "at": time.time(),
        }
    )
    session.state.setdefault("admin_attention", []).append(
        {
            "shot_id": shot_id,
            "kind": "accepted_with_issues",
            "identity": str(accepted.get("identity") or "")[:16],
            "blockers": blockers,
            "why": why,
        }
    )
    remaining = active_handoff(session.state)
    if not remaining and session.state.get("status") == "needs_human_visual_judgement":
        session.state["status"] = "needs_agent_work"
    session.director.persist()
    session.persist()
    return {"shot_id": shot_id, "accepted": len(blockers), "remaining": remaining}


def reopen_handoff(
    root: Path, video_id: str, shot_id: str, note: str, *, use_suggestions=False
) -> dict:
    """按管理员意见重开这一镜；其他转人工镜头仍保持人工待处理。"""
    from .video_state import active_handoff

    session = _session(folder(root, video_id))
    handoff = _handoff_row(session, shot_id)
    why = (note or "").strip()
    if use_suggestions:
        review = (session.state.get("shot_reviews") or {}).get(shot_id) or {}
        blockers = handoff.get("blockers") or review.get("blockers") or []
        suggestions = handoff.get("suggestion") or [
            row.get("evidence") for row in blockers
        ]
        suggestions = "\n".join(text for text in suggestions if text)
        if not suggestions:
            raise VideoError("当前镜头没有系统审片建议，请填写修改意见")
        why = f"{why}\n\n系统审片建议：\n{suggestions}" if why else suggestions
    if not why:
        raise VideoError("请填写这一镜要怎么改")
    session.state.get("handoff", {}).pop(shot_id, None)
    session.add_feedback(
        [{"shot_id": shot_id, "seconds": 0.0, "note": why}],
        reviewer="admin",
        video_version=session.state.get("film_versions", 0) + 1,
    )
    session.state["status"] = "revising_from_feedback"
    session.persist()
    return {"shot_id": shot_id, "remaining": active_handoff(session.state)}


def request_revision(root: Path, video_id: str, items: list, reviewer: str) -> list:
    from services.explainer_video.common import _save

    workdir = Path(root) / video_id
    base = folder(root, video_id)
    if (workdir / "quick-plan.json").is_file() and not (
        base / "visual" / "visual-session.json"
    ).is_file():
        if not items:
            raise VideoError("请至少提供一条镜头修改意见")
        first = items[0] if isinstance(items[0], dict) else {}
        sid = str(first.get("shot_id") or "").strip()
        note = "；".join(
            str(it.get("note") or "").strip()
            for it in items
            if isinstance(it, dict) and str(it.get("note") or "").strip()
        )
        if not sid or not note:
            raise VideoError("请指定镜头 ID 与修改意见")
        qtask = _read_checkpoint(workdir / "quick-task.json")
        qtask["revision_shot_id"] = sid
        qtask["revision_note"] = note
        qtask["reviewer"] = reviewer
        _save(workdir / "quick-task.json", qtask)
        return [{"shot_id": sid, "note": note, "reviewer": reviewer}]

    session = _session(base)
    if session.state.get("status") not in (
        "film_ready_for_human_review",
        "needs_agent_work",
        "revising_from_feedback",
    ):
        raise VideoError("该视频当前不在可修改状态")
    added = session.add_feedback(
        items, reviewer=reviewer, video_version=session.state.get("film_versions")
    )
    publish(
        root, video_id
    )  # record the open notes so the current version cannot be approved meanwhile
    return added


async def revise(root: Path, video_id: str, report) -> dict:
    from services.explainer_video.lab.director.core.progress import bind_progress
    from services.explainer_video.lab.director.stages import parallel
    from services.explainer_video.lab.director.stages.export import ShotExportError

    workdir = Path(root) / video_id
    base = folder(root, video_id)
    if (workdir / "quick-plan.json").is_file() and not (
        base / "visual" / "visual-session.json"
    ).is_file():
        qtask = _read_checkpoint(workdir / "quick-task.json")
        mats = _read_checkpoint(workdir / "materials.json")
        topic = str(mats.get("title") or qtask.get("topic") or video_id)
        return await _produce_quick_long(
            root,
            video_id,
            topic,
            mats,
            report,
            revision_shot_id=str(qtask.get("revision_shot_id") or ""),
            revision_note=str(qtask.get("revision_note") or ""),
        )
    _session(base)
    report("agent_revision", 0.02, "只重做审核员标注的镜头，重新审片后导出")
    try:
        with bind_progress(report, stage_override="agent_revision"):
            film = await parallel.film(base / "visual", base / "editorial")
    except ShotExportError as error:
        return await _automatic_review_draft(
            root, video_id, report, "agent_revision", str(error)
        )
    if film["status"] in ("needs_agent_work", "needs_human_visual_judgement"):
        reason = film.get("reason") or _stuck(base) or film["status"]
        return await _automatic_review_draft(
            root, video_id, report, "agent_revision", reason
        )
    if film["status"] != "film_ready_for_human_review":
        raise VideoError(f"按审核意见修改未完成（{film['status']}）{_stuck(base)}")
    return publish(root, video_id)


def package(root: Path, video_id: str) -> dict:
    path = folder(root, video_id) / "visual" / "candidate" / "review-package.json"
    if not path.is_file():
        raise VideoError("关键帧审核包尚未生成")
    return json.loads(path.read_text(encoding="utf-8"))


def force_publish(
    root: Path, video_id: str, reason: str, items: list | None = None
) -> dict:
    """管理员看过成片后决定照发：接受剩余真问题，重写发布判定与 quality.json。

    与 `legacy/admin_review.py --accept` 走同一套会话方法（waive + review_package.build），
    不另写判定；接受绑定当次镜头版本，镜头一改旧接受自动失效。
    items 为空表示接受当前全部真问题；否则按 {shot_id, rule} 匹配。
    """
    from services.explainer_video.lab.director.stages import review_package
    from services.explainer_video.lab.director.stages.visual import VisualSession

    why = (reason or "").strip()
    if not why:
        raise VideoError("强制发布要写理由：你看了什么、为什么可以发")
    quality_file = Path(root) / video_id / "quality.json"
    if quality_file.is_file():
        try:
            quality_meta = json.loads(quality_file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise VideoError(
                "质量报告损坏或无法读取，不能强制发布，请重新导出"
            ) from exc
        if not isinstance(quality_meta, dict):
            raise VideoError("质量报告格式异常，不能强制发布，请重新导出")
        if quality_meta.get("review_draft"):
            raise VideoError(
                "这是未通过验收的预览片，请先逐镜处置并重新导出成片，不能直接强制发布"
            )
        from .videos import _placeholder_shots, _severe_overflow_shots

        placeholders = _placeholder_shots(quality_meta)
        if placeholders:
            raise VideoError(
                f"镜头 {'、'.join(placeholders)} 仍是占位画面，不能强制发布，请先补齐并重新导出"
            )
        overflows = _severe_overflow_shots(quality_meta)
        if overflows:
            raise VideoError(
                f"镜头 {'、'.join(overflows)} 存在严重越界几何（超出画布 >1000px），不能强制发布，请修复并重新导出"
            )
    base = folder(root, video_id)
    visual = base / "visual"
    session_path = visual / "visual-session.json"
    if not session_path.is_file():
        raise VideoError("这个视频没有可用的制作会话，无法记录管理员的接受")
    stored = json.loads(session_path.read_text(encoding="utf-8"))
    session = VisualSession(
        visual, base / "editorial", reviewer_model=stored["reviewer_model"]
    )
    package = review_package.build(session)["package"]
    blocking = (package.get("publish") or {}).get("blocking") or []
    wanted = [
        row
        for row in blocking
        if not items
        or any(
            row.get("shot_id") == item.get("shot_id")
            and row.get("rule") == item.get("rule")
            for item in items
        )
    ]
    if wanted:
        session.waive(
            [
                {
                    "shot_id": row.get("shot_id"),
                    "rule": row.get("rule"),
                    "reason": why,
                }
                for row in wanted
            ],
            reviewer="admin",
            reason=why,
        )
        package = review_package.build(session)["package"]
    publish = package.get("publish") or {}
    if not publish.get("publishable"):
        left = publish.get("blocking") or []
        raise VideoError(
            "还有 "
            + str(len(left))
            + " 条不能自动接受的问题（例如镜头源码层面的版面错误），请先让 agent 修改"
        )
    quality_path = Path(root) / video_id / "quality.json"
    quality = {}
    if quality_path.is_file():
        try:
            quality = json.loads(quality_path.read_text(encoding="utf-8"))
        except ValueError:
            quality = {}
    accepted = len(publish.get("waived") or [])
    quality.update(
        status="passed",
        blocking_issues=[],
        admin_force_publish={
            "reason": why[:500],
            "accepted": accepted,
            "at": time.time(),
        },
    )
    notes = list(quality.get("notes") or [])
    notes.append(
        f"管理员看过成片，接受 {accepted} 条遗留问题后发布：{why[:200]}"
        if accepted
        else f"管理员看过成片后发布：{why[:200]}"
    )
    quality["notes"] = notes
    quality_path.write_text(
        json.dumps(quality, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    logger.info(
        "管理员强制发布 video=%s accepted=%s reason=%s", video_id, accepted, why[:120]
    )
    return publish


def frame(
    root: Path, video_id: str, shot_id: str, index: int, *, contact: bool = False
) -> Path:
    """Resolve a key frame only through the package, never from a client path."""
    data = package(root, video_id)
    shot = next((row for row in data["shots"] if row["shot_id"] == shot_id), None)
    if not shot:
        raise VideoError("镜头不存在")
    if contact:
        relative = shot["contact"]
    else:
        match = next((row for row in shot["frames"] if row["index"] == index), None)
        if not match:
            raise VideoError("关键帧不存在")
        relative = match["image"]
    base = (folder(root, video_id) / "visual").resolve()
    path = (base / relative).resolve()
    if base not in path.parents or not path.is_file():
        raise VideoError("关键帧不存在")
    return path


def review_draft(
    root: Path, video_id: str, *, inspection=False, on_progress=None
) -> dict:
    """Keep a watchable draft when creation stops; never grant content approval."""
    from services.explainer_video.lab.director.stages.candidate import (
        build_review_draft,
    )
    from services.explainer_video.lab.director.stages.parallel import RunLock
    from services.explainer_video.common import _save

    base = folder(root, video_id)
    visual = base / "visual"
    with RunLock(visual):
        options = {"inspection": True, "on_progress": on_progress} if inspection else {}
        result = build_review_draft(visual, **options)
        out = Path(root) / video_id
        out.mkdir(parents=True, exist_ok=True)
        snapshot = Path(result["snapshot"]) / "candidate"
        temporary_movie = out / ".export-video.mp4"
        shutil.copyfile(result["video"], temporary_movie)
        for source, target in (
            ("subtitles.bilingual.srt", "final.srt"),
            ("cover.jpg", "cover.jpg"),
        ):
            if (snapshot / source).is_file():
                shutil.copyfile(snapshot / source, out / target)
        if not (out / "cover.jpg").is_file():
            cover = next(
                iter(sorted((snapshot / "encoded-checks").glob("*.jpg"))), None
            )
            if cover is not None:
                shutil.copyfile(cover, out / "cover.jpg")
        story = json.loads((snapshot / "story.json").read_text())
        _save(
            out / "draft.json",
            {"generator": "agent", "story": story, "review_draft": True},
        )
        issues = [
            "自动迭代已停止：这是已有镜头的未通过预览片，尚未完成内容与整片验收。"
        ]
        issues += [
            f"{r['shot_id']}：{b.get('evidence')}"
            for r in result["shots"]
            for b in r["open_findings"]
            if b.get("rule") != "viewer"
        ]
        export_findings = result.get("export_findings", [])
        if inspection:
            _save(out / "export-findings.json", {"findings": export_findings})
            issues += [
                f"{row['shot_id']}"
                + (
                    f" · {row['seconds']:.3f}s"
                    if row.get("seconds") is not None
                    else ""
                )
                + f" · {row['evidence']}"
                for row in export_findings
            ]
        _save(
            out / "quality.json",
            {
                "generator": "agent",
                "version": "agent-review-draft-1",
                "review_draft": True,
                "status": "blocked",
                "film_ready": True,
                "gates": {**{gate: "blocked" for gate in GATES}, "visual": "blocked"},
                "blocking_issues": issues,
                "technical_verification": result.get("technical_verification"),
                "export_findings": export_findings,
                "notes": [
                    "可完整观看已有候选；请逐镜修改或处置后重新导出，不能直接发布。"
                ],
            },
        )
        os.replace(temporary_movie, out / "final.mp4")
        return {
            "generator": "agent",
            "review_draft": True,
            "quality_status": "blocked",
            "title": result["title"],
            "duration": result["duration"],
            "width": 1280,
            "height": 720,
            "video": str(out / "final.mp4"),
            "snapshot_key": result["snapshot_key"],
        }


def export_released(
    root: Path, video_id: str, *, reason: str = "", on_progress=None
) -> dict:
    """管理员已逐镜放行：绕开 agent 的创作/审片循环，按当前源码确定性导出成片。

    11-18 黑箱片：六镜审片全部通过、遗留问题管理员也接受了，但渲染宿主升级让
    所有源码指纹漂移、s4 从未生成预演，agent 又在 s1 反复预演触发防死循环，
    整片永远卡在 needs_agent_work。放行之后不该再回头问 agent，也不该再调模型。
    """
    base = folder(root, video_id)
    visual = base / "visual"
    if not (visual / "director-session.json").is_file():
        raise VideoError("这个视频还没有分镜与画面源码，无法导出")
    from services.explainer_video.lab.director.stages.export import export
    from services.explainer_video.lab.director.stages.parallel import RunLock

    # 不传 on_progress 时保持原有调用形状，旧通道的行为与测试一字不改。
    kwargs = {"released": True}
    if on_progress is not None:
        kwargs["on_progress"] = on_progress
    with RunLock(visual):
        export(visual, **kwargs)
        if on_progress:
            on_progress("finalize", note="成片已生成，写入审核包与质量状态")
        return finalize_released_export(root, video_id, reason=reason)


def finalize_released_export(root: Path, video_id: str, *, reason: str = "") -> dict:
    """审核包、会话留痕与发布收尾：可在渲染完成后单独补跑，不必重渲染镜头。"""
    base = folder(root, video_id)
    visual = base / "visual"
    if not (visual / "candidate" / "film.mp4").is_file():
        raise VideoError("还没有导出的成片，无法收尾")
    from services.explainer_video.lab.director.stages import review_package
    from services.explainer_video.lab.director.stages.visual import VisualSession

    try:
        stored = json.loads(
            (visual / "visual-session.json").read_text(encoding="utf-8")
        )
        session = VisualSession(
            visual, base / "editorial", reviewer_model=stored["reviewer_model"]
        )
        review_package.build(session)
        session.state["status"] = "film_ready_for_human_review"
        attention = session.state.setdefault("admin_attention", [])
        if not any(row.get("kind") == "admin_release_export" for row in attention):
            attention.append(
                {
                    "kind": "admin_release_export",
                    "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "reason": (reason or "管理员已放行全部镜头").strip(),
                    "note": "跳过 agent 创作与审片循环，按当前源码直接渲染并导出成片",
                }
            )
        session.persist()
    except Exception:  # 审核包只是给管理员看的视图，不能反过来挡住成片
        logger.exception("放行导出：重建审核包失败 video=%s", video_id)
        _minimal_review_package(visual)
    meta = publish(root, video_id)
    _archive_release_quality(root, video_id)
    return {"video": str(Path(root) / video_id / "final.mp4"), **meta}


def _archive_release_quality(root: Path, video_id: str) -> None:
    """管理员已逐镜放行：agent 自己判的「不可发布」不能再当当前阻塞显示。

    问题原文留进 accepted_blocking_issues 备查；`passed` 只表示发布门禁已豁免，
    完整观看仍是管理员的动作（notes 里写明）。
    """
    path = Path(root) / video_id / "quality.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    issues = list(data.get("blocking_issues") or [])
    if issues:
        history = list(data.get("accepted_blocking_issues") or [])
        history.extend(
            {
                "issue": text,
                "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            for text in issues
        )
        data["accepted_blocking_issues"] = history
    data["blocking_issues"] = []
    data["status"] = "passed"
    data["notes"] = [
        "管理员已逐镜放行并按当前源码直接导出成片；已接受的历史意见归档备查，仍请完整观看后再决定发布或驳回。"
    ]
    try:
        path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except OSError:
        logger.warning("放行导出：归档质量报告失败 video=%s", video_id)


def _minimal_review_package(visual: Path) -> None:
    """审核包建不出来时的兜底：只保留发布与封面需要的最小结构。"""
    from services.explainer_video.common import _save

    path = visual / "candidate" / "review-package.json"
    if path.is_file():
        return
    story = json.loads((visual / "candidate" / "story.json").read_text())
    shots = []
    for shot in story["shots"]:
        directory = visual / "shots" / shot["id"]
        frame = next(iter(sorted(directory.rglob("frame-00.jpg"))), None)
        shots.append(
            {
                "shot_id": shot["id"],
                "duration": shot["duration"],
                "frames": [{"image": str(frame.relative_to(visual))}] if frame else [],
            }
        )
    _save(
        path,
        {
            "schema": 1,
            "title": story.get("title"),
            "duration": sum(s["duration"] for s in story["shots"]),
            "film_version": 1,
            "video": "candidate/film.mp4",
            "shots": shots,
            "released_without_agent_review": True,
        },
    )


def publish(root: Path, video_id: str, *, deadline: float | None = None) -> dict:
    """Copy the agent's film to the served names and write the quality record."""
    from services.explainer_video.common import _save

    out = Path(root) / video_id
    candidate = folder(root, video_id) / "visual" / "candidate"
    # 重新按当前会话算一遍发布判定：管理员接受/打回之后，盘上的 review-package 是旧的，
    # 直接用它会让 quality.json 永远停在"不可发布"（或反过来，接受后仍被挡）。
    data = None
    try:
        from services.explainer_video.lab.director.stages import review_package
        from services.explainer_video.lab.director.stages.visual import VisualSession

        visual = folder(root, video_id) / "visual"
        stored = json.loads(
            (visual / "visual-session.json").read_text(encoding="utf-8")
        )
        session = VisualSession(
            visual,
            folder(root, video_id) / "editorial",
            reviewer_model=stored["reviewer_model"],
        )
        previous = package(root, video_id)
        data = review_package.build(session)["package"]
        # 重建只是重新判定，不是新一版片子：版本号沿用盘上的，否则每次 publish 都会 +1
        if previous.get("film_version"):
            data["film_version"] = previous["film_version"]
    except Exception:  # noqa: BLE001 - 会话读不出来时退回盘上的审核包，不能因此让导出失败
        logger.exception("重建审核包失败，改用盘上的版本 video=%s", video_id)
    if data is None:
        data = package(root, video_id)
    _production_remaining(deadline)
    shutil.copyfile(candidate / "film.mp4", out / "final.mp4")
    srt = candidate / "subtitles.bilingual.srt"
    if srt.is_file():
        shutil.copyfile(srt, out / "final.srt")
    story = json.loads((candidate / "story.json").read_text(encoding="utf-8"))
    _save(out / "draft.json", {"generator": "agent", "story": story})
    hero = story.get("hero_shot_id") or data["shots"][0]["shot_id"]
    shot = next(
        (row for row in data["shots"] if row["shot_id"] == hero), data["shots"][0]
    )
    middle = shot["frames"][len(shot["frames"]) // 2]
    shutil.copyfile(
        folder(root, video_id) / "visual" / middle["image"], out / "cover.jpg"
    )
    # Live session state, not the package: notes added after export must block approval.
    state = json.loads(
        (folder(root, video_id) / "visual" / "visual-session.json").read_text(
            encoding="utf-8"
        )
    )
    open_feedback = [
        f for f in state.get("admin_feedback", []) if f["status"] == "open"
    ]
    # The agent's own publish verdict (content errors kept in shots, picture problems handed over and never fixed)
    # blocks approval exactly like an open reviewer note; the film is still delivered for review and revision.
    verdict = data.get("publish") or {}
    # A kept shot also lists content errors raised on its *other* versions (they may or may not still be there); say so,
    # or the admin reads 23 issues as 23 current errors (11-10: half of them were about earlier drafts or captions
    # that had since been corrected).
    earlier = {
        (row["shot_id"], str(b.get("evidence"))[:300]): b.get("raised_on_version")
        for row in data.get("accepted_with_issues") or []
        for b in row.get("blockers") or []
        if b.get("raised_on_version")
    }
    held = []
    if verdict.get("publishable") is False:
        for row in verdict.get("blocking") or []:
            version = earlier.get((row.get("shot_id"), str(row.get("evidence"))[:300]))
            tag = f"[第 {version} 版提出，保留版未复核] " if version else ""
            held.append(
                f"{row.get('shot_id') or '全片'}：{tag}{row.get('evidence') or row.get('rule')}"[
                    :340
                ]
            )
        held.sort(
            key=lambda text: "保留版未复核" in text
        )  # errors seen on the kept version first
    issues = [f["note"] for f in open_feedback] + held
    _production_remaining(deadline)
    _save(
        out / "quality.json",
        {
            "generator": "agent",
            "version": "agent-film-1",
            "status": "blocked" if issues else "passed",
            "film_ready": True,
            "gates": {gate: "passed" for gate in GATES},
            "blocking_issues": issues,
            "film_version": data["film_version"],
            "notes": [
                "每个镜头都通过了程序版面检查与独立图审，全片通过跨镜一致性审查；图片审片不能代替人工完整观看。"
                if not held and not state.get("combined_film_review")
                else "实际画面逐帧通过区域检查，整片内容与美学由同一位审查员审核，等待人工观看。"
                if not held
                else "成片已导出，但 agent 的发布判定未通过：上面列出的镜头仍有内容或美术问题，可在关键帧审核里逐帧提意见让 agent 修改。"
            ],
        },
    )
    return {
        "title": data["title"],
        "duration": data["duration"],
        "width": 1280,
        "height": 720,
        "generator": "agent",
        "film_version": data["film_version"],
    }


def reports(root: Path, video_id: str, *, fresh_seconds: float = 45) -> dict:
    """Build the run's production trace and, once a review package exists, the key-frame page.

    Both are read-only views over files the run already wrote (outside every identity), so they can be rebuilt
    while the run works, after a failure, or after it finished. Never raises: a report must not break production.
    """
    base = folder(root, video_id)
    out = {}
    if not (base / "editorial").is_dir():
        return out
    page = base / REPORT_PAGES["trace"]
    try:
        if not page.is_file() or time.time() - page.stat().st_mtime > fresh_seconds:
            from services.explainer_video.lab.director import trace

            trace.build(base)
        out["trace"] = REPORT_PAGES["trace"]
    except Exception:  # pylint: disable=broad-except
        logger.warning("视频制作记录生成失败 video=%s", video_id, exc_info=True)
    package_path = base / "visual" / "candidate" / "review-package.json"
    page = base / REPORT_PAGES["key_frames"]
    if package_path.is_file():
        try:
            if (
                not page.is_file()
                or page.stat().st_mtime < package_path.stat().st_mtime
            ):
                from services.explainer_video.lab.director.stages import keyframes

                keyframes.build(base / "visual")
            out["key_frames"] = REPORT_PAGES["key_frames"]
        except Exception:  # pylint: disable=broad-except
            logger.warning("关键帧审核页生成失败 video=%s", video_id, exc_info=True)
    return out


def report_file(root: Path, video_id: str, relative: str) -> tuple[Path, str]:
    """A file inside this run's folder that a report page links to; nothing outside it, no other file types."""
    base = folder(root, video_id).resolve()
    path = (base / relative).resolve()
    media = REPORT_TYPES.get(path.suffix.lower())
    if not media or base not in path.parents or not path.is_file():
        raise VideoError("制作记录文件不存在")
    return path, media
