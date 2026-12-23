"""Per-run production limits (film length, shot count).

Stored in each run's editorial session when it starts and carried to the
visual stage, so changing the default for new runs never invalidates films
made under the earlier limits (they stay revisable from the admin page).
Defaults 120–150 s across four to five shots. Override for a different brief
with EXPLAINER_FILM_SECONDS and EXPLAINER_FILM_SHOTS.

The number we give the author and the number the program enforces are deliberately different (admin 11-11):
we ask for 90–150 s, and only reject above 180 s. Telling the author the hard cap made every draft sit right at the
edge (153 s vs 150 s), and patches that shaved a few seconds still failed the next check.
"""

import os

LEGACY = {"film_seconds": [120, 180], "shots": [5, 24]}

# 系统硬上限（管理员 11-11）：作者被告知 90–150 s，程序只在超过 180 s 时才拒绝。
# 两个数字分开，草稿不会再卡在 150 s 的边界上（153 s vs 150 s 那种）。
FILM_HARD_MAX = float(os.getenv("EXPLAINER_FILM_SECONDS_MAX", "180"))


def _pair(env, default):
    raw = os.getenv(env)
    if not raw:
        return list(default)
    low, high = (float(x) for x in raw.split(","))
    return [
        int(low) if low.is_integer() else low,
        int(high) if high.is_integer() else high,
    ]


def defaults():
    return {
        "film_seconds": _pair("EXPLAINER_FILM_SECONDS", (120, 150)),
        "shots": _pair("EXPLAINER_FILM_SHOTS", (4, 5)),
        # A reviewed brief (genre, core question, must-cover points) before any script.
        "brief_required": os.getenv("EXPLAINER_REQUIRE_BRIEF", "1") != "0",
        # Each shot as timed picture states (beats) instead of start/end/must_see free text (11-10, admin).
        "beats_required": os.getenv("EXPLAINER_REQUIRE_BEATS", "1") != "0",
        "beat_invariants_required": os.getenv("EXPLAINER_REQUIRE_BEAT_INVARIANTS", "1")
        != "0",
        "teaching_model_required": os.getenv("EXPLAINER_REQUIRE_TEACHING_MODEL", "1")
        != "0",
    }


def limits(state):
    """The limits a run was started with (runs from before this setting: legacy)."""
    return (state or {}).get("production") or LEGACY


def hard_film_seconds(limits):
    """The range the program actually rejects outside of: the asked lower bound, the system cap above it."""
    low, high = (limits or LEGACY)["film_seconds"]
    return low, max(high, FILM_HARD_MAX)
