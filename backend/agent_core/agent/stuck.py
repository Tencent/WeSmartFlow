"""Shared loop-breaker: notices an agent repeating the same failure and stops it.

Every tool failure is reduced to a signature (tool + error text with numbers
and ids blanked). When one signature recurs, the agent gets one short notice
listing its own failed attempts; if it keeps failing the same way, the run
stops with a clear reason instead of spending more calls.
"""

from __future__ import annotations
import json
import re
from dataclasses import dataclass, field

WARN_AT = 3  # same failure this many times in a row -> notice
STOP_AT = 6  # same failure this many times in a row -> stop
WARN_STREAK = 8  # steps in a row where every tool call failed -> notice
STOP_STREAK = 20  # ... -> stop (identical failures are caught earlier by STOP_AT)
# Failures caused by the outside world (a site refusing our fetcher, the gateway, the sandbox, the vision
# provider), not by the agent: they never count toward the all-failed streak or the same-error counter.
# 11-16: "_BrokerProtocolError: execution capability 已过期" and "visual reviewer unavailable (provider error)"
# were counted as the agent's own failures, so six of them killed a topic that had nothing wrong with it.
ENVIRONMENT = re.compile(
    r"could not fetch|body unavailable|gateway refused|unusable here|could not be decoded|temporarily unavailable|timed out"
    r"|_brokerprotocolerror|execution capability|provider error|reviewer unavailable|service unavailable|rate limit|429",
    re.I,
)


def failure_text(result: str):
    """The error message of a failed tool result, or None if it succeeded."""
    text = (result or "").strip()
    if text.startswith("{"):
        try:
            data = json.loads(text)
        except ValueError:
            return None
        if isinstance(data, dict) and data.get("ok") is False:
            return str(data.get("error") or "failed")
        return None
    if text.startswith("Error"):
        return text
    return None


def signature(tool: str, error: str) -> str:
    """Same failure despite varying numbers/ids; failures on different URLs or patch targets differ."""
    body = re.sub(r"^「连续第\s*\d+\s*次同样的失败[^」]*」[^\n]*\n+", "", error)
    urls = re.findall(r"https?://\S+", body)
    targets = re.findall(r'shot_id\s+"([^"]+)"[^)\n]*?path\s+"([^"]+)"', body)
    norm = re.sub(r"https?://\S+", "<url>", body.lower())
    norm = re.sub(r"[0-9a-f]{12,}", "<id>", norm)
    norm = re.sub(r"\d+(\.\d+)?", "<n>", norm)
    suffix = " ".join(urls)
    if targets:
        suffix = (suffix + " " if suffix else "") + ",".join(
            f"{sid}:{path}" for sid, path in targets[:12]
        )
    return tool + "|" + norm[:160] + "|" + suffix


REPEAT_WARN = 3  # the same call with the same result this many times -> notice
REPEAT_STOP = 10  # ... -> stop (bench vla 11-06: read_style_source returned the same empty source 944 times)
REPEAT_WINDOW = 30  # ... counted among the most recent tool calls only: a long run that re-reads a page now and then is
# not stuck (bench kakeya v6 11-06: the editorial was stopped after 10 re-reads spread over 120 calls)


def _ack(result):
    """A bare acknowledgement ({"ok": true}) carries nothing to repeat; only results with content count as repeats."""
    try:
        data = json.loads(result or "")
    except ValueError:
        return False
    return isinstance(data, dict) and set(data) <= {"ok"}


@dataclass
class StuckDetector:
    failures: dict = field(default_factory=dict)
    warned: set = field(default_factory=set)
    streak: int = 0
    streak_warned: bool = False
    repeats: dict = field(default_factory=dict)
    recent: list = field(default_factory=list)

    def observe(self, step_results):
        """step_results: [(tool, arguments, result_text)] for one model step.
        Returns (notice_or_None, stop_reason_or_None)."""
        failed = []
        own = 0  # results that reflect the agent's own choices (not the environment)
        repeated = []
        for tool, arguments, result in step_results:
            # A successful call that returns exactly what the same call returned before makes no progress.
            if failure_text(result) is None and not _ack(result):
                args = (
                    json.dumps(
                        arguments, ensure_ascii=False, sort_keys=True, default=str
                    )
                    if not isinstance(arguments, str)
                    else arguments
                )
                key = tool + "|" + args[:300] + "|" + str(hash(result or ""))
                n = self.recent.count(key) + 1
                if n >= REPEAT_WARN:
                    repeated.append((tool, args, n))
            else:
                key = None
            self.recent = (self.recent + [key])[-REPEAT_WINDOW:]
            error = failure_text(result)
            if error is not None and ENVIRONMENT.search(error):
                continue
            own += 1
            if error is None:
                continue
            key = signature(tool, error)
            row = self.failures.setdefault(
                key,
                {"tool": tool, "error": error, "count": 0, "streak": 0, "attempts": []},
            )
            # count 是整场的总次数（只用于日志）；streak 是"连续多少次"，也是唯一的停止依据。
            # 11-16 compound：8 次成功之后零散 6 次引文没对上（最长连续 3 次），按总数计数就把一条
            # 正常推进的长跑判成了死循环。
            row["count"] += 1
            row["streak"] = int(row.get("streak") or 0) + 1
            row["error"] = error
            args = (
                json.dumps(arguments, ensure_ascii=False, default=str)
                if not isinstance(arguments, str)
                else arguments
            )
            row["attempts"] = (row["attempts"] + [args[:160]])[-3:]
            failed.append(key)
        # 本步没有出现的签名，连续链就断了
        for key, row in self.failures.items():
            if key not in failed:
                row["streak"] = 0
                self.warned.discard(("failure", key))
        if own:
            self.streak = self.streak + 1 if len(failed) == own else 0
        if not failed:
            self.streak_warned = False
        for key in failed:
            row = self.failures[key]
            if row["streak"] >= STOP_AT:
                return None, (
                    f"stopped: {row['tool']} failed {row['streak']} times in a row with the same error "
                    f'("{row["error"][:200]}") despite a notice to change approach'
                )
        if self.streak >= STOP_STREAK:
            return (
                None,
                f"stopped: every tool call failed for {self.streak} steps in a row",
            )
        for tool, args, n in repeated:
            if n >= REPEAT_STOP:
                return (
                    None,
                    f"stopped: {tool} was called {n} times with the same arguments ({args[:120]}) and returned the same result each time",
                )
        notices = []
        for key in failed:
            row = self.failures[key]
            warning = ("failure", key)
            if row["streak"] >= WARN_AT and warning not in self.warned:
                self.warned.add(warning)
                notices.append(
                    f'{row["tool"]} has failed {row["streak"]} times in a row with the same error: "{row["error"][:300]}". '
                    f"Your recent attempts: {' | '.join(row['attempts'])}. "
                    "Repeating them will fail again. Fix what the error names, try a different approach, "
                    f"or move on to other work. After {STOP_AT} identical failures in a row the run stops."
                )
        for tool, args, n in repeated:
            key = "repeat|" + tool + "|" + args[:300]
            if key not in self.warned:
                self.warned.add(key)
                notices.append(
                    f"{tool} returned the same result for the same arguments {n} times ({args[:120]}). Calling it again changes "
                    f"nothing: use what it returned and take the next step of your task. After {REPEAT_STOP} identical calls the run stops."
                )
        if self.streak >= WARN_STREAK and not self.streak_warned:
            self.streak_warned = True
            notices.append(
                f"Every tool call has failed for {self.streak} steps in a row. Stop and re-read the errors; "
                f"change approach. After {STOP_STREAK} such steps the run stops."
            )
        return ("[Loop notice] " + " ".join(notices)) if notices else None, None
