"""Model-facing context views over saved production evidence."""

import json
import re

from agent_core.context.assemble import DEFAULT_OUTPUT_RESERVE
from agent_core.memory.base import estimate_tokens, estimate_tools
from agent_core.runtime.budget import BudgetExceeded

from .... import VideoError
from ....common import _save, digest

CONTEXT_WINDOW = 96_000
# Reserve per attached image until provider usage gives us a calibrated estimate.
IMAGE_TOKEN_ESTIMATE = 1024


class ContextBudgetExceeded(BudgetExceeded, VideoError):
    """A budget stop for tool loops and a production error for direct reviews."""


def prepare_request(
    folder,
    family,
    request_id,
    stage,
    messages,
    config=None,
    *,
    tools=None,
    shot_id=None,
    dependencies=None,
    saved_messages=None,
    tool_choice=None,
    log_fields=None,
):
    """Log and bound the final request, after projecting history and selecting frames."""
    context = request_metrics(stage, request_id, messages, tools, shot_id=shot_id)
    text_tokens = (
        sum(context["estimated_message_tokens"].values())
        + context["estimated_tool_tokens"]
    )
    image_tokens = context["images"] * IMAGE_TOKEN_ESTIMATE
    available = CONTEXT_WINDOW - text_tokens - image_tokens
    config = dict(config or {})
    requested = config.get("max_tokens")
    minimum_output = (
        min(requested, DEFAULT_OUTPUT_RESERVE) if requested else DEFAULT_OUTPUT_RESERVE
    )
    accepted = available >= minimum_output
    if accepted and requested and requested > available:
        config["max_tokens"] = available
    context.update(
        dependencies=dependencies or {},
        window=CONTEXT_WINDOW,
        estimated_image_tokens=image_tokens,
        output_tokens_requested=requested,
        output_tokens_allowed=config.get("max_tokens") if accepted else None,
        accepted=accepted,
    )
    _save(
        folder / f"{family}-input-{request_id}.json",
        {
            **(log_fields or {}),
            "messages": messages if saved_messages is None else saved_messages,
            "tools": tools,
            "config": config,
            "context": context,
            "tool_choice": tool_choice,
        },
    )
    if not accepted:
        raise ContextBudgetExceeded(
            "context_window",
            f"{stage} input estimate {text_tokens + image_tokens} plus minimum output "
            f"{minimum_output} exceeds the {CONTEXT_WINDOW} token window",
        )
    return context, config


def stage_dependencies(editorial, visual=None, director=None, *, shot_id=None):
    """Use the keys that already bind reviewed production artifacts."""
    visual = visual or {}
    director = director or {}
    binding = visual.get("binding_parts") or {}
    board = visual.get("storyboard")
    dependencies = {
        "story_key": editorial.get("story_key")
        or binding.get("editorial_key")
        or director.get("story_key"),
        "storyboard_key": digest({"board": board, "binding": visual.get("binding")})
        if board
        else None,
    }
    if shot_id:
        dependencies["shot_identity"] = (
            (director.get("components") or {}).get(shot_id) or {}
        ).get("identity")
    elif director.get("components"):
        dependencies["shot_identities"] = {
            sid: row["identity"]
            for sid, row in sorted(director["components"].items())
            if row.get("identity")
        }
    return {name: value for name, value in dependencies.items() if value}


def course_material_index(task):
    if not task:
        return None
    return {
        **{
            key: task[key]
            for key in (
                "topic",
                "summary",
                "knowledge_point",
                "outline",
                "math_problem",
            )
            if key in task
        },
        "cards": [
            {
                "index": index,
                "title": card.get("title"),
                "images": len(
                    card.get("images") or ([card["image"]] if card.get("image") else [])
                ),
            }
            for index, card in enumerate(task.get("cards") or [], 1)
        ],
        "read": "Use read_course_card(index) for exact card text, including formulas and supporting material.",
    }


def read_course_card(task, index):
    cards = (task or {}).get("cards") or []
    if type(index) is not int or not 1 <= index <= len(cards):
        raise VideoError(
            f"Unknown course card index. Available indices: 1–{len(cards)}"
        )
    return {
        "index": index,
        **{key: value for key, value in cards[index - 1].items() if key != "index"},
    }


def save_calculation_evidence(folder, shot_id, source_digest, rows, checks):
    evidence = {
        "shot_id": shot_id,
        "source_digest": source_digest,
        "samples": rows,
        "checks": checks,
    }
    key = digest(evidence)
    directory = folder / "context-evidence"
    directory.mkdir(exist_ok=True)
    path = directory / f"calculation-{key}.json"
    if not path.is_file():
        _save(path, evidence)
    return key


def _compact_value(value):
    if isinstance(value, list):
        if len(value) > 4 or any(isinstance(element, list) for element in value):
            return {
                "length": len(value),
                "head": [
                    {"length": len(element)} if isinstance(element, list) else element
                    for element in value[:4]
                ],
            }
    return value


def calculation_summary(rows):
    selected = rows if len(rows) < 3 else [rows[0], rows[-1]]
    return [
        {
            "seconds": row["seconds"],
            "id": row["id"],
            "values": {
                name: _compact_value(value) for name, value in row["values"].items()
            },
        }
        for row in selected
    ]


def project_calculation_result(result, evidence_id):
    rows = result["samples"]
    return {
        **result,
        "samples": calculation_summary(rows),
        "sample_count": len(rows),
        "evidence_id": evidence_id,
        "internal_checks": [
            {"id": rid, "status": "passed"}
            for rid in sorted(
                {row["id"] for row in result.get("internal_checks") or []}
            )
        ],
    }


def read_calculation_evidence(
    folder,
    shot_id,
    evidence_id,
    node,
    sample_offset=0,
    element_offset=0,
    element_path=None,
):
    if not isinstance(evidence_id, str) or not re.fullmatch(
        r"[a-f0-9]{64}", evidence_id
    ):
        raise VideoError("Use an evidence_id returned by write_calculation")
    element_path = [] if element_path is None else element_path
    if not isinstance(element_path, list) or any(
        type(offset) is not int or offset < 0
        for offset in (sample_offset, element_offset, *element_path)
    ):
        raise VideoError("Evidence offsets must be nonnegative integers")
    path = folder / "context-evidence" / f"calculation-{evidence_id}.json"
    try:
        evidence = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise VideoError(
            "Calculation evidence is unavailable. Call write_calculation to refresh it."
        ) from error
    if evidence["shot_id"] != shot_id:
        raise VideoError("Calculation evidence belongs to another shot")
    rows = evidence["samples"]
    page = rows[sample_offset : sample_offset + 3]
    if not page:
        raise VideoError(f"Sample offset exceeds the {len(rows)} available samples")
    samples = []
    for row in page:
        if node not in row["values"]:
            raise VideoError(f"Unknown calculation node {node!r} at {row['seconds']}s")
        value = row["values"][node]
        for index in element_path:
            if not isinstance(value, list) or index >= len(value):
                raise VideoError(
                    f"Element path is unavailable in {node!r} at {row['seconds']}s"
                )
            value = value[index]
        item = {
            "seconds": row["seconds"],
            "dependencies": row["dependencies"].get(node, []),
        }
        if isinstance(value, list):
            end = element_offset + 8
            item.update(
                value=[
                    {"length": len(element)} if isinstance(element, list) else element
                    for element in value[element_offset:end]
                ],
                elements=len(value),
                next_element_offset=end if end < len(value) else None,
            )
        else:
            item["value"] = value
        samples.append(item)
    return {
        "source_digest": evidence["source_digest"],
        "node": node,
        "samples": samples,
        "sample_count": len(rows),
        "next_sample_offset": sample_offset + len(page)
        if sample_offset + len(page) < len(rows)
        else None,
    }


def view_shot_history(messages, *, calculation_reference=None):
    """Shorten superseded previews within a single shot conversation."""
    calls = {
        call["id"]: (call.get("function") or {}).get("name")
        for message in messages
        for call in message.get("tool_calls") or []
        if isinstance(call, dict) and call.get("id")
    }
    projected = list(messages)
    has_newer_preview = False
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        name = calls.get(message.get("tool_call_id"))
        if message.get("role") != "tool" or name not in (
            "render_preview",
            "write_calculation",
        ):
            continue
        try:
            preview = json.loads(message.get("content") or "")
        except (TypeError, ValueError):
            continue
        if not isinstance(preview, dict) or not preview.get("ok"):
            continue
        if name == "write_calculation":
            if (
                calculation_reference
                and preview.get("samples")
                and not preview.get("evidence_id")
            ):
                summary = project_calculation_result(
                    preview, calculation_reference(preview)
                )
                body = json.dumps(summary, ensure_ascii=False, separators=(",", ":"))
                if len(body) < len(message["content"]):
                    projected[index] = {**message, "content": body}
            continue
        if not preview.get("identity"):
            continue
        if has_newer_preview and not (
            preview.get("planning_return") or preview.get("planning_conflicts")
        ):
            summary = {
                key: preview[key]
                for key in (
                    "ok",
                    "identity",
                    "version",
                    "technical_pass",
                    "check_status",
                    "contact",
                )
                if key in preview
            }
            summary["finding_types"] = sorted(
                {
                    issue["kind"]
                    for issue in preview.get("layout_issues") or []
                    if isinstance(issue, dict) and isinstance(issue.get("kind"), str)
                }
            )
            summary["note"] = (
                "Superseded preview. See the latest preview for current measurements."
            )
            body = json.dumps(summary, ensure_ascii=False, separators=(",", ":"))
            if len(body) < len(message["content"]):
                projected[index] = {**message, "content": body}
        has_newer_preview = True
    return projected


def view_editorial_history(messages, facts, unrecorded_sources):
    """Keep the latest read and passages for which evidence is still being collected."""
    facts_by_source = {}
    for fact_id, fact in facts.items():
        if (source_id := fact.get("source_id")) and fact.get("quote"):
            facts_by_source.setdefault(source_id, []).append((fact_id, fact["quote"]))
    if not facts_by_source:
        return messages
    read_calls = {
        call["id"]
        for message in messages
        for call in message.get("tool_calls") or []
        if isinstance(call, dict)
        and call.get("id")
        and (call.get("function") or {}).get("name") == "read_source"
    }
    projected = list(messages)
    seen_latest = False
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        if (
            message.get("role") != "tool"
            or message.get("tool_call_id") not in read_calls
        ):
            continue
        try:
            passage = json.loads(message.get("content") or "")
        except (TypeError, ValueError):
            continue
        if not isinstance(passage, dict) or not passage.get("text"):
            continue
        source_id = passage.get("source_id")
        recorded = [
            fact_id
            for fact_id, quote in facts_by_source.get(source_id, [])
            if quote in passage["text"]
        ]
        if seen_latest and recorded and source_id not in unrecorded_sources:
            summary = {
                key: passage[key]
                for key in ("ok", "source_id", "url", "offset", "total_chars")
                if key in passage
            }
            summary["recorded_facts"] = recorded
            summary["note"] = (
                "Earlier passage archived. Read this source_id and offset again for the original text."
            )
            body = json.dumps(summary, ensure_ascii=False, separators=(",", ":"))
            if len(body) < len(message["content"]):
                projected[index] = {**message, "content": body}
        seen_latest = True
    return projected


def request_metrics(stage, request_id, messages, tools=None, *, shot_id=None):
    counts = {}
    images = 0
    for message in messages:
        category = message["role"]
        counts[category] = counts.get(category, 0) + estimate_tokens([message])
        if isinstance(message.get("content"), list):
            images += sum(
                part.get("type") == "image_url"
                for part in message["content"]
                if isinstance(part, dict)
            )
    return {
        "schema": 1,
        "stage": stage,
        "request_id": str(request_id),
        "shot_id": shot_id,
        "estimated_message_tokens": counts,
        "estimated_tool_tokens": estimate_tools(tools),
        "images": images,
    }


def response_metrics(request, response):
    from services.pricing import normalize_usage

    raw_usage = response.usage or {}
    usage = normalize_usage(raw_usage)
    if isinstance(raw_usage.get("cost_usd"), (float, int)):
        usage["cost_usd"] = raw_usage["cost_usd"]
    return {**request, "usage": usage, "finish_reason": response.finish_reason}
