"""Preflight a bounded numeric model with the actual browser's model engine."""

import json
import os
from pathlib import Path
import shutil
import subprocess
from .... import VideoError
from .sandbox import run_isolated

HERE = Path(__file__).resolve().parent
ACORN = (
    Path(__file__).resolve().parents[6] / "frontend/node_modules/acorn/dist/acorn.js"
)

GUIDE = {
    "signature": "function buildModel(t,d,A); t and d are seconds. Return A.model, not a plain object or snapshot.",
    "model": "A.model(modelId,{inputs:{node:finiteNumberOrNumericArray},derived:{node:{deps:[inputOrDerivedNodeNames],compute:(...dependencyValues)=>finiteNumberOrNumericArray}}}). IMPORTANT: compute receives positional arguments in deps order, e.g. deps:['a','b'], compute:(a,b)=>a+b — NEVER a single object like x=>x.a+x.b.",
    "identifiers": "modelId uses lowercase letters/digits/hyphens and starts with a lowercase letter (max 48). Node, teaching reference and numeric check IDs allow letters/digits/underscores/hyphens, starting with a letter or underscore (max 64). Actual drawing object IDs use lowercase letters/digits/hyphens.",
    "values": "Use M.value(node) to read a computed value; the drawing host later consumes M.ref(node). No Canvas/DOM APIs are available during preflight.",
    "helpers": "A.clamp(value,min,max), A.lerp(a,b,q), A.smooth(q), A.ramp(t,start,end).",
    "example": "function buildModel(t,d,A){return A.model('shared',{inputs:{a:2,b:3},derived:{sum:{deps:['a','b'],compute:(a,b)=>a+b}}});}",
    "checks": "Before story: use internal left/right node selectors; omit duration/when for static checks (default samples 0,0.5,1); duration:0 samples only 0. Optional when is a pair [start,end], never [oneTime]. Later drawing requires actual visible intervals. component is only for numeric arrays, not scalars. Numeric checks are examples, not a general scientific proof.",
}


def validate_calculation_source(source: str) -> dict:
    """Static Acorn AST guard executed before calculation.cjs ever evaluates source."""
    if not isinstance(source, str) or not 30 <= len(source) <= 20000:
        raise VideoError(
            "calculation source needs 30–20000 characters and function buildModel(t,d,A) returning A.model"
        )
    node = shutil.which("node")
    if not node:
        raise VideoError("node is required for calculation preflight")
    check = subprocess.run(
        [node, str(HERE / "source_check.cjs"), "--mode=calculation", str(ACORN)],
        input=source,
        capture_output=True,
        text=True,
        timeout=6,
        env={
            "PATH": os.path.dirname(node) + ":/usr/bin:/bin:/usr/local/bin",
            "LANG": "en_US.UTF-8",
        },
    )
    if check.returncode:
        raise VideoError("calculation source rejected: " + check.stderr[-400:])
    return json.loads(check.stdout)


def evaluate(source, duration, times=None):
    validate_calculation_source(source)
    times = times if times is not None else [0, duration / 2, duration]
    if (
        not isinstance(times, list)
        or not 1 <= len(times) <= 36
        or any(type(t) not in (int, float) or not 0 <= t <= duration for t in times)
    ):
        raise VideoError(
            "calculation times must be 1–36 finite moments inside the shot"
        )
    node = shutil.which("node")
    if not node:
        raise VideoError("node is required for calculation preflight")
    try:
        result = run_isolated(
            [node, "--max-old-space-size=96", str(Path(__file__).with_suffix(".cjs"))],
            input_text=json.dumps(
                {"source": source, "duration": duration, "times": times}
            ),
            timeout=6,
            env={
                "PATH": os.path.dirname(node) + ":/usr/bin:/bin",
                "LANG": "en_US.UTF-8",
            },
            ro_mounts=(HERE,),
            memory="256m",
            cpus="1",
            pids_limit=32,
            cpu_limit_seconds=6,
        )
    except subprocess.TimeoutExpired:
        raise VideoError(
            "calculation preflight exceeded its bounded execution time"
        ) from None
    if result.returncode:
        raise VideoError("calculation rejected: " + result.stderr[-1200:])
    rows = json.loads(result.stdout)
    if any(
        not isinstance(r.get("values"), dict) or not r.get("dependencies") for r in rows
    ):
        raise VideoError(
            "buildModel must return the immutable A.model, not an independent object"
        )
    return rows
