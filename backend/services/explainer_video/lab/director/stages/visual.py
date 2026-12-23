"""Autonomous representative-shot development from a submitted research story.

The model chooses shots, writes Canvas, reads worker evidence, requests separate
visual critiques and revises. The operator never supplies shot-specific notes.
This stage proves neither a complete film nor human aesthetic acceptance.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
from pathlib import Path

from agent_core.agent.events import AgentFinalEvent
from agent_core.agent.loop import tool_calling_loop
from agent_core.llm.base import StreamFinishEvent
from agent_core.runtime.run_context import new_context

from .... import VideoError
from ....common import MODEL
from ....common import _save, digest
from ....common import _complete
from ..render.canvas import identity
from . import segments
from .editorial import EditorialSession, experiment_budget, provider_failure
from ..reviews import shot_review
from .session import DirectorSession
from ..plugins import record_decision
from ..perceive.frames import (
    course_reference_message,
    frame_message,  # noqa: F401
    attach_frames,
    FRAME_URL,  # noqa: F401
)  # noqa: F401  (frame messages for authors that see)
from ..paths import DOCS
from ..core.context import (
    CONTEXT_WINDOW,
    course_material_index,
    prepare_request,
    response_metrics,
    stage_dependencies,
)

HERE = Path(__file__).resolve().parent
VISION_MODEL_ENV = "EXPLAINER_VISION_MODEL"
DEFAULT_VISION_MODEL = MODEL


def vision_model():
    return os.getenv(VISION_MODEL_ENV) or DEFAULT_VISION_MODEL


class VisionWithFallback:
    """审片模型的主备切换：同一条长 prompt，主模型报 572 时换一个型号重试一次。

    11-12 实测：17k 字符 + 2 图的审片请求，gpt-6-luna 稳定返回 572，gpt-5.6-luna 正常；
    短 prompt 两个都行。所以重试不能只是"再试同一个模型"，要换型号。
    model_name 仍报主模型，落库口径不变。
    """

    def __init__(self, primary, fallback=None):
        self.primary = primary
        self.fallback = fallback

    @property
    def model_name(self):
        return getattr(self.primary, "model_name", None)

    def __getattr__(self, name):
        return getattr(self.primary, name)

    async def async_think(self, messages, config=None):
        response = await _complete(self.primary, messages, config or {})
        if self.fallback is None or not (
            response.is_error or response.finish_reason != "stop"
        ):
            return response
        retry = await _complete(self.fallback, messages, config or {})
        if retry.is_error or retry.finish_reason != "stop":
            return response
        return retry


def get_vision_llm():
    from services.llm_factory import create_openai_llm
    from ..core.tenant import llm_billing_kwargs

    billing = llm_billing_kwargs()

    def build(name):
        return create_openai_llm(
            billing["user_id"],
            api_key=os.getenv("LLM_API_KEY", ""),
            base_url=os.getenv("LLM_BASE_URL", ""),
            model=name,
            with_quota=billing["with_quota"],
            scene="explainer_video",
            is_system=billing["is_system"],
            timeout=240,
            max_retries=0,  # VisualLLM owns retries under the stage deadline.
        )

    primary_name = vision_model()
    primary = build(primary_name)
    fallback_name = os.getenv("EXPLAINER_VISION_FALLBACK")
    if not fallback_name or fallback_name == primary_name:
        return primary
    try:
        fallback = build(fallback_name)
    except Exception:  # noqa: BLE001 - 备用模型构造失败不该让整段跑不起来
        return primary
    return VisionWithFallback(primary, fallback)


def grant_style_review_budget(session):
    """跨镜审美点名某镜后，给那一镜一次重审额度（只给一次）。

    单镜审片只看"这一镜自己对不对"，看不到"跟别的镜是否一致"——一致性只能在跨镜那一步发现。
    等它发现时，那个镜头的审片预算往往已经用尽、还已经被"带问题放行"，于是模型既不敢改
    （改了就审不了）也审不了（预算没了），只能反复看状态（11-13 soap2 的 s2 油分子画成黑色，
    就这样被循环守护停住）。这里给它一次返修通道，判据一条不动。

    复用 review.py 已有的额度机制（`review_budget_extensions[sid]["extra"]`）：
    那个判断本来就是 `done >= MAX_FRESH_REVIEWS + extra`，加额度即可，不需要改审片代码。
    """
    styles = session.state.get("style_reviews") or {}
    if not styles:
        return []
    latest = max(styles.values(), key=lambda row: row.get("at") or 0)
    if latest.get("pass"):
        return []
    selected = session.state.get("selected") or {}
    granted = []
    for blocker in latest.get("blockers") or []:
        sid = blocker.get("shot_id")
        if sid not in selected:
            continue
        ext = session.state.setdefault("review_budget_extensions", {}).setdefault(
            sid, {"extra": 0, "grants": []}
        )
        if any(g.get("reviewer") == "style" for g in ext.get("grants") or []):
            continue  # 只给一次：改了还不过就走原来的"带问题接受"，不再无限试
        ext["extra"] = int(ext.get("extra") or 0) + 1
        ext.setdefault("grants", []).append(
            {
                "extra": 1,
                "reviewer": "style",
                "reason": "cross-shot inconsistency: "
                + str(blocker.get("rule") or "")[:60],
                "at": time.time(),
            }
        )
        granted.append(sid)
    if granted:
        session.persist()
        record_decision(
            session.folder,
            "stages.visual",
            shot_id=",".join(granted),
            decision="style_review_extension",
            reason="cross-shot review named these shots after their review budget was spent",
        )
    return granted


def visual_identity():
    # Only files that decide what is approved, as declared by their plugins (plugins.py, identity 'visual').
    # Orchestration (model wrappers, retries, how tool output is condensed) can change
    # without invalidating runs in progress or finished films awaiting admin notes.
    from ..plugins import identity_digest

    return identity_digest("visual")


def visual_identity_files():
    """每个进身份的文件各一份摘要：迁移时用来判断"到底动了哪几个文件"。"""
    from ..plugins import identity_file_digest

    return identity_file_digest("visual")


def identity_advisory():
    """管理员对"这次改动不触碰判据"的显式声明（一次性，绑定目标实现摘要）。

    没有它，任何文件改动都会让已画过的运行作废；有了它，像"只改回退选择"这种
    不影响已产生判决的修改可以落到已完成的线上，并留一条 identity_migration。
    """
    try:
        return json.loads((DOCS / "identity_advisory.json").read_text())
    except (OSError, ValueError):
        return {}


class VisualSession:
    def __init__(self, folder, editorial_folder, *, reviewer_model=None):
        self.failed_response = None
        self.reviewer_model = reviewer_model or vision_model()
        # 绝对路径：导出时要用它拼 ffmpeg 的输入，相对路径会被拼成
        # ".../candidate/../data/..." 这种打不开的地址（11-11 整片段实测）。
        self.folder = Path(folder).resolve()
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path = self.folder / "visual-session.json"
        self.lock = asyncio.Lock()
        data = json.loads(
            (Path(editorial_folder) / "editorial-session.json").read_text()
        )
        self.topic = data["topic"]
        editorial = EditorialSession(editorial_folder, data["topic"])
        editorial.assert_reviewed()
        self.course_materials = editorial.course_video_task
        self.course_reference = course_reference_message(
            editorial.folder.parent, self.course_materials
        )
        self.course_drawing_reference = course_reference_message(
            editorial.folder.parent, self.course_materials, drawing=True
        )
        parts = {
            "editorial_key": editorial.state["story_key"],
            "implementation": visual_identity(),
            "reviewer_model": self.reviewer_model,
        }
        binding = digest(parts)
        self.state = (
            json.loads(self.path.read_text())
            if self.path.exists()
            else {
                "schema": 1,
                "combined_film_review": bool(
                    editorial.state.get("combined_film_review")
                ),
                "binding": binding,
                "reviewer_model": self.reviewer_model,
                "editorial_folder": str(Path(editorial_folder).resolve()),
                "status": "selecting_style_shots",
                "selected": {},
                "shot_reviews": {},
                "shot_review_history": {},
                "style_reviews": {},
                "model_calls": 0,
                "tool_calls": 0,
                "usage": [],
                "budget": {},
                "interventions": [],
                # Runs started with this feature plan the whole film before drawing (older runs keep working without).
                "storyboard_required": os.getenv("EXPLAINER_REQUIRE_STORYBOARD", "1")
                != "0",
                # Pilot-parallel: the planning agent only writes and passes the storyboard and picks pilot
                # shots; every shot (pilots first) is then drawn in parallel and the style gate runs on the
                # pilots while the others are drawn. Older runs keep the serial style phase.
                "pilot_parallel": bool(editorial.state.get("combined_film_review"))
                or os.getenv("EXPLAINER_PILOT_PARALLEL", "1") != "0",
                # Component library + layout archetypes: every storyboard entry names a layout and its main subject.
                "layout_required": os.getenv("EXPLAINER_REQUIRE_LAYOUT", "1") != "0",
                "visual_plan_required": os.getenv("EXPLAINER_REQUIRE_VISUAL_PLAN", "1")
                != "0",
            }
        )
        files = visual_identity_files()
        self.state.setdefault("implementation_files", files)
        if self.state["binding"] != binding:
            self.migrate_implementation(parts, binding, files)
        self.state.setdefault("binding_parts", parts)
        self.state.setdefault("shot_review_history", {})
        if list(self.folder.glob("director-note-*.md")) or self.state["interventions"]:
            raise VideoError(
                "autonomous visual development cannot include external shot notes"
            )
        self.facts = editorial.state.get("facts", {})
        from ..checks.factcheck import numbers, evidence_text

        # Years, percentages and counts the cited sources give; on-screen ones are checked against these.
        self.fact_evidence = numbers(
            evidence_text(self.facts, editorial.state.get("sources"))
        )
        self.director = DirectorSession(folder)
        self.director.accept_editorial_story(editorial)
        if self.state.get("combined_film_review"):
            self.director.state["strict_regions"] = True
            self._set_board_render_contracts(
                (self.state.get("storyboard") or {}).get("shots", [])
            )
            self.director.persist()
        if (
            not self.state.get("combined_film_review")
            and self.state.get("layout_required")
            and not self.director.state.get("subject_required")
        ):
            self.director.state["subject_required"] = True
            self.director.persist()
        self.persist()

    def persist(self):
        _save(self.path, self.state)

    def _set_board_render_contracts(self, shots):
        self.director.state["board_render_contracts"] = {
            row["shot_id"]: {
                "board_formulas": row.get("formulas") or [],
                "board_key_frames": row["key_frames"],
            }
            for row in shots
        }

    def migrate_implementation(self, parts, binding, files=None):
        """A finished film stays open for admin notes when only the visual rules/docs changed.

        The script and reviewer must be the same; the previous implementation is known from the
        stored binding parts (or, for older runs, from visual_identity_history.json). Shots are
        not approved by this: each one is bound to its own render identity and is re-rendered and
        re-reviewed when the new host, checks or rules apply to it. Unfinished runs still refuse.
        """
        old = self.state.get("binding_parts")
        if old is None:
            try:
                known = json.loads((DOCS / "visual_identity_history.json").read_text())
            except (OSError, ValueError):
                known = []
            old = next(
                (
                    {**parts, "implementation": impl}
                    for impl in known
                    if digest({**parts, "implementation": impl})
                    == self.state["binding"]
                ),
                None,
            )
        if old is None and self.state.get("reviewer_model") == parts["reviewer_model"]:
            # Films finished before implementations were recorded: the reviewer is stored separately and the
            # director session re-checks that the accepted story is unchanged (accept_editorial_story) right after.
            old = {**parts, "implementation": "unrecorded"}
        if old is None and self.state.get("reviewer_model") == parts["reviewer_model"]:
            # Films finished before implementations were recorded: the reviewer is stored separately and the
            # director session re-checks that the accepted story is unchanged (accept_editorial_story) right after.
            old = {**parts, "implementation": "unrecorded"}
        same_inputs = old is not None and all(
            old.get(k) == parts[k] for k in ("editorial_key", "reviewer_model")
        )
        finished = self.state.get("phase") == "film" or self.state.get("status") in (
            "film_ready_for_human_review",
            "revising_from_feedback",
        )
        # 还没开始画的线也能迁移：没有任何镜头被批准过，分镜审查会按当前规则重跑一次，
        # 不存在"沿用旧判决"的风险。否则改一句审查提示词就要把已经付过钱的运行全丢掉。
        # 注意：这里 director 还没建（见 __init__ 里的顺序），只能看磁盘上的画布会话。
        drawn = False
        canvas = self.folder / "director-session.json"
        if canvas.is_file():
            try:
                row = json.loads(canvas.read_text())
            except ValueError:
                row = {}
            drawn = bool(row.get("components") or row.get("previews"))
        untouched = self.state.get("phase") != "film" and not drawn
        old_files = self.state.get("implementation_files")
        changed = None
        if files and old_files:
            changed = sorted(key for key in files if old_files.get(key) != files[key])
        advisory = identity_advisory()
        adopted = bool(
            advisory
            and advisory.get("to") == parts["implementation"]
            and (
                (
                    changed is not None
                    and set(changed) <= set(advisory.get("allow") or [])
                )
                or (changed is None and advisory.get("legacy_adopt"))
            )
        )
        if not (same_inputs and (finished or untouched or adopted)):
            raise VideoError("visual inputs changed; use a new visual run directory")
        self.state.setdefault("identity_migrations", []).append(
            {
                "from": self.state["binding"],
                "to": binding,
                "at": time.time(),
                "implementation": [
                    old["implementation"][:16],
                    parts["implementation"][:16],
                ],
                "reason": (
                    "visual rules/docs changed after the film was finished; shots re-render and are re-reviewed under the current rules when reopened"
                    if finished
                    else "visual rules/docs changed before any shot was drawn; the storyboard is reviewed again under the current rules"
                    if untouched
                    else "implementation changed only in "
                    + ", ".join(changed or [])
                    + " (advisory: "
                    + str(advisory.get("reason"))[:160]
                    + "); verdicts already recorded stay valid"
                ),
            }
        )
        if untouched:
            # 规则变了但一帧还没画：分镜审查要按新规则重来一次。旧审查是在旧提示词下做的，
            # 不能算数；这一轮不占预算（不是"又改坏一版"，而是"换了尺子"）。
            self.state["review_again_after_migration"] = binding[:16]
        self.state["binding"] = binding
        self.state["binding_parts"] = parts
        if files:
            self.state["implementation_files"] = files
        # The storyboard review was bound to the old binding; it stays the approved plan of this film.
        board = self.state.get("storyboard_review")
        if board and board.get("key") == digest(
            {
                "board": self.state.get("storyboard"),
                "binding": self.state["identity_migrations"][-1]["from"],
            }
        ):
            board["key"] = digest(
                {"board": self.state.get("storyboard"), "binding": binding}
            )
        _save(self.path, self.state)

    def point_types(self):
        """must_cover id -> definition/status/claim, from the script's learner test (empty if none)."""
        try:
            data = json.loads(
                (
                    Path(self.state["editorial_folder"]) / "editorial-session.json"
                ).read_text()
            )
            record = ((data.get("reviews") or {}).get("story") or {}).get(
                "learner"
            ) or []
            rows = record.get("points", []) if isinstance(record, dict) else record
            return {
                r["id"]: r.get("point_type")
                for r in rows
                if isinstance(r, dict) and r.get("id")
            }
        except (OSError, ValueError, KeyError):
            return {}

    def storyboard_key(self):
        return digest(
            {"board": self.state.get("storyboard"), "binding": self.state["binding"]}
        )

    def storyboard_entry(self, sid):
        board = self.state.get("storyboard") or {}
        return next(
            (row for row in board.get("shots", []) if row.get("shot_id") == sid), None
        )

    def drawing_plan_shots(self, *, remember=False):
        """Shots named by pending measured returns or authorized by an independent board review."""
        ledger = set(self.state.get("drawing_plan_return_ledger") or [])
        receipts = {
            key: receipt["shot_id"]
            for key, receipt in (self.state.get("drawing_plan_evidence") or {}).items()
            if key in ledger
            and receipt.get("key") == key
            and receipt.get("status") == "pending"
            and receipt.get("shot_id")
        }
        if not receipts:
            return set()

        receipt_keys = sorted(receipts)
        returned = set(receipts.values())
        saved_scope = self.state.get("drawing_plan_review_scope") or {}
        expanded = (
            set(saved_scope.get("shots", []))
            if saved_scope.get("receipt_keys") == receipt_keys
            else set()
        )
        review = self.state.get("storyboard_review") or {}
        history = self.state.get("storyboard_reviews") or []
        review_keys = {self.storyboard_key()}
        for migration in reversed(self.state.get("identity_migrations") or []):
            if migration.get("to") == self.state["binding"]:
                review_keys.add(
                    digest(
                        {
                            "board": self.state.get("storyboard"),
                            "binding": migration["from"],
                        }
                    )
                )
                break
        last_review = history[-1] if history else {}
        if (
            review.get("key") == self.storyboard_key()
            and last_review.get("key") in review_keys
            and {**last_review, "key": review["key"]} == review
            and review.get("reviewer_model") == self.reviewer_model
        ):
            expanded.update(
                finding["shot_id"]
                for finding in review.get("blockers") or []
                if finding.get("severity") == "blocker"
                and finding.get("shot_id")
                and str(finding.get("evidence") or "").strip()
            )
        expanded = {
            sid
            for sid in expanded - returned
            if self.storyboard_entry(sid) and not self.shot_gate(sid)[0]
        }
        if remember:
            self.state["drawing_plan_review_scope"] = {
                "receipt_keys": receipt_keys,
                "shots": sorted(expanded),
            }
        return returned | expanded

    def storyboard_ready(self):
        if self.contract_blockers() or self.state.get("planning_handoff"):
            return False
        row = self.state.get("storyboard_review") or {}
        if row and row.get("key") == self.storyboard_key() and not row.get("pass"):
            return False
        if not self.state.get("storyboard_required"):
            return True
        return (
            bool(self.state.get("storyboard"))
            and row.get("key") == self.storyboard_key()
            and bool(row.get("pass"))
            and not self.contract_blockers()
        )

    def drawing_allowed(self, sid):
        if self.state.get("prototype_scope"):
            from .prototype import allowed

            return allowed(self, sid)
        return self.storyboard_ready()

    def contract_blockers(self):
        # Old followups omitted severity: keep them unresolved until an actual
        # upstream correction and a fresh board review replace the findings.
        return [
            b
            for b in self.state.get("contract_followups") or []
            if b.get("severity", "blocker") == "blocker"
        ]

    def storyboard_shot(self, sid):
        """分镜里这一镜的条目（数据声明 data 就在这儿，不在剧本镜头上）。"""
        for entry in (self.state.get("storyboard") or {}).get("shots") or []:
            if entry.get("shot_id") == sid:
                return entry
        return {}

    def declared_data(self, sid):
        """这一镜的数据声明：优先分镜里的 data，其次剧本镜头上临时写的（兼容旧写法）。"""
        declared = self.storyboard_shot(sid).get("data")
        if isinstance(declared, dict) and declared.get("kind"):
            return declared
        shot = self.director.shot(sid) or {}
        declared = shot.get("data")
        return declared if isinstance(declared, dict) and declared.get("kind") else None

    def finish_board(self):
        """数据段收尾：分镜已过审、每镜的数据声明自洽，落 board-report.json 并停。

        这一段只做"图上的数"：分镜里的 data 声明（数独/分项/表格）在渲染前就被程序算过。
        没有声明的镜头不算错——示意图本来就没有数据——但要如实列出来，别让"没查"看起来像"查过了"。
        """
        from ..checks.data import declaration_issues, declared_numbers

        review = self.state.get("storyboard_review") or {}
        if review.get("key") != self.storyboard_key() or not (
            review.get("pass")
            or review.get("budget_exhausted")
            or self.contract_blockers()
        ):
            # A current review is required even to stop. A contract blocker
            # must be saved and handed upstream before drawing, also when
            # this same review has board-owned failures and budget remains.
            raise VideoError(
                "storyboard is not reviewed yet: write_storyboard, then review_storyboard, then finish_board"
            )
        board = self.state["storyboard"]
        rows = []
        problems = []
        for shot in self.director.effective_story()["shots"]:
            sid = shot["id"]
            declared = self.declared_data(sid)
            issues = declaration_issues(declared) if declared else []
            problems += issues
            rows.append(
                {
                    "shot_id": sid,
                    "heading": self.storyboard_shot(sid).get("heading"),
                    "data_kind": (declared or {}).get("kind"),
                    "numbers": len(declared_numbers(declared)) if declared else 0,
                    "issues": [issue["evidence"] for issue in issues],
                }
            )
        if problems:
            raise VideoError(
                "数据声明不自洽，先改分镜再收尾：\n- "
                + "\n- ".join(issue["evidence"] for issue in problems)
            )
        review = self.state.get("storyboard_review") or {}
        contract = self.contract_blockers()
        blocked = not review.get("pass") or bool(contract)
        report = {
            "segment": "board",
            "topic": self.topic,
            "at": time.time(),
            "ok": not blocked,
            "theme": board.get("theme"),
            "theme_reason": board.get("theme_reason"),
            "shots": rows,
            "declared": sum(1 for row in rows if row["data_kind"]),
            "no_data": [row["shot_id"] for row in rows if not row["data_kind"]],
            "review": {
                # 过审 != 没有意见：审稿预算用尽时按流水线的既有策略放行，但悬着的阻塞项要如实记下来，
                # 否则"这一段落了"会盖住"它带着未解决的问题落的"。
                "pass": bool(review.get("pass")),
                "budget_exhausted": bool(review.get("budget_exhausted")),
                "rounds": len(self.state.get("storyboard_reviews") or []),
                "blockers": [
                    str(b.get("evidence") or "")[:240]
                    for b in review.get("blockers") or []
                ],
                "contract_blockers": contract,
            },
            "next": "先修合同/分镜并重新独立审查；不要把上游错误交给绘图反复尝试。"
            if blocked
            else "数据段到此为止。绘制段用同一个目录继续（EXPLAINER_UNTIL=canvas）。",
        }
        _save(self.folder / "board-report.json", report)
        self.state["status"] = (
            "needs_human_visual_judgement" if blocked else "board_ready"
        )
        if blocked:
            planning = {
                "scope": "storyboard",
                "at": time.time(),
                "reason": "contract_revision"
                if contract
                else "storyboard_review_exhausted",
                "blockers": list(review.get("blockers") or []) + contract,
                "next": report["next"],
            }
            self.state["planning_handoff"] = planning
            for shot in self.director.effective_story()["shots"]:
                self.state.setdefault("handoff", {})[shot["id"]] = {
                    **planning,
                    "shot_id": shot["id"],
                    "note": report["next"],
                }
        self.state["board_finished_at"] = time.time()
        self.persist()
        return {
            "stopped": True,
            "status": self.state["status"],
            "shots": len(rows),
            "declared": report["declared"],
            "no_data": report["no_data"],
            "open_blockers": len(report["review"]["blockers"]),
            "open_contract_blockers": len(contract),
            "report": str(self.folder / "board-report.json"),
            "next": report["next"],
        }

    def set_storyboard(self, shots, theme=None, theme_reason=None):
        from . import storyboard

        # 分镜审查预算用尽之后，板子就冻结：再审没有预算，改一版就会让"已审"对不上当前板子，
        # finish_board 永远过不去（11-12 soap2：预算用尽后又写了两版，两件工具互相锁死）。
        reviews = self.state.get("storyboard_reviews") or []
        failed = 0
        for row in reversed(reviews):
            if row.get("pass"):
                break
            failed += 1
        extra = int(self.state.get("storyboard_review_extensions") or 0)
        if (
            failed >= storyboard.MAX_FAILED_REVIEWS
            and not extra
            and not self.state.get("review_again_after_migration")
            and reviews
            and reviews[-1].get("budget_exhausted")
        ):
            raise VideoError(
                f"storyboard review budget is used up ({failed} rounds without a pass); the board is frozen. "
                "Do not rewrite it: call finish_board to save the failed plan and end the segment. "
                "A spent budget does not approve it for drawing."
            )
        story = self.director.effective_story()
        board = {"theme": theme, "theme_reason": theme_reason, "shots": shots}
        # Runs started with the component library choose a layout archetype and name the main subject per shot.
        storyboard.validate(
            story,
            {
                **board,
                "layout_required": bool(self.state.get("layout_required")),
                "visual_plan_required": bool(self.state.get("visual_plan_required")),
            },
        )
        card_count = len((self.course_materials or {}).get("cards") or [])
        for shot in shots:
            references = shot.get("reference_cards", [])
            if (
                not isinstance(references, list)
                or len(references) > 2
                or any(
                    type(index) is not int or not 1 <= index <= card_count
                    for index in references
                )
                or len(set(references)) != len(references)
            ):
                raise VideoError(
                    f"{shot['shot_id']}: reference_cards must contain up to two existing course card indices"
                )
        previous = self.state.get("storyboard")
        affected = self.drawing_plan_shots()
        if previous and affected:
            before = {row["shot_id"]: row for row in previous["shots"]}
            after = {row["shot_id"]: row for row in shots}
            unrelated = sorted(
                sid for sid in before.keys() - affected if before[sid] != after.get(sid)
            )
            if unrelated:
                raise VideoError(
                    "Only shots in the current planning return scope can be changed. "
                    f"Restore unrelated shots {', '.join(unrelated)} and use patch_storyboard for "
                    f"{', '.join(sorted(affected))}."
                )
            if list(before) != list(after) or any(
                board[k] != previous.get(k) for k in ("theme", "theme_reason")
            ):
                raise VideoError(
                    "Keep the current storyboard shot order, theme and theme reason during a local planning return."
                )
            self.drawing_plan_shots(remember=True)
        if self.state.get("visual_plan_required"):
            board["visual_plan_required"] = True
        self.state["storyboard"] = board
        if self.state.pop("planning_handoff", None):
            self.state["handoff"] = {
                sid: row
                for sid, row in self.state.get("handoff", {}).items()
                if row.get("scope") != "storyboard"
            }
            self.state["status"] = "selecting_style_shots"
        self.persist()
        # The film's theme is part of every shot it renders; changing it re-renders the shots.
        if self.director.state.get("theme") != theme:
            self.director.state["theme"] = theme
            self.director.persist()
        self.director.state["geometry_contracts"] = {
            row["shot_id"]: row["geometry"] for row in shots if row.get("geometry")
        }
        self.director.state["model_contracts"] = {
            row["shot_id"]: row["model_relations"]
            for row in shots
            if row.get("model_relations")
        }
        if self.director.state.get("strict_regions"):
            self._set_board_render_contracts(shots)
        self.director.persist()
        report = storyboard.timeline_report(self.director.effective_story(), board)
        out = {
            "storyboard_key": self.storyboard_key()[:16],
            "theme": theme,
            "shots": len(shots),
            "next": "review_storyboard",
        }
        notes = storyboard.planning_notes(board)
        if notes:
            out["planning_notes"] = notes
        if report:
            out["timeline_notes"] = (
                f"程序对了一遍字幕、关键帧与出场表的时间：{sum(len(r['notes']) for r in report)} 处对不上。"
                "字幕起点不代表句中所有词的口播时刻；句内按解释顺序出场是正常的。"
                "请核对本句/节拍结束前是否完成关系并留观察时间，以及关键帧是否声称出现了尚未出场的对象。"
                + json.dumps(report, ensure_ascii=False)
            )
        return out

    def log(self, kind, **payload):
        with (self.folder / "visual-events.jsonl").open("a") as stream:
            stream.write(
                json.dumps(
                    {"at": time.time(), "kind": kind, **payload}, ensure_ascii=False
                )
                + "\n"
            )

    def select(self, shots):
        if not isinstance(shots, list) or not 2 <= len(shots) <= 3:
            raise VideoError(
                f"select 2–3 representative shots (got {len(shots) if isinstance(shots, list) else 0}), including the hero shot"
            )
        selected = {}
        for row in shots:
            sid = row.get("shot_id")
            self.director.shot(sid)
            if (
                sid in selected
                or not isinstance(row.get("reason"), str)
                or not row["reason"].strip()
            ):
                raise VideoError(
                    "unique shot_id and concrete style-risk reason required"
                )
            selected[sid] = row["reason"]
        if self.director.state["story"]["hero_shot_id"] not in selected:
            raise VideoError(
                f"the selection must include the hero shot {self.director.state['story']['hero_shot_id']!r}"
            )
        if self.state["selected"] and self.state["selected"] != selected:
            raise VideoError(
                "representative selection is fixed for this trial; revise source, not the test set"
            )
        self.state.update(selected=selected, status="crafting_style_shots")
        self.persist()
        return {"selected": selected}

    def selected_shot(self, sid):
        if self.state.get("prototype_scope"):
            if not self.drawing_allowed(sid):
                raise VideoError(f"{sid} is outside the current prototype scope")
            return self.director.shot(sid)
        # In the film phase every story shot is in scope; before it, only the
        # representative shots the agent selected.
        if self.state.get("phase") == "film":
            return self.director.shot(sid)
        if sid not in self.state["selected"]:
            raise VideoError(
                f"{sid} is not a selected representative shot; in the style phase work only on {sorted(self.state['selected'])}"
            )
        return self.director.shot(sid)

    def open_feedback(self, sid=None):
        return [
            row
            for row in self.state.get("admin_feedback", [])
            if row["status"] == "open" and (sid is None or row["shot_id"] == sid)
        ]

    def begin_film(self):
        if self.state.get("prototype_scope"):
            raise VideoError("prototype evidence cannot begin full-film production")
        if self.state.get("phase") == "film":
            return
        if self.state["status"] not in (
            "style_ready_for_full_production",
            "canvas_ready",
        ):
            raise VideoError(
                "the representative shots must pass before full production"
            )
        if not self.state.get("pilot_parallel") and self.style_key() != self.state.get(
            "accepted_style_key"
        ):
            raise VideoError(
                "representative shots changed after approval; review style again"
            )
        self.state.update(phase="film", status="producing_film")
        self.persist()

    def shot_gate(self, sid):
        """Is this shot ready for the whole-film review? Returns (passed, reason).

        Soap2 11-13: the author finished a preview, skipped review_preview, and called review_film six times in a
        row; every answer was "shots not passed yet: s2", which never said that the missing step was the review
        itself. The reason here names the first unmet condition and the tool that clears it.
        """
        shot = self.director.shot(sid)
        source = self.director.state["components"].get(sid, {}).get("source", "")
        preview = self.director.state["previews"].get(sid, {})
        review = self.state["shot_reviews"].get(sid, {})
        agreed = (self.director.state.get("reviews") or {}).get(sid, {})
        if not source:
            return False, f'no source yet — write_canvas(shot_id="{sid}", source=...)'
        if preview.get("identity") != identity(shot, source):
            return (
                False,
                f'the current source has not been previewed — render_preview(shot_id="{sid}")',
            )
        if self.state.get("combined_film_review"):
            if not preview.get("technical_pass"):
                return (
                    False,
                    "current preview has programmatic findings; fix them and render again",
                )
            if any(
                note["reported_identity"] == preview["identity"]
                for note in self.open_feedback(sid)
            ):
                return False, "render a revised version for the open admin note"
            return True, ""
        if review.get("identity") != preview.get("identity"):
            return (
                False,
                f'this preview has no review yet — review_preview(shot_id="{sid}")',
            )
        # 11-14 (T7): a requirement that was fixed and broken again is not a new finding — say so, and do not
        # let the shot count as passed on the strength of the older verdict (pnp2 s5 came back twice).
        from .tools.common import regression_of

        holds = (self.state.get("shot_holds") or {}).get(sid) or []
        regressed = next(
            (
                b
                for b in (review.get("blockers") or [])
                if regression_of(b.get("evidence"), holds)
            ),
            None,
        )
        if regressed:
            return False, (
                "「回归」这一条以前修好过，这一版又坏了（按新问题重算会让片子反复回到同一处）："
                + str(regressed.get("evidence"))[:140]
            )
        from ..reviews.policy import review_passed

        if not review_passed(review, allow_admin=True):
            first = (review.get("blockers") or [{}])[0].get("evidence") or ""
            return (
                False,
                f"the review on this preview failed ({first[:140]}) — fix the picture and review again",
            )
        notes = self.open_feedback(sid)
        if notes:
            return False, f"an admin note is still open ({notes[0]['note'][:140]})"
        if agreed.get("identity") != preview.get("identity") or not review_passed(
            agreed, allow_admin=True
        ):
            return (
                False,
                "the director's own review record does not match this preview — review again",
            )
        if not preview.get("technical_pass"):
            kinds = sorted(
                {
                    i.get("kind")
                    for i in (preview.get("layout_issues") or [])
                    if i.get("kind")
                }
            )
            return False, "the technical check failed" + (
                f" ({', '.join(kinds)})" if kinds else ""
            )
        return True, ""

    def film_status(self):
        rows = []
        for shot in self.director.effective_story()["shots"]:
            sid = shot["id"]
            source = self.director.state["components"].get(sid, {}).get("source", "")
            preview = self.director.state["previews"].get(sid, {})
            review = self.state["shot_reviews"].get(sid, {})
            current = bool(source) and preview.get("identity") == identity(shot, source)
            passed, reason = self.shot_gate(sid)
            rows.append(
                {
                    "shot_id": sid,
                    "duration": shot["duration"],
                    "source": bool(source),
                    "previewed": current,
                    "passed": passed,
                    "reason": reason,
                    "open_admin_feedback": [
                        {"id": f["id"], "seconds": f["seconds"], "note": f["note"]}
                        for f in self.open_feedback(sid)
                    ],
                    "blockers": [
                        b["evidence"][:160] for b in review.get("blockers", [])
                    ]
                    if current and review.get("identity") == preview.get("identity")
                    else [],
                }
            )
        return {
            "shots": rows,
            "remaining": [row["shot_id"] for row in rows if not row["passed"]],
        }

    def film_key(self, allow_open=False):
        if self.state.get("prototype_scope"):
            raise VideoError("prototype evidence cannot approve or export a film")
        # allow_open: the early whole-film review (stages/parallel.py) runs while one shot is still being drawn.
        status = self.film_status()
        if status["remaining"] and not allow_open:
            reasons = {
                row["shot_id"]: row.get("reason") or ""
                for row in status["shots"]
                if not row["passed"]
            }
            detail = "; ".join(
                f"{sid}: {reasons[sid]}"
                for sid in status["remaining"]
                if reasons.get(sid)
            )
            raise VideoError(
                "shots not passed yet: "
                + ", ".join(status["remaining"])
                + (f". What is missing — {detail}" if detail else "")
                + ". review_film needs every shot passed; work on the shot first, then review the whole film."
            )
        return digest(
            {
                "binding": self.state["binding"],
                "shots": {
                    sid: self.current_preview(sid)["identity"]
                    for sid in (r["shot_id"] for r in status["shots"])
                },
            }
        )

    def extend_review_budget(self, sid, *, extra=1, reviewer, reason):
        """A human grants more fresh reviews for one shot (recorded); it allows a review, it never passes one."""
        self.director.shot(sid)
        if not reviewer or not reason:
            raise VideoError("a budget extension needs the reviewer and a reason")
        row = self.state.setdefault("review_budget_extensions", {}).setdefault(
            sid, {"extra": 0, "grants": []}
        )
        row["extra"] += int(extra)
        row["grants"].append(
            {
                "extra": int(extra),
                "reviewer": reviewer,
                "reason": reason,
                "at": time.time(),
            }
        )
        if self.state.get("status") == "needs_human_visual_judgement":
            self.state["status"] = "producing_film"
        self.persist()
        return row

    def waive(self, items, *, reviewer="admin", reason=""):
        """管理员逐条显式接受一条阻塞项（看过、知道是什么、决定就这样发）。

        `publishability` 只认"改掉"或"人被明确接受"；此前只有前者，note 里写着 "waive them explicitly"
        却没有入口。豁免绑定当次版本（identity）：镜头一改，旧豁免自动失效，不能拿它盖住新错误。
        """
        from .review_package import content_blocker

        if not isinstance(items, list) or not items:
            raise VideoError("waive needs at least one item {shot_id, rule, reason}")
        stored = self.state.setdefault("admin_waivers", [])
        added = []
        for item in items:
            rule = str(item.get("rule") or "")
            sid = item.get("shot_id")
            if not rule:
                raise VideoError(
                    "each waiver needs the rule it accepts (e.g. 'must_see:1')"
                )
            if not content_blocker({"rule": rule}) and rule != "aesthetic":
                raise VideoError(
                    f"{rule!r} is not a content rule; layout nits are handled by the ladder, not here"
                )
            why = str(item.get("reason") or reason or "").strip()
            if not why:
                raise VideoError(
                    "a waiver needs a reason: say what you saw and why it can ship"
                )
            identity = None
            if sid:
                identity = (self.director.state["previews"].get(sid) or {}).get(
                    "identity"
                )
            row = {
                "id": f"waive-{len(stored) + 1}",
                "shot_id": sid,
                "rule": rule,
                "reason": why,
                "reviewer": reviewer,
                "identity": identity,
                "at": time.time(),
            }
            stored.append(row)
            added.append(row)
        self.persist()
        return added

    def add_feedback(self, items, *, reviewer="admin", video_version=None):
        """Reviewer notes tied to a shot and time reopen only those shots."""
        if not isinstance(items, list) or not items:
            raise VideoError("feedback needs at least one item")
        stored = self.state.setdefault("admin_feedback", [])
        added = []
        for item in items:
            sid = item.get("shot_id")
            note = (item.get("note") or "").strip()
            seconds = item.get("seconds")
            shot = self.director.shot(sid)
            if not note:
                raise VideoError("each feedback item needs a note")
            if (
                not isinstance(seconds, (int, float))
                or not 0 <= seconds <= shot["duration"]
            ):
                raise VideoError(
                    f"feedback time must be within {sid} (0–{shot['duration']}s)"
                )
            row = {
                "id": f"fb-{len(stored) + 1}",
                "shot_id": sid,
                "seconds": round(float(seconds), 2),
                "note": note,
                "status": "open",
                "reported_identity": self.director.state["previews"]
                .get(sid, {})
                .get("identity"),
                "reviewer": reviewer,
                "video_version": video_version,
                "created_at": time.time(),
            }
            stored.append(row)
            added.append(row)
            # A human note is a fresh direction: the shot gets a new render budget and one more subtitle correction.
            from .tools.convergence import begin_repair_cycle

            begin_repair_cycle(self.state, sid, f"{reviewer} feedback {row['id']}")
            self.state.get("technical_failures", {}).pop(sid, None)
            self.state.get("stuck_shots", {}).pop(sid, None)
            extra = self.state.setdefault("caption_budget_extensions", {})
            extra[sid] = extra.get(sid, 0) + 1
            # 11-14: with the image-review budget spent, a human note could never be confirmed fixed —
            # review_preview only answered "budget used up, keeping version N", so the note stayed open, the shot
            # stayed unpassed and the author rewrote it 149 times (pnp2 s5).
            # The budget is counted against reviews already done, so "+1" is nothing on a shot that is already
            # over its cap (s5: done 8, MAX 5). A note buys at least two fresh reviews: one for the fix, one to
            # confirm it — and never less than the shot still needs to get back under its own cap.
            from ..reviews import shot_review as _shot_review

            done = (self.state.get("review_ledger", {}).get(sid) or [{"version": 0}])[
                -1
            ]["version"]
            # 从"这一版"起还要能做两次全新审片：改一次、复核一次。预算充足的镜头不加（done 小的时候 want<=0）。
            want = done + 2 - _shot_review.MAX_FRESH_REVIEWS
            current = (
                self.state.get("review_budget_extensions", {}).get(sid) or {}
            ).get("extra", 0)
            if want > current:
                self.extend_review_budget(
                    sid,
                    extra=want - current,
                    reviewer=reviewer,
                    reason=f"human note on {sid} ({row['id']}): the fix must be reviewable",
                )
        if self.state.get("combined_film_review") and self.state.get(
            "film_review_ledger"
        ):
            from .combined_review import reset_for_feedback

            reset_for_feedback(self)
        self.state.update(phase="film", status="revising_from_feedback")
        self.persist()
        return added

    def note_version_verdict(self, shot_id, layer, identity, passed, rules=()):
        """版本账本：哪一层（shot/style/film）、在哪个版本上、过了没有。

        回退的目标函数必须看全部三层——单镜过了不代表整片过。11-13 soap2 的闭环就是
        `restore_passed` 只看单镜，把镜头退回到"跨镜审美点名要改"的那一版，于是改→退→改。
        """
        if not identity:
            return
        book = self.state.setdefault("version_verdicts", {})
        row = book.setdefault(str(identity), {})
        row[layer] = {
            "pass": bool(passed),
            "rules": sorted({str(r).split(":")[0] for r in rules if r}),
            "at": time.time(),
        }
        self.persist()

    def version_rejected_by_higher_layer(self, identity):
        """这个版本有没有被更高层（跨镜审美 / 整片审查）否过——回退时不能选它。"""
        row = (self.state.get("version_verdicts") or {}).get(str(identity)) or {}
        return any(
            (row.get(layer) or {}).get("pass") is False for layer in ("style", "film")
        )

    def current_preview(self, sid):
        shot = self.selected_shot(sid)
        source = self.director.state["components"].get(sid, {}).get("source", "")
        preview = self.director.state["previews"].get(sid, {})
        if not source or preview.get("identity") != identity(shot, source):
            raise VideoError(
                f'render the current source of {sid} before review (render_preview("{sid}"))'
            )
        return preview

    def style_key(self):
        if not self.state["selected"]:
            raise VideoError("select representative shots first")
        keys = {}
        for sid in self.state["selected"]:
            p = self.current_preview(sid)
            r = self.state["shot_reviews"].get(sid, {})
            if (
                sid in self.director.missing()
                or r.get("identity") != p["identity"]
                or not r.get("pass")
            ):
                raise VideoError("representative shot not reviewed: " + sid)
            keys[sid] = p["identity"]
        return digest({"binding": self.state["binding"], "shots": keys})

    def accept_style(self, reason):
        """管理员接受当前跨镜审美的剩余意见（绑定当次的 style_key）。

        跨镜审美是模型看着缩略图比对配色，会把调色板里的暗金（sun #9A7216）读成"黑色"，
        而画面其实与其它镜同色（11-13 soap2 的 s2，三次审片、两次加粗都仍判黑）。
        这种情况不该让整段无限重画：记录下来、写明理由、绑定这一版的 style_key；
        镜头一改，key 就变，接受自动失效。
        """
        key = self.style_key()
        review = self.state["style_reviews"].get(key) or {}
        blockers = review.get("blockers") or []
        if not blockers:
            raise VideoError("current cross-shot review has no open findings to accept")
        if not str(reason or "").strip():
            raise VideoError("say why these cross-shot findings are acceptable")
        self.state.setdefault("style_waivers", {})[key] = {
            "reason": str(reason).strip()[:500],
            "blockers": blockers,
            "at": time.time(),
            "by": "admin",
        }
        self.persist()
        record_decision(
            self.folder,
            "stages.visual",
            decision="style_waived",
            style_key=key[:16],
            rules=sorted({str(b.get("rule")) for b in blockers}),
        )
        return {"style_key": key, "accepted": len(blockers)}

    def submit(self):
        if self.state.get("prototype_scope"):
            raise VideoError("prototype evidence cannot submit visual approval")
        self.director.assert_story_reviewed()
        if self.state["interventions"] or list(self.folder.glob("director-note-*.md")):
            raise VideoError(
                "external shot interventions prevent autonomous acceptance"
            )
        if self.state.get("pilot_parallel"):
            if not self.storyboard_ready():
                raise VideoError("the storyboard must pass review_storyboard first")
            if not self.state["selected"]:
                raise VideoError(
                    "select_style_shots first: 2–3 pilot shots including the hero shot"
                )
            self.state.update(
                status="style_ready_for_full_production",
                accepted_style_key=None,
                style_gate="skipped"
                if self.state.get("combined_film_review")
                else "pending",
            )
            self.persist()
            result = {
                "status": self.state["status"],
                "pilots": self.state["selected"],
                "next": (
                    "Stop here. The shot workers will render all scenes for one combined film review."
                    if self.state.get("combined_film_review")
                    else "Stop here. All shots are now drawn in parallel (pilots first); the style gate reviews the pilots as soon as they pass."
                ),
            }
            _save(self.folder / "visual-result.json", result)
            return result
        key = self.style_key()
        review = self.state["style_reviews"].get(key, {})
        waived = (self.state.get("style_waivers") or {}).get(key)
        if not waived:
            shot_review.check_style(review)
        if review.get("pass") is not True and not waived:
            raise VideoError(
                "current representative shots need passing cross-shot art review"
            )
        self.state.update(
            status="style_ready_for_full_production",
            accepted_style_key=key,
            style_gate="waived"
            if waived and review.get("pass") is not True
            else "passed",
        )
        self.persist()
        result = {
            "status": self.state["status"],
            "style_key": key,
            "selected": self.state["selected"],
            "external_content_interventions": 0,
            "contacts": {
                sid: self.current_preview(sid)["contact"]
                for sid in self.state["selected"]
            },
            "scope": "Agent-authored representative shots only; no complete film or human aesthetic approval.",
        }
        _save(self.folder / "visual-result.json", result)
        return result


# 放在文件末尾：导入 tools 包会先执行 tools/__init__.py，其中的工具模块会引用本模块，提前导入会循环
# 以下名称由 stages.parallel 与测试从本模块转引，标 noqa 防止 ruff 当作未使用导入删除
from .tools.common import (  # noqa: E402, F401
    MAX_FILM_REVIEWS,
    MAX_TECHNICAL_FAILURES,
    compact_issues,
    record_review,
    review_summary,
)


def collapse_repeats(messages):
    """Send one copy of consecutive identical tool-call turns.

    A model can lock into resending the same call when its short window holds
    nothing but earlier copies of it. Only the request view is collapsed: the
    latest copy and its tool result (which carries the repeat count) are kept,
    and the saved history stays complete.
    """

    def signature(message):
        calls = message.get("tool_calls") or []
        return tuple(
            (
                call.get("function", {}).get("name"),
                call.get("function", {}).get("arguments"),
            )
            for call in calls
        )

    turns, index = [], 0
    while index < len(messages):
        message = messages[index]
        if message.get("role") == "assistant" and message.get("tool_calls"):
            end = index + 1
            while end < len(messages) and messages[end].get("role") == "tool":
                end += 1
            turns.append((signature(message), messages[index:end]))
            index = end
        else:
            turns.append((None, [message]))
            index += 1
    result = []
    for position, (key, block) in enumerate(turns):
        following = turns[position + 1][0] if position + 1 < len(turns) else None
        if key is not None and key == following:
            continue
        result.extend(block)
    return result


class VisualLLM:
    def __init__(self, raw, session, ctx, *, stage="visual_review", shot_id=None):
        self.raw, self.session, self.ctx = raw, session, ctx
        self.stage, self.shot_id = stage, shot_id
        self.model_name = raw.model_name
        self.base_url = getattr(raw, "base_url", "")
        self.history = (
            None  # the conversation file this model call belongs to (for WAF recovery)
        )
        # Request-view trimming (robust.waf.sanitize). Conversations kept by core.memory pass
        # keep_prose=0, keep_results=0 so earlier messages never change between turns (prefix cache).
        self.sanitize_options = {}
        # A function returning a tool_choice for the next call (None: the model decides). Shot workers force a tool call
        # until their shot passes (stages/parallel.py).
        self.tool_choice = None
        self.before_stream = None

    def record(self, response):
        self.session.state["model_calls"] += 1
        self.session.state["usage"].append(
            {"usage": response.usage, "finish_reason": response.finish_reason}
        )
        failure = provider_failure(response)
        if failure:
            if self.history:
                failure = {**failure, "history": str(self.history)}
            self.session.failed_response = response
            self.session.state["provider_failure"] = failure
            _save(self.session.folder / "provider-failure.json", failure)
        self.session.persist()

    async def stream_think(self, messages, **kwargs):
        from .tools.convergence import checkpoint_environment

        checkpoint_environment(self.session)
        if self.before_stream is not None:
            self.before_stream()
        if self.session.failed_response is not None:
            yield StreamFinishEvent(self.session.failed_response)
            return
        stamp = time.time_ns()
        choice = self.tool_choice() if self.tool_choice else None
        if choice and kwargs.get("tools"):
            from ..robust.models import compatible_tool_choice

            choice = compatible_tool_choice(self.model_name, choice)
            kwargs = {**kwargs, "tool_choice": choice}
        from ..robust.waf import sanitize

        messages = sanitize(collapse_repeats(messages), **self.sanitize_options)
        if self.shot_id is not None:
            card_indices = (self.session.storyboard_entry(self.shot_id) or {}).get(
                "reference_cards"
            )
            if card_indices is not None:
                messages = [m for m in messages if m.get("reference_kind") != "course"]
                if self.session.state.get("shot_sees_frames", True):
                    reference = course_reference_message(
                        Path(self.session.state["editorial_folder"]).parent,
                        self.session.course_materials,
                        drawing=True,
                        indices=card_indices,
                    )
                    if reference:
                        reference["keep_with_preview"] = True
                        after_system = int(
                            bool(messages and messages[0].get("role") == "system")
                        )
                        messages.insert(after_system, reference)
        saved_messages = messages
        messages = attach_frames(messages)
        context, config = prepare_request(
            self.session.folder,
            "visual",
            stamp,
            self.stage,
            messages,
            kwargs.get("config"),
            tools=kwargs.get("tools"),
            shot_id=self.shot_id,
            saved_messages=saved_messages,
            tool_choice=kwargs.get("tool_choice"),
            dependencies=stage_dependencies(
                {},
                self.session.state,
                self.session.director.state,
                shot_id=self.shot_id,
            ),
        )
        kwargs = {**kwargs, "config": config}
        from ..robust.transient import is_transient, wait

        attempt = 0
        while True:
            finish = None
            async for event in self.raw.stream_think(messages, **kwargs):
                if isinstance(event, StreamFinishEvent):
                    finish = event
                    break
                yield event
            failure = provider_failure(finish.response) if finish else None
            if failure and is_transient(failure) and await wait(attempt, failure):
                attempt += 1
                continue
            break
        if finish is not None:
            self.record(finish.response)
            _save(
                self.session.folder / f"visual-response-{stamp}.json",
                {
                    "content": finish.response.content,
                    "tool_calls": [
                        x.to_openai_tool_call() for x in finish.response.tool_calls
                    ],
                    "usage": finish.response.usage,
                    "finish_reason": finish.response.finish_reason,
                    "metadata": finish.response.metadata,
                    "context": response_metrics(context, finish.response),
                },
            )
            yield finish

    async def async_think(self, messages, config=None, **kwargs):
        from .tools.convergence import checkpoint_environment

        checkpoint_environment(self.session)
        if self.session.failed_response is not None:
            return self.session.failed_response
        self.ctx.checkpoint()
        stamp = time.time_ns()
        context, config = prepare_request(
            self.session.folder,
            "visual-review",
            stamp,
            self.stage,
            messages,
            config,
            shot_id=self.shot_id,
            dependencies=stage_dependencies(
                {},
                self.session.state,
                self.session.director.state,
                shot_id=self.shot_id,
            ),
        )
        from ..robust.transient import is_transient, wait

        attempt = 0
        while True:
            if isinstance(self.raw, VisionWithFallback):
                # Enter the fallback wrapper before selecting a client's transport.
                request = self.raw.async_think(messages, config=config)
            else:
                request = _complete(self.raw, messages, config or {})
            response = await self.ctx.wait(request)
            failure = provider_failure(response)
            if (
                failure
                and is_transient(failure)
                and await self.ctx.wait(wait(attempt, failure))
            ):
                attempt += 1
                continue
            break
        self.record(response)
        self.ctx.budget.add_tokens((response.usage or {}).get("total_tokens", 0))
        if self.ctx.budget.credits_fn:
            self.ctx.budget.add_credits(
                self.ctx.budget.credits_fn(self.model_name, response.usage)
            )
        _save(
            self.session.folder / f"visual-review-response-{stamp}.json",
            {
                "content": response.content,
                "usage": response.usage,
                "finish_reason": response.finish_reason,
                "metadata": response.metadata,
                "context": response_metrics(context, response),
            },
        )
        return response


class SideLLM(VisualLLM):
    """A helper judge (the second model at key gates): saved and costed like any review call, but its failure
    never marks the run as failed — the primary reviewer decides alone when the helper is unavailable."""

    def record(self, response):
        self.session.state["model_calls"] += 1
        self.session.state["usage"].append(
            {
                "usage": response.usage,
                "finish_reason": response.finish_reason,
                "helper": True,
            }
        )
        if provider_failure(response):
            self.session.log("second_judge_failure", failure=provider_failure(response))
        self.session.persist()


def registry(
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
    """The drawing-stage tools for this session (stages/tools). second_llm: the second judge at key gates (reviews/gate.py)."""
    from .tools import build_registry

    return build_registry(
        session,
        llm,
        capture_fn=capture_fn,
        calibrate_fn=calibrate_fn,
        export_fn=export_fn,
        second_llm=second_llm,
        sound_llm=sound_llm,
        board_only=board_only,
    )


def composer_llm():
    """The model that writes the score after the pictures are final (EXPLAINER_SOUND_COMPOSER=0: fallback score only)."""
    if os.getenv("EXPLAINER_SOUND_COMPOSER", "1") == "0":
        return None
    from ..robust.models import agent_llm

    return agent_llm()


def next_action_hint(session):
    """The one concrete action left, for whoever reads the run's result next.

    11-13: the old text pointed at state.segment_note / state.next_step.pending, which are null for most film
    runs, so the next agent read two empty fields and went back to calling inspect_visual. 11-14 pnp2 then
    spent five hours and 60M tokens and stopped on "film_status was called 10 times with the same arguments".
    Say which shot is open, quote its first finding, name the tool calls.
    """
    try:
        status = session.film_status()
    except Exception:
        return "上一轮停住了。先 film_status 看还剩哪几镜没过审，再从第一镜开始改。"
    rows = status.get("shots") or []
    remaining = status.get("remaining") or []
    if not remaining:
        return "上一轮停住了，但每一镜都已过审：直接 review_film，通过后 submit_film 收尾。"
    first = next((r for r in rows if r.get("shot_id") == remaining[0]), {})
    notes = first.get("open_admin_feedback") or []
    detail = (first.get("blockers") or [None])[0] or (
        f"管理员意见：{notes[0]['note']}" if notes else ""
    )
    return (
        f"上一轮停住了。还没过审的镜头：{', '.join(remaining)}。"
        + (f"先从 {remaining[0]} 这条开始：{detail} " if detail else "")
        + f'用 inspect_visual(shots=["{remaining[0]}"]) 读这一镜的源码和最近审查，'
        "改完 render_preview → review_preview。读了就不要重复读同一份结果。"
    )


def rotate_history(path, session=None, limit_bytes=150_000):
    """Archive a conversation that has outgrown the context window, then start a new one.

    11-14 pnp2: six film runs left a 27MB film-history.json, and the next run stopped before its first model
    call — "上下文估算 97575 tokens + 输出预留 4096，超过窗口 96000". The session state is the durable record
    (shots, reviews, feedback); the chat log is not, so keep the file but start from the state summary.
    The limit is bytes, not megabytes: one rotate put a 375KB file back (≈100k tokens of Chinese JSON), and the
    next run died at its first call with nothing done.
    """
    from pathlib import Path as _Path

    path = _Path(path)
    try:
        size = path.stat().st_size
    except OSError:
        return None
    if size < limit_bytes:
        return None
    rotated = path.with_name(
        f"{path.stem}-{time.strftime('%Y%m%d-%H%M%S')}{path.suffix}"
    )
    try:
        path.rename(rotated)
        side = path.with_name(path.stem + "-memory.json")
        if side.exists():
            side.rename(rotated.with_name(rotated.stem + "-memory.json"))
    except OSError:
        return None
    if session is not None:
        session.state.setdefault("history_rotations", []).append(
            {
                "at": time.time(),
                "bytes": size,
                "to": rotated.name,
                "reason": "conversation no longer fits the context window",
            }
        )
        session.persist()
    return rotated


async def run(
    folder,
    editorial_folder,
    *,
    phase="style",
    raw=None,
    review_raw=None,
    capture_fn=None,
    calibrate_fn=None,
    export_fn=None,
    until=None,
    review_attached_evidence=False,
    _lock_held=False,
    **limits,
):
    if not _lock_held:
        from .parallel import RunLock

        Path(folder).mkdir(parents=True, exist_ok=True)
        with RunLock(folder):
            return await run(
                folder,
                editorial_folder,
                phase=phase,
                raw=raw,
                review_raw=review_raw,
                capture_fn=capture_fn,
                calibrate_fn=calibrate_fn,
                export_fn=export_fn,
                until=until,
                review_attached_evidence=review_attached_evidence,
                _lock_held=True,
                **limits,
            )
    from services.pricing import calc_llm_credits

    board_only = phase != "film" and segments.ends_here("board", until)

    # Fixtures may pass one raw client for both roles; production builds two.
    review_raw = review_raw or raw or get_vision_llm()
    session = VisualSession(
        folder, editorial_folder, reviewer_model=review_raw.model_name
    )
    if review_attached_evidence:
        from .prototype import prototype_review_evidence
        from .tools.convergence import production_limits

        pending_review = session.state.get("prototype_review_requested")
        if not pending_review or not any(
            row.get("matches_current_shot_plan")
            for row in prototype_review_evidence(session)
        ):
            return {
                "status": "needs_agent_work",
                "reason": "No current reviewed prototype evidence",
            }
        session.state.pop("provider_failure", None)
        budget = experiment_budget(
            credits_fn=calc_llm_credits, **production_limits(session.state, limits)
        )
        for key in ("steps", "tool_calls", "tokens", "credits"):
            setattr(budget, key, session.state["budget"].get(key, 0))
        judge = VisualLLM(
            review_raw, session, new_context(scope="explainer_visual", budget=budget)
        )
        review_count = len(session.state.get("storyboard_reviews") or [])
        try:
            await (
                registry(session, judge, board_only=True).get("review_storyboard").fn()
            )
            if session.storyboard_ready():
                return session.finish_board()
            return {"status": "needs_human_visual_judgement"}
        except VideoError:
            if session.failed_response is None:
                raise
            return {"status": "provider_unavailable"}
        finally:
            if len(session.state.get("storyboard_reviews") or []) == review_count:
                session.state.setdefault("prototype_review_requested", pending_review)
            session.state["budget"] = budget.snapshot()
            session.persist()
    if phase == "film":
        session.begin_film()
        if (
            session.state["status"] == "film_ready_for_human_review"
            and not session.open_feedback()
        ):
            return {
                "status": session.state["status"],
                "review_package": str(
                    session.folder / "candidate" / "review-package.json"
                ),
            }
    if (
        phase != "film"
        and not board_only
        and segments.ends_here("canvas", until)
        and session.state.get("pilot_parallel")
        and raw is None
    ):
        # Production factories keep planning and drawing roles distinct. Plan
        # first, then reuse the native scoped worker pool for all pilots.
        previous_scope = (session.state.get("parallel") or {}).get("scope")
        if not (
            session.storyboard_ready()
            and session.state.get("selected")
            and (
                session.state.get("status") == "style_ready_for_full_production"
                or session.state.get("phase") == "canvas"
                or previous_scope == "representative_canvas"
            )
        ):
            plan = await run(
                folder,
                editorial_folder,
                review_raw=review_raw,
                until="cut",
                _lock_held=True,
                **limits,
            )
            if plan["status"] != "style_ready_for_full_production":
                from .prototype import run as trial

                return await trial(
                    folder,
                    editorial_folder,
                    review_raw=review_raw,
                    focus_open_findings=True,
                    capture_fn=capture_fn,
                    calibrate_fn=calibrate_fn,
                    **limits,
                )
        from .parallel import run_film

        return await run_film(
            folder,
            editorial_folder,
            review_raw=review_raw,
            capture_fn=capture_fn,
            calibrate_fn=calibrate_fn,
            export_fn=export_fn,
            representatives_only=True,
            **limits,
        )
    if (
        phase != "film"
        and not board_only
        and segments.ends_here("canvas", until)
        and session.state.get("pilot_parallel")
    ):
        # Explicit raw-client fixtures retain the serial entry; production
        # factories use the scoped worker pool above.
        session.state["pilot_parallel"] = False
        if session.state["status"] == "style_ready_for_full_production":
            session.state["status"] = "selecting_style_shots"
        session.persist()
    if board_only and session.state["status"] == "board_ready":
        return {
            "status": "board_ready",
            "report": str(session.folder / "board-report.json"),
        }
    elif session.state["status"] in ("style_ready_for_full_production", "canvas_ready"):
        if segments.ends_here("canvas", until):
            # 绘制段的报告要落盘：report.canvas_report 只返回 dict，之前没有任何地方写它，
            # 于是 pnp2 到了 style_ready 却没有 canvas-report.json（recall 那份是更早的代码写的）。
            from . import report as segment_report

            _save(
                session.folder / "canvas-report.json",
                segment_report.canvas_report(session),
            )
            if session.state["status"] == "canvas_ready":
                return {
                    "status": "canvas_ready",
                    "report": str(session.folder / "canvas-report.json"),
                }
        return session.submit()
    done = (
        "film_ready_for_human_review"
        if phase == "film"
        else "board_ready"
        if board_only
        else "style_ready_for_full_production"
    )
    from .tools.convergence import production_limits

    # 11-18：budget 一直在计量，但默认上限全是 null，等于没有累计预算。
    # 显式传入的值优先；续跑时上限会自动抬到已消耗之上。
    budget = experiment_budget(
        credits_fn=calc_llm_credits, **production_limits(session.state, limits)
    )
    for key, value in session.state["budget"].items():
        if key in ("steps", "tool_calls", "tokens", "credits"):
            setattr(budget, key, value)
    ctx = new_context(scope="explainer_visual", budget=budget)
    from ..robust.models import agent_llm, shot_llm, shot_sees_frames

    drawing = phase == "film" or (
        not board_only
        and (
            segments.ends_here("canvas", until)
            or not session.state.get("pilot_parallel")
        )
    )
    author = raw or (shot_llm() if drawing else agent_llm())
    if (
        raw is None
        and not drawing
        and session.course_reference
        and not shot_sees_frames(author.model_name)
    ):
        image_author = shot_llm()
        author = (
            image_author if shot_sees_frames(image_author.model_name) else review_raw
        )
    llm = VisualLLM(
        author, session, ctx, stage="visual_author" if drawing else "storyboard"
    )
    sees = drawing and shot_sees_frames(author.model_name)
    auto_submit_board = bool(
        session.state.get("combined_film_review")
        and session.state.get("pilot_parallel")
        and not drawing
        and not board_only
    )
    session.state["shot_sees_frames"] = sees
    session.state["agent_model"] = llm.model_name
    reviewer = VisualLLM(review_raw, session, ctx)
    session.state.pop("provider_failure", None)
    session.state.pop("environment_failure", None)
    session.state["budget_limits"] = {
        key: getattr(budget, key)
        for key in (
            "max_steps",
            "max_tool_calls",
            "max_tokens",
            "max_credits",
            "deadline",
        )
    }
    path = session.folder / (
        "film-history.json" if phase == "film" else "visual-history.json"
    )
    opening = (
        "先film_status，逐个完成全部镜头：写源码、预演、审片、修订；全部通过后review_film，再submit_film。"
        "已通过的镜头不要改动；有审核员意见的镜头必须按意见修改。外层不给具体镜头答案。"
        if phase == "film"
        else "先inspect_visual，写整片分镜 write_storyboard 并通过 review_storyboard；"
        "画数据图形（柱、饼、表、矩阵、数独）的镜头，在分镜里写 data 声明（kind + 数），"
        "然后调用 finish_board 结束这一段。本轮不画镜头：画布工具不存在，绘制是下一段。"
        if board_only
        else "分镜已过审。先inspect_visual 确认现状，然后 select_style_shots 选 2–3 个代表镜头"
        "（含 hero，说明各自的视觉难点），按分镜写源码/预演/审片/修订，跨镜审美通过后 submit_visual。"
        "分镜里的开放发现要在画的时候尽量处理掉；不要改已审剧本与分镜。"
        if session.storyboard_ready()
        else "先inspect_visual，写整片分镜 write_storyboard 并通过 review_storyboard；"
        "再用 select_style_shots 选 2–3 个先行镜头（含 hero，说明各自的视觉难点），然后 submit_visual。"
        "本阶段不画镜头：全部镜头随后由并行的镜头 agent 按分镜绘制。"
        if session.state.get("pilot_parallel")
        else "先inspect_visual，写整片分镜 write_storyboard 并通过 review_storyboard；"
        "再选择代表镜头，按分镜写源码/预演/审片/修订，跨镜审美通过后submit_visual。"
        "不要改已审剧本；外层不给具体镜头答案。"
    )
    if session.state.get("combined_film_review") and phase != "film":
        opening = (
            "先 inspect_visual，按已定剧本写全片分镜。按拍给说明文字、公式和字幕预留清楚的阅读空间，"
            "逐镜按主图形状和图注长度选择上下或左右布局。横向图配短图注时可选 hero-wide，给主图整幅宽度，短注放下方。需要多行并排比较时可选 hero。"
            "上下布局在 regions.full 写明主图与图注的上下位置。需要相接的图形归入同一组。调用 review_storyboard 完成程序预检。"
            + (
                "然后调用 finish_board。"
                if board_only
                else "然后用 select_style_shots 选出含核心机制的先行镜头。"
            )
            + (
                "程序核对后直接开始绘制。"
                if auto_submit_board
                else ""
                if board_only
                else "最后调用 submit_visual。"
            )
        )
    if session.state.get("planning_review_requested"):
        opening = (
            "本轮从实际绘图的类型/选择器冲突回到规划。先inspect_visual读取drawing_plan_evidence："
            "其中有原失败身份、真实帧、要求、available_nodes与原作者calculation。"
            "以当前storyboard为提案，在原研究/教学合同内修改受影响的选择器、节点依赖和时段，保留仍正确的要求。"
            "不要只改无关镜头，也不要用重复读数或弱化数值关系来凑通过。"
            "规划不能宣称修后画面已成立；改完独立review_storyboard，按本轮分段结束。"
        )
    elif (
        phase != "film"
        and session.state.get("storyboard")
        and not session.storyboard_ready()
    ):
        opening = (
            "先 inspect_visual 读取当前分镜和独立审查意见。用 patch_storyboard 修订受影响的镜头，"
            "保留同一镜已通过的条件、数据来源和时段，并检查局部修改是否改变其他关系。"
            "两点在同一坐标轴上对齐时，比较实际点对应的坐标分量；测试点在曲线上用 point_on_curve。"
            "长度比例用来比较两条现有线段，正差或零差用共同模型比较。"
            "用 review_storyboard 复审，然后按本轮分段结束。"
        )
    rotate_history(path, session)
    # 防跑飞按"这次运行写了多少版"算，见 tools/source.py::_write。
    # 上一次运行把 provider 挂掉的记录留在了状态里；这一轮重新开始，先按"可用"起步，真挂了再记。
    session.state.pop("provider_failure", None)
    session.state["run_version_base"] = {
        sid: len(rows) for sid, rows in (session.state.get("versions") or {}).items()
    }
    # The public entry and parallel.film own RunLock. Never overwrite its token.
    llm.history = path
    llm.sanitize_options = {"keep_prose": 0, "keep_results": 0}
    from .editorial import complete_turns
    from ..core import memory as conversation

    def state_text():
        # 跨镜审美点名之后补一次重审额度（幂等）：放在这里是因为它每轮都会跑，
        # 而重新授额度只依赖"最新一次跨镜结论"，早一轮晚一轮都不影响判断。
        style_grants = grant_style_review_budget(session) if phase != "film" else []
        in_draw = bool(session.storyboard_ready()) and phase != "film"
        state = {
            "phase": session.state.get("phase", "style"),
            # 本段是哪一段，写死在这里：会话记忆里可能还留着上一段的话（"调 finish_board"），
            # 那些工具在这一段并不存在，模型会照着旧记忆找不存在的工具（11-13 pnp2 两次这样停住）。
            "segment": "draw"
            if in_draw
            else ("film" if phase == "film" else "storyboard"),
            "segment_note": (
                "本段是绘制段：分镜已定，write_storyboard / review_storyboard / finish_board 都不存在也不需要。"
                "按已审分镜用 write_canvas / patch_canvas 写镜头→ render_preview → review_preview；"
                "代表镜头全过审后 review_style，通过后 submit_visual 结束这一段。"
                if in_draw
                else None
            ),
            "selected": session.state["selected"],
            "status": session.state["status"],
            "open_admin_feedback": [
                {k: f[k] for k in ("id", "shot_id", "seconds", "note")}
                for f in session.open_feedback()
            ],
            "current_components": {
                sid: c["identity"]
                for sid, c in session.director.state["components"].items()
            },
            "shot_reviews": {
                sid: review_summary(r)
                for sid, r in session.state["shot_reviews"].items()
            },
            "style_reviews": session.state["style_reviews"],
            "storyboard_ready": session.storyboard_ready(),
            # 分镜审查留下的开放意见每轮都摆在状态里：模型会忘，状态不会。
            # board 类在画对应镜头时解决；captions 类要走 correct_captions（会过独立科学核查）。
            "open_findings": {
                "board": [
                    {
                        "shot_id": b.get("shot_id"),
                        "rule": b.get("rule"),
                        "evidence": str(b.get("evidence"))[:160],
                    }
                    for b in (
                        session.state.get("storyboard_attention")
                        or (session.state.get("storyboard_review") or {}).get(
                            "blockers"
                        )
                        or []
                    )
                ],
                "captions": [
                    {
                        "shot_id": b.get("shot_id"),
                        "evidence": str(b.get("evidence"))[:160],
                    }
                    for b in (session.state.get("contract_followups") or [])
                ],
                "note": "合同/分镜 blocker 必须先在所属阶段更正并重审；预算耗尽只保存报告、停止制作，不批准绘制。不要用画面补字替字幕解释。",
            },
            "review_ledger": {
                sid: rows[-2:]
                for sid, rows in session.state.get("review_ledger", {}).items()
            },
            "review_ledger_note": "Every fresh review of each shot, oldest first. Keep earlier fixes in place while addressing the latest issues.",
        }
        selected = session.state.get("selected") or {}
        if phase == "film":
            # 整片段也要"下一步"：这一段要画的是全部镜头，不只是三个代表镜头。
            # 没有这份清单时，模型会反复 inspect（amgm 整片段就这样被循环守护停住）。
            story_ids = [
                row["id"] for row in session.director.effective_story()["shots"]
            ]
            drawn = set(session.director.state.get("components") or {})
            reviews = session.state.get("shot_reviews") or {}
            pending = []
            for sid in story_ids:
                review = reviews.get(sid) or {}
                if sid in drawn and review.get("pass"):
                    continue
                first = (review.get("blockers") or [{}])[0]
                pending.append(
                    {
                        "shot_id": sid,
                        "drawn": sid in drawn,
                        "blockers": len(review.get("blockers") or []),
                        "first": str(first.get("evidence") or "")[:90]
                        or "还没画：先 write_canvas，再 render_preview，再 review_preview",
                    }
                )
            films = session.state.get("film_reviews") or {}
            if pending:
                state["next_step"] = {
                    "do": "整片段：逐个把还没画或没过审的镜头画出来并过审（一次只改被点名的地方），全部过审后再 film_review。",
                    "pending": pending,
                }
            elif not films:
                state["next_step"] = (
                    "全部镜头已过审。调用 film_review 审整片（跨镜叙事、must_see、科学与美术）；"
                    "按意见修完后再审，直到通过或预算用尽，然后 submit_film 出片。"
                )
            else:
                latest = max(films.values(), key=lambda row: row.get("at") or 0)
                if latest.get("pass"):
                    state["next_step"] = "整片审查已通过：调用 submit_film 出片。"
                else:
                    # 审查没过时也要给下一步：否则 next_step 消失，模型只能反复看状态
                    # （amgm 整片段第一轮审查后就这样被循环守护停住）。
                    state["next_step"] = {
                        "do": "整片审查没过：按下面的意见修对应镜头（一次只改被点名的地方），"
                        "改完调 review_film 再审；审查预算用尽就 submit_film 出片，剩下的意见会列进审核包交给管理员。",
                        "pending": [
                            {
                                "shot_id": b.get("shot_id"),
                                "rule": b.get("rule"),
                                "first": str(b.get("evidence") or "")[:110],
                            }
                            for b in (latest.get("blockers") or [])[:6]
                        ],
                    }
        elif selected:
            passed = all(
                (session.state["shot_reviews"].get(sid) or {}).get("pass") is True
                for sid in selected
            )
            state["all_selected_passed"] = passed
            styles = session.state.get("style_reviews") or {}
            last_style = list(styles.values())[-1] if styles else None
            if passed and last_style and not last_style.get("pass"):
                # 跨镜审美没过时，next_step 不能还写着"调 review_style"——那会让模型原地打转
                # （11-13 soap2：s2 的油分子画成黑色、其余镜是黄色，模型看到这条却不知道该回哪一镜，
                # 连调 10 次 inspect_visual 被守护停住）。
                state["next_step"] = {
                    "do": "跨镜审美没过：回到被点名的那一镜改源码（write_canvas 或 patch_canvas），"
                    "再 render_preview → review_preview → review_style。只改被点名的那个不一致，别动别的镜。"
                    + (
                        f" 已给这些镜头各 1 次重审额度（原来的审片预算已经用尽，这一次不占它）：{style_grants}。"
                        if style_grants
                        else ""
                    ),
                    "pending": [
                        {
                            "shot_id": b.get("shot_id"),
                            "rule": b.get("rule"),
                            "first": str(b.get("evidence") or "")[:130],
                        }
                        for b in (last_style.get("blockers") or [])[:4]
                    ],
                }
            elif (
                passed and session.state["status"] != "style_ready_for_full_production"
            ):
                # 镜头逐个过审之后最容易停在那儿（11-11 制造业那门就是这样停的）：
                # 把"这一段还差哪一步"直接写进状态，而不是等模型自己想起来。
                state["next_step"] = (
                    "选中的镜头都已过审。调用 review_style 做跨镜审美；通过后 submit_visual 结束这一段。"
                )
            elif not passed:
                # 还没过审时同样要写下一步：11-12 pnp2 在"看了 10 次状态"上被循环守护停住，
                # 因为它知道哪一镜没过，但不知道这一轮该先做哪件事。
                pending = []
                for sid in selected:
                    review = session.state["shot_reviews"].get(sid) or {}
                    if review.get("pass"):
                        continue
                    first = (review.get("blockers") or [{}])[0]
                    pending.append(
                        {
                            "shot_id": sid,
                            "blockers": len(review.get("blockers") or []),
                            "first": str(first.get("evidence") or "")[:90]
                            or "还没审过：先 write_canvas，再 render_preview，再 review_preview",
                        }
                    )
                state["next_step"] = {
                    "do": "逐个把这些代表镜头改到过审（每次改完 render_preview → review_preview；一次只改被点名的地方，别重写整段）：",
                    "pending": pending,
                }
        plan_scope = sorted(session.drawing_plan_shots()) if board_only else []
        if session.state.get("planning_review_requested") or plan_scope:
            state["next_step"] = {
                "do": "规划回交：读取drawing_plan_evidence的当前测量/模型，修正受影响的分镜提案后独立review_storyboard；本轮不画图。",
                "receipts": list(session.state.get("drawing_plan_evidence", {})),
                "affected_shots": plan_scope,
            }
        return "[State] 自己的持久状态，可inspect取回完整稿与源码：" + json.dumps(
            state, ensure_ascii=False
        )

    def compacted(event):
        session.log("memory_compacted", **event)
        record_decision(
            session.folder,
            "core.memory",
            decision="compact",
            conversation=path.name,
            **event,
        )

    initial = [{"role": "user", "content": opening}]
    if not drawing and session.course_materials:
        initial.append(
            {
                "role": "user",
                "content": "每日课程的提纲和卡片索引如下。用 read_course_card 读取相关卡片的原文与公式，再按已审剧本安排画面。"
                "将已核实且解释主关系的公式放进对应分镜的 formulas，给公式留独立区域，安排它与图形变化同屏出现。"
                "用 reference_cards 指定与本镜直接相关的配图来源。\n"
                + json.dumps(
                    course_material_index(session.course_materials), ensure_ascii=False
                ),
            }
        )
    course_reference = (
        session.course_drawing_reference if drawing else session.course_reference
    )
    if course_reference and (not drawing or sees):
        initial.append(course_reference)
    memory = conversation.load(
        path,
        complete_turns(json.loads(path.read_text())) if path.exists() else initial,
        limit=24,
        keep=10,
        max_live_tokens=40000,
        trailer=state_text,
        on_compact=compacted,
    )
    if path.exists() and not (phase == "film" and session.open_feedback()):
        # A resumed run: the agent's last words may be a stop or a diagnosis
        # made before tools were fixed. Make it look at the current state.
        memory.append(
            {
                "role": "user",
                "content": "[Resume] This run was resumed; tools may have been fixed since your last message, "
                "so earlier conclusions about tool state may be out of date. Call "
                + ("film_status" if phase == "film" else "inspect_visual")
                + " now and continue from the actual current state: "
                + opening,
            }
        )
    if phase == "film" and session.open_feedback() and path.exists():
        memory.append(
            {
                "role": "user",
                "content": "审核员对成片提出了新的逐帧意见，相关镜头已重新打开："
                + json.dumps(
                    [
                        {k: f[k] for k in ("shot_id", "seconds", "note")}
                        for f in session.open_feedback()
                    ],
                    ensure_ascii=False,
                )
                + "。先film_status，只修改这些镜头，审片通过后review_film并submit_film。",
            }
        )

    async def system(_):
        # Static: live state goes in the trailing [State] message (core.memory), so the cached prefix survives.
        return (
            (
                DOCS
                / ("film_commission.md" if phase == "film" else "visual_commission.md")
            ).read_text()
            + "\n"
            + (DOCS / "component_api.md").read_text()
            + "\n每次请求的最后一条 [State] 消息是你自己的持久状态，可inspect取回完整稿与源码。"
        )

    def check_iteration():
        from .tools.convergence import checkpoint_shot, runnable_shots
        from agent_core.runtime.budget import CancelledByCaller

        if board_only and session.state["status"] == "board_ready":
            raise CancelledByCaller("分镜已完成")
        if (
            auto_submit_board
            and session.storyboard_ready()
            and session.state.get("selected")
        ):
            if session.state["status"] != done:
                session.submit()
            raise CancelledByCaller("分镜已通过检查且已选定先行镜头")

        planning_reopened = (
            phase != "film"
            and not session.storyboard_ready()
            and (
                session.state.get("review_again_after_migration")
                or (
                    not session.contract_blockers()
                    and int(session.state.get("storyboard_review_extensions") or 0) > 0
                )
            )
        )
        if session.state.get("planning_handoff") and not planning_reopened:
            raise CancelledByCaller("合同/分镜仍有阻塞，已保存报告并停止绘图")
        if not drawing:
            return
        if phase != "film" and any(
            sid in session.state.get("handoff", {})
            for sid in session.state.get("selected", {})
        ):
            raise CancelledByCaller(
                "代表镜头仍有未解决的质量问题，已保留候选并转人工，停止扩展全片"
            )
        remaining = (
            session.film_status()["remaining"]
            if phase == "film"
            else [
                sid
                for sid in session.state.get("selected") or {}
                if not (session.state.get("shot_reviews", {}).get(sid) or {}).get(
                    "pass"
                )
            ]
        )
        for sid in remaining:
            checkpoint_shot(session, sid, budget)
        if remaining and not runnable_shots(remaining, session.state):
            raise CancelledByCaller("所有待修改镜头均已转人工，停止自动迭代")

    llm.before_stream = check_iteration

    async def save(name=None, args=None, result=None, *_):
        if name and isinstance(args, dict) and args.get("shot_id") and result:
            from .tools.convergence import observe_tool_failure

            try:
                outcome = json.loads(result)
            except (ValueError, TypeError):
                outcome = {}
            if isinstance(outcome, dict) and outcome.get("ok") is False:
                observe_tool_failure(
                    session, args["shot_id"], name, outcome.get("error", "")
                )
        if (
            sees
            and name == "render_preview"
            and isinstance(args, dict)
            and args.get("shot_id")
        ):
            from ..perceive.frames import show_frames

            show_frames(memory, args["shot_id"], session)
        _save(path, memory.all_messages())
        _save(conversation.state_path(path), memory.state())
        session.state["budget"] = budget.snapshot()
        session.persist()
        if session.state.get("phase") != "film":
            from ..core.progress import report_board_progress

            report_board_progress(session, last_tool=name or "")
        if name is not None:
            check_iteration()

    final = None
    async for event in tool_calling_loop(
        llm=llm,
        tools=registry(
            session,
            reviewer,
            capture_fn=capture_fn,
            calibrate_fn=calibrate_fn,
            export_fn=export_fn,
            sound_llm=composer_llm() if raw is None and phase == "film" else None,
            board_only=board_only,
        ),
        ctx=ctx,
        memory=memory,
        system_prompt=system,
        llm_config={
            "max_tokens": 24000,
            "temperature": 0.45,
            "reasoning_effort": "none",
        },
        on_tool_result=save,
        context_window=CONTEXT_WINDOW,
    ):  # see parallel.WORKER_MAX_TOKENS
        if event.__class__.__name__ == "AgentToolCallEvent":
            print("visual:", event.tool_name, flush=True)
        if isinstance(event, AgentFinalEvent):
            final = {
                "reason": event.finish_reason.value,
                "detail": event.detail,
                "content": event.content,
            }
    await save()
    if session.state["status"] != done:
        # 11-16: the sandbox's execution capability expiring is neither the picture nor the provider; say so,
        # otherwise the operator spends the morning re-rendering frames that were never the problem.
        session.state["status"] = (
            "environment_interrupted"
            if session.state.get("environment_failure")
            else "provider_unavailable"
            if session.state.get("provider_failure")
            else "needs_human_visual_judgement"
            if session.state.get("handoff")
            else "needs_agent_work"
        )
    session.state["last_final"] = final
    session.persist()
    payload = {
        "status": session.state["status"],
        "budget": budget.snapshot(),
        "final": final,
    }
    if payload["status"] == "needs_agent_work":
        # 被循环守护停住时 final.content 是空的：给下一位（人或同一个 agent 的下一轮）
        # 一个能直接开始的动作，而不是"再看一次状态"。
        payload["next"] = next_action_hint(session)
    return payload


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--editorial", required=True, type=Path)
    parser.add_argument("--phase", choices=("style", "film"), default="style")
    parser.add_argument(
        "--until",
        default=None,
        help="跑到这一段为止：board（只写分镜）/ canvas / cut（默认，整段视觉）",
    )
    parser.add_argument(
        "--review-model",
        help="image-review model (default: $EXPLAINER_VISION_MODEL or "
        + DEFAULT_VISION_MODEL
        + ")",
    )
    for flag, kind in (
        ("max-steps", int),
        ("max-tool-calls", int),
        ("max-tokens", int),
        ("max-credits", int),
        ("timeout", float),
    ):
        parser.add_argument("--" + flag, type=kind, default=0)
    args = vars(parser.parse_args())
    if args.get("review_model"):
        os.environ[VISION_MODEL_ENV] = args["review_model"]
    args.pop("review_model", None)
    print(
        json.dumps(
            asyncio.run(run(args.pop("folder"), args.pop("editorial"), **args)),
            ensure_ascii=False,
            indent=2,
        )
    )
