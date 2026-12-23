"""Fixed benchmark suite and run metrics, so a change is judged on the same films every time.

    # metrics for finished runs (one column each), as a Markdown table
    python -m services.explainer_video.lab.director.benchmark report vla-20261103-b kakeya-20261102-f
    # the suite: print the supervise commands for a tag (add --start to launch them all at once)
    python -m services.explainer_video.lab.director.benchmark suite 20261104-a [--start]
    # run the suite one film at a time (blocks; each run is supervised), optionally only some keys in that order
    python -m services.explainer_video.lab.director.benchmark run 20261104-a [vla determinant kakeya harness]

Metrics are read only from what a run already writes (actions.jsonl, sessions, previews,
supervisor.log, the candidate film). Nothing here calls a model.
"""

from __future__ import annotations

import json
import os
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

DATA = Path(__file__).resolve().parents[5] / "data"
FILMS = DATA / "video-agent" / "films"  # finished films and new runs
ARCHIVE = DATA / "video-agent" / "archive"  # superseded, failed and development runs


def locate(name):
    """A run given by path, or by folder name under films/, archive/ or data/."""
    for base in (Path("."), FILMS, ARCHIVE, DATA):
        if (base / name).exists():
            return base / name
    return FILMS / name


# Four genres that stress different parts of the agent: a maths concept with history (formulas,
# dates), a frontier AI topic (fresh facts, numbers), a maths relation (derivation, matrices) and a
# long comparison (many names, layout-heavy). Topics are the ones earlier films used, so old runs
# are a baseline.
SUITE = [
    {
        "key": "kakeya",
        "topic": "挂谷猜想（Kakeya conjecture）",
        "leads": [
            "OpenAI 于 2026-10-26 宣布其模型证明了各维的局部光滑化（local smoothing）猜想，并称由此推出各维的 Kakeya 极大函数与维数猜想"
            "（在猜想范围内部）；目前尚无独立验证。可检索 OpenAI 公告及 Quartz 等媒体报道核实，并说明证据强度。"
        ],
        "baseline": "kakeya-20261102-f",
    },
    {
        "key": "vla",
        "topic": "视觉-语言-动作模型（Vision-Language-Action models, VLA）",
        "leads": [],
        "baseline": "vla-20261103-b",
    },
    {
        "key": "determinant",
        "topic": "行列式与面积的关系",
        "leads": [],
        "baseline": "determinant-area-why-20261101-b",
    },
    {
        "key": "harness",
        "topic": "不同厂商的编程智能体 harness 对比：Claude Code、OpenClaude、pi、dsh 等——各自如何组织智能体循环、工具、上下文管理、权限与扩展",
        "leads": [],
        "env": {"EXPLAINER_FILM_SECONDS": "150,240", "EXPLAINER_FILM_SHOTS": "8,16"},
        "baseline": "agent-harness-vendors-20261103-a",
    },
]

# Maths topics by level (11-07, admin: test more maths, high school / undergraduate / graduate). Not part of the default
# suite: run them by key, e.g. `benchmark run 20261107-m1 hs-ellipse gr-lebesgue`.
MATH_SUITE = [
    {
        "key": "hs-ellipse",
        "topic": "高中解析几何：椭圆的定义、标准方程与光学性质",
        "leads": [],
    },
    {
        "key": "hs-derivative",
        "topic": "高中数学：导数与函数的单调性、极值",
        "leads": [],
    },
    {"key": "hs-bayes", "topic": "高中概率：条件概率与全概率公式", "leads": []},
    {"key": "ug-eigen", "topic": "线性代数：特征值与特征向量的几何意义", "leads": []},
    {
        "key": "ug-taylor",
        "topic": "微积分：泰勒展开——为什么多项式能逼近函数",
        "leads": [],
    },
    {
        "key": "ug-clt",
        "topic": "概率论：中心极限定理——为什么到处都是正态分布",
        "leads": [],
    },
    {
        "key": "gr-lebesgue",
        "topic": "实分析：勒贝格积分与黎曼积分的区别（从测度出发）",
        "leads": [],
    },
    {
        "key": "gr-fundamental",
        "topic": "代数拓扑：基本群——用绕圈数区分空间，为什么圆周的基本群是整数群",
        "leads": [],
    },
    {
        "key": "gr-stokes",
        "topic": "微分几何：广义斯托克斯定理——微分形式如何统一格林、高斯与斯托克斯公式",
        "leads": [],
    },
]

ACTIVE_GAP = (
    600  # seconds; a longer silence (sleep, a stall) is not counted as active time
)


def _json(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def _lines(path):
    try:
        with open(path) as stream:
            for line in stream:
                try:
                    yield json.loads(line)
                except ValueError:
                    continue
    except OSError:
        return


def _minutes(times):
    if not times:
        return None, None
    times = sorted(times)
    active = sum(min(b - a, ACTIVE_GAP) for a, b in zip(times, times[1:]))
    return round((times[-1] - times[0]) / 60, 1), round(active / 60, 1)


def _film_seconds(path):
    try:
        out = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "csv=p=0",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=20,
        )
        return round(float(out.stdout.strip()), 1)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def metrics(folder) -> dict:
    folder = Path(folder)
    row = {"run": folder.name}
    result = _json(folder / "development-result.json", {}) or {}
    row["status"] = result.get("status")
    actions = list(_lines(folder / "actions.jsonl"))
    span, active = _minutes(
        [a["at"] for a in actions if isinstance(a.get("at"), (int, float))]
    )
    row["wall_min"], row["active_min"] = span, active
    for stage in ("editorial", "visual"):
        row[f"{stage}_active_min"] = _minutes(
            [
                a["at"]
                for a in actions
                if a.get("stage") == stage and isinstance(a.get("at"), (int, float))
            ]
        )[1]
    row["model_calls"] = sum(
        1 for a in actions if a.get("kind") in ("model_call", "reviewer_call")
    )
    row["tokens_k"] = round(sum(a.get("tokens") or 0 for a in actions) / 1000)
    tools = [a for a in actions if a.get("kind") == "tool"]
    row["tool_calls"] = len(tools)
    errors = [
        str(a.get("error") or "")
        for a in tools
        if not a.get("ok", True) or a.get("error")
    ]
    row["tool_errors"] = len(errors)
    row["schema_errors"] = sum(
        1
        for e in errors
        if "参数校验失败" in e
        or "could not use these arguments" in e
        or "unexpected keyword" in e
    )
    row["gateway_refusals"] = sum(
        1 for e in errors if "gateway refused" in e or "waf" in e.lower()
    )

    editorial = _json(folder / "editorial" / "editorial-session.json", {}) or {}
    row["facts"] = len(editorial.get("facts") or {})
    row["brief_reviews"] = len(editorial.get("brief_reviews") or [])
    ledger = editorial.get("review_ledger")
    row["script_review_rounds"] = (
        len(ledger) if isinstance(ledger, (list, dict)) else None
    )

    visual = _json(folder / "visual" / "visual-session.json", {}) or {}
    director = _json(folder / "visual" / "director-session.json", {}) or {}
    previews = [p for p in (folder / "visual" / "shots").glob("*/*/preview.json")]
    passed = 0
    for p in previews:
        data = _json(p, {}) or {}
        passed += bool(data.get("technical_pass"))
    row["renders"] = len(previews)
    row["render_pass_rate"] = round(passed / len(previews), 2) if previews else None
    reviews = visual.get("review_ledger") or {}
    row["shot_reviews"] = (
        sum(len(v) for v in reviews.values()) if isinstance(reviews, dict) else None
    )
    row["storyboard_reviews"] = len(visual.get("storyboard_reviews") or [])
    row["film_review_rounds"] = len(visual.get("film_review_ledger") or [])
    row["admin_attention"] = len(visual.get("admin_attention") or [])
    row["storyboard_attention"] = len(visual.get("storyboard_attention") or [])
    row["auto_budget_refreshes"] = len(visual.get("auto_budget") or {})
    row["budget_grants"] = len(visual.get("render_budget_grants") or [])
    row["admin_feedback"] = len(visual.get("admin_feedback") or [])
    supervisor = (
        (folder / "supervisor.log").read_text()
        if (folder / "supervisor.log").exists()
        else ""
    )
    row["supervisor_resumes"] = len(re.findall(r"start \(restart [1-9]", supervisor))
    row["human_interventions"] = row["budget_grants"] + row["admin_feedback"]

    story = director.get("story") or {}
    row["shots"] = len(story.get("shots") or [])
    film = folder / "visual" / "candidate" / "film.mp4"
    row["film_s"] = _film_seconds(film) if film.exists() else None
    row["theme"] = director.get("theme")
    row["agent_model"] = visual.get("agent_model") or (editorial.get("agent_model"))

    # Automatic quality probes on the current previews: unbacked figures and how much of the stage is used.
    try:
        from .checks.factcheck import numbers, evidence_text, screen_issues

        evidence = numbers(
            evidence_text(editorial.get("facts") or {}, editorial.get("sources"))
        )
        unbacked, subject = 0, []
        for sid, p in (director.get("previews") or {}).items():
            shot = next((s for s in story.get("shots") or [] if s.get("id") == sid), {})
            unbacked += len(
                screen_issues(
                    (p.get("worker") or {}).get("states"),
                    shot.get("captions"),
                    evidence,
                )
            )
            # Main-subject size per shot (A.subject, measured by the host from what was actually drawn).
            sizes = [
                c.get("stage_fraction")
                for st in (p.get("worker") or {}).get("states") or []
                for c in st.get("checks") or []
                if c.get("kind") == "subject" and c.get("stage_fraction") is not None
            ]
            if sizes:
                subject.append(max(sizes))
        row["unbacked_figures"] = unbacked
        row["subject_stage_fraction"] = (
            round(statistics.median(subject), 2) if subject else None
        )
    except Exception as error:  # metrics never stop a report
        row["probe_error"] = str(error)[:120]
    return row


COLUMNS = [
    "status",
    "wall_min",
    "active_min",
    "editorial_active_min",
    "visual_active_min",
    "model_calls",
    "tokens_k",
    "tool_errors",
    "schema_errors",
    "gateway_refusals",
    "facts",
    "brief_reviews",
    "script_review_rounds",
    "storyboard_reviews",
    "renders",
    "render_pass_rate",
    "shot_reviews",
    "film_review_rounds",
    "admin_attention",
    "storyboard_attention",
    "auto_budget_refreshes",
    "supervisor_resumes",
    "human_interventions",
    "shots",
    "film_s",
    "theme",
    "agent_model",
    "unbacked_figures",
    "subject_stage_fraction",
]


def table(rows) -> str:
    head = "| 指标 | " + " | ".join(r["run"] for r in rows) + " |"
    sep = "|---|" + "---|" * len(rows)
    body = [
        "| "
        + c
        + " | "
        + " | ".join("" if r.get(c) is None else str(r.get(c)) for r in rows)
        + " |"
        for c in COLUMNS
    ]
    return "\n".join([head, sep, *body])


def suite_commands(tag: str):
    backend = Path(__file__).resolve().parents[4]
    python = sys.executable
    rows = []
    for item in SUITE:
        folder = FILMS / f"bench-{item['key']}-{tag}"
        env = " ".join(f"{k}={v}" for k, v in (item.get("env") or {}).items())
        leads = " ".join(
            f"--lead {json.dumps(lx, ensure_ascii=False)}"
            for lx in item.get("leads") or []
        )
        command = (
            f"cd {backend} && mkdir -p {folder} && {env + ' ' if env else ''}nohup {python} -u -m "
            f"services.explainer_video.lab.director.supervise {folder} --topic {json.dumps(item['topic'], ensure_ascii=False)} "
            f"{leads} >> {folder}/supervisor.out 2>&1 < /dev/null &"
        )
        rows.append((item, folder, command))
    return rows


def main(argv):
    if argv and argv[0] == "run":
        tag = argv[1] if len(argv) > 1 else "x"
        keys = argv[2:] or [i["key"] for i in SUITE]
        items = {i["key"]: i for i in SUITE + MATH_SUITE}
        for key in keys:
            item = items[key]
            folder = FILMS / f"bench-{key}-{tag}"
            folder.mkdir(parents=True, exist_ok=True)
            args = [
                sys.executable,
                "-u",
                "-m",
                "services.explainer_video.lab.director.supervise",
                str(folder),
                "--topic",
                item["topic"],
            ]
            for lead in item.get("leads") or []:
                args += ["--lead", lead]
            from .robust.health import wait_until_available

            if not wait_until_available(
                log=lambda text: print(time.strftime("%H:%M:%S"), text, flush=True)
            ):
                return 1
            print(time.strftime("%H:%M:%S"), "start", folder.name, flush=True)
            with open(folder / "supervisor.out", "a") as out:
                code = subprocess.call(
                    args,
                    cwd=Path(__file__).resolve().parents[4],
                    env={**os.environ, **(item.get("env") or {})},
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                )
            row = metrics(folder)
            print(
                time.strftime("%H:%M:%S"),
                "done",
                folder.name,
                "exit",
                code,
                "status",
                row.get("status"),
                "active_min",
                row.get("active_min"),
                flush=True,
            )
        return 0
    if not argv or argv[0] not in ("report", "suite"):
        print(__doc__)
        return 2
    if argv[0] == "report":
        folders = [locate(a) for a in argv[1:]] or [
            locate(i["baseline"]) for i in SUITE
        ]
        rows = [metrics(f) for f in folders]
        print(table(rows))
        return 0
    tag = argv[1] if len(argv) > 1 else "x"
    for item, folder, command in suite_commands(tag):
        print(f"# {item['key']} (baseline {item['baseline']})\n{command}\n")
        if "--start" in argv:
            env = {**os.environ, **(item.get("env") or {})}
            folder.mkdir(parents=True, exist_ok=True)
            args = [
                sys.executable,
                "-u",
                "-m",
                "services.explainer_video.lab.director.supervise",
                str(folder),
                "--topic",
                item["topic"],
            ]
            for lead in item.get("leads") or []:
                args += ["--lead", lead]
            with open(folder / "supervisor.out", "a") as out:
                subprocess.Popen(
                    args,
                    cwd=Path(__file__).resolve().parents[4],
                    env=env,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    start_new_session=True,
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
