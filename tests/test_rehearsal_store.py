"""M5: rehearsal_session / rehearsal_turn in the schema, the in-memory store and the PostgreSQL store."""

from __future__ import annotations

import pytest

from app.adapters.mock_store_speech import InMemoryStore
from app.adapters.pg_schema import ddl_statements
from app.adapters.postgres import Database, PostgresStore
from tests.test_azure_adapters import _FakePool, az_settings

SESSION = {
    "id": "s-1",
    "user_oid": "u-1",
    "persona_id": "AN-1",
    "provider": "realtime",
    "sections": ["Enterprise"],
    "started_at": "2026-11-22T10:00:00+00:00",
}


def turn(idx, role="analyst", **kw):
    return {
        "session_id": "s-1",
        "idx": idx,
        "role": role,
        "text": f"t{idx}",
        "block_id": None,
        "scorecard": None,
        "ts": "2026-11-22T10:00:01+00:00",
        **kw,
    }


def test_ddl_declares_both_tables_with_the_agreed_columns():
    ddl = " ".join(" ".join(ddl_statements(1536)).split())
    for column in ("user_oid text NOT NULL", "persona_id text NOT NULL", "provider text NOT NULL"):
        assert column in ddl
    assert "CREATE TABLE IF NOT EXISTS rehearsal_session" in ddl
    assert "CREATE TABLE IF NOT EXISTS rehearsal_turn" in ddl
    for column in ("sections jsonb", "ended_at timestamptz", "scorecard jsonb", "block_id text", "idx int"):
        assert column in ddl
    assert "UNIQUE (session_id, idx)" in ddl


def test_in_memory_store_round_trips_a_session_and_its_turns_in_order():
    store = InMemoryStore()
    assert store.get_rehearsal_session("s-1") is None
    store.add_rehearsal_session(SESSION)
    store.add_rehearsal_turn(turn(1, "executive", block_id="FQ-001", scorecard={"score": 0.5}))
    store.add_rehearsal_turn(turn(0))
    assert [t["idx"] for t in store.list_rehearsal_turns("s-1")] == [0, 1]
    assert store.list_rehearsal_turns("other") == []
    session = store.get_rehearsal_session("s-1")
    assert session["ended_at"] is None and session["sections"] == ["Enterprise"]
    assert store.end_rehearsal_session("s-1", "2026-11-22T10:05:00+00:00") is True
    assert store.get_rehearsal_session("s-1")["ended_at"] == "2026-11-22T10:05:00+00:00"
    assert store.end_rehearsal_session("nope", "x") is False


def test_in_memory_store_returns_copies():
    store = InMemoryStore()
    store.add_rehearsal_session(SESSION)
    store.add_rehearsal_turn(turn(0, scorecard={"score": 1.0}))
    store.get_rehearsal_session("s-1")["sections"].append("X")
    store.list_rehearsal_turns("s-1")[0]["scorecard"]["score"] = 0.0
    assert store.get_rehearsal_session("s-1")["sections"] == ["Enterprise"]
    assert store.list_rehearsal_turns("s-1")[0]["scorecard"]["score"] == 1.0


def test_postgres_store_writes_sessions_and_turns():
    pool = _FakePool()
    store = PostgresStore(az_settings(), Database(az_settings(), pool))
    store.add_rehearsal_session(SESSION)
    store.add_rehearsal_turn(turn(0, "executive", block_id="FQ-001", scorecard={"score": 1.0}))
    store.end_rehearsal_session("s-1", "2026-11-22T10:05:00+00:00")
    store.get_rehearsal_session("s-1")
    store.list_rehearsal_turns("s-1")
    sql = [s for s, _ in pool.conn.statements]
    assert any(s.startswith("INSERT INTO rehearsal_session") for s in sql)
    assert any(s.startswith("UPDATE rehearsal_session SET ended_at") for s in sql)
    assert any(s.startswith("SELECT") and "FROM rehearsal_turn" in s and "ORDER BY idx" in s for s in sql)
    insert = next(p for s, p in pool.conn.statements if s.startswith("INSERT INTO rehearsal_turn"))
    assert insert[:4] == ["s-1", 0, "executive", "t0"] and insert[4] == "FQ-001"


def test_rehearsal_tables_are_created_once_before_first_use_under_an_advisory_lock():
    pool = _FakePool()
    store = PostgresStore(az_settings(), Database(az_settings(), pool))
    store.add_rehearsal_session(SESSION)
    store.add_rehearsal_turn(turn(0))
    store.list_rehearsal_turns("s-1")
    sql = [s for s, _ in pool.conn.statements]
    creates = [i for i, s in enumerate(sql) if s.startswith("CREATE TABLE IF NOT EXISTS rehearsal_")]
    assert len(creates) == 2
    assert sql[creates[0] - 1].startswith("SELECT pg_advisory_xact_lock")
    assert creates[1] < next(i for i, s in enumerate(sql) if s.startswith("INSERT INTO rehearsal_session"))


def test_concurrent_first_uses_create_the_tables_once():
    from concurrent.futures import ThreadPoolExecutor

    pool = _FakePool()
    store = PostgresStore(az_settings(), Database(az_settings(), pool))
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda _: store.get_rehearsal_session("s-1"), range(8)))
    creates = [s for s, _ in pool.conn.statements if s.startswith("CREATE TABLE IF NOT EXISTS rehearsal_")]
    assert len(creates) == 2


def test_a_failed_creation_is_retried_on_the_next_use():
    pool = _FakePool()
    store = PostgresStore(az_settings(), Database(az_settings(), pool))
    real = pool.conn.execute
    failing = [True]

    def flaky(sql, params=None):
        if failing and " ".join(sql.split()).startswith("CREATE TABLE IF NOT EXISTS rehearsal_session"):
            raise ValueError("boom")
        return real(sql, params)

    pool.conn.execute = flaky
    with pytest.raises(ValueError):
        store.get_rehearsal_session("s-1")
    failing.clear()
    store.get_rehearsal_session("s-1")
    assert any(s.startswith("SELECT") and "FROM rehearsal_session" in s for s, _ in pool.conn.statements)
    assert sum(s.startswith("CREATE TABLE IF NOT EXISTS rehearsal_") for s, _ in pool.conn.statements) == 2
