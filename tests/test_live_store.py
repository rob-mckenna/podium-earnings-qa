"""M6 S2: live_session / live_event / selection_audit in the schema and both stores, their retention (#59) and
what the pipeline logs when a write fails (#59: error type names and counts only)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

import pytest

from app import retention
from app.adapters.mock_store_speech import InMemoryStore
from app.adapters.pg_schema import LIVE_DDL
from app.adapters.postgres import LIVE_LOCK_KEY, REHEARSAL_LOCK_KEY, Database, PostgresStore
from tests.live_fakes import IR_OID, FakeRetrieve, Speaker, new_session
from tests.test_azure_adapters import _FakePool, az_settings

NOW = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)
SECRET = "Contoso secret live transcript text"


def iso(days_ago: float) -> str:
    return (NOW - timedelta(days=days_ago)).isoformat()


def live_session(sid: str = "L-1", days_ago: float = 0) -> dict:
    return {
        "id": sid,
        "created_at": iso(days_ago),
        "status": "created",
        "source": "script",
        "script_id": "SIM-A",
        "speed": 1,
        "gate": "ir",
        "retriever": "search",
        "created_by_oid": IR_OID,
        "created_by_role": "IR",
    }


def event(sid: str, seq: int, exec_seq: int | None = None, days_ago: float = 0) -> dict:
    return {
        "session_id": sid,
        "seq": seq,
        "exec_seq": exec_seq,
        "ts": iso(days_ago),
        "type": "transcript.final",
        "data": {"text": SECRET},
    }


def audit(sid: str, days_ago: float = 0) -> dict:
    return {
        "ts": iso(days_ago),
        "session_id": sid,
        "question_id": "Q-1",
        "part": 0,
        "proposed_block_id": "FQ-001",
        "proposed_confidence": 0.9,
        "selected_block_id": "FQ-001",
        "action": "confirm",
        "source": "podium",
        "gate": "ir",
        "display_id": 1,
        "actor_oid": IR_OID,
        "actor_name": "IR Demo",
        "actor_role": "IR",
        "latency_ms": 1200,
    }


def populate(store, sid: str, days_ago: float) -> None:
    store.add_live_session(live_session(sid, days_ago))
    for seq in (1, 2, 3):
        store.add_live_event(event(sid, seq, days_ago=days_ago))
    store.add_selection_audit(audit(sid, days_ago))


# ---------------------------------------------------------------- schema


def test_ddl_declares_the_three_live_tables_with_the_agreed_columns():
    ddl = " ".join(" ".join(LIVE_DDL).split())
    for table in ("live_session", "live_event", "selection_audit"):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in ddl
    for column in (
        "created_at timestamptz NOT NULL",
        "started_at timestamptz",
        "ended_at timestamptz",
        "ended_reason text",
        "created_by_oid text NOT NULL",
        "exec_seq int",
        "data jsonb NOT NULL",
        "actor_oid text NOT NULL",
        "latency_ms int",
    ):
        assert column in ddl, column
    assert "CHECK (status IN ('created', 'running', 'stopped', 'ended'))" in ddl
    assert "CHECK (action IN ('confirm', 'override', 'clear', 'offline'))" in ddl
    assert "UNIQUE (session_id, seq)" in ddl
    assert "REFERENCES live_session (id) ON DELETE CASCADE" in ddl


# ---------------------------------------------------------------- in-memory store


def test_in_memory_store_round_trips_sessions_events_and_audit_rows():
    store = InMemoryStore()
    assert store.get_live_session("L-1") is None
    store.add_live_session(live_session())
    store.update_live_session("L-1", {"status": "running", "started_at": iso(0)})
    store.add_live_event(event("L-1", 2, exec_seq=1))
    store.add_live_event(event("L-1", 1))
    store.add_selection_audit(audit("L-1"))
    row = store.get_live_session("L-1")
    assert row["status"] == "running" and row["ended_at"] is None and row["ended_reason"] is None
    assert [(e["seq"], e["exec_seq"]) for e in store.list_live_events("L-1")] == [(1, None), (2, 1)]
    assert store.list_live_events("other") == []
    assert store.list_selection_audit("L-1")[0]["actor_oid"] == IR_OID
    store.list_live_events("L-1")[0]["data"]["text"] = "changed"
    assert store.list_live_events("L-1")[0]["data"]["text"] == SECRET


def test_in_memory_purge_deletes_old_live_sessions_with_their_events_and_audit_rows():
    store = InMemoryStore()
    populate(store, "L-old", 91)
    populate(store, "L-new", 10)
    counts = retention.purge_expired(store, 90, now=NOW)
    assert (counts["live_session"], counts["live_event"], counts["selection_audit"]) == (1, 3, 1)
    assert store.get_live_session("L-old") is None and store.list_live_events("L-old") == []
    assert store.list_selection_audit("L-old") == []
    assert len(store.list_live_events("L-new")) == 3 and store.get_live_session("L-new")


def test_retention_logs_live_counts_only(caplog):
    store = InMemoryStore()
    populate(store, "L-old", 120)
    with caplog.at_level(logging.DEBUG, logger="app"):
        retention.purge_expired(store, 90, now=NOW)
    assert "live_session=1" in caplog.text and "live_event=3" in caplog.text
    assert "selection_audit=1" in caplog.text
    assert SECRET not in caplog.text and "L-old" not in caplog.text and IR_OID not in caplog.text


# ---------------------------------------------------------------- PostgreSQL store


def test_postgres_store_writes_and_reads_live_rows():
    pool = _FakePool()
    store = PostgresStore(az_settings(), Database(az_settings(), pool))
    store.add_live_session(live_session())
    store.update_live_session("L-1", {"status": "ended", "ended_at": iso(0), "ended_reason": "stopped"})
    store.add_live_event(event("L-1", 1, exec_seq=1))
    store.add_selection_audit(audit("L-1"))
    store.get_live_session("L-1")
    store.list_live_events("L-1")
    store.list_selection_audit("L-1")
    sql = [s for s, _ in pool.conn.statements]
    assert any(s.startswith("INSERT INTO live_session") for s in sql)
    update = next((s, p) for s, p in pool.conn.statements if s.startswith("UPDATE live_session SET"))
    assert update[0] == "UPDATE live_session SET status = %s, ended_at = %s, ended_reason = %s WHERE id = %s"
    assert update[1] == ["ended", iso(0), "stopped", "L-1"]
    insert = next(p for s, p in pool.conn.statements if s.startswith("INSERT INTO live_event"))
    assert insert[:5] == ["L-1", 1, 1, iso(0), "transcript.final"]
    assert any(s.startswith("INSERT INTO selection_audit") for s in sql)
    assert any("FROM live_event" in s and "ORDER BY seq" in s for s in sql)


def test_postgres_live_update_rejects_unknown_columns():
    store = PostgresStore(az_settings(), Database(az_settings(), _FakePool()))
    with pytest.raises(ValueError):
        store.update_live_session("L-1", {"status; DROP TABLE live_event": "x"})


def test_live_tables_are_created_once_before_first_use_under_their_own_advisory_lock():
    pool = _FakePool()
    store = PostgresStore(az_settings(), Database(az_settings(), pool))
    store.add_live_session(live_session())
    store.add_live_event(event("L-1", 1))
    store.list_live_events("L-1")
    statements = pool.conn.statements
    sql = [s for s, _ in statements]
    creates = [i for i, s in enumerate(sql) if s.startswith("CREATE TABLE IF NOT EXISTS")]
    assert [sql[i].split()[5] for i in creates] == ["live_session", "live_event", "selection_audit"]
    lock = statements[creates[0] - 1]
    assert lock[0].startswith("SELECT pg_advisory_xact_lock") and lock[1] == [LIVE_LOCK_KEY]
    assert LIVE_LOCK_KEY != REHEARSAL_LOCK_KEY
    assert creates[-1] < next(i for i, s in enumerate(sql) if s.startswith("INSERT INTO live_session"))


# ---------------------------------------------------------------- #59: write failures


class _FailingStore(InMemoryStore):
    def add_live_event(self, record):
        raise RuntimeError(f"insert failed: {record['data']}")

    def add_selection_audit(self, record):
        raise ConnectionError(f"audit failed for {record['actor_oid']}")

    def update_live_session(self, session_id, fields):
        raise TimeoutError(f"update failed for {session_id}")


def test_live_write_failures_log_table_type_and_count_only_and_never_stop_the_session(caplog):
    store = _FailingStore()
    retrieve = FakeRetrieve([("FQ-001", 0.9)])
    session, collector, clock, _ = new_session(retrieve=retrieve, store=store)
    with caplog.at_level(logging.DEBUG):
        session.start()
        speaker = Speaker(session, clock)
        speaker.say(f"{SECRET} - what is the EPS range?")
        speaker.pause()
        assert session.select("IR", IR_OID, "IR Demo", "Q-1", 0, None, "confirm") == 1
        session.stop()
    assert "exec.display" in collector.types("exec"), "a failed write never stops the broadcast"
    assert (
        "RuntimeError" in caplog.text and "ConnectionError" in caplog.text and "TimeoutError" in caplog.text
    )
    assert "live_event" in caplog.text and "selection_audit" in caplog.text and "live_session" in caplog.text
    assert SECRET not in caplog.text and IR_OID not in caplog.text and session.id not in caplog.text
    assert "EPS" not in caplog.text
    assert session.write_failures["live_event"] >= 5 and session.write_failures["selection_audit"] == 1
