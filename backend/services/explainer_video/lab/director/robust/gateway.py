"""Recover an editorial or visual run after the model gateway's WAF refuses a request.

Kept outside the editorial identity: it changes no editorial policy. The
refused request is never resent. Sources read in the turn just before the
refusal are marked unusable, their text is removed from the saved history and
session, and later fetches of their URLs return nothing (so read_source
reports the body unavailable). The agent then continues with other sources.
"""

from __future__ import annotations
import json
import time
from pathlib import Path

from ....common import _save

NOTICE = (
    "the model gateway refused a request that contained this source's text, so it is unusable here; "
    "choose another source and do not reconstruct its content from memory"
)
MAX_WITHDRAWALS = 5


def withdraw(folder):
    """Edit the saved state of a WAF-stopped editorial run. Returns withdrawn source ids."""
    folder = Path(folder)
    session_path = folder / "editorial-session.json"
    history_path = folder / "editorial-history.json"
    if not session_path.exists() or not history_path.exists():
        return []
    state = json.loads(session_path.read_text())
    if (state.get("provider_failure") or {}).get("category") != "gateway_waf_response":
        return []
    messages = json.loads(history_path.read_text())
    while (
        messages
        and messages[-1].get("role") == "assistant"
        and not messages[-1].get("tool_calls")
    ):
        messages.pop()  # never keep a gateway interstitial as the model's own words
    start = next(
        (
            i
            for i in range(len(messages) - 1, -1, -1)
            if messages[i].get("role") == "assistant" and messages[i].get("tool_calls")
        ),
        None,
    )
    if start is None:
        return []
    # Cheapest first: the agent's own narration. Long reasoning prose next to the tool
    # definitions has tripped the WAF on its own; dropping it loses no tool result.
    prose = [
        i
        for i, row in enumerate(messages)
        if row.get("role") == "assistant"
        and row.get("tool_calls")
        and str(row.get("content") or "").strip()
    ]
    if prose:
        for i in prose:
            messages[i] = {**messages[i], "content": ""}
        state.setdefault("gateway_refusals", []).append(
            {
                "sources": ["prose"],
                "failure": state.get("provider_failure"),
                "at": time.time(),
            }
        )
        state.pop("provider_failure", None)
        _save(history_path, messages)
        _save(session_path, state)
        return ["prose"]
    calls = {
        c.get("id"): (c.get("function") or {}).get("name")
        for c in messages[start]["tool_calls"]
    }
    withdrawn = []
    for index in range(start + 1, len(messages)):
        row = messages[index]
        if (
            row.get("role") != "tool"
            or calls.get(row.get("tool_call_id")) != "read_source"
        ):
            continue
        try:
            data = json.loads(row.get("content") or "")
        except ValueError:
            continue
        sid = data.get("source_id") if isinstance(data, dict) else None
        source = state["sources"].get(sid)
        if not data.get("ok") or not source:
            continue
        source.update(status="gateway_refused", text=None, refused_at=time.time())
        state["facts"] = {
            k: v for k, v in state["facts"].items() if v.get("source_id") != sid
        }
        messages[index] = {
            **row,
            "content": json.dumps(
                {"ok": False, "source_id": sid, "error": NOTICE}, ensure_ascii=False
            ),
        }
        withdrawn.append(sid)
    if not withdrawn:
        # Nothing newly read: the refused request differed from the last
        # accepted one only by the agent's own last turn. Remove that turn
        # (never resent) and tell the agent, so it continues differently.
        names = sorted(
            {
                (c.get("function") or {}).get("name")
                for c in messages[start]["tool_calls"]
            }
        )
        messages = messages[:start] + [
            {
                "role": "user",
                "content": f"[Gateway notice] Your previous step ({', '.join(names)}) was part of a request the model gateway refused, "
                "so it was removed and did not take effect. Do not resend it verbatim; continue with different wording or a different action.",
            }
        ]
        withdrawn = ["turn:" + "+".join(names)]
    if withdrawn:
        state.setdefault("gateway_refusals", []).append(
            {
                "sources": withdrawn,
                "failure": state.get("provider_failure"),
                "at": time.time(),
            }
        )
        state.pop(
            "provider_failure", None
        )  # handled: the refused history no longer exists
        _save(history_path, messages)
        _save(session_path, state)
    return withdrawn


def _stopped_by_waf(folder):
    path = Path(folder) / "editorial-session.json"
    return (
        path.exists()
        and (json.loads(path.read_text()).get("provider_failure") or {}).get("category")
        == "gateway_waf_response"
    )


def refused_urls(folder):
    path = Path(folder) / "editorial-session.json"
    if not path.exists():
        return set()
    return {
        s["url"]
        for s in json.loads(path.read_text())["sources"].values()
        if s.get("status") == "gateway_refused"
    }


async def run_editorial(folder, topic, *, fetch=None, **kwargs):
    """editorial.run, resumed after each WAF refusal that withdrew a source (bounded)."""
    from ..stages import editorial

    async def guarded(url):
        if url in refused_urls(folder):
            return ""
        if fetch:
            return await fetch(url)
        from .webtext import fetch_text

        # 认得的站点走机器接口：Wikipedia / StackExchange 的网页会拒绝通用 HTTP 客户端，
        # 而它们的正文是公开的（P&NP 研究段 7 次抓取失败 4 次全是这一类）。
        return await fetch_text(url)

    # A run stopped by the WAF earlier must not resume with the refused history.
    if withdraw(folder) == [] and _stopped_by_waf(folder):
        return {
            "status": "provider_unavailable",
            "detail": "gateway refusal with no source to withdraw; operator review needed",
        }
    result = None
    for attempt in range(MAX_WITHDRAWALS + 1):
        result = await editorial.run(folder, topic, fetch=guarded, **kwargs)
        status = result if isinstance(result, str) else result["status"]
        if status != "provider_unavailable" or attempt == MAX_WITHDRAWALS:
            break
        withdrawn = withdraw(folder)
        if not withdrawn:
            break
        print(
            "editorial: gateway refused a request; withdrew sources",
            withdrawn,
            "and resumed",
            flush=True,
        )
    return result


VISUAL_NOTICE = (
    "[Gateway notice] The model gateway refused a request that contained your previous step ({names}) and its results, "
    "so that step was removed from this conversation and the refused request is not resent. Effects it had on files "
    "(sources written, previews rendered) may remain: call {check} to see the current state, then continue with "
    "different wording or a different action; do not resend the removed content verbatim."
)


SOURCE_NOTICE = (
    "[Gateway notice] Requests containing your previous source for {sid} were refused by the model gateway twice, "
    "so that source was withdrawn and this conversation restarted. Write {sid} anew from inspect_shot and the storyboard, "
    "with a different code structure; do not reconstruct the withdrawn source from memory."
)


def recover_visual(folder):
    """Edit the saved conversation of a WAF-stopped visual run: drop the refused last turn and tell
    the agent. Returns the removed tool names, or None when there is nothing to recover."""
    folder = Path(folder)
    session_path = folder / "visual-session.json"
    if not session_path.exists():
        return None
    state = json.loads(session_path.read_text())
    failure = state.get("provider_failure") or {}
    if failure.get("category") != "gateway_waf_response":
        return None
    refusals = state.setdefault("gateway_refusals", [])
    if len(refusals) >= MAX_WITHDRAWALS * 4:
        return None  # a whole film's worth of refusals: stop for operator review
    path = Path(failure["history"]) if failure.get("history") else None
    if path is None:  # failures recorded before conversations were labelled
        films = sorted(
            folder.glob("film-shot-*-history.json"), key=lambda f: f.stat().st_mtime
        )
        path = (
            films[-1]
            if state.get("phase") == "film" and films
            else folder
            / (
                "film-history.json"
                if state.get("phase") == "film"
                else "visual-history.json"
            )
        )
    if not path.exists():
        return None
    messages = json.loads(path.read_text())
    while (
        messages
        and messages[-1].get("role") == "assistant"
        and not messages[-1].get("tool_calls")
    ):
        messages.pop()
    start = next(
        (
            i
            for i in range(len(messages) - 1, -1, -1)
            if messages[i].get("role") == "assistant" and messages[i].get("tool_calls")
        ),
        None,
    )
    if start is None:
        return None
    names = sorted(
        {(c.get("function") or {}).get("name") for c in messages[start]["tool_calls"]}
    )
    import hashlib

    # what the step brought into the request: its tool results (call ids differ on every retry)
    content = hashlib.sha256(
        json.dumps(
            [
                m.get("content")
                for m in messages[start + 1 :]
                if m.get("role") == "tool"
            ],
            ensure_ascii=False,
        ).encode()
    ).hexdigest()
    if any(
        r.get("history") == path.name and r.get("content") == content for r in refusals
    ):
        # The same tool results were refused again, so they carry the trigger. For a shot worker that
        # is its own current source (inside inspect_shot): withdraw that source, start the worker over.
        if not path.name.startswith("film-shot-"):
            return None
        sid = path.name[len("film-shot-") : -len("-history.json")]
        director_path = folder / "director-session.json"
        director = (
            json.loads(director_path.read_text()) if director_path.exists() else {}
        )
        component = (director.get("components") or {}).pop(sid, None)
        if not component or any(
            r.get("removed") == ["source:" + sid] for r in refusals
        ):
            return None
        director.setdefault("withdrawn_components", []).append(
            {"shot_id": sid, "component": component, "at": time.time()}
        )
        (director.get("previews") or {}).pop(sid, None)
        _save(director_path, director)
        _save(path, [{"role": "user", "content": SOURCE_NOTICE.format(sid=sid)}])
        refusals.append(
            {
                "history": path.name,
                "removed": ["source:" + sid],
                "content": content,
                "failure": failure,
                "at": time.time(),
            }
        )
        state.pop("provider_failure", None)
        if state.get("status") == "provider_unavailable":
            state["status"] = "producing_film"
        _save(session_path, state)
        return ["source:" + sid]
    check = (
        "inspect_shot"
        if path.name.startswith("film-shot-")
        else ("film_status" if state.get("phase") == "film" else "inspect_visual")
    )
    messages = messages[:start] + [
        {
            "role": "user",
            "content": VISUAL_NOTICE.format(names=", ".join(names), check=check),
        }
    ]
    _save(path, messages)
    refusals.append(
        {
            "history": path.name,
            "removed": names,
            "content": content,
            "failure": failure,
            "at": time.time(),
        }
    )
    state.pop("provider_failure", None)
    if state.get("status") == "provider_unavailable":
        state["status"] = (
            "producing_film"
            if state.get("phase") == "film"
            else (
                "crafting_style_shots"
                if state.get("selected")
                else "selecting_style_shots"
            )
        )
    _save(session_path, state)
    return names


def stopped_visual(folder):
    path = Path(folder) / "visual-session.json"
    return (
        path.exists()
        and (json.loads(path.read_text()).get("provider_failure") or {}).get("category")
        == "gateway_waf_response"
    )
