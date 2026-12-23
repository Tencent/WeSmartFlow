"""Retry model calls that failed for transient network reasons.

A read timeout or dropped connection (for example the computer losing its
network for a moment) used to end a whole multi-hour run. Such failures are
retried with backoff; gateway WAF refusals and real model errors are not.
"""

from __future__ import annotations
import asyncio
import logging

logger = logging.getLogger(__name__)
TRANSIENT_TYPES = {
    "ReadTimeout",
    "ConnectTimeout",
    "WriteTimeout",
    "PoolTimeout",
    "TimeoutError",
    "ConnectError",
    "RemoteProtocolError",
    "ReadError",
    "APIConnectionError",
    "APITimeoutError",
    "gaierror",
    "SSLWantReadError",
}
TRANSIENT_STATUS = {429, 500, 502, 503, 504}
DELAYS = (15, 45, 120, 300)
TRANSIENT_PHRASES = (
    "unreachable",
    "please try again",
    "temporarily unavailable",
    "overloaded",
    "timed out",
    "timeout",
    "connection reset",
    "bad gateway",
    "service unavailable",
    "rate limit",
)


def is_transient(failure) -> bool:
    if not failure or failure.get("category") != "provider_error":
        return False
    status = failure.get("http_status")
    # Any 5xx is the server's side, not ours: the gateway also invents codes (11-10: "Error code: 572" took down all
    # six shot workers within 40 s because only 500/502/503/504 were retried). Gateway WAF refusals have their own
    # category and never reach here.
    if status in TRANSIENT_STATUS or (isinstance(status, int) and 500 <= status <= 599):
        return True
    types = {failure.get("exception_type")} | {
        row.get("exception_type") for row in failure.get("cause_chain") or []
    }
    if types & TRANSIENT_TYPES:
        return True
    # Gateways also report upstream outages as a generic APIError with text only.
    text = str(failure.get("summary") or "").lower()
    return any(phrase in text for phrase in TRANSIENT_PHRASES)


async def wait(attempt: int, failure) -> bool:
    """Sleep before retry `attempt` (0-based); False when retries are used up."""
    if attempt >= len(DELAYS):
        return False
    delay = DELAYS[attempt]
    if (
        failure.get("http_status") == 429
        and failure.get("retry_after_seconds") is not None
    ):
        delay = max(delay, failure["retry_after_seconds"])
        if delay > DELAYS[-1]:
            # Preserve the upstream failure when the required cooldown exceeds the retry schedule.
            return False
    logger.warning(
        "model call failed transiently (%s); retrying in %ss",
        failure.get("summary") or failure.get("exception_type"),
        delay,
    )
    print(
        f"model call: transient failure ({failure.get('exception_type')}), retry {attempt + 1} in {delay:g}s",
        flush=True,
    )
    await asyncio.sleep(delay)
    return True
