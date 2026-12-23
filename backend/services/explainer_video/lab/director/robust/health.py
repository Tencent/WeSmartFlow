"""Provider health: wait for the authoring model to answer before starting or resuming a run.

A provider outage (HTTP 5xx, read timeouts on a 3-token request) is not the run's fault. Starting or
resuming into it burns the transient retries and the supervisor's resume budget; waiting costs nothing.
The probe is a tiny fixed prompt, never a refused request resent.
"""

from __future__ import annotations

import os
import time


def probe(model: str | None = None, timeout: float = 60.0) -> tuple[bool, str]:
    import httpx

    try:
        import config  # noqa: F401  (loads backend/.env)
    except Exception:
        pass
    from .models import agent_model

    model = model or agent_model()
    base = os.getenv("LLM_BASE_URL", "").rstrip("/")
    key = os.getenv("LLM_API_KEY", "")
    if not base:
        return True, "no LLM_BASE_URL configured; not probing"
    try:
        r = httpx.post(
            base + "/chat/completions",
            headers={"Authorization": "Bearer " + key},
            timeout=timeout,
            json={
                "model": model,
                "messages": [{"role": "user", "content": "ping"}],
                "max_tokens": 3,
            },
        )
    except Exception as error:
        return False, f"{model}: {type(error).__name__}"
    if r.status_code == 200 and '"choices"' in r.text:
        return True, f"{model}: ok"
    return False, f"{model}: HTTP {r.status_code}"


def wait_until_available(
    *, every: float = 120.0, limit: float = 3 * 3600.0, log=print
) -> bool:
    """Probe until the model answers; True when it does, False after `limit` seconds."""
    started = time.time()
    while True:
        ok, note = probe()
        if ok:
            return True
        waited = time.time() - started
        if waited >= limit:
            log(
                f"provider still unavailable after {waited / 60:.0f} min ({note}); giving up"
            )
            return False
        log(
            f"provider unavailable ({note}); waiting {every:.0f}s (waited {waited / 60:.0f} min)"
        )
        time.sleep(every)
