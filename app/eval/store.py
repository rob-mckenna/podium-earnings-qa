"""Eval run storage (M7 S1, SQUAD_BOOTSTRAP.md §6 `eval_run` / `eval_result`).

The in-memory store serves mock runs and tests; `PostgresEvalStore` creates its tables on first use under
its own advisory lock (like the live tables) and is never purged. Status changes are conditional, so a run
can only move `queued` -> `running` -> `succeeded` | `failed` | `interrupted` (or `queued` -> `interrupted`).

One run at a time is enforced where a run is created (S5, Lead #147 item 1): the in-memory store checks and
inserts under one lock, and PostgreSQL checks and inserts in one transaction that first takes the eval
advisory lock, so two concurrent starts (API or `--store` CLI, any process) cannot both create a run; the
loser gets `EvalBusy`.
"""

from __future__ import annotations

import copy
import threading
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Protocol

from app.adapters.pg_schema import EVAL_DDL

EVAL_LOCK_KEY = 5_150_003  # advisory lock id for the eval DDL (5_150_001 rehearsal, 5_150_002 live)
STATUSES = ("queued", "running", "succeeded", "failed", "interrupted")
UNFINISHED = ("queued", "running")
TRANSITIONS: dict[str, tuple[str, ...]] = {
    "queued": ("running", "interrupted"),
    "running": ("succeeded", "failed", "interrupted"),
}
RUN_FIELDS = ("started_at", "ended_at", "metrics", "error_class", "progress_done", "progress_total")
RESULT_COLUMNS = (
    "suite",
    "retriever",
    "repeat",
    "item_id",
    "part",
    "expected",
    "actual",
    "ok",
    "ok_strict",
    "timings",
)


class EvalBusy(Exception):
    """Another eval run is `queued` or `running` (`eval_busy`). A 4xx: `app.resilience` never retries it."""

    status_code = 409

    def __init__(self) -> None:
        super().__init__("eval_busy")


def sources_for(to: str) -> tuple[str, ...]:
    """The statuses a run may move to `to` from."""
    return tuple(src for src, targets in TRANSITIONS.items() if to in targets)


def new_run_id() -> str:
    return str(uuid.uuid4())


def utc_now() -> datetime:
    return datetime.now(UTC)


class EvalStore(Protocol):
    def create_run(self, record: Mapping[str, Any]) -> None:
        """Insert a `queued` run; `EvalBusy` (atomically, no insert) while another run is unfinished."""
        ...

    def transition(self, run_id: str, to: str, **fields: Any) -> bool:
        """Move the run to `to` if its current status allows it; False (and no change) otherwise."""
        ...

    def update_progress(self, run_id: str, done: int, total: int) -> None: ...

    def add_results(self, run_id: str, rows: Sequence[Mapping[str, Any]]) -> None: ...

    def get_run(self, run_id: str) -> dict[str, Any] | None: ...

    def status(self, run_id: str) -> str | None:
        """The run's current status (re-read between items, so a run interrupted elsewhere stops)."""
        ...

    def list_runs(self, limit: int = 50) -> list[dict[str, Any]]: ...

    def list_results(
        self, run_id: str, offset: int = 0, limit: int = 100
    ) -> tuple[list[dict[str, Any]], int]: ...

    def has_unfinished(self) -> bool:
        """True while any run is `queued` or `running` (one run at a time: `eval_busy`)."""
        ...

    def interrupt_unfinished(self, now: datetime) -> int:
        """Startup recovery: every `queued` or `running` run becomes `interrupted`."""
        ...


def _check_fields(fields: Mapping[str, Any]) -> None:
    unknown = set(fields) - set(RUN_FIELDS)
    if unknown:
        raise ValueError("eval_run update with unknown columns")


class InMemoryEvalStore:
    def __init__(self) -> None:
        self._runs: dict[str, dict[str, Any]] = {}
        self._results: dict[str, list[dict[str, Any]]] = {}
        self._lock = threading.Lock()

    def create_run(self, record: Mapping[str, Any]) -> None:
        if record["status"] != "queued":
            raise ValueError("a new eval run must be queued")
        row = {
            "metrics": None,
            "error_class": None,
            "started_at": None,
            "ended_at": None,
            "progress_done": 0,
            "progress_total": 0,
            **copy.deepcopy(dict(record)),
        }
        with self._lock:
            if row["id"] in self._runs:
                raise ValueError("duplicate eval run id")
            if any(r["status"] in UNFINISHED for r in self._runs.values()):
                raise EvalBusy
            self._runs[row["id"]] = row
            self._results[row["id"]] = []

    def transition(self, run_id: str, to: str, **fields: Any) -> bool:
        _check_fields(fields)
        with self._lock:
            run = self._runs.get(run_id)
            if run is None or run["status"] not in sources_for(to):
                return False
            run.update(copy.deepcopy(fields), status=to)
            return True

    def update_progress(self, run_id: str, done: int, total: int) -> None:
        with self._lock:
            run = self._runs.get(run_id)
            if run is not None:
                run.update(progress_done=done, progress_total=total)

    def add_results(self, run_id: str, rows: Sequence[Mapping[str, Any]]) -> None:
        with self._lock:
            stored = self._results[run_id]
            for row in rows:
                stored.append({"id": len(stored) + 1, "run_id": run_id, **copy.deepcopy(dict(row))})

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            run = self._runs.get(run_id)
            return copy.deepcopy(run) if run else None

    def status(self, run_id: str) -> str | None:
        with self._lock:
            run = self._runs.get(run_id)
            return run["status"] if run else None

    def list_runs(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            runs = sorted(self._runs.values(), key=lambda r: r["created_at"], reverse=True)
            return copy.deepcopy(runs[:limit])

    def list_results(
        self, run_id: str, offset: int = 0, limit: int = 100
    ) -> tuple[list[dict[str, Any]], int]:
        with self._lock:
            rows = self._results.get(run_id, [])
            return copy.deepcopy(rows[offset : offset + limit]), len(rows)

    def has_unfinished(self) -> bool:
        with self._lock:
            return any(r["status"] in UNFINISHED for r in self._runs.values())

    def interrupt_unfinished(self, now: datetime) -> int:
        with self._lock:
            stale = [r for r in self._runs.values() if r["status"] in UNFINISHED]
            for run in stale:
                run.update(status="interrupted", ended_at=now)
            return len(stale)


class PostgresEvalStore:
    """`eval_run` / `eval_result` on the app's PostgreSQL (`PostgresStore.db`)."""

    def __init__(self, db: Any) -> None:
        self.db = db
        self._ready = False
        self._lock = threading.Lock()

    def _ensure(self) -> None:
        if self._ready:
            return
        with self._lock:
            if self._ready:
                return

            def work(conn: Any) -> None:
                conn.execute("SELECT pg_advisory_xact_lock(%s)", [EVAL_LOCK_KEY])
                for stmt in EVAL_DDL:
                    conn.execute(stmt)

            self.db.run("ensure_eval_tables", work)
            self._ready = True

    def create_run(self, record: Mapping[str, Any]) -> None:
        from app.adapters.postgres import _jsonb

        if record["status"] != "queued":
            raise ValueError("a new eval run must be queued")
        self._ensure()
        r = record

        def work(conn: Any) -> None:
            # Check and insert under one transaction-scoped lock: concurrent creates serialise here, and
            # each sees the run the one before it committed.
            conn.execute("SELECT pg_advisory_xact_lock(%s)", [EVAL_LOCK_KEY])
            busy = conn.execute(
                "SELECT id FROM eval_run WHERE status = ANY(%s) LIMIT 1", [list(UNFINISHED)]
            ).fetchone()
            if busy is not None:
                raise EvalBusy
            conn.execute(
                "INSERT INTO eval_run (id, suite, retriever, status, repeats, item_ids, created_at, git_sha, "
                "config, progress_total) VALUES (%s::uuid, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                [
                    r["id"],
                    r["suite"],
                    r["retriever"],
                    r["status"],
                    r["repeats"],
                    list(r["item_ids"]) if r.get("item_ids") is not None else None,
                    r["created_at"],
                    r.get("git_sha"),
                    _jsonb(r["config"]),
                    r.get("progress_total", 0),
                ],
            )

        self.db.run("create_eval_run", work)

    def transition(self, run_id: str, to: str, **fields: Any) -> bool:
        from app.adapters.postgres import _jsonb

        _check_fields(fields)
        sources = sources_for(to)
        if not sources:
            return False
        self._ensure()
        sets = ["status = %s"]
        params: list[Any] = [to]
        for name, value in fields.items():
            sets.append(f"{name} = %s")
            params.append(_jsonb(value) if name == "metrics" and value is not None else value)

        def work(conn: Any) -> bool:
            cur = conn.execute(
                f"UPDATE eval_run SET {', '.join(sets)} "
                "WHERE id = %s::uuid AND status = ANY(%s) RETURNING id",
                [*params, run_id, list(sources)],
            )
            return cur.fetchone() is not None

        return self.db.run("transition_eval_run", work)

    def update_progress(self, run_id: str, done: int, total: int) -> None:
        self._ensure()
        self.db.run(
            "update_eval_progress",
            lambda conn: conn.execute(
                "UPDATE eval_run SET progress_done = %s, progress_total = %s WHERE id = %s::uuid",
                [done, total, run_id],
            ),
        )

    def add_results(self, run_id: str, rows: Sequence[Mapping[str, Any]]) -> None:
        from app.adapters.postgres import _jsonb

        if not rows:
            return
        self._ensure()
        params = [
            [
                run_id,
                *(
                    _jsonb(row[c]) if c in ("expected", "actual", "timings") else row.get(c)
                    for c in RESULT_COLUMNS
                ),
            ]
            for row in rows
        ]

        def work(conn: Any) -> None:
            with conn.cursor() as cur:
                cur.executemany(
                    f"INSERT INTO eval_result (run_id, {', '.join(RESULT_COLUMNS)}) "
                    f"VALUES (%s::uuid, {', '.join(['%s'] * len(RESULT_COLUMNS))})",
                    params,
                )

        self.db.run("add_eval_results", work)

    @staticmethod
    def _run(row: Mapping[str, Any] | None) -> dict[str, Any] | None:
        if row is None:
            return None
        out = dict(row)
        out["id"] = str(out["id"])
        return out

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        self._ensure()
        row = self.db.run(
            "get_eval_run",
            lambda conn: conn.execute("SELECT * FROM eval_run WHERE id = %s::uuid", [run_id]).fetchone(),
        )
        return self._run(row)

    def status(self, run_id: str) -> str | None:
        self._ensure()
        row = self.db.run(
            "eval_run_status",
            lambda conn: conn.execute("SELECT status FROM eval_run WHERE id = %s::uuid", [run_id]).fetchone(),
        )
        return row["status"] if row else None

    def list_runs(self, limit: int = 50) -> list[dict[str, Any]]:
        self._ensure()
        rows = self.db.run(
            "list_eval_runs",
            lambda conn: conn.execute(
                "SELECT * FROM eval_run ORDER BY created_at DESC LIMIT %s", [limit]
            ).fetchall(),
        )
        return [r for r in (self._run(row) for row in rows) if r is not None]

    def list_results(
        self, run_id: str, offset: int = 0, limit: int = 100
    ) -> tuple[list[dict[str, Any]], int]:
        self._ensure()

        def work(conn: Any) -> tuple[list[dict[str, Any]], int]:
            total = conn.execute(
                "SELECT count(*) AS n FROM eval_result WHERE run_id = %s::uuid", [run_id]
            ).fetchone()["n"]
            rows = conn.execute(
                f"SELECT id, run_id, {', '.join(RESULT_COLUMNS)} FROM eval_result WHERE run_id = %s::uuid "
                "ORDER BY id OFFSET %s LIMIT %s",
                [run_id, offset, limit],
            ).fetchall()
            return [{**dict(r), "run_id": str(r["run_id"])} for r in rows], int(total)

        return self.db.run("list_eval_results", work)

    def has_unfinished(self) -> bool:
        """No DDL: when the table does not exist yet nothing is running."""

        def work(conn: Any) -> bool:
            present = conn.execute("SELECT to_regclass('eval_run') IS NOT NULL AS present").fetchone()
            if not present or not present["present"]:
                return False
            row = conn.execute(
                "SELECT id FROM eval_run WHERE status = ANY(%s) LIMIT 1", [list(UNFINISHED)]
            ).fetchone()
            return row is not None

        return self.db.run("eval_runs_unfinished", work)

    def interrupt_unfinished(self, now: datetime) -> int:
        """No DDL at startup: when the table does not exist yet there is nothing to recover."""

        def work(conn: Any) -> int:
            present = conn.execute("SELECT to_regclass('eval_run') IS NOT NULL AS present").fetchone()
            if not present or not present["present"]:
                return 0
            cur = conn.execute(
                "UPDATE eval_run SET status = 'interrupted', ended_at = %s "
                "WHERE status = ANY(%s) RETURNING id",
                [now, list(UNFINISHED)],
            )
            return len(cur.fetchall())

        return self.db.run("interrupt_eval_runs", work)


def eval_store(settings: Any, adapters: Any, persist: bool) -> EvalStore:
    """PostgreSQL over the app's pool when persisting on Azure, else an in-memory store."""
    db = getattr(adapters.store, "db", None)
    if persist and not settings.mock_azure and db is not None:
        return PostgresEvalStore(db)
    return InMemoryEvalStore()
