"""Where the director's non-code files live."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent
DOCS = (
    ROOT / "docs"
)  # what agents and reviewers read: commissions, component API, aesthetic, reference frames
RENDER = ROOT / "render"  # canvas host, source check, worker
