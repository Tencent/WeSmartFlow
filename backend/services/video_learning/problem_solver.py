"""题目讲解 Stage 0：解题推演 + 隔离沙箱 Python 数值验算。

专为智力题、概率论、博弈论、组合数学与面试题专辑设计：
在进入分镜与画图之前，先由低预算推理模型严格求解并输出一份纯标准库 Python 验算脚本，
在 OS 沙箱内运行校验（assert + 精确数据输出），把锁死的 ``verified_facts`` 交给后续分镜与画图，
杜绝「边画 Canvas 边心算出错」或「直觉误区/分支概率自相矛盾」。
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from pathlib import Path
from typing import Any, Callable, Optional

from services.explainer_video.common import _complete, _save, parse_json
from services.explainer_video.lab.director.render.sandbox import run_isolated

logger = logging.getLogger(__name__)

_SOLVER_SYSTEM_PROMPT = """你是一位精通量化面试智力题、概率论、博弈论与竞赛数学的金牌解题教练。
在把一道题拍成「悬念破局式动画讲解视频」之前，你的任务是先把题**彻底解准、用 Python 代码验算锁死每一个关键数字**，并拆出最适合视频讲述的认知弧线。

只输出一个合法 JSON 对象（不要加解释或 markdown 废话）：
{
  "problem_object": "清晰、无歧义地界定本题的研究对象、已知条件与符号含义（如：一枚公平硬币，每次独立出现正面 H 或反面 T，概率各 1/2；记 N 为首次出现目标连续图案的总抛掷次数）。不编造花哨故事或情景剧，严禁混入任何解题辅助构造（如赌徒/鞅/染色/抽屉）",
  "problem_statement": "完整、准确的原始题面：对象 + 合法操作或停止条件 + 精确所求（1–3 句，保留全部关键数字与假设，绝不篡改题意）",
  "rule_demo": "仅用原始题目对象展示 1 个最简具体实例，让观众彻底明白题面本身在统计/操作什么（严禁提前引入任何解题技巧或辅助构造！例如：硬币期望题只演真实抛掷序列 T-H-H-T 在第 4 次首次出现 HHT、记 N=4；黑板操作题只演 [6,10]→[2,30]）",
  "problem_type": "game_theory | probability | invariant | extremal | logic | geometry | combinatorics",
  "intuition_trap": "大多数人的第一直觉错解及具体错误原因/错误数字（制造反差感，便于第2镜演出）",
  "aha_insight": "最令人拍案叫绝的破局视角（一句话讲透核心抓手，如逆向归纳、模3不变量、对称性、公平赌场鞅构造）",
  "step_by_step": [
    {"step": 1, "label": "简短步骤标题（<=12字）", "detail": "精确推导与对应数值"}
  ],
  "final_answer": "唯一、明确、精确的最终答案",
  "general_takeaway": "提炼成可迁移到同类题的一招通解（15–35字）",
  "verify_python": "一段 <=35 行的纯 Python 标准库代码（仅用 math/fractions/itertools/collections/random/json），用 assert 校验关键结论并用 print(json.dumps(data, ensure_ascii=False)) 打印供动画直接引用的精确数值表（若做蒙特卡洛模拟务必固定 random.Random(42) 且仅作辅助对照，核心结论用精确公式/枚举 assert）。"
}

硬性要求：
1. **严格区分「原始题面」与「解题构造」**：即使题目名称或参考资料里提到了解法工具（如鞅、赌徒下注、状态机、黑白染色、抽屉原理、素因子分解），`problem_object`、`problem_statement` 与 `rule_demo` 中**绝对禁止**出现这些解法构造，必须只用纯粹的原始题目对象把问题本身阐述清楚！
2. **严禁输出草稿与自我否定**：`step_by_step` 3–5 步，只写最终核验无误的干净推导，严禁出现“不对/矛盾/需仔细/14？”等草稿过程；若补充背景提供了配套课程卡片的核心推导（如状态机递推方程与鞅通式），请完整承接并用 Python 独立验算，不要扔掉关键递推步骤！
3. `verify_python` 严禁读写文件、联网或导入第三方库（如 numpy/scipy），运行时间必须 <2 秒。
4. 严禁胡编边界条件或篡改所求（例如求“分别首次出现的期望次数”不可写成“谁先出现”）；若题目存在经典假设（如硬币公平独立、至少50%即通过），必须在 `problem_statement` 写明。
"""


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def run_verify_script(code: str, workdir: Path) -> tuple[bool, str]:
    """在 OS 隔离沙箱中运行纯标准库 Python 验算脚本，返回 (是否通过, stdout或错误信息)。"""
    clean = (code or "").strip()
    if not clean:
        return False, "未提供 verify_python 验算脚本"
    workdir.mkdir(parents=True, exist_ok=True)
    proc = run_isolated(
        [sys.executable, "-I", "-c", clean],
        input_text="",
        timeout=10.0,
        env={
            "PATH": "/usr/bin:/bin:/usr/local/bin",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        },
        cwd=workdir,
        ro_mounts=(),
        rw_mounts=(workdir,),
        memory="512m",
        cpus="1",
        pids_limit=32,
        cpu_limit_seconds=6,
    )
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if proc.returncode != 0:
        return False, (err or out or f"exit={proc.returncode}")[:600]
    return True, out[:1800]


def _normalize_solution(raw: Any, topic: str) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {
            "problem_object": "",
            "problem_statement": topic,
            "rule_demo": "",
            "problem_type": "logic",
            "intuition_trap": "",
            "aha_insight": "",
            "step_by_step": [],
            "final_answer": "",
            "general_takeaway": "",
            "verify_python": "",
        }
    steps: list[dict[str, Any]] = []
    for idx, row in enumerate((raw.get("step_by_step") or [])[:6], start=1):
        if isinstance(row, dict):
            steps.append(
                {
                    "step": int(row.get("step") or idx),
                    "label": str(row.get("label") or f"步骤 {idx}").strip()[:24],
                    "detail": str(row.get("detail") or "").strip()[:240],
                }
            )
    return {
        "problem_object": str(
            raw.get("problem_object") or raw.get("scene_hook") or ""
        ).strip()[:240],
        "problem_statement": str(raw.get("problem_statement") or topic).strip()[:400],
        "rule_demo": str(raw.get("rule_demo") or raw.get("toy_example") or "").strip()[
            :320
        ],
        "problem_type": str(raw.get("problem_type") or "logic").strip()[:32],
        "intuition_trap": str(raw.get("intuition_trap") or "").strip()[:300],
        "aha_insight": str(raw.get("aha_insight") or "").strip()[:300],
        "step_by_step": steps,
        "final_answer": str(raw.get("final_answer") or "").strip()[:200],
        "general_takeaway": str(raw.get("general_takeaway") or "").strip()[:160],
        "verify_python": str(raw.get("verify_python") or "").strip()[:3500],
    }


async def solve_and_verify_problem(
    *,
    topic: str,
    llm: Any,
    workdir: Path,
    extra_context: str = "",
    record_credits: Optional[Callable[[Any, Any], None]] = None,
    report: Optional[Callable[[str, float, str], None]] = None,
) -> dict[str, Any]:
    """执行 Stage 0 解题与 Python 沙箱验算，并缓存到 workdir/problem-solution.json。"""
    sol_path = workdir / "problem-solution.json"
    cached = _read_json(sol_path)
    if cached.get("final_answer") and cached.get("problem_statement"):
        return cached

    if report:
        report("agent_story", 0.08, "正在深度解题并用 Python 沙箱验算关键数值与分支")

    user_text = f"## 题目\n{topic.strip()}"
    if extra_context.strip():
        user_text += (
            f"\n\n## 补充背景与配套课程卡片脉络\n{extra_context.strip()[:2800]}"
        )
    user_text += (
        "\n\n请先严谨求解并给出可运行的纯标准库 Python 验算脚本，直接输出 JSON。"
    )

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": _SOLVER_SYSTEM_PROMPT},
        {"role": "user", "content": user_text},
    ]

    best: Optional[dict[str, Any]] = None
    for attempt, effort in enumerate(("low", "low", "none"), start=1):
        resp = await _complete(
            llm,
            messages,
            {
                "temperature": 0.15,
                "max_tokens": 6000 if effort == "low" else 4000,
                "reasoning_effort": effort,
            },
        )
        if record_credits is not None:
            record_credits(resp, llm)
        content = getattr(resp, "content", "") or ""
        if getattr(resp, "is_error", False) or not content.strip():
            continue
        try:
            parsed = parse_json(content)
        except Exception:  # pylint: disable=broad-except
            continue
        sol = _normalize_solution(parsed, topic)
        py_code = sol.get("verify_python") or ""
        ok, output = await asyncio.to_thread(run_verify_script, py_code, workdir)
        sol["python_verified"] = ok
        sol["verified_facts"] = output if ok else ""
        sol["verify_error"] = "" if ok else output
        best = sol
        if ok and sol.get("final_answer"):
            break
        logger.info(
            "题目 Stage 0 验算第 %d 轮未通过，准备修正：%s", attempt, output[:180]
        )
        messages.append({"role": "assistant", "content": content[:3000]})
        messages.append(
            {
                "role": "user",
                "content": (
                    f"你提供的 verify_python 在沙箱中执行未通过：\n{output[:400]}\n"
                    "请检查数学推导与 Python 验算代码，修正后重新输出完整 JSON（仅使用 Python 标准库）。"
                ),
            }
        )

    final_sol = best or _normalize_solution({}, topic)
    final_sol.setdefault("python_verified", False)
    final_sol.setdefault("verified_facts", "")
    _save(sol_path, final_sol)
    return final_sol
