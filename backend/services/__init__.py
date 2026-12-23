"""Lazy service exports (PEP 562) so offline workers/RLVR don't pull web/DB deps."""

from __future__ import annotations

import importlib
from typing import Any

_LAZY_MAP: dict[str, tuple[str, str]] = {
    "TutorService": (".tutor_service", "TutorService"),
    "ExtractService": (".extract_service", "ExtractService"),
    "MemoryService": (".memory_service", "MemoryService"),
    "QuizService": (".quiz_service", "QuizService"),
    "DailyBriefService": (".daily_brief_service", "DailyBriefService"),
    "DailyPlanService": (".daily_plan_service", "DailyPlanService"),
    "UserService": (".user_service", "UserService"),
    "NodeService": (".node_service", "NodeService"),
    "DocumentService": (".document_service", "DocumentService"),
    "get_llm": (".llm_factory", "get_llm"),
}

__all__ = list(_LAZY_MAP.keys())


def __getattr__(name: str) -> Any:
    if name in _LAZY_MAP:
        mod_path, attr = _LAZY_MAP[name]
        mod = importlib.import_module(mod_path, __name__)
        val = getattr(mod, attr)
        globals()[name] = val
        return val
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
