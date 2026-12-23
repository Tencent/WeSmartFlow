"""Measure recorded video requests by stage without making model calls."""

import argparse
from collections import defaultdict
import json
from pathlib import Path

from services.pricing import normalize_usage

from .core.context import request_metrics, view_shot_history


def replay(folder):
    totals = defaultdict(
        lambda: {
            "requests": 0,
            "saved_usage": 0,
            "rejected": 0,
            "estimated_text_before": 0,
            "estimated_text_after": 0,
            "provider_input": 0,
            "provider_cached": 0,
            "provider_output": 0,
            "recorded_images": 0,
            "requests_with_recorded_images": 0,
        }
    )
    files = sorted(
        file
        for family in ("editorial", "visual", "sound-review")
        for file in folder.rglob(f"{family}*-input-*.json")
    )
    legacy_matches = {}
    for directory in {
        path.parent for path in files if path.name.startswith("editorial-")
    }:
        # Historical editorial traces stamped the response after each serialized call.
        for family in ("editorial", "editorial-review"):
            events = sorted(
                (path.stem.rsplit("-", 1)[-1], path)
                for direction in ("input", "response")
                for path in directory.glob(f"{family}-{direction}-*.json")
            )
            waiting = None
            for _, path in events:
                if path.name.startswith(f"{family}-input-"):
                    waiting = path
                elif waiting is not None:
                    if family == "editorial":
                        legacy_matches[waiting] = path
                    waiting = None
    for path in files:
        request = json.loads(path.read_text(encoding="utf-8"))
        messages = request.get("messages") or [
            {"role": "user", "content": request.get("prompt") or ""}
        ]
        tools = request.get("tools") or []
        names = {row["function"]["name"] for row in tools}
        context = request.get("context") or {}
        stage = context.get("stage")
        if not stage:
            stage = (
                "shot"
                if "inspect_shot" in names
                else "storyboard"
                if "write_storyboard" in names
                else path.name.split("-input-")[0]
            )
        usage_path = path.with_name(path.name.replace("-input-", "-response-", 1))
        if not usage_path.is_file():
            usage_path = legacy_matches.get(path, usage_path)
        row = totals[stage]
        row["requests"] += 1
        row["rejected"] += context.get("accepted") is False
        if "images" in context:
            row["recorded_images"] += context["images"]
            row["requests_with_recorded_images"] += 1
        if usage_path.is_file():
            usage = json.loads(usage_path.read_text(encoding="utf-8"))
            usage = normalize_usage(
                (usage.get("context") or {}).get("usage") or usage.get("usage")
            )
            if usage.get("prompt_tokens"):
                row["saved_usage"] += 1
                row["provider_input"] += usage["prompt_tokens"]
                row["provider_cached"] += usage["cached_tokens"]
                row["provider_output"] += usage["completion_tokens"]
        after = messages
        if stage == "shot":
            after = view_shot_history(
                messages, calculation_reference=lambda _: "0" * 64
            )
        for key, view in (("before", messages), ("after", after)):
            estimate = request_metrics(stage, path.stem, view, tools)
            row[f"estimated_text_{key}"] += (
                sum(estimate["estimated_message_tokens"].values())
                + estimate["estimated_tool_tokens"]
            )
    return dict(totals)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "folder", type=Path, help="Video agent folder or directory containing runs"
    )
    args = parser.parse_args()
    if not args.folder.is_dir():
        parser.error("folder must exist")
    print(json.dumps(replay(args.folder), ensure_ascii=False, indent=2, sort_keys=True))
