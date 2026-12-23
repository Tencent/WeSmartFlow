"""Research → reviewed story → representative shots → full film with a key-frame review package."""

import argparse
import asyncio
import json
from pathlib import Path

from ...common import _save
from .robust import gateway
from . import timeline
from .stages import editorial  # noqa: F401  测试通过 develop.editorial 打桩


from .robust.fsutil import tolerate_existing_dirs

tolerate_existing_dirs()


def record(folder):
    """Refresh actions.jsonl / timeline.html; recording must never stop production."""
    try:
        timeline.build(folder)
    except Exception as error:
        print("timeline:", error, flush=True)


def acquire(folder):
    """One process per run folder: a second launch on the same folder is refused while the first is alive."""
    import os
    import atexit

    lock = Path(folder) / "run.lock"
    if lock.exists():
        try:
            pid = int(lock.read_text().split()[0])
        except (ValueError, IndexError):
            pid = 0
        if pid and pid != os.getpid():
            try:
                os.kill(pid, 0)
                alive = True
            except ProcessLookupError:
                alive = False
            except PermissionError:
                alive = True
            if alive:
                raise SystemExit(
                    f"{folder} is already being produced by process {pid}; stop it first (kill {pid}) or use another folder"
                )
    lock.write_text(f"{os.getpid()}\n")

    def release():
        from .robust.fsutil import remove

        if lock.exists() and lock.read_text().split()[:1] == [str(os.getpid())]:
            remove(lock)  # emptied if it cannot be deleted

    atexit.register(release)


async def resumed(stage, visual_folder):
    """Run a visual stage; after a WAF refusal drop the refused turn and resume (bounded)."""
    result = None
    for attempt in range(gateway.MAX_WITHDRAWALS + 1):
        result = await stage()
        if (
            result["status"] != "provider_unavailable"
            or attempt == gateway.MAX_WITHDRAWALS
        ):
            break
        removed = gateway.recover_visual(visual_folder)
        if not removed:
            break
        print(
            "visual: gateway refused a request; removed the turn",
            removed,
            "and resumed",
            flush=True,
        )
    return result


async def run(folder, topic, *, research_from=None):
    from . import workflow

    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    acquire(folder)
    record(folder)
    result = await workflow.run(folder, topic, research_from=research_from)
    result.setdefault(
        "film_generated", (result.get("media") or {}).get("film_generated", False)
    )
    if result.get("film_generated"):
        try:
            from .stages import keyframes

            result["key_frames"] = str(keyframes.build(folder / "visual"))
        except Exception as error:
            print("key frames:", error, flush=True)
    _save(folder / "development-result.json", result)
    record(folder)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--topic", required=True)
    parser.add_argument("--research-from", type=Path)
    parser.add_argument(
        "--lead",
        action="append",
        default=[],
        help="admin research lead to verify (recorded in editorial/admin-leads.json)",
    )
    args = parser.parse_args()
    if args.lead:
        # Admin research leads are recorded with provenance; the agent must verify them with sources.
        path = args.folder / "editorial" / "admin-leads.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = json.loads(path.read_text()) if path.exists() else []
        rows += [
            {
                "note": note,
                "by": "admin",
                "at": __import__("time").strftime("%Y-%m-%d %H:%M"),
            }
            for note in args.lead
            if note not in [r["note"] for r in rows]
        ]
        _save(path, rows)
    print(
        json.dumps(
            asyncio.run(run(args.folder, args.topic, research_from=args.research_from)),
            ensure_ascii=False,
            indent=2,
        )
    )
