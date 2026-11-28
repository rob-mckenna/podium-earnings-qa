"""Eval API and background runner (M7 S5; SQUAD_BOOTSTRAP.md §7 "Eval contract", D1, D6).

Admin only, checked server side before the body is read. `POST /api/eval/run` validates the body against the
closed `eval.run.request` shape and the committed item IDs, then queues the run and executes it on one
background thread (off the event loop; one run at a time; the per-item `ITEM_TIMEOUT_S` and per-run
`EVAL_RUN_TIMEOUT_S` apply). Errors are `{"detail": "<code>"}` and never echo the submitted input.

D6: a live session that is not ended and was not created by the eval runner (server-side `origin='eval'`,
never client-settable, never keyed on a name or OID) refuses a start (`live_active`) and pauses a running run
before its next item; the run stays `running` and resumes when no such session is open.

Lifecycle: startup recovery (`interrupt_unfinished`, the `--recover` logic) runs once in the app lifespan
before any start is accepted; on shutdown the run stops before its next item and ends `interrupted` (marked
directly if the in-flight item does not finish within `SHUTDOWN_GRACE_S`). Failures log the class only.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import json
import logging
import re
import threading
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

import app.eval.retrieval  # noqa: F401  (registers the retrieval suite; S2)
from app.auth import Principal, require_roles
from app.eval import core
from app.eval.core import EvalRunner, EvalStartError, RunOptions, build_suites, run_detail, run_summary
from app.eval.store import EvalBusy, eval_store, utc_now

router = APIRouter()
_log = logging.getLogger("app.eval")
_admin = Depends(require_roles("Admin"))

PAUSE_POLL_S = 1.0  # how often a paused run looks for the live session to end
SHUTDOWN_GRACE_S = 5.0  # how long shutdown waits for the in-flight item before marking the run itself
RECOVERY_WAIT_S = 30.0  # a start waits this long for startup recovery, then answers `eval_busy`
MAX_BODY_BYTES = 16_384
RUNS_LIMIT = 50
PAGE_LIMIT_DEFAULT, PAGE_LIMIT_MAX = 100, 500
RUN_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
_E_ID, _PA_ID = re.compile(r"^E-[0-9]{3}$"), re.compile(r"^PA-[0-9]{3}$")
_QUERY_INT = re.compile(r"^[0-9]{1,9}$")
_SUITE_IDS = {"retrieval": (_E_ID,), "grading": (_PA_ID,), "all": (_E_ID, _PA_ID), "live": ()}


def _error(status: int, code: str) -> HTTPException:
    return HTTPException(status_code=status, detail=code)


class InvalidRequest(ValueError):
    """The body does not match eval.run.request.json (422 `invalid_request`; nothing of it is echoed)."""


class RunRequest(BaseModel):
    """eval.run.request.json: closed, committed IDs only; `origin` or text fields are unknown fields."""

    model_config = ConfigDict(extra="forbid", strict=True)

    suite: Literal["retrieval", "grading", "live", "all"]
    retriever: Literal["search", "pgvector", "both"]
    repeats: int | None = Field(default=None, ge=1, le=10)
    item_ids: list[str] | None = Field(default=None, min_length=1, max_length=183)

    @model_validator(mode="before")
    @classmethod
    def _present_means_not_null(cls, data: Any) -> Any:
        if isinstance(data, dict) and any(k in data and data[k] is None for k in ("repeats", "item_ids")):
            raise ValueError("null")
        return data

    @model_validator(mode="after")
    def _ids_fit_the_suite(self) -> RunRequest:
        ids = self.item_ids
        if ids is None:
            return self
        patterns = _SUITE_IDS[self.suite]
        if len(set(ids)) != len(ids) or not all(any(p.match(i) for p in patterns) for i in ids):
            raise ValueError("item_ids")
        return self


def parse_run_request(raw: bytes) -> RunRequest:
    if len(raw) > MAX_BODY_BYTES:
        raise InvalidRequest
    try:
        return RunRequest.model_validate(json.loads(raw))
    except Exception:  # JSON or schema errors: one code, and the message (which quotes input) is dropped
        raise InvalidRequest from None


@functools.lru_cache(maxsize=4)
def committed_ids(data_dir: Path) -> frozenset[str]:
    """Item IDs in the committed eval data (eval_set.jsonl, practice_answers.jsonl)."""
    ids: set[str] = set()
    for name in ("eval_set.jsonl", "practice_answers.jsonl"):
        for line in (data_dir / name).read_text("utf-8").splitlines():
            if line.strip():
                ids.add(json.loads(line)["id"])
    return frozenset(ids)


def live_blocking(handles: dict[str, Any]) -> bool:
    """D6: any live session not ended and not created by the eval runner (`origin` is set server side)."""
    for handle in list(handles.values()):
        session = handle.session
        if session.status != "ended" and getattr(session.cfg, "origin", "user") != "eval":
            return True
    return False


class EvalService:
    """The app's single eval runner slot (`app.state.eval`)."""

    def __init__(self, app: Any) -> None:
        self.app = app
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._runner: EvalRunner | None = None
        self._run_id: str | None = None
        self._recovered = threading.Event()
        self._recovery_scheduled = False
        self._stopping = False
        self._git_sha: tuple[str | None] | None = None

    # --- store and startup recovery

    def store(self) -> Any:
        """The app's eval store: PostgreSQL over the app's pool on Azure (no pool of its own), else memory."""
        with self._lock:
            state = self.app.state
            if getattr(state, "eval_store", None) is None:
                state.eval_store = eval_store(state.settings, state.adapters, True)
            return state.eval_store

    def schedule_recovery(self) -> None:
        self._recovery_scheduled = True
        threading.Thread(target=self.recover, name="eval-recover", daemon=True).start()

    def recover(self) -> None:
        """Startup recovery: a run left `queued`/`running` by a previous process is not running any more."""
        try:
            n = self.store().interrupt_unfinished(utc_now())
            if n:
                _log.info("eval recovery: %d run(s) marked interrupted", n)
        except Exception as exc:
            _log.warning("eval recovery failed (%s)", type(exc).__name__)
        finally:
            self._recovered.set()

    # --- start, pause, shutdown

    def paused(self) -> bool:
        return live_blocking(self.app.state.live)

    def git_sha(self) -> str | None:
        if self._git_sha is None:
            self._git_sha = (core.git_sha(),)
        return self._git_sha[0]

    def start(self, options: RunOptions) -> str:
        """Queue the run and start it on the background thread; raises 409/422 `HTTPException`s."""
        if self._recovery_scheduled and not self._recovered.wait(RECOVERY_WAIT_S):
            raise _error(409, "eval_busy")
        with self._lock:
            if self._stopping or (self._thread is not None and self._thread.is_alive()):
                raise _error(409, "eval_busy")
            store = self.store()
            if store.has_unfinished():
                raise _error(409, "eval_busy")
            if self.paused():
                raise _error(409, "live_active")
            state = self.app.state
            try:
                suites = build_suites(options.suites, state.settings, state.adapters)
            except LookupError:
                raise _error(422, "invalid_request") from None  # the suite is not registered yet (S2-S4)
            runner = EvalRunner(
                state.settings,
                state.adapters,
                store,
                suites,
                item_timeout_s=core.ITEM_TIMEOUT_S,
                git_sha=self.git_sha(),
                pause=self.paused,
                pause_poll_s=PAUSE_POLL_S,
            )
            try:
                run_id = runner.create(options)  # atomic: another process may have created a run meanwhile
            except EvalBusy:
                raise _error(409, "eval_busy") from None
            thread = threading.Thread(
                target=self._execute, args=(runner, run_id, options), name="eval-run", daemon=True
            )
            self._thread, self._runner, self._run_id = thread, runner, run_id
            thread.start()
            return run_id

    def _execute(self, runner: EvalRunner, run_id: str, options: RunOptions) -> None:
        try:
            runner.execute(run_id, options)
        except EvalStartError as exc:
            _log.warning("eval run did not start (%s)", exc.error_class)
        except Exception as exc:  # the class only; never the message or a traceback
            error_class = type(exc).__name__
            _log.error("eval run failed (%s)", error_class)
            with contextlib.suppress(Exception):  # else startup recovery finishes it
                runner.store.transition(run_id, "failed", ended_at=utc_now(), error_class=error_class)

    def shutdown(self) -> None:
        with self._lock:
            self._stopping = True
            thread, runner, run_id = self._thread, self._runner, self._run_id
        if thread is None or runner is None or run_id is None:
            return
        runner.request_stop()
        thread.join(SHUTDOWN_GRACE_S)
        if thread.is_alive():  # an item is still in flight: never leave the run `running`
            try:
                self.store().transition(run_id, "interrupted", ended_at=utc_now())
            except Exception as exc:
                _log.warning("eval shutdown could not mark the run interrupted (%s)", type(exc).__name__)


def _service(request: Request) -> EvalService:
    return request.app.state.eval


def _options(req: RunRequest, settings: Any) -> RunOptions:
    live = req.suite in ("live", "all")
    return RunOptions(
        suite=req.suite,
        retriever=req.retriever,
        repeats=req.repeats or settings.eval_default_repeats,
        item_ids=tuple(req.item_ids) if req.item_ids is not None else None,
        live_speed=1 if live else None,  # the CLI's defaults (`--speed 1 --clock real`)
        live_clock="real" if live else None,
    )


@router.post("/api/eval/run", status_code=202)
async def start_run(request: Request, _: Principal = _admin) -> dict[str, str]:
    # The body is read here, after the role check, so a non-Admin never learns whether it was valid.
    try:
        req = parse_run_request(await request.body())
    except InvalidRequest:
        raise _error(422, "invalid_request") from None
    settings = request.app.state.settings
    try:
        if req.item_ids is not None:
            known = await asyncio.to_thread(committed_ids, settings.data_path)
            if not set(req.item_ids) <= known:
                raise _error(422, "unknown_item")
        run_id = await asyncio.to_thread(_service(request).start, _options(req, settings))
    except HTTPException:
        raise
    except Exception as exc:
        # A database error's message can quote SQL parameters, and an unhandled one would be logged with its
        # traceback by the server: answer the app's generic 500 here and log the class only.
        _log.error("eval run start failed (%s)", type(exc).__name__)
        return PlainTextResponse("Internal Server Error", status_code=500)
    return {"run_id": run_id, "status": "queued"}


@router.get("/api/eval/runs")
def list_runs(request: Request, _: Principal = _admin) -> dict[str, Any]:
    return {"runs": [run_summary(r) for r in _service(request).store().list_runs(RUNS_LIMIT)]}


def _query_int(request: Request, name: str, default: int, lo: int, hi: int) -> int:
    raw = request.query_params.get(name)
    if raw is None:
        return default
    if not _QUERY_INT.match(raw) or not lo <= int(raw) <= hi:
        raise _error(422, "invalid_request")
    return int(raw)


@router.get("/api/eval/runs/{run_id}")
def get_run(run_id: str, request: Request, _: Principal = _admin) -> dict[str, Any]:
    offset = _query_int(request, "offset", 0, 0, 10**9)
    limit = _query_int(request, "limit", PAGE_LIMIT_DEFAULT, 1, PAGE_LIMIT_MAX)
    if not RUN_ID.match(run_id):
        raise _error(404, "run_not_found")
    store = _service(request).store()
    run = store.get_run(run_id)
    if run is None:
        raise _error(404, "run_not_found")
    rows, total = store.list_results(run_id, offset, limit)
    return run_detail(run, rows, total, offset=offset, limit=limit)
