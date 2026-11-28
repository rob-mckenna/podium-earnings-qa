"""M7 S5: eval API and background runner (SQUAD_BOOTSTRAP.md §7 "Eval contract", D1, D6; #8 plan v2 S5).

Also Lead's #147 follow-ups (1 atomic busy check, 2 prompt stop when interrupted elsewhere, 3 clean exit when
`queued -> running` fails) and Security's S0 condition (422 bodies never echo the input; `unknown_item`; 403).
Every run here is a mock run (`MOCK_AZURE=true`) on fake or mock suites.
"""

from __future__ import annotations

import copy
import json
import logging
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.eval import __main__ as cli
from app.eval import api as eval_api
from app.eval import core
from app.eval.core import EvalRunner, RunOptions, config_snapshot, metric_row, sample
from app.eval.store import EvalBusy, InMemoryEvalStore, PostgresEvalStore, utc_now
from app.live.clock import RealClock
from app.live.session import LiveSession, SessionConfig
from app.live.transport import LiveHandle
from app.main import create_app
from app.retrieval.core import RetrievalCore
from tests.conftest import DATA_DIR, make_settings
from tests.test_eval_contract import errors
from tests.test_eval_core import (
    INTERNAL,
    QUESTION,
    RATIONALE,
    FakeClock,
    FakeDb,
    FakeSuite,
    fake_adapters,
    part_actual,
    run_record,
)

ORIGIN = {"Origin": "http://testserver"}
RUN = "/api/eval/run"
RUNS = "/api/eval/runs"
VALID = {"suite": "retrieval", "retriever": "search", "item_ids": ["E-001"]}


@pytest.fixture(autouse=True)
def _fast_pause_poll(monkeypatch):
    monkeypatch.setattr(eval_api, "PAUSE_POLL_S", 0.02)


def wait_for(predicate, timeout: float = 15.0, step: float = 0.01):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = predicate()
        if value:
            return value
        time.sleep(step)
    raise AssertionError("condition not reached in time")


class SleepSuite(FakeSuite):
    """A retrieval suite whose items take `item_s` of real time (so a run is in flight while we look)."""

    def __init__(self, item_s: float = 0.0, **kw) -> None:
        super().__init__(**kw)
        self.item_s = item_s
        self.executed: list[str] = []

    def run_item(self, ctx, item_id):
        self.executed.append(item_id)
        time.sleep(self.item_s)
        return super().run_item(ctx, item_id)


def register(monkeypatch, suite, *names: str) -> None:
    for name in names or (suite.name,):
        monkeypatch.setitem(core.SUITE_FACTORIES, name, lambda settings, adapters, s=suite: s)


def make_app(adapters=None, **settings):
    app = create_app(make_settings(**settings))
    if adapters is not None:
        app.state.adapters = adapters
    return app


def client(app, role: str = "Admin") -> TestClient:
    return TestClient(app, headers={"X-Mock-Role": role, **ORIGIN})


def detail(c: TestClient, run_id: str, **params) -> dict:
    r = c.get(f"{RUNS}/{run_id}", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def finished(c: TestClient, run_id: str) -> dict:
    return wait_for(lambda: (d := detail(c, run_id))["status"] not in ("queued", "running") and d)


def join_runner(app, timeout: float = 15.0) -> None:
    thread = app.state.eval._thread
    if thread is not None:
        thread.join(timeout)
        assert not thread.is_alive()


# ---------------------------------------------------------------- roles (403) and Security's S0 condition


@pytest.mark.parametrize("role", ["Executive", "IR"])
def test_executive_and_ir_get_403_on_every_eval_route(monkeypatch, ingested, role):
    register(monkeypatch, SleepSuite())
    app = make_app(ingested[0])
    with client(app) as admin, client(app, role) as c:
        run_id = admin.post(RUN, json=VALID).json()["run_id"]
        finished(admin, run_id)
        calls = [
            c.post(RUN, json=VALID),
            c.post(RUN, json={**VALID, "question": QUESTION}),
            c.post(RUN, content=f'{{"suite": "{QUESTION}"'),  # malformed JSON is still 403 first
            c.post(RUN, json={**VALID, "item_ids": ["E-999"]}),
            c.get(RUNS),
            c.get(f"{RUNS}/{run_id}"),
            c.get(f"{RUNS}/{run_id}", params={"limit": 9999}),
        ]
        for r in calls:
            assert (r.status_code, r.json()) == (403, {"detail": "insufficient role"})
            assert QUESTION not in r.text
        assert len(admin.get(RUNS).json()["runs"]) == 1  # nothing was queued by Executive or IR


BAD_BODIES = [
    json.dumps({**VALID, "question": QUESTION}),
    json.dumps({**VALID, "item_ids": [QUESTION]}),
    json.dumps({**VALID, "item_ids": ["E-001", "E-001"]}),
    json.dumps({**VALID, "item_ids": [{"id": "E-001", "question": QUESTION}]}),
    json.dumps({**VALID, "context_block_id": "FQ-001", "note": INTERNAL}),
    json.dumps({**VALID, "origin": "eval"}),
    json.dumps({**VALID, "repeats": 11}),
    json.dumps({"suite": QUESTION, "retriever": "search"}),
    json.dumps([QUESTION]),
    f'{{"suite": "retrieval", "question": "{QUESTION}"',  # malformed JSON
    QUESTION,
]


@pytest.mark.parametrize("raw", BAD_BODIES)
def test_422_bodies_are_a_code_and_never_echo_the_submitted_input(monkeypatch, ingested, raw):
    register(monkeypatch, SleepSuite())
    with client(make_app(ingested[0])) as c:
        r = c.post(RUN, content=raw, headers={"Content-Type": "application/json"})
        assert (r.status_code, r.json()) == (422, {"detail": "invalid_request"})
        assert errors(r.json(), "eval.error.json") == []
        for echoed in (QUESTION, INTERNAL, "E-001", "FQ-001", "origin", "loc", "input"):
            assert echoed not in r.text
        assert c.get(RUNS).json() == {"runs": []}


@pytest.mark.parametrize(
    "body,leak",
    [
        ({"suite": "retrieval", "retriever": "search", "item_ids": ["E-001", "E-999"]}, "E-999"),
        ({"suite": "grading", "retriever": "search", "item_ids": ["PA-999"]}, "PA-999"),
        ({"suite": "all", "retriever": "both", "item_ids": ["E-002", "PA-001", "E-777"]}, "E-777"),
    ],
)
def test_a_well_formed_id_not_in_the_committed_data_is_422_unknown_item(monkeypatch, ingested, body, leak):
    register(monkeypatch, SleepSuite(), "retrieval", "grading", "live")
    with client(make_app(ingested[0])) as c:
        r = c.post(RUN, json=body)
        assert (r.status_code, r.json()) == (422, {"detail": "unknown_item"})
        assert leak not in r.text and errors(r.json(), "eval.error.json") == []
        assert c.get(RUNS).json() == {"runs": []}


@pytest.mark.parametrize(
    "body",
    [
        {"suite": "retrieval", "retriever": "search"},
        {"suite": "retrieval", "retriever": "both", "repeats": 7, "item_ids": ["E-001", "E-122"]},
        {"suite": "grading", "retriever": "search", "repeats": 3, "item_ids": ["PA-006"]},
        {"suite": "live", "retriever": "pgvector", "repeats": 7},
        {"suite": "all", "retriever": "both", "repeats": 1, "item_ids": ["E-001", "PA-001"]},
        {"suite": "retrieval", "retriever": "search", "item_ids": ["What is the EPS guide?"]},
        {"suite": "retrieval", "retriever": "search", "item_ids": ["E-001 or anything"]},
        {"suite": "retrieval", "retriever": "search", "item_ids": ["E-1"]},
        {"suite": "retrieval", "retriever": "search", "item_ids": ["e-001"]},
        {"suite": "retrieval", "retriever": "search", "item_ids": ["E-001", "E-001"]},
        {"suite": "retrieval", "retriever": "search", "item_ids": []},
        {"suite": "retrieval", "retriever": "search", "item_ids": ["PA-001"]},
        {"suite": "grading", "retriever": "search", "item_ids": ["E-001"]},
        {"suite": "live", "retriever": "search", "item_ids": ["E-001"]},
        {"suite": "live", "retriever": "search", "item_ids": None},
        {"suite": "retrieval", "retriever": "search", "item_ids": None},
        {"suite": "retrieval", "retriever": "search", "repeats": None},
        {"suite": "retrieval", "retriever": "search", "repeats": 0},
        {"suite": "retrieval", "retriever": "search", "repeats": 11},
        {"suite": "retrieval", "retriever": "search", "repeats": True},
        {"suite": "retrieval", "retriever": "search", "repeats": "3"},
        {"suite": "retrieval", "retriever": "search", "origin": "eval"},
        {"suite": "ab", "retriever": "both"},
        {"suite": "retrieval", "retriever": "bm25"},
        {"suite": "retrieval"},
        {"suite": "retrieval", "retriever": "search", "item_ids": [f"E-{i:03d}" for i in range(1, 185)]},
    ],
)
def test_the_request_parser_agrees_with_the_frozen_request_schema(body):
    schema_ok = errors(body, "eval.run.request.json") == []
    try:
        eval_api.parse_run_request(json.dumps(body).encode())
        parsed = True
    except eval_api.InvalidRequest:
        parsed = False
    assert parsed is schema_ok


# ---------------------------------------------------------------- off the event loop, end to end


class SlowPicker:
    def __init__(self, seconds: float) -> None:
        self.seconds = seconds

    def pick(self, *args, **kwargs):
        time.sleep(self.seconds)
        return SimpleNamespace(block_id="FQ-001", confidence=0.9, rationale=RATIONALE)


def test_healthz_answers_under_200_ms_while_a_run_with_a_2_s_picker_is_in_flight(monkeypatch, ingested):
    adapters = copy.copy(ingested[0])
    adapters.picker = SlowPicker(2.0)
    register(monkeypatch, FakeSuite(items=("E-001",)))
    app = make_app(adapters)
    with client(app) as c:
        t0 = time.perf_counter()
        r = c.post(RUN, json=VALID)
        post_s = time.perf_counter() - t0
        assert r.status_code == 202 and post_s < 1.0  # the run was queued, not executed in the request
        assert errors(r.json(), "eval.run.response.json") == [] and r.json()["status"] == "queued"
        run_id = r.json()["run_id"]
        wait_for(lambda: detail(c, run_id)["status"] == "running")
        for _ in range(3):
            t0 = time.perf_counter()
            assert c.get("/healthz").status_code == 200
            assert time.perf_counter() - t0 < 0.2
        assert detail(c, run_id)["status"] == "running"  # still in the 2 s pick
        assert finished(c, run_id)["status"] == "succeeded"


def _texts(node, out: list[str]) -> list[str]:
    if isinstance(node, str):
        out.append(node)
    elif isinstance(node, list):
        for v in node:
            _texts(v, out)
    elif isinstance(node, dict):
        for v in node.values():
            _texts(v, out)
    return out


class AskSuite(FakeSuite):
    """Retrieval-shaped suite on the real mock RetrievalCore (ask semantics, `mode='eval'`). It hands the
    runner everything it has, approved and internal text included, so the test proves none of it gets out."""

    QUESTIONS = {
        json.loads(line)["id"]: json.loads(line)
        for line in (DATA_DIR / "eval_set.jsonl").read_text("utf-8").splitlines()
        if line.strip()
    }

    def run_item(self, ctx, item_id):
        item = self.QUESTIONS[item_id]
        result = RetrievalCore(ctx.adapters, ctx.settings).ask(
            item["question"], item.get("context_id"), ctx.retriever, mode="eval"
        )
        rows = []
        for i, part in enumerate(result.parts):
            match = part.match or {}
            block = match.get("block_id")
            ok = block == item["expected_id"] or block in item["acceptable_ids"]
            actual = {
                **part_actual(
                    "abstain" if part.abstained else "correct" if ok else "wrong", block or "FQ-001"
                ),
                "match": match,  # approved answer text and everything else ask returned: must be dropped
                "part": part.to_dict(),
                "internal_notes": [INTERNAL],
            }
            rows.append(
                {
                    "item_id": item_id,
                    "part": i,
                    "question": item["question"],
                    "expected": {
                        "expected_id": item["expected_id"],
                        "acceptable_ids": item["acceptable_ids"],
                        "kind": item["kind"],
                        "context_id": item["context_id"],
                        "question": item["question"],
                    },
                    "actual": actual,
                    "ok": ok and not part.abstained,
                    "ok_strict": block == item["expected_id"],
                    "timings": part.timings,
                }
            )
        return rows

    def metrics(self, rows, *, repeats, retrievers):
        out = []
        for retriever in retrievers:
            mine = [r for r in rows if r["retriever"] == retriever]
            out.append(
                metric_row(
                    suite="retrieval",
                    retriever=retriever,
                    name="top1",
                    unit="ratio",
                    variant="lenient",
                    per_repeat=[sample(sum(1 for r in mine if r["ok"]), len(mine))],
                )
            )
        return {"rows": out}


def test_a_mock_end_to_end_run_succeeds_with_schema_valid_responses_and_no_text(
    monkeypatch, ingested, reference, internal_paragraphs
):
    items = ("E-001", "E-002", "E-003", "E-004", "E-005")
    register(monkeypatch, AskSuite(items=items))
    app = make_app(ingested[0])
    with client(app) as c:
        r = c.post(RUN, json={"suite": "retrieval", "retriever": "both", "item_ids": list(items)})
        assert r.status_code == 202 and errors(r.json(), "eval.run.response.json") == []
        run_id = r.json()["run_id"]
        done = finished(c, run_id)
        assert done["status"] == "succeeded" and done["progress"] == {"done": 10, "total": 10}
        assert done["mock_azure"] is True and done["error_class"] is None
        assert errors(done, "eval.run.detail.json") == []
        assert done["items"]["total"] == len(done["items"]["rows"]) >= 10
        page = detail(c, run_id, offset=3, limit=2)
        assert errors(page, "eval.run.detail.json") == []
        assert (page["items"]["offset"], page["items"]["limit"], len(page["items"]["rows"])) == (3, 2, 2)
        assert page["items"]["rows"] == done["items"]["rows"][3:5]
        runs = c.get(RUNS)
        assert runs.status_code == 200 and errors(runs.json(), "eval.runs.response.json") == []
        assert [x["run_id"] for x in runs.json()["runs"]] == [run_id]
        bodies = [r.text, runs.text, json.dumps(done), json.dumps(page)]
        for bad in ({"limit": 501}, {"limit": 0}, {"offset": -1}, {"limit": "ten"}, {"offset": QUESTION}):
            bad_r = c.get(f"{RUNS}/{run_id}", params=bad)
            assert (bad_r.status_code, bad_r.json()) == (422, {"detail": "invalid_request"}), bad
            bodies.append(bad_r.text)
        for missing in ("3f1c9a2e-7b4d-4e8a-9c31-5d2e8f6a0b17", "not-a-uuid", QUESTION):
            nf = c.get(f"{RUNS}/{missing}")
            assert (nf.status_code, nf.json()) == (404, {"detail": "run_not_found"})
            assert errors(nf.json(), "eval.error.json") == []
            bodies.append(nf.text)
    approved = _texts([fq["approved_answer"] for fq in reference["focus_questions"]], [])
    internal = [p["text"] for p in internal_paragraphs] + _texts(
        [fq["internal_notes"] for fq in reference["focus_questions"]], []
    )
    questions = [AskSuite.QUESTIONS[i]["question"] for i in items]
    assert approved and internal
    for body in bodies:
        for text in (*approved, *internal, *questions, INTERNAL, RATIONALE):
            assert len(text) < 12 or text not in body


# ---------------------------------------------------------------- one run at a time (409) and Lead item 1


def test_a_second_start_is_409_eval_busy_until_the_run_finishes(monkeypatch, ingested):
    register(monkeypatch, SleepSuite(0.2, items=("E-001", "E-002")))
    with client(make_app(ingested[0])) as c:
        run_id = c.post(RUN, json={"suite": "retrieval", "retriever": "search"}).json()["run_id"]
        busy = c.post(RUN, json=VALID)
        assert (busy.status_code, busy.json()) == (409, {"detail": "eval_busy"})
        assert errors(busy.json(), "eval.error.json") == []
        assert finished(c, run_id)["status"] == "succeeded"
        assert c.post(RUN, json=VALID).status_code == 202


def test_concurrent_api_starts_create_exactly_one_run(monkeypatch, ingested):
    register(monkeypatch, SleepSuite(0.3))
    app = make_app(ingested[0])
    with client(app) as c:
        barrier, codes = threading.Barrier(6), []

        def start() -> None:
            barrier.wait()
            r = c.post(RUN, json=VALID)
            codes.append((r.status_code, r.json().get("detail")))

        threads = [threading.Thread(target=start) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        assert sorted(codes, key=str) == sorted([(202, None)] + [(409, "eval_busy")] * 5, key=str)
        assert len(c.get(RUNS).json()["runs"]) == 1
        join_runner(app)


def test_the_mock_store_creates_at_most_one_unfinished_run_under_a_race():
    store, barrier, outcomes = InMemoryEvalStore(), threading.Barrier(8), []

    def create(i: int) -> None:
        barrier.wait()
        try:
            store.create_run(run_record(f"r{i}"))
            outcomes.append("created")
        except EvalBusy:
            outcomes.append("busy")

    threads = [threading.Thread(target=create, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(outcomes) == ["busy"] * 7 + ["created"]
    (run,) = store.list_runs()
    assert store.transition(run["id"], "running") and store.transition(run["id"], "succeeded")
    store.create_run(run_record("next"))  # a finished run no longer blocks


class CreateConn:
    """Records the create transaction; `unfinished` is what the busy check inside it sees."""

    def __init__(self, unfinished: bool) -> None:
        self.unfinished, self.statements = unfinished, []

    def execute(self, sql, params=None):
        flat = " ".join(sql.split())
        self.statements.append(flat)
        row = {"id": "x"} if self.unfinished and flat.startswith("SELECT id FROM eval_run") else None
        return SimpleNamespace(fetchone=lambda: row, fetchall=lambda: [])


@pytest.mark.parametrize("unfinished", [False, True])
def test_postgres_create_checks_busy_and_inserts_in_one_locked_transaction(unfinished):
    conn = CreateConn(unfinished)
    db = FakeDb(conn)
    store = PostgresEvalStore(db)
    store._ready = True
    record = {**run_record("3f1c9a2e-7b4d-4e8a-9c31-5d2e8f6a0b17"), "config": None}
    if unfinished:
        with pytest.raises(EvalBusy) as exc:
            store.create_run(record)
        assert exc.value.status_code == 409  # a 4xx: never retried by app.resilience
    else:
        store.create_run(record)
    assert db.names == ["create_eval_run"]  # one Db.run = one transaction
    lock, check, *rest = conn.statements
    assert lock.startswith("SELECT pg_advisory_xact_lock(")
    assert check.startswith("SELECT id FROM eval_run WHERE status = ANY(")
    assert [s.split(" (")[0] for s in rest] == ([] if unfinished else ["INSERT INTO eval_run"])


def test_a_cli_store_run_and_an_api_run_cannot_both_be_created(monkeypatch, ingested, cli_env, capsys):
    """Both stale busy checks pass; the store's atomic create still lets only one through, either way."""
    register(monkeypatch, SleepSuite(0.3))
    app = make_app(ingested[0])
    store = InMemoryEvalStore()
    app.state.eval_store = store
    monkeypatch.setattr(store, "has_unfinished", lambda: False)  # the race: both checks saw nothing
    monkeypatch.setattr(cli, "eval_store", lambda settings, adapters, persist: store)
    with client(app) as c:
        assert c.post(RUN, json=VALID).status_code == 202  # API first
        code = cli.main(["--suite", "retrieval", "--store", "--out", str(cli_env / "r")])
        assert code == 2 and capsys.readouterr().err.strip() == "eval_busy"
        join_runner(app)
        assert len(store.list_runs()) == 1
        busy = InMemoryEvalStore()
        busy.create_run(run_record("cli"))  # CLI first
        app.state.eval_store = busy
        monkeypatch.setattr(busy, "has_unfinished", lambda: False)
        r = c.post(RUN, json=VALID)
        assert (r.status_code, r.json()) == (409, {"detail": "eval_busy"})
        assert [x["id"] for x in busy.list_runs()] == ["cli"]


@pytest.fixture
def cli_env(monkeypatch, tmp_path):
    monkeypatch.setenv("MOCK_AZURE", "true")
    monkeypatch.setenv("AUTH_MODE", "mock")
    clock = FakeClock()
    monkeypatch.setattr("app.adapters.factory.build_adapters", lambda s: fake_adapters(clock))
    return tmp_path


# ------------------------------------------------------------ Lead item 2: stop when interrupted elsewhere


def _runner(suite, store, **kw) -> EvalRunner:
    clock = FakeClock()
    return EvalRunner(
        make_settings(),
        fake_adapters(clock),
        store,
        {suite.name: suite},
        clock=clock,
        sleep=clock.sleep,
        **kw,
    )


def test_a_run_marked_interrupted_elsewhere_stops_before_its_next_item():
    store = InMemoryEvalStore()
    items = tuple(f"E-{i:03d}" for i in range(1, 9))
    suite = SleepSuite(items=items)
    suite.on_item = lambda ctx, item_id: item_id == "E-003" and store.interrupt_unfinished(utc_now())
    runner = _runner(suite, store)
    out = runner.run(RunOptions(suite="retrieval", retriever="search"))
    assert suite.executed == ["E-001", "E-002", "E-003"]  # the in-flight item only; none after the mark
    assert out["status"] == "interrupted" and store.list_runs()[0]["status"] == "interrupted"
    assert out["progress"]["done"] == 3


def test_a_paused_run_marked_interrupted_elsewhere_stops_without_running_more_items():
    store = InMemoryEvalStore()
    suite = SleepSuite(items=("E-001", "E-002", "E-003"))
    polls = []

    def paused() -> bool:
        polls.append(1)
        if len(polls) == 3:
            store.interrupt_unfinished(utc_now())
        return len(suite.executed) >= 1

    runner = _runner(suite, store, pause=paused)
    out = runner.run(RunOptions(suite="retrieval", retriever="search"))
    assert suite.executed == ["E-001"] and out["status"] == "interrupted"


# ------------------------------------------------------------ Lead item 3: queued -> running fails cleanly


class NoStartStore(InMemoryEvalStore):
    """`queued -> running` is rejected (another process finished the run) or raises (the database)."""

    def __init__(self, raises: bool) -> None:
        super().__init__()
        self.raises = raises

    def transition(self, run_id, to, **fields):
        if to == "running":
            if self.raises:
                raise ConnectionError(f"server closed the connection: {QUESTION}")
            super().transition(run_id, "interrupted", ended_at=utc_now())
            return False
        return super().transition(run_id, to, **fields)


@pytest.mark.parametrize("raises,error_class", [(False, "EvalTransitionRejected"), (True, "ConnectionError")])
def test_cli_exits_3_with_the_class_when_the_run_cannot_start(
    cli_env, monkeypatch, capsys, raises, error_class
):
    register(monkeypatch, SleepSuite())
    store = NoStartStore(raises)
    monkeypatch.setattr(cli, "eval_store", lambda settings, adapters, persist: store)
    code = cli.main(["--suite", "retrieval", "--store", "--out", str(cli_env / "r")])
    captured = capsys.readouterr()
    assert code == 3 and captured.err == f"{error_class}\n"
    assert "Traceback" not in captured.err + captured.out and QUESTION not in captured.err + captured.out
    (run,) = store.list_runs()
    assert run["status"] == "interrupted" and not store.has_unfinished()


@pytest.mark.parametrize("raises,error_class", [(False, None), (True, "ConnectionError")])
def test_api_run_that_cannot_start_ends_interrupted_and_logs_the_class_only(
    monkeypatch, ingested, caplog, raises, error_class
):
    register(monkeypatch, SleepSuite())
    app = make_app(ingested[0])
    app.state.eval_store = NoStartStore(raises)
    with caplog.at_level(logging.INFO), client(app) as c:
        run_id = c.post(RUN, json=VALID).json()["run_id"]
        join_runner(app)
        d = detail(c, run_id)
        assert (d["status"], d["error_class"]) == ("interrupted", error_class)
        assert errors(d, "eval.run.detail.json") == [] and "Traceback" not in json.dumps(d)
        app.state.eval_store.raises = False
        assert c.post(RUN, json=VALID).status_code == 202  # not stuck busy
        join_runner(app)
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "eval run did not start (" + (error_class or "EvalTransitionRejected") + ")" in logged
    assert QUESTION not in logged and not any(r.exc_info for r in caplog.records)


# ---------------------------------------------------------------- D6 interlock


def _live_handle(app, origin: str | None = None, oid: str = "user-oid") -> LiveHandle:
    kw = {"origin": origin} if origin else {}
    settings = app.state.settings
    session = LiveSession.create(
        SessionConfig(source="script", script_id="SIM-A", **kw),
        store=app.state.adapters.store,
        retrieve=lambda *a, **k: None,
        settings=settings,
        clock=RealClock(),
        created_by_oid=oid,
        created_by_role="IR",
    )
    handle = LiveHandle(session, settings=settings, clock=RealClock(), script=None)
    app.state.live[session.id] = handle
    return handle


def test_start_is_409_live_active_while_a_non_eval_live_session_is_open(monkeypatch, ingested):
    from app.eval.live import HARNESS_OID

    register(monkeypatch, SleepSuite())
    app = make_app(ingested[0])
    with client(app) as c:
        created = c.post("/api/live/sessions", json={"source": "script"}, headers={"X-Mock-Role": "IR"})
        assert created.status_code == 201
        r = c.post(RUN, json=VALID)
        assert (r.status_code, r.json()) == (409, {"detail": "live_active"})
        assert errors(r.json(), "eval.error.json") == []
        session_id = created.json()["session_id"]
        assert (
            c.post(f"/api/live/sessions/{session_id}/stop", headers={"X-Mock-Role": "IR"}).status_code == 200
        )
        # A session named like the harness gets no exemption: only the server-side origin counts.
        harness = _live_handle(app, oid=HARNESS_OID)
        assert c.post(RUN, json=VALID).json() == {"detail": "live_active"}
        harness.session.stop()
        assert c.post(RUN, json=VALID).status_code == 202
        assert c.get(RUNS).json()["runs"][0]["status"] in ("queued", "running", "succeeded")
        join_runner(app)


def test_a_new_ir_session_pauses_the_run_at_the_next_item_and_stopping_it_resumes(monkeypatch, ingested):
    items = tuple(f"E-{i:03d}" for i in range(1, 9))
    suite = SleepSuite(0.1, items=items)
    register(monkeypatch, suite)
    app = make_app(ingested[0])
    with client(app) as c:
        run_id = c.post(RUN, json={"suite": "retrieval", "retriever": "search"}).json()["run_id"]
        wait_for(lambda: len(suite.executed) >= 2)
        created = c.post("/api/live/sessions", json={"source": "script"}, headers={"X-Mock-Role": "IR"})
        at_pause = len(suite.executed)
        time.sleep(0.6)  # six item-lengths
        assert len(suite.executed) <= at_pause + 1  # at most the item already in flight
        d = detail(c, run_id)
        assert d["status"] == "running" and d["progress"]["done"] < len(items)
        session_id = created.json()["session_id"]
        c.post(f"/api/live/sessions/{session_id}/stop", headers={"X-Mock-Role": "IR"})
        assert finished(c, run_id)["status"] == "succeeded" and suite.executed == list(items)


def test_eval_origin_sessions_neither_block_a_start_nor_pause_the_run(monkeypatch, ingested):
    items = ("E-001", "E-002", "E-003")
    suite = SleepSuite(0.05, items=items)
    app = make_app(ingested[0])
    suite.on_item = lambda ctx, item_id: item_id == "E-001" and _live_handle(app, origin="eval")
    register(monkeypatch, suite)
    with client(app) as c:
        _live_handle(app, origin="eval")
        r = c.post(RUN, json={"suite": "retrieval", "retriever": "search"})
        assert r.status_code == 202
        assert finished(c, r.json()["run_id"])["status"] == "succeeded" and suite.executed == list(items)
        assert all(h.session.cfg.origin == "eval" for h in app.state.live.values())


def test_a_suite_not_registered_yet_is_refused_before_anything_is_queued(ingested):
    with client(make_app(ingested[0])) as c:
        r = c.post(RUN, json={"suite": "grading", "retriever": "search"})
        assert (r.status_code, r.json()) == (422, {"detail": "invalid_request"})
        assert c.get(RUNS).json() == {"runs": []}


def test_no_client_request_can_set_origin(monkeypatch, ingested):
    register(monkeypatch, SleepSuite())
    app = make_app(ingested[0])
    with client(app) as c:
        r = c.post(
            "/api/live/sessions", json={"source": "script", "origin": "eval"}, headers={"X-Mock-Role": "IR"}
        )
        assert r.status_code == 422 and not app.state.live
        r = c.post(RUN, json={**VALID, "origin": "eval"})
        assert r.json() == {"detail": "invalid_request"}
        created = c.post("/api/live/sessions", json={"source": "script"}, headers={"X-Mock-Role": "IR"})
        (handle,) = app.state.live.values()
        assert created.status_code == 201 and handle.session.cfg.origin == "user"


def test_the_eval_live_harness_creates_its_sessions_with_origin_eval(monkeypatch):
    from app.eval import live

    seen = []

    class Stop(Exception):
        pass

    def create(cfg, **kw):
        seen.append(cfg)
        raise Stop

    monkeypatch.setattr(live.LiveSession, "create", create)
    adapters = SimpleNamespace(store=None)
    with pytest.raises(Stop):
        import asyncio

        asyncio.run(
            live.replay("SIM-A", "search", adapters=adapters, settings=make_settings(), clock=RealClock())
        )
    assert [c.origin for c in seen] == ["eval"]


# ---------------------------------------------------------------- lifecycle: timeouts, shutdown, startup


def test_the_per_run_timeout_interrupts_an_api_run(monkeypatch, ingested):
    suite = SleepSuite(0.4, items=tuple(f"E-{i:03d}" for i in range(1, 9)))
    register(monkeypatch, suite)
    with client(make_app(ingested[0], eval_run_timeout_s=1)) as c:
        run_id = c.post(RUN, json={"suite": "retrieval", "retriever": "search"}).json()["run_id"]
        d = finished(c, run_id)
        assert (d["status"], d["error_class"]) == ("interrupted", "TimeoutError")
        assert len(suite.executed) < 8


def test_the_per_item_timeout_applies_to_api_runs(monkeypatch, ingested):
    monkeypatch.setattr(core, "ITEM_TIMEOUT_S", 0.2)
    register(monkeypatch, SleepSuite(1.0, items=("E-001",)))
    with client(make_app(ingested[0])) as c:
        run_id = c.post(RUN, json=VALID).json()["run_id"]
        d = finished(c, run_id)
        assert d["status"] == "succeeded"
        assert d["items"]["rows"][0]["actual"]["error_class"] == "TimeoutError"


@pytest.mark.parametrize("item_s,grace_s", [(0.2, 5.0), (1.0, 0.1)])
def test_shutdown_leaves_the_run_interrupted(monkeypatch, ingested, item_s, grace_s):
    """Either the runner stops at its next item, or (a hung item) shutdown marks the run itself."""
    monkeypatch.setattr(eval_api, "SHUTDOWN_GRACE_S", grace_s)
    suite = SleepSuite(item_s, items=tuple(f"E-{i:03d}" for i in range(1, 9)))
    register(monkeypatch, suite)
    app = make_app(ingested[0])
    with client(app) as c:
        run_id = c.post(RUN, json={"suite": "retrieval", "retriever": "search"}).json()["run_id"]
        wait_for(lambda: suite.executed)
    run = app.state.eval_store.get_run(run_id)
    assert run["status"] == "interrupted" and run["ended_at"] is not None
    join_runner(app)  # the hung item finishes later; the run stays interrupted and runs nothing more
    assert app.state.eval_store.get_run(run_id)["status"] == "interrupted" and len(suite.executed) < 8


def test_startup_recovery_interrupts_runs_left_unfinished(monkeypatch, ingested):
    register(monkeypatch, SleepSuite())
    app = make_app(ingested[0])
    store = InMemoryEvalStore()
    store.create_run(
        {**run_record("3f1c9a2e-7b4d-4e8a-9c31-5d2e8f6a0b17"), "config": config_snapshot(make_settings())}
    )
    assert store.transition("3f1c9a2e-7b4d-4e8a-9c31-5d2e8f6a0b17", "running")
    app.state.eval_store = store
    with client(app) as c:
        r = c.post(RUN, json=VALID)  # waits for the recovery, then is not busy
        assert r.status_code == 202
        old = detail(c, "3f1c9a2e-7b4d-4e8a-9c31-5d2e8f6a0b17")
        assert old["status"] == "interrupted" and errors(old, "eval.run.detail.json") == []
        join_runner(app)


class FailingResultsStore(InMemoryEvalStore):
    def add_results(self, run_id, rows):
        raise RuntimeError(f"insert failed: {QUESTION} {INTERNAL}")


def test_a_failed_run_stores_and_logs_the_exception_class_only(monkeypatch, ingested, caplog):
    register(monkeypatch, SleepSuite())
    app = make_app(ingested[0])
    app.state.eval_store = FailingResultsStore()
    with caplog.at_level(logging.DEBUG), client(app) as c:
        run_id = c.post(RUN, json=VALID).json()["run_id"]
        d = finished(c, run_id)
    assert (d["status"], d["error_class"]) == ("failed", "RuntimeError")
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert QUESTION not in logged and INTERNAL not in logged and QUESTION not in json.dumps(d)
    assert not any(r.exc_info for r in caplog.records)


class FlakyFinishStore(InMemoryEvalStore):
    """The first terminal transition fails with a message carrying text (the database dropped)."""

    def __init__(self) -> None:
        super().__init__()
        self.failed_once = False

    def transition(self, run_id, to, **fields):
        if to not in ("running", "interrupted") and not self.failed_once:
            self.failed_once = True
            raise ConnectionError(f"lost: {QUESTION} {INTERNAL}")
        return super().transition(run_id, to, **fields)


def test_a_runner_crash_still_finishes_the_run_and_logs_the_class_only(monkeypatch, ingested, caplog):
    register(monkeypatch, SleepSuite())
    app = make_app(ingested[0])
    app.state.eval_store = FlakyFinishStore()
    with caplog.at_level(logging.DEBUG), client(app) as c:
        run_id = c.post(RUN, json=VALID).json()["run_id"]
        join_runner(app)
        d = detail(c, run_id)
        assert (d["status"], d["error_class"]) == ("failed", "ConnectionError")
        assert c.post(RUN, json=VALID).status_code == 202  # the slot is free again
        join_runner(app)
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "eval run failed (ConnectionError)" in logged
    assert QUESTION not in logged and INTERNAL not in logged and not any(r.exc_info for r in caplog.records)


class TrackingStore(InMemoryEvalStore):
    """Counts store calls in flight at once; each PostgresEvalStore call is one pooled connection."""

    def __init__(self) -> None:
        super().__init__()
        self.inflight = self.max_inflight = self.calls = 0
        self.guard = threading.Lock()

    def __getattribute__(self, name):
        attr = super().__getattribute__(name)
        if name.startswith("_") or name in ("guard", "inflight", "max_inflight", "calls", "raises"):
            return attr
        if not callable(attr):
            return attr

        def tracked(*args, **kwargs):
            with self.guard:
                self.inflight += 1
                self.calls += 1
                self.max_inflight = max(self.max_inflight, self.inflight)
            try:
                time.sleep(0.002)
                return attr(*args, **kwargs)
            finally:
                with self.guard:
                    self.inflight -= 1

        return tracked


def test_a_run_uses_at_most_one_database_connection_at_a_time(monkeypatch, ingested):
    register(monkeypatch, SleepSuite(items=tuple(f"E-{i:03d}" for i in range(1, 21)), paced=False))
    app = make_app(ingested[0])
    store = TrackingStore()
    app.state.eval_store = store
    with client(app) as c:
        assert c.post(RUN, json={"suite": "retrieval", "retriever": "both", "repeats": 2}).status_code == 202
        join_runner(app)
        time.sleep(0.05)
    assert store.calls > 80 and store.max_inflight == 1


def test_on_azure_the_eval_store_shares_the_app_database_pool(ingested):
    app = make_app(ingested[0])
    db = object()
    app.state.settings = SimpleNamespace(mock_azure=False)
    app.state.adapters = SimpleNamespace(store=SimpleNamespace(db=db))
    store = app.state.eval.store()
    assert isinstance(store, PostgresEvalStore) and store.db is db
    assert app.state.eval.store() is store  # one store for the app, no new pool per run


def test_eval_routes_are_documented_in_section_7():
    text = (Path(__file__).resolve().parents[1] / "SQUAD_BOOTSTRAP.md").read_text("utf-8")
    routes = {(r.path, tuple(sorted(r.methods))) for r in eval_api.router.routes}
    assert routes == {
        ("/api/eval/run", ("POST",)),
        ("/api/eval/runs", ("GET",)),
        ("/api/eval/runs/{run_id}", ("GET",)),
    }
    for path in ("POST /api/eval/run", "GET /api/eval/runs", "GET /api/eval/runs/{id}"):
        assert path in text


# ------------------------------------------------------ #151 Security follow-ups, Rob's item_ids decision

_FRESH_API_RUN = """
import sys, time
import app.eval.api
from app.eval import core
assert "retrieval" in core.SUITE_FACTORIES, "not registered by importing the API"
from fastapi.testclient import TestClient
from app.config import Settings
from app.main import create_app
app = create_app(Settings(_env_file=None, mock_azure=True, auth_mode="mock", mock_role="Admin"))
with TestClient(app, headers={"X-Mock-Role": "Admin", "Origin": "http://testserver"}) as c:
    r = c.post("/api/eval/run", json={"suite": "retrieval", "retriever": "search", "item_ids": ["E-001"]})
    assert r.status_code == 202, (r.status_code, r.text)
    run_id = r.json()["run_id"]
    end = time.monotonic() + 60
    while (d := c.get(f"/api/eval/runs/{run_id}").json())["status"] in ("queued", "running"):
        assert time.monotonic() < end, d["status"]
        time.sleep(0.05)
print(d["status"], d["progress"]["done"], "app.eval.__main__" in sys.modules)
"""


def test_a_retrieval_run_starts_through_the_api_with_no_test_registration():
    """#151 Security 1: the API registers the retrieval suite itself, not through `app/eval/__main__.py`."""
    import os
    import subprocess
    import sys

    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "MOCK_AZURE": "true", "AUTH_MODE": "mock", "PYTHONPATH": str(root)}
    out = subprocess.run(
        [sys.executable, "-c", _FRESH_API_RUN], cwd=root, env=env, capture_output=True, text=True, timeout=180
    )
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.split()[-3:] == ["succeeded", "1", "False"]


class BrokenStartStore(InMemoryEvalStore):
    """The database fails during the start path with a message that quotes text."""

    def __init__(self, failing: str) -> None:
        super().__init__()
        self.failing = failing

    def _fail(self, name: str) -> None:
        if name == self.failing:
            raise ConnectionError(f"server closed the connection: {QUESTION} {INTERNAL}")

    def has_unfinished(self):
        self._fail("has_unfinished")
        return super().has_unfinished()

    def create_run(self, run):
        self._fail("create_run")
        return super().create_run(run)


@pytest.mark.parametrize("failing", ["has_unfinished", "create_run"])
def test_a_database_failure_on_start_is_a_generic_500_and_logs_the_class_only(
    monkeypatch, ingested, caplog, failing
):
    """#151 Security 2: no message or traceback in the log, no stack in the response."""
    register(monkeypatch, SleepSuite())
    app = make_app(ingested[0])
    app.state.eval_store = BrokenStartStore(failing)
    with caplog.at_level(logging.DEBUG), client(app) as c:
        r = c.post(RUN, json=VALID)
        assert (r.status_code, r.text) == (500, "Internal Server Error")
        assert r.headers.get("x-content-type-options") == "nosniff"
        assert app.state.eval._thread is None  # nothing started
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "eval run start failed (ConnectionError)" in logged
    assert QUESTION not in logged and INTERNAL not in logged and "Traceback" not in logged
    assert not any(r.exc_info for r in caplog.records)


def test_clients_treat_an_absent_item_ids_as_all_items(monkeypatch, ingested):
    """Rob (#8): `item_ids` is omitted for the full set (null is rejected); absent means all items."""
    from tests.test_eval_contract import _example

    example = _example("eval.run.detail")
    assert example["item_ids"] is None
    del example["item_ids"]
    assert "- Items: all (pinned set)" in core.markdown(example)  # the report renderer
    stored = run_record("3f1c9a2e-7b4d-4e8a-9c31-5d2e8f6a0b17", "succeeded")
    del stored["item_ids"]
    summary = core.run_summary(stored)
    assert summary["item_ids"] is None and errors(summary, "eval.common.json", "/$defs/run_summary") == []
    assert cli.parse(["--suite", "retrieval"]).items is None  # the CLI omits it by default

    suite = SleepSuite()
    register(monkeypatch, suite)
    with client(make_app(ingested[0])) as c:
        r = c.post(RUN, json={"suite": "retrieval", "retriever": "search"})
        d = finished(c, r.json()["run_id"])
        assert d["item_ids"] is None and d["progress"]["total"] == len(suite.items) == 3
        assert suite.executed == list(suite.items)
        r = c.post(RUN, json={"suite": "retrieval", "retriever": "search", "item_ids": None})
        assert (r.status_code, r.json()) == (422, {"detail": "invalid_request"})
