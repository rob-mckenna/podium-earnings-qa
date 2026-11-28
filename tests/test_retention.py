"""#34 L3 and #53: practice, rehearsal and match_log rows are purged after ATTEMPT_RETENTION_DAYS (default 30
days for the demo; production retention is set by the customer's IR/Legal)."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import ValidationError

from app import retention
from app.adapters.mock_store_speech import InMemoryStore
from app.adapters.postgres import Database, PostgresStore
from app.config import Settings
from tests.conftest import make_settings
from tests.test_azure_adapters import _FakePool, az_settings

NOW = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)
SECRET = "Contoso secret transcript text"
OID = "oid-retention-user"


def iso(days_ago: float) -> str:
    return (NOW - timedelta(days=days_ago)).isoformat()


def attempt(days_ago: float, block_id: str = "FQ-001") -> dict:
    return {
        "ts": iso(days_ago),
        "user_oid": OID,
        "block_id": block_id,
        "input_mode": "text",
        "answer_text": SECRET,
        "verdicts": [],
        "score": 1.0,
        "coaching": [],
    }


def add_session(store: InMemoryStore, sid: str, days_ago: float, ended: bool = True) -> None:
    store.add_rehearsal_session(
        {
            "id": sid,
            "user_oid": OID,
            "persona_id": "AN-1",
            "provider": "realtime",
            "sections": ["Enterprise"],
            "started_at": iso(days_ago),
        }
    )
    for idx in range(2):
        store.add_rehearsal_turn(
            {
                "session_id": sid,
                "idx": idx,
                "role": "executive",
                "text": SECRET,
                "block_id": None,
                "scorecard": None,
                "ts": iso(days_ago),
            }
        )
    if ended:
        store.end_rehearsal_session(sid, iso(days_ago))


def log_match(store: InMemoryStore, days_ago: float, mode: str, question: str = SECRET) -> None:
    store.log_match(
        {
            "ts": iso(days_ago),
            "mode": mode,
            "session_id": f"s-{mode}",
            "question": question,
            "sub_index": 0,
            "retriever": "search",
            "result_block_id": "FQ-001",
            "abstained": False,
            "rule_id": None,
            "confidence": 0.9,
            "candidates": [],
            "timings": {},
        }
    )


# ---------------------------------------------------------------- setting validation


def test_retention_defaults_to_30_days():
    assert make_settings().attempt_retention_days == 30


def test_retention_default_agrees_across_config_env_example_infra_and_settings_table():
    """#34 L3 (Rob): config default, .env.example, infra app setting and the §8 table all say 30."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    default = Settings.model_fields["attempt_retention_days"].default
    env = re.search(
        r"^ATTEMPT_RETENTION_DAYS=(\d+)$", (root / ".env.example").read_text(encoding="utf-8"), re.M
    )
    tf = re.search(
        r'^\s*ATTEMPT_RETENTION_DAYS\s*=\s*"(\d+)"',
        (root / "infra" / "app.tf").read_text(encoding="utf-8"),
        re.M,
    )
    table = re.search(
        r"^\| `ATTEMPT_RETENTION_DAYS` \| `(\d+)` \|",
        (root / "SQUAD_BOOTSTRAP.md").read_text(encoding="utf-8"),
        re.M,
    )
    assert (default, int(env[1]), int(tf[1]), int(table[1])) == (30, 30, 30, 30)


def test_retention_is_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("ATTEMPT_RETENTION_DAYS", "45")
    assert Settings(_env_file=None).attempt_retention_days == 45


@pytest.mark.parametrize("bad", ["0", "-1", "1.5", "90.0", "abc", "", "true", 0, -5, 2.5, True])
def test_invalid_retention_fails_with_a_clear_error(monkeypatch, bad):
    with pytest.raises(ValidationError, match="ATTEMPT_RETENTION_DAYS"):
        make_settings(attempt_retention_days=bad)


def test_invalid_retention_from_the_environment_fails_startup(monkeypatch):
    monkeypatch.setenv("ATTEMPT_RETENTION_DAYS", "zero")
    with pytest.raises(ValidationError, match="ATTEMPT_RETENTION_DAYS"):
        Settings(_env_file=None)


# ---------------------------------------------------------------- in-memory purge


def test_old_attempts_are_purged_and_recent_ones_kept():
    store = InMemoryStore()
    store.add_attempt(attempt(120, "FQ-OLD"))
    store.add_attempt(attempt(91, "FQ-OLD"))
    store.add_attempt(attempt(89, "FQ-NEW"))
    store.add_attempt(attempt(0, "FQ-NEW"))
    counts = retention.purge_expired(store, 90, now=NOW)
    assert counts["practice_attempt"] == 2
    assert [a["block_id"] for a in store.list_attempts(OID)] == ["FQ-NEW", "FQ-NEW"]


def test_boundary_row_exactly_at_the_cutoff_is_kept_and_one_second_older_is_purged():
    store = InMemoryStore()
    store.add_attempt(attempt(90, "FQ-EDGE"))
    store.add_attempt({**attempt(90), "ts": (NOW - timedelta(days=90, seconds=1)).isoformat()})
    add_session(store, "s-edge", 90)
    store.add_rehearsal_session(
        {
            "id": "s-older",
            "user_oid": OID,
            "persona_id": "AN-1",
            "provider": "realtime",
            "sections": [],
            "started_at": (NOW - timedelta(days=90, seconds=1)).isoformat(),
        }
    )
    counts = retention.purge_expired(store, 90, now=NOW)
    assert counts == {
        "practice_attempt": 1,
        "rehearsal_session": 1,
        "rehearsal_turn": 0,
        "match_log": 0,
        "live_session": 0,
        "live_event": 0,
        "selection_audit": 0,
    }
    assert [a["block_id"] for a in store.list_attempts(OID)] == ["FQ-EDGE"]
    assert store.get_rehearsal_session("s-edge") is not None
    assert store.get_rehearsal_session("s-older") is None


def test_old_sessions_take_their_turns_with_them_and_recent_sessions_are_kept():
    store = InMemoryStore()
    add_session(store, "s-old", 100)
    add_session(store, "s-new", 10)
    counts = retention.purge_expired(store, 90, now=NOW)
    assert counts == {
        "practice_attempt": 0,
        "rehearsal_session": 1,
        "rehearsal_turn": 2,
        "match_log": 0,
        "live_session": 0,
        "live_event": 0,
        "selection_audit": 0,
    }
    assert store.get_rehearsal_session("s-old") is None
    assert store.list_rehearsal_turns("s-old") == []
    assert store.get_rehearsal_session("s-new") is not None
    assert len(store.list_rehearsal_turns("s-new")) == 2


def test_an_open_session_older_than_retention_is_purged_by_its_start_time():
    """Open = ended_at is null. Sessions are capped at REHEARSAL_MAX_SESSION_S, so an open session older than
    a day was abandoned (a restart lost it); its age is its start time, like every other session."""
    store = InMemoryStore()
    add_session(store, "s-open-old", 95, ended=False)
    add_session(store, "s-open-new", 1, ended=False)
    counts = retention.purge_expired(store, 90, now=NOW)
    assert counts["rehearsal_session"] == 1 and counts["rehearsal_turn"] == 2
    assert store.get_rehearsal_session("s-open-old") is None
    assert store.get_rehearsal_session("s-open-new")["ended_at"] is None


def test_a_session_whose_turns_are_recent_is_still_aged_by_its_start_time():
    store = InMemoryStore()
    add_session(store, "s-1", 100)
    store.add_rehearsal_turn(
        {
            "session_id": "s-1",
            "idx": 5,
            "role": "executive",
            "text": SECRET,
            "block_id": None,
            "scorecard": None,
            "ts": iso(1),
        }
    )
    counts = retention.purge_expired(store, 90, now=NOW)
    assert counts["rehearsal_turn"] == 3 and store.list_rehearsal_turns("s-1") == []


@pytest.mark.parametrize("mode", ["ask", "flashcard", "rehearsal", "live"])
def test_old_match_log_rows_are_purged_and_recent_ones_kept(mode):
    store = InMemoryStore()
    log_match(store, 120, mode, "old question")
    log_match(store, 90, mode, "edge question")
    log_match(store, 10, mode, "new question")
    store.log_match(
        {"ts": (NOW - timedelta(days=90, seconds=1)).isoformat(), "mode": mode, "question": "older"}
    )
    counts = retention.purge_expired(store, 90, now=NOW)
    assert counts["match_log"] == 2
    assert [r["question"] for r in store.match_log] == ["edge question", "new question"]


def test_eval_match_log_rows_are_exempt_from_retention():
    store = InMemoryStore()
    log_match(store, 400, "eval", "synthetic eval question")
    log_match(store, 400, "live", "live question")
    counts = retention.purge_expired(store, 90, now=NOW)
    assert counts["match_log"] == 1
    assert [(r["mode"], r["question"]) for r in store.match_log] == [("eval", "synthetic eval question")]


def test_purge_honours_the_configured_days():
    store = InMemoryStore()
    store.add_attempt(attempt(8))
    store.add_attempt(attempt(6))
    assert retention.purge_expired(store, 7, now=NOW)["practice_attempt"] == 1
    assert len(store.list_attempts(OID)) == 1


def test_purge_logs_and_traces_counts_only(caplog, monkeypatch):
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(retention, "_tracer", provider.get_tracer("test"))
    store = InMemoryStore()
    store.add_attempt(attempt(100))
    add_session(store, "s-old", 100)
    question = "Analyst live question about Contoso margins"
    log_match(store, 100, "live", question)
    log_match(store, 100, "rehearsal", question)
    log_match(store, 100, "eval", question)
    with caplog.at_level(logging.DEBUG, logger="app"):
        retention.purge_expired(store, 90, now=NOW)
    (span,) = exporter.get_finished_spans()
    assert span.name == "retention.purge"
    assert span.attributes["podium.retention_days"] == 90
    assert span.attributes["podium.purged.practice_attempt"] == 1
    assert span.attributes["podium.purged.rehearsal_session"] == 1
    assert span.attributes["podium.purged.rehearsal_turn"] == 2
    assert span.attributes["podium.purged.match_log"] == 2
    text = caplog.text + repr(dict(span.attributes)) + repr([e.attributes for e in span.events])
    assert "practice_attempt=1" in caplog.text and "match_log=2" in caplog.text
    assert SECRET not in text and OID not in text and "s-old" not in text
    assert question not in text and "s-live" not in text and "s-rehearsal" not in text


# ---------------------------------------------------------------- PostgreSQL purge


class _CountingResult:
    def __init__(self, rows, rowcount=0):
        self._rows, self.rowcount = rows, rowcount

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return self._rows


def _pg_store(tables=("practice_attempt", "rehearsal_session", "match_log", "live_session")):
    pool = _FakePool()
    real = pool.conn.execute

    def execute(sql, params=None):
        real(sql, params)
        flat = " ".join(sql.split())
        if "to_regclass" in flat:
            return _CountingResult(
                [
                    {
                        "practice_attempt": "practice_attempt" in tables,
                        "rehearsal_session": "rehearsal_session" in tables,
                        "match_log": "match_log" in tables,
                        "live_session": "live_session" in tables,
                    }
                ]
            )
        if flat.startswith("DELETE FROM practice_attempt"):
            return _CountingResult([], 3)
        if flat.startswith("DELETE FROM rehearsal_turn"):
            return _CountingResult([], 5)
        if flat.startswith("DELETE FROM rehearsal_session"):
            return _CountingResult([], 2)
        if flat.startswith("DELETE FROM match_log"):
            return _CountingResult([], 7)
        if flat.startswith("DELETE FROM live_event"):
            return _CountingResult([], 11)
        if flat.startswith("DELETE FROM selection_audit"):
            return _CountingResult([], 4)
        if flat.startswith("DELETE FROM live_session"):
            return _CountingResult([], 1)
        return _CountingResult([])

    pool.conn.execute = execute
    return pool, PostgresStore(az_settings(), Database(az_settings(), pool))


def test_postgres_purge_is_one_transaction_with_a_timeout_and_deletes_turns_with_their_sessions():
    pool, store = _pg_store()
    cutoff = NOW - timedelta(days=90)
    counts = store.purge_before(cutoff)
    assert counts == {
        "practice_attempt": 3,
        "rehearsal_session": 2,
        "rehearsal_turn": 5,
        "match_log": 7,
        "live_session": 1,
        "live_event": 11,
        "selection_audit": 4,
    }
    assert len(pool.timeouts) == 1  # one connection = one transaction
    sql = [(s, p) for s, p in pool.conn.statements]
    assert sql[0][0].startswith("SELECT set_config('statement_timeout'")
    deletes = [(s, p) for s, p in sql if s.startswith("DELETE")]
    assert [s.split()[2] for s, _ in deletes] == [
        "practice_attempt",
        "rehearsal_turn",
        "rehearsal_session",
        "match_log",
        "live_event",
        "selection_audit",
        "live_session",
    ]
    assert "ts < %s" in deletes[0][0]
    assert "started_at < %s" in deletes[1][0] and "started_at < %s" in deletes[2][0]
    assert all(p == [cutoff] for _, p in deletes[:3])
    match_sql, match_params = deletes[3]
    assert "ts < %s" in match_sql and "mode IS DISTINCT FROM %s" in match_sql
    assert match_params == [cutoff, "eval"]
    # #59: live children are deleted explicitly, by their session's created_at, before the sessions.
    for live_sql, live_params in deletes[4:]:
        assert "created_at < %s" in live_sql and live_params == [cutoff]
    assert "session_id IN (SELECT id FROM live_session" in deletes[4][0]
    assert "session_id IN (SELECT id FROM live_session" in deletes[5][0]
    assert not any(s.startswith("CREATE") for s, _ in sql)  # no startup DDL


def test_postgres_purge_skips_tables_that_do_not_exist_yet():
    pool, store = _pg_store(tables=())
    assert store.purge_before(NOW) == {
        "practice_attempt": 0,
        "rehearsal_session": 0,
        "rehearsal_turn": 0,
        "match_log": 0,
        "live_session": 0,
        "live_event": 0,
        "selection_audit": 0,
    }
    assert not any(s.startswith("DELETE") for s, _ in pool.conn.statements)


# ---------------------------------------------------------------- failure and scheduling


class _BrokenStore:
    def purge_before(self, cutoff):
        raise RuntimeError(f"connection failed for {OID}: {SECRET}")


def test_a_purge_failure_logs_a_warning_without_details_and_does_not_raise(caplog):
    with caplog.at_level(logging.WARNING, logger="app.retention"):
        assert retention.purge_safely(_BrokenStore(), 90, now=NOW) is None
    assert "RuntimeError" in caplog.text
    assert SECRET not in caplog.text and OID not in caplog.text


def test_the_background_task_purges_at_startup_then_on_every_interval_and_survives_failures():
    calls: list[str] = []
    store = InMemoryStore()

    class Flaky:
        def purge_before(self, cutoff):
            calls.append("purge")
            if len(calls) == 1:
                raise RuntimeError("db down")
            return store.purge_before(cutoff)

    sleeps: list[float] = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) >= 3:
            raise asyncio.CancelledError

    flaky = Flaky()
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(retention.run_retention(lambda: flaky, 90, interval_s=86400.0, sleep=fake_sleep))
    assert calls == ["purge", "purge", "purge"]
    assert sleeps == [86400.0, 86400.0, 86400.0]


def test_a_store_lookup_failure_is_logged_and_the_next_run_still_happens(caplog):
    lookups: list[str] = []
    store = InMemoryStore()

    def store_fn():
        lookups.append("lookup")
        if len(lookups) == 1:
            raise RuntimeError(f"adapters missing for {OID}: {SECRET}")
        return store

    sleeps: list[float] = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) >= 2:
            raise asyncio.CancelledError

    with caplog.at_level(logging.WARNING, logger="app.retention"), pytest.raises(asyncio.CancelledError):
        asyncio.run(retention.run_retention(store_fn, 90, interval_s=86400.0, sleep=fake_sleep))
    assert lookups == ["lookup", "lookup"] and sleeps == [86400.0, 86400.0]
    assert "retention purge failed (RuntimeError)" in caplog.text
    assert SECRET not in caplog.text and OID not in caplog.text


def test_the_app_starts_and_serves_when_the_startup_purge_fails(monkeypatch, caplog):
    from fastapi.testclient import TestClient

    from app.main import create_app

    app = create_app(make_settings())
    app.state.adapters.store.purge_before = _BrokenStore().purge_before
    with caplog.at_level(logging.WARNING, logger="app.retention"), TestClient(app) as client:
        assert client.get("/healthz").status_code == 200
        for _ in range(50):
            if "retention purge failed" in caplog.text:
                break
            time.sleep(0.02)
    assert "retention purge failed" in caplog.text


def test_the_app_purges_old_rows_at_startup():
    from fastapi.testclient import TestClient

    from app.main import create_app

    app = create_app(make_settings(attempt_retention_days=30))
    store = app.state.adapters.store
    now = datetime.now(UTC)
    store.add_attempt({**attempt(0), "ts": (now - timedelta(days=31)).isoformat()})
    store.add_attempt({**attempt(0), "ts": (now - timedelta(days=29)).isoformat()})
    with TestClient(app) as client:
        assert client.get("/healthz").status_code == 200
        for _ in range(50):
            if len(store.list_attempts(OID)) == 1:
                break
            time.sleep(0.02)
    assert len(store.list_attempts(OID)) == 1
