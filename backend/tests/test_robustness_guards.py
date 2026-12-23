"""Small cases for the guards added on 11-14…11-16. Each one is a bug that actually happened.

The rule from the admin (11-16): a change ships with a case that fails before it. Most of these are one
assertion on a pure function — the index-out-of-range bug that cost a whole topic would have been caught by
the three lines in ``test_a_reviewer_answering_an_index_that_does_not_exist_does_not_crash``.
"""

import os
import time
from types import SimpleNamespace

from services.explainer_video.lab.director.stages.tools.common import compact_attention
from services.explainer_video.lab.director.stages.tools.review import (
    PROVIDER_GIVE_UP,
    provider_exhausted,
    provider_message,
    truncated_message,
)


def test_open_findings_are_one_line_each_not_the_whole_record():
    """11-14 pnp2: admin_attention carried every blocker's full text; one shot's view was 61k characters and
    a single inspect_visual blew the 96k context window."""
    long_blocker = {
        "rule": "must_see:0",
        "seconds": 3.0,
        "evidence": "三秒帧里只见两条交叉蓝色箭头" * 40,
    }
    rows = [
        {
            "shot_id": "s1",
            "kind": "film_review",
            "blockers": [long_blocker, long_blocker],
        }
        for _ in range(12)
    ]
    compact = compact_attention(rows)
    assert len(compact) == 8  # capped
    assert all(len(row["evidence"]) <= 200 for row in compact)
    assert compact[0]["more_blockers"] == 1
    assert compact[0]["rule"] == "must_see:0"


def test_after_three_provider_errors_the_reviewer_stops_being_asked():
    """11-16 average: the reviewer was down, the author retried until the loop-breaker killed the topic."""

    def session(count):
        return SimpleNamespace(
            state={"provider_failure": {"count": count}} if count else {}
        )

    assert not provider_exhausted(session(0))
    assert not provider_exhausted(session(PROVIDER_GIVE_UP - 1))
    assert provider_exhausted(session(PROVIDER_GIVE_UP))
    assert "resume later" in provider_message()


def test_a_truncated_answer_is_a_contract_problem_not_a_provider_outage():
    """11-16 rainbow2: finish_reason=length was reported as "reviewer unavailable" and cost a whole topic."""
    message = truncated_message()
    assert "contract-size" in message and "not a picture problem" in message
    assert "unavailable" not in message


def test_the_film_is_stale_only_when_a_write_is_newer_than_the_render(tmp_path):
    """11-15 soap2 s1: comparing stored identities flagged every shot after a renderer upgrade; the timestamps
    are what actually move."""
    from services.explainer_video.lab.director.stages.review_package import stale_shots

    rendered = tmp_path / "shot-a"
    rendered.mkdir()
    old = time.time() - 600
    os.utime(rendered, (old, old))
    director = SimpleNamespace(
        state={
            "components": {"s1": {"identity": "x"}, "s2": {"identity": "y"}},
            "previews": {
                "s1": {"directory": str(rendered)},
                "s2": {"directory": str(rendered)},
            },
        }
    )
    session = SimpleNamespace(
        director=director,
        state={"versions": {"s1": [{"at": old - 60}], "s2": [{"at": time.time()}]}},
    )
    assert stale_shots(session) == ["s2"]


def test_adopted_current_render_does_not_become_stale(tmp_path):
    from services.explainer_video.lab.director.render.canvas import identity
    from services.explainer_video.lab.director.stages.review_package import stale_shots

    shot = {"id": "s1"}
    source = "rendered component"
    rendered = tmp_path / "shot"
    rendered.mkdir()
    old = time.time() - 600
    os.utime(rendered, (old, old))
    director = SimpleNamespace(
        shot=lambda sid: shot,
        state={
            "components": {"s1": {"source": source}},
            "previews": {
                "s1": {"identity": identity(shot, source), "directory": str(rendered)},
            },
        },
    )
    session = SimpleNamespace(
        director=director,
        state={
            "versions": {
                "s1": [{"at": time.time(), "via": "prototype_adoption"}],
            }
        },
    )
    assert stale_shots(session) == []
    director.state["components"]["s1"]["source"] = "new drawing"
    assert stale_shots(session) == ["s1"]
