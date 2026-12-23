"""Regression tests for Wave 1 framework optimizations."""

from __future__ import annotations

import asyncio
import sqlite3
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def test_sqlite_indexes_and_settings_cache_invalidation(tmp_path, monkeypatch):
    import database

    db_file = tmp_path / "wave1_test.db"
    monkeypatch.setattr(database, "DB_PATH", db_file)
    database.init_db()

    # Verify new secondary indexes exist on high-traffic tables
    with database.get_db() as conn:
        idx_names = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index'"
            ).fetchall()
        }
    expected = {
        "idx_documents_user_created",
        "idx_documents_user_type_status",
        "idx_documents_session",
        "idx_document_hash_user_hash",
        "idx_nodes_user_due",
        "idx_nodes_user_created",
        "idx_sessions_user_created",
        "idx_sessions_user_status",
        "idx_usage_events_user_session",
    }
    assert expected.issubset(idx_names), f"Missing indexes: {expected - idx_names}"

    # Verify settings cache reflects set_setting and out-of-band raw SQL writes
    database.set_setting("default", "llm_model", "model-v1")
    assert database.get_setting("default", "llm_model") == "model-v1"
    database.set_setting("default", "llm_model", "model-v2")
    assert database.get_setting("default", "llm_model") == "model-v2"

    # Simulate direct SQL write bypassing set_setting
    conn = sqlite3.connect(str(db_file))
    try:
        conn.execute(
            "UPDATE settings SET value='model-raw-sql' WHERE user_id='default' AND key='llm_model'"
        )
        conn.commit()
    finally:
        conn.close()
    assert database.get_setting("default", "llm_model") == "model-raw-sql"


def test_openai_llm_client_pool_retry_after_and_stream_retry(monkeypatch):
    from agent_core.llm import openai_llm
    from agent_core.llm.base import StreamChunkEvent, StreamFinishEvent

    # 1. Verify Retry-After is respected
    class _FakeResp:
        headers = {"retry-after": "3.5"}

    class _Fake429(Exception):
        status_code = 429
        response = _FakeResp()

    llm = openai_llm.OpenAILLM(
        model_name="test-model",
        api_key="sk-test",
        base_url="https://example.invalid/v1",
        max_retries=2,
        retry_base_delay=0.01,
    )
    assert llm._compute_retry_delay(1, _Fake429()) == pytest.approx(3.5)

    # 2. Verify stream_think retries transient error before first chunk & closes stream
    attempts = {"count": 0, "closed": 0}

    class _Delta:
        def __init__(self, content):
            self.content = content
            self.tool_calls = None

    class _Choice:
        def __init__(self, content, finish_reason=None):
            self.delta = _Delta(content)
            self.finish_reason = finish_reason

    class _Chunk:
        def __init__(self, content, finish_reason=None):
            self.choices = [_Choice(content, finish_reason)]
            self.usage = None

    class _FakeStream:
        def __init__(self):
            self._items = [_Chunk("hello "), _Chunk("world", "stop")]

        def __aiter__(self):
            return self

        async def __anext__(self):
            if not self._items:
                raise StopAsyncIteration
            return self._items.pop(0)

        async def close(self):
            attempts["closed"] += 1

    class _FakeCompletions:
        async def create(self, **_kw):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise TimeoutError("transient timeout before first chunk")
            return _FakeStream()

    class _FakeChat:
        completions = _FakeCompletions()

    class _FakeAsyncClient:
        chat = _FakeChat()

    monkeypatch.setattr(llm, "_make_async_client", lambda: _FakeAsyncClient())

    async def _collect():
        events = []
        async for ev in llm.stream_think([{"role": "user", "content": "hi"}]):
            events.append(ev)
        return events

    events = asyncio.run(_collect())
    assert attempts["count"] == 2
    assert attempts["closed"] == 1
    chunks = [e for e in events if isinstance(e, StreamChunkEvent)]
    finishes = [e for e in events if isinstance(e, StreamFinishEvent)]
    assert "".join(c.delta for c in chunks) == "hello world"
    assert len(finishes) == 1
    assert finishes[0].response.finish_reason == "stop"
    assert finishes[0].response.metadata.get("attempts") == 2


def test_provider_gateway_stream_error_records_once():
    from services.provider_gateway import (
        ProviderCapabilities,
        ProviderGateway,
        ProviderProfile,
        RetryPolicy,
    )

    gw = ProviderGateway()
    profile = ProviderProfile(
        id="test-llm",
        category="llm",
        model="m1",
        endpoint="https://example.invalid",
        capabilities=ProviderCapabilities(streaming=True),
        retry=RetryPolicy(timeout_seconds=10.0),
    )

    async def _boom_stream():
        yield "chunk-1"
        raise RuntimeError("mid-stream boom")

    wrapped = gw.instrument_async_stream(profile, "stream_think", _boom_stream)

    async def _run():
        with pytest.raises(RuntimeError, match="mid-stream boom"):
            async for _ in wrapped():
                pass

    asyncio.run(_run())
    snap = gw.metrics.snapshot()
    # Must record exactly 1 error event (NOT 1 error + 1 cancelled!)
    assert len(snap["recent"]) == 1
    assert snap["recent"][0]["outcome"] == "error"


def test_daily_course_quick_long_checkpoint_detection(tmp_path):
    from services.daily_courses import agent_videos

    vid = "v_quick_long_ckpt"
    assert not agent_videos.has_checkpoint(tmp_path, vid)

    workdir = tmp_path / vid
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / "quick-plan.json").write_text('{"title":"demo"}', encoding="utf-8")
    assert agent_videos.has_checkpoint(tmp_path, vid)


def test_weclaw_manager_stop_awaits_cancelled_tasks():
    from channels.manager import WeclawChannelManager

    mgr = WeclawChannelManager()
    finished = {"cancelled": False}

    async def _run():
        async def _fake_loop():
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                finished["cancelled"] = True
                raise

        mgr._tasks["u1"] = asyncio.create_task(_fake_loop())
        mgr._stops["u1"] = asyncio.Event()
        await asyncio.sleep(0)
        await mgr.stop()

    asyncio.run(_run())
    assert finished["cancelled"] is True
    assert not mgr._tasks
