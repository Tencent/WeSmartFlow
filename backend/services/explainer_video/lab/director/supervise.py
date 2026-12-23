"""Supervisor for one development run: keeps the Mac awake and resumes the run when it stops.

    python -m services.explainer_video.lab.director.supervise <folder> --topic "..." [develop args]

- runs develop under `caffeinate -i -s` (macOS) so idle sleep does not stop it; a sleep it cannot prevent (lid closed on
  battery) is detected and not counted as a stall;
- when the run exits without a finished film, resumes it (the run resumes from its saved state);
- when the run log has not changed for STALE seconds, stops the process (SIGTERM, then SIGKILL)
  and resumes it;
- gives up after MAX_RESTARTS resumes, or after the same unfinished status three times in a row,
  so a run that cannot progress is not resumed forever. Every decision is logged in supervisor.log.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

STALE = int(
    os.getenv("EXPLAINER_SUPERVISE_STALE", "1500")
)  # 25 min: longer than a 540 s call deadline plus retries
SLEPT = 120  # a 30 s tick that took this much longer means the process was suspended (system sleep)
MAX_RESTARTS = int(os.getenv("EXPLAINER_SUPERVISE_RESTARTS", "8"))
DONE = {"film_ready_for_human_review"}
MAX_OUTAGES = int(
    os.getenv("EXPLAINER_SUPERVISE_OUTAGES", "12")
)  # outage resumes, separate from MAX_RESTARTS


def log(folder, text):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + text
    print(line, flush=True)
    with (folder / "supervisor.log").open("a") as stream:
        stream.write(line + "\n")


def status(folder):
    try:
        return json.loads((folder / "development-result.json").read_text()).get(
            "status"
        )
    except (OSError, ValueError):
        return None


def waf_stop(folder):
    """True when the stop was a gateway WAF refusal (that is handled by develop's recovery, not by waiting)."""
    for path in folder.glob("*/provider-failure.json"):
        try:
            if (
                json.loads(path.read_text()).get("category") == "gateway_waf_response"
                and path.stat().st_mtime > time.time() - 600
            ):
                return True
        except (OSError, ValueError):
            continue
    return False


def refresh_trace(folder):
    """Rebuild <run>/trace.html (read-only over the run's files); a failure here never affects the run."""
    try:
        from .trace import build

        build(folder)
    except Exception as error:  # noqa: BLE001
        log(folder, f"trace refresh failed: {type(error).__name__}: {error}"[:300])


def stop(proc):
    proc.send_signal(signal.SIGTERM)
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def main(argv):
    folder = Path(argv[0]).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        "-u",
        "-m",
        "services.explainer_video.lab.director.develop",
        str(folder),
        *argv[1:],
    ]
    if shutil.which("caffeinate"):
        command = [
            "caffeinate",
            "-i",
            "-s",
            *command,
        ]  # -s: no system sleep on AC power (lid-closed sleep on battery still happens)
    restarts, last, same, outages = 0, None, 0, 0
    while True:
        # Do not start or resume into a provider outage: wait for the authoring model to answer first.
        from .robust.health import wait_until_available

        if not wait_until_available(log=lambda text: log(folder, text)):
            return 1
        log(folder, f"start (restart {restarts}): {' '.join(command[:6])} ...")
        with (folder / "run.log").open("a") as out:
            out.write(
                f"=== supervisor start {time.strftime('%c')} (restart {restarts})\n"
            )
            out.flush()
            proc = subprocess.Popen(
                command,
                stdout=out,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                cwd=Path(__file__).resolve().parents[4],
            )
            ticks, woke, tick_at = 0, 0.0, time.time()
            while proc.poll() is None:
                time.sleep(30)
                ticks += 1
                now = time.time()
                if now - tick_at > 30 + SLEPT:
                    # The supervisor itself was suspended: the machine slept (11-05: lid closed twice; on waking the
                    # run log looked hours old and a healthy run was killed). Give the run STALE seconds from the wake.
                    woke = now
                    log(
                        folder,
                        f"machine was asleep for about {(now - tick_at) / 60:.0f} min; not counting it as a stall",
                    )
                tick_at = now
                if ticks % 4 == 0:
                    refresh_trace(folder)
                age = now - max((folder / "run.log").stat().st_mtime, woke)
                if age > STALE:
                    log(
                        folder,
                        f"run log unchanged for {age:.0f}s: stopping pid {proc.pid} to resume it",
                    )
                    stop(proc)
        refresh_trace(folder)
        current = status(folder)
        if current in DONE:
            log(folder, f"finished: {current}")
            return 0
        if (
            current == "provider_unavailable"
            and not waf_stop(folder)
            and outages < MAX_OUTAGES
        ):
            # An outage, not a stuck run: wait for the provider and resume without spending the resume budget.
            outages += 1
            log(
                folder,
                f"run stopped on a provider outage ({outages}/{MAX_OUTAGES}); waiting for the provider before resuming",
            )
            continue
        same = same + 1 if current == last else 1
        last = current
        restarts += 1
        if restarts > MAX_RESTARTS or same >= 3:
            log(
                folder,
                f"giving up after {restarts - 1} resumes; last status {current!r} ({same} times in a row)",
            )
            return 1
        log(folder, f"run ended with status {current!r}; resuming in 20 s")
        time.sleep(20)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
