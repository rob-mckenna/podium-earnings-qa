"""M7 S1 eval core: lifecycle, pacer (plan v2 A1), timeouts, DDL + store, snapshot allowlist (C-S1), report"""

from __future__ import annotations

import inspect
import json
import re
import threading
import typing
from pathlib import Path
from types import SimpleNamespace

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.adapters.factory import build_adapters
from app.adapters.pg_schema import EVAL_DDL, ddl_statements
from app.adapters.postgres import LIVE_LOCK_KEY, REHEARSAL_LOCK_KEY, PostgresStore
from app.config import Settings
from app.eval import __main__ as cli
from app.eval import core
from app.eval.core import CHAT_ADAPTERS, ChatPacer, EvalRunner, RunOptions, metric_row, sample
from app.eval.store import EVAL_LOCK_KEY, InMemoryEvalStore, PostgresEvalStore, utc_now
from app.models import Candidate
from tests.conftest import make_settings
from tests.test_eval_contract import BASELINE, errors, load

QUESTION = "What is Contoso Health's FY26 EPS guidance range"
RATIONALE = "the model reasoned that the margin block fits"
INTERNAL = "[Internal] board-only pricing note"
TEXTS = (QUESTION, RATIONALE, INTERNAL)


class FakeClock:
    """Virtual monotonic clock; `sleep` advances it, so pacer waits cost no real time."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


class FakeChat:
    """One chat adapter; each call takes `call_s` of virtual time."""

    def __init__(self, clock: FakeClock, call_s: float = 0.0) -> None:
        self.clock, self.call_s, self.calls = clock, call_s, 0

    def _call(self, *args, **kwargs):
        self.calls += 1
        self.clock.now += self.call_s
        return SimpleNamespace(block_id="FQ-001", confidence=0.9, rationale=RATIONALE)

    pick = split = grade = coach = extract = _call


def fake_adapters(clock: FakeClock, call_s: float = 0.0) -> SimpleNamespace:
    return SimpleNamespace(**{name: FakeChat(clock, call_s) for name in CHAT_ADAPTERS}, store=None)


def part_actual(outcome: str = "correct", block: str | None = "FQ-001") -> dict:
    return {
        "outcome": outcome,
        "abstained": outcome == "abstain",
        "block_id": None if outcome == "abstain" else block,
        "confidence": 0.9,
        "deterministic": False,
        "rule_id": None,
        "guard_swapped": False,
        "picked_block_id": block,
        "low_retrieval_support": False,
        "top_block_id": block,
        "top_score": 0.9,
        "candidates": [{"block_id": block, "score": 0.9}],
        "missing_part": False,
        "detected": None,
        "published_parts": None,
        "error_class": None,
    }


PART_EXPECTED = {"expected_id": "FQ-001", "acceptable_ids": [], "kind": "paraphrase", "context_id": None}


class FakeSuite:
    """A deterministic suite: each item calls each of `calls` `per_call` times and times its picks with the
    context clock; a pick slower than `pick_budget_s` abstains (like a call over its budget)."""

    def __init__(
        self,
        name: str = "retrieval",
        *,
        paced: bool | None = None,
        items: tuple[str, ...] = ("E-001", "E-002", "E-003"),
        calls: tuple[str, ...] = ("picker",),
        per_call: int = 1,
        declared: int | None = None,
        pick_budget_s: float = 5.0,
        leak: bool = False,
        free_text_value: bool = False,
        fail_on: str | None = None,
        on_item=None,
    ) -> None:
        self.name = name
        self.paced = name != "live" if paced is None else paced
        self.uses_retriever = name != "grading"
        self.items, self.calls, self.per_call = items, calls, per_call
        self.declared = len(calls) * per_call if declared is None else declared
        self.pick_budget_s, self.leak, self.free_text_value = pick_budget_s, leak, free_text_value
        self.fail_on, self.on_item = fail_on, on_item

    def item_ids(self, selected):
        return [i for i in self.items if selected is None or i in selected]

    def max_chat_calls(self, item_id):
        return self.declared

    def run_item(self, ctx, item_id):
        if self.on_item:
            self.on_item(ctx, item_id)
        if item_id == self.fail_on:
            raise RuntimeError(f"failure that quotes the question: {QUESTION}")
        t0 = ctx.clock()
        result = None
        for name in self.calls:
            for _ in range(self.per_call):
                result = getattr(getattr(ctx.adapters, name), _METHOD[name])(QUESTION, [])
        pick_s = ctx.clock() - t0
        outcome = "abstain" if pick_s > self.pick_budget_s else "correct"
        if self.name == "grading":
            row = {
                "item_id": item_id,
                "expected": {
                    "category": "paraphrase_correct",
                    "points": [{"key_point_id": "FQ-001-KP1", "verdict": "covered"}],
                    "wrong_figure_key_point_id": None,
                },
                "actual": {
                    "points": [{"key_point_id": "FQ-001-KP1", "verdict": "covered", "figure_result": None}],
                    "error_class": None,
                },
                "ok": True,
                "ok_strict": True,
                "part": 0,
                "timings": {"grade_ms": pick_s * 1000},
            }
        else:
            row = {
                "item_id": item_id,
                "part": 0,
                "expected": dict(PART_EXPECTED),
                "actual": part_actual(outcome),
                "ok": outcome == "correct",
                "ok_strict": outcome == "correct",
                "timings": {"pick_ms": pick_s * 1000, "total_ms": (ctx.clock() - t0) * 1000},
            }
        if self.leak:
            row["question"] = QUESTION
            row["actual"]["rationale"] = getattr(result, "rationale", RATIONALE)
            row["expected"]["question"] = QUESTION
            row["timings"]["note"] = INTERNAL
        if self.free_text_value:
            row["actual"]["picked_block_id"] = INTERNAL
        return [row]

    def error_rows(self, ctx, item_id, error_class):
        if self.name == "grading":
            return [
                {
                    "item_id": item_id,
                    "expected": {"category": "omission", "points": [], "wrong_figure_key_point_id": None},
                    "actual": {"points": [], "error_class": error_class},
                    "ok": False,
                    "timings": {},
                }
            ]
        actual = {
            **part_actual("error", None),
            "candidates": [],
            "error_class": error_class,
            "top_score": None,
        }
        return [
            {"item_id": item_id, "part": 0, "expected": dict(PART_EXPECTED), "actual": actual, "ok": False}
        ]

    def metrics(self, rows, *, repeats, retrievers):
        out = []
        for retriever in retrievers if self.uses_retriever else (None,):
            per_repeat, wrong = [], []
            for r in range(1, repeats + 1):
                mine = [x for x in rows if x["repeat"] == r and x["retriever"] == retriever]
                per_repeat.append(sample(sum(1 for x in mine if x["ok"]), len(mine)))
                wrong.append(sample(sum(1 for x in mine if x["actual"].get("outcome") == "wrong"), len(mine)))
            target = {"op": ">=", "value": 0.9, "judged_on": "mean", "scope": "mock"}
            out.append(
                metric_row(
                    suite=self.name,
                    retriever=retriever,
                    name="top1",
                    unit="ratio",
                    per_repeat=per_repeat,
                    variant="lenient",
                    target=target,
                )
            )
            cw_target = {"op": "==", "value": 0, "judged_on": "every_repeat", "scope": "mock"}
            cw = [sample(s["num"], s["den"], s["num"]) for s in wrong]
            out.append(
                metric_row(
                    suite=self.name,
                    retriever=retriever,
                    name="confident_wrong",
                    unit="count",
                    per_repeat=cw,
                    target=cw_target,
                )
            )
        return {"rows": out}


_METHOD = {"picker": "pick", "splitter": "split", "grader": "grade", "coach": "coach", "keypoints": "extract"}


def runner_for(suites, *, clock=None, adapters=None, settings=None, store=None, **kw) -> EvalRunner:
    clock = clock or FakeClock()
    return EvalRunner(
        settings or make_settings(),
        adapters if adapters is not None else fake_adapters(clock),
        store or InMemoryEvalStore(),
        {s.name: s for s in suites},
        clock=clock,
        sleep=clock.sleep,
        **kw,
    )


# ---------------------------------------------------------------- settings (§8 D2)


def test_eval_settings_have_the_section_8_names_defaults_and_ranges(monkeypatch):
    s = make_settings()
    assert (s.eval_max_chat_per_min, s.eval_run_timeout_s, s.eval_default_repeats) == (40, 14400, 1)
    monkeypatch.setenv("EVAL_MAX_CHAT_PER_MIN", "12")
    monkeypatch.setenv("EVAL_DEFAULT_REPEATS", "7")
    assert (
        Settings(_env_file=None).eval_max_chat_per_min,
        Settings(_env_file=None).eval_default_repeats,
    ) == (12, 7)
    for bad in ({"eval_default_repeats": 11}, {"eval_default_repeats": 0}, {"eval_max_chat_per_min": 0}):
        with pytest.raises(ValueError):
            make_settings(**bad)
    example = (Path(__file__).resolve().parents[1] / ".env.example").read_text(encoding="utf-8")
    for line in ("EVAL_MAX_CHAT_PER_MIN=40", "EVAL_RUN_TIMEOUT_S=14400", "EVAL_DEFAULT_REPEATS=1"):
        assert line in example.splitlines()


# ---------------------------------------------------------------- DDL + store


class CatalogConn:
    """Enough of PostgreSQL's catalogue to prove the DDL is idempotent: re-creating an object without
    IF NOT EXISTS fails as PostgreSQL would."""

    def __init__(self) -> None:
        self.objects: set[str] = set()
        self.statements: list[tuple[str, list]] = []

    def execute(self, sql, params=None):
        flat = " ".join(sql.split())
        self.statements.append((flat, list(params or [])))
        created = _CREATE.match(flat)
        if created:
            name = created.group(1)
            if name in self.objects and "IF NOT EXISTS" not in flat:
                raise RuntimeError(f"relation {name} already exists")
            self.objects.add(name)
        return SimpleNamespace(fetchone=lambda: None, fetchall=lambda: [])


_CREATE = re.compile(r"^CREATE (?:UNIQUE )?(?:TABLE|INDEX|EXTENSION)(?: IF NOT EXISTS)? (\S+)")


class FakeDb:
    def __init__(self, conn) -> None:
        self.conn, self.names = conn, []

    def run(self, name, fn, timeout_s=None):
        self.names.append(name)
        return fn(self.conn)


def test_eval_ddl_runs_twice_under_its_own_advisory_lock():
    conn = CatalogConn()
    db = FakeDb(conn)
    for _ in range(2):  # two app instances (or a restart): each ensures the tables once
        store = PostgresEvalStore(db)
        store._ensure()
        store._ensure()
    assert db.names == ["ensure_eval_tables", "ensure_eval_tables"]
    assert {"eval_run", "eval_result", "eval_result_run_idx"} <= conn.objects
    locks = [p for s, p in conn.statements if "pg_advisory_xact_lock" in s]
    assert locks == [[EVAL_LOCK_KEY], [EVAL_LOCK_KEY]]
    assert len({EVAL_LOCK_KEY, LIVE_LOCK_KEY, REHEARSAL_LOCK_KEY}) == 3
    full = CatalogConn()
    for _ in range(2):  # and the full schema (Database.ensure_schema) includes them, also idempotently
        for stmt in ddl_statements(1536):
            full.execute(stmt)
    assert {"eval_run", "eval_result"} <= full.objects


def test_eval_tables_hold_ids_only_cascade_and_are_never_purged():
    ddl = " ".join(" ".join(EVAL_DDL).split())
    assert "REFERENCES eval_run (id) ON DELETE CASCADE" in ddl
    assert "CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'interrupted'))" in ddl
    result_ddl = next(s for s in EVAL_DDL if "TABLE IF NOT EXISTS eval_result" in s)
    columns = {line.split()[0] for line in result_ddl.splitlines()[1:-1]}
    assert columns == {
        "id",
        "run_id",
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
    }
    assert "eval_" not in inspect.getsource(PostgresStore.purge_before)


def test_status_transitions_only_move_forward():
    store = InMemoryEvalStore()
    store.create_run(run_record("r1"))
    assert store.transition("r1", "succeeded", ended_at=utc_now()) is False  # queued cannot finish
    assert store.transition("r1", "running", started_at=utc_now()) is True
    assert store.transition("r1", "running") is False
    assert store.transition("r1", "queued") is False
    assert store.transition("r1", "succeeded", ended_at=utc_now()) is True
    for to in ("running", "failed", "interrupted", "queued"):
        assert store.transition("r1", to) is False
    assert store.get_run("r1")["status"] == "succeeded"
    with pytest.raises(ValueError):
        store.transition("r1", "failed", error_message="x")  # unknown column
    with pytest.raises(ValueError):
        store.create_run({**run_record("r2"), "status": "running"})


def run_record(run_id: str, status: str = "queued") -> dict:
    return {
        "id": run_id,
        "suite": "retrieval",
        "retriever": "both",
        "status": status,
        "repeats": 1,
        "item_ids": None,
        "created_at": utc_now(),
        "git_sha": None,
        "config": {"mock_azure": True},
    }


@pytest.mark.parametrize("path", [[], ["running"]])
def test_running_and_queued_runs_become_interrupted_at_startup(path):
    store = InMemoryEvalStore()
    for run_id, done in (("s", ["running", "succeeded"]), ("f", ["running", "failed"]), ("u", path)):
        store.create_run(run_record(run_id))  # one unfinished run at most (the store refuses a second)
        for to in done:
            assert store.transition(run_id, to)
    now = utc_now()
    assert store.interrupt_unfinished(now) == 1
    status = {r["id"]: (r["status"], r["ended_at"]) for r in store.list_runs()}
    assert status == {
        "u": ("interrupted", now),
        "s": ("succeeded", None),
        "f": ("failed", None),
    }
    assert store.transition("u", "succeeded") is False  # an interrupted run never comes back
    assert store.interrupt_unfinished(now) == 0


class RecoveryConn:
    def __init__(self, present: bool) -> None:
        self.present, self.statements = present, []

    def execute(self, sql, params=None):
        self.statements.append((" ".join(sql.split()), list(params or [])))
        if "to_regclass" in sql:
            return SimpleNamespace(fetchone=lambda: {"present": self.present})
        return SimpleNamespace(fetchall=lambda: [{"id": "a"}], fetchone=lambda: {"id": "a"})


def test_postgres_startup_recovery_interrupts_unfinished_runs_without_creating_tables():
    absent = RecoveryConn(present=False)
    assert PostgresEvalStore(FakeDb(absent)).interrupt_unfinished(utc_now()) == 0
    assert not any(s.startswith(("CREATE", "UPDATE")) for s, _ in absent.statements)
    present = RecoveryConn(present=True)
    now = utc_now()
    assert PostgresEvalStore(FakeDb(present)).interrupt_unfinished(now) == 1
    sql, params = present.statements[-1]
    assert sql.startswith("UPDATE eval_run SET status = 'interrupted'") and params == [
        now,
        ["queued", "running"],
    ]


def test_postgres_busy_check_reads_unfinished_runs_without_creating_tables():
    absent = RecoveryConn(present=False)
    assert PostgresEvalStore(FakeDb(absent)).has_unfinished() is False
    assert not any(s.startswith(("CREATE", "UPDATE")) for s, _ in absent.statements)
    present = RecoveryConn(present=True)
    assert PostgresEvalStore(FakeDb(present)).has_unfinished() is True
    sql, params = present.statements[-1]
    assert sql.startswith("SELECT id FROM eval_run WHERE status = ANY(%s)") and params == [
        ["queued", "running"]
    ]


def test_postgres_transitions_are_conditional_on_the_allowed_source_states():
    conn = RecoveryConn(present=True)
    store = PostgresEvalStore(FakeDb(conn))
    store._ready = True
    assert store.transition("r1", "succeeded", error_class=None) is True
    sql, params = conn.statements[-1]
    assert "WHERE id = %s::uuid AND status = ANY(%s)" in sql and params[-2:] == ["r1", ["running"]]
    assert store.transition("r1", "queued") is False  # nothing moves back to queued: no SQL at all
    assert len(conn.statements) == 1


# ---------------------------------------------------------------- pacer (A1)


def _max_in_any_window(times: list[float], window: float = 60.0) -> int:
    return max(sum(1 for u in times if t - window < u <= t) for t in times)


def test_pacer_allows_at_most_40_calls_in_any_60_s_window():
    clock = FakeClock()
    pacer = ChatPacer(40, clock=clock, sleep=clock.sleep)
    for i in range(200):
        n = (1, 2, 3, 5, 8)[i % 5]
        pacer.admit(n)
        for _ in range(n):
            clock.now += 0.05  # each call takes 50 ms
            pacer.charge()
    assert pacer.calls == 760 and len(pacer.times) == 760
    assert _max_in_any_window(pacer.times) <= 40
    assert pacer.waits > 0 and pacer.in_call_waits == 0
    # 760 calls at <= 40/min need at least 18 full windows of virtual time
    assert pacer.times[-1] - pacer.times[0] >= 18 * 60


def test_pacer_still_holds_the_limit_when_a_suite_under_declares():
    clock = FakeClock()
    pacer = ChatPacer(40, clock=clock, sleep=clock.sleep)
    for _ in range(50):
        pacer.admit(1)
        for _ in range(3):  # three calls on a one-call reservation
            pacer.charge()
    assert _max_in_any_window(pacer.times) <= 40 and pacer.in_call_waits > 0
    assert pacer.unreserved_calls == 100


def test_an_unenforced_pacer_skips_the_waits_but_keeps_the_accounting():
    clock = FakeClock()
    pacer = ChatPacer(40, clock=clock, sleep=clock.sleep, enforce=False)
    for _ in range(50):
        pacer.admit(1)
        for _ in range(3):  # under-declared, as above
            pacer.charge()
    assert clock.slept == [] and pacer.waits == 0 and pacer.waited_s == 0
    assert pacer.calls == len(pacer.times) == 150 and set(pacer.times) == {clock.now}
    assert pacer.unreserved_calls == 100 and pacer.in_call_waits > 0 and pacer.skipped_waits > 0
    honest = ChatPacer(40, clock=clock, sleep=clock.sleep, enforce=False)
    for _ in range(50):
        honest.admit(2)
        honest.charge()
        honest.charge()
    assert honest.calls == 100 and honest.unreserved_calls == honest.in_call_waits == 0
    assert honest.skipped_waits > 0 and clock.slept == []


@pytest.mark.parametrize(("mock_azure", "pace_waits", "enforced"), [(True, None, False), (True, True, True)])
def test_the_runner_skips_pacer_waits_in_mock_mode_only(mock_azure, pace_waits, enforced):
    clock = FakeClock()
    items = tuple(f"E-{i:03d}" for i in range(1, 31))
    suite = FakeSuite(items=items, calls=CHAT_ADAPTERS, per_call=2)
    runner = runner_for([suite], clock=clock, pace_waits=pace_waits)
    detail = runner.run(RunOptions(suite="retrieval", retriever="search"))
    assert detail["status"] == "succeeded" and runner.pacer.enforce is enforced
    assert runner.pacer.calls == 300 and runner.pacer.unreserved_calls == runner.pacer.in_call_waits == 0
    assert (runner.pacer.waits > 0) is enforced and (runner.pacer.skipped_waits > 0) is not enforced
    assert (_max_in_any_window(runner.pacer.times) <= 40) is enforced


def test_the_runner_enforces_pacer_waits_on_azure():
    settings = make_settings(mock_azure=False, auth_mode="easyauth")
    runner = runner_for([FakeSuite()], settings=settings)
    assert runner.pacer.enforce is True


def test_every_chat_adapter_call_of_a_paced_suite_is_paced():
    clock = FakeClock()
    adapters = fake_adapters(clock)
    items = tuple(f"E-{i:03d}" for i in range(1, 31))
    suite = FakeSuite(items=items, calls=CHAT_ADAPTERS, per_call=2)
    runner = runner_for([suite], clock=clock, adapters=adapters, pace_waits=True)
    detail = runner.run(RunOptions(suite="retrieval", retriever="search"))
    made = {name: getattr(adapters, name).calls for name in CHAT_ADAPTERS}
    assert made == {name: 60 for name in CHAT_ADAPTERS}
    assert runner.pacer.calls == sum(made.values()) == 300
    assert runner.pacer.in_call_waits == 0 and _max_in_any_window(runner.pacer.times) <= 40
    assert detail["status"] == "succeeded"
    # the real mock adapters are wrapped too
    real = build_adapters(make_settings())
    paced = core.paced_adapters(real, runner.pacer)
    before = runner.pacer.calls
    paced.picker.pick(QUESTION, [Candidate("FQ-001", 0.9, "t", "block", None)])
    assert runner.pacer.calls == before + 1 and paced.store is real.store and real.picker is not paced.picker


def test_the_live_suite_is_never_paced():
    clock = FakeClock()
    adapters = fake_adapters(clock)
    live = FakeSuite("live", items=("SIM-A:S-4", "SIM-A:S-6", "SIM-B:S-3"), per_call=50)
    runner = runner_for([live], clock=clock, adapters=adapters)
    detail = runner.run(RunOptions(suite="live", retriever="both"))
    assert adapters.picker.calls == 50 * 3 * 2  # 150 calls per retriever in zero virtual time
    assert runner.pacer.waits == 0 and runner.pacer.calls == 0 and clock.slept == []
    assert detail["status"] == "succeeded" and detail["progress"] == {"done": 6, "total": 6}


def test_a_30_s_pacer_wait_is_outside_the_timed_and_budgeted_region():
    clock = FakeClock()
    adapters = fake_adapters(clock, call_s=0.1)
    suite = FakeSuite(items=("E-001",), pick_budget_s=5.0)
    runner = runner_for([suite], clock=clock, adapters=adapters, item_timeout_s=20.0, pace_waits=True)
    runner.pacer.admit(40)  # the window is full ...
    for _ in range(40):
        runner.pacer.charge()
    clock.now += 30.0  # ... and frees up in 30 s
    detail = runner.run(RunOptions(suite="retrieval", retriever="search"))
    assert clock.slept == [pytest.approx(30.0)] and runner.pacer.waits == 1
    (row,) = detail["items"]["rows"]
    assert row["timings"] == {"pick_ms": 100, "total_ms": 100}  # the wait is not in any stage
    assert row["actual"]["outcome"] == "correct" and row["actual"]["error_class"] is None  # no budget abstain
    assert row["ok"] is True and detail["status"] == "succeeded"


# ---------------------------------------------------------------- lifecycle and timeouts


def test_a_run_moves_queued_running_succeeded_and_stores_one_row_per_part_per_repeat():
    clock = FakeClock()
    seen = []
    store = InMemoryEvalStore()
    suite = FakeSuite(on_item=lambda ctx, item: seen.append(store.get_run(run_id)["status"]))
    runner = runner_for([suite], clock=clock, store=store, git_sha="abc1234")
    options = RunOptions(suite="retrieval", retriever="both", repeats=2)
    run_id = runner.create(options)
    assert store.get_run(run_id)["status"] == "queued"
    detail = runner.execute(run_id, options)
    assert set(seen) == {"running"}
    assert detail["status"] == "succeeded" and detail["items"]["total"] == 3 * 2 * 2
    assert detail["progress"] == {"done": 12, "total": 12} and detail["git_sha"] == "abc1234"
    assert errors(detail, "eval.run.detail.json") == []
    assert {(r["retriever"], r["repeat"]) for r in detail["items"]["rows"]} == {
        (r, n) for r in ("search", "pgvector") for n in (1, 2)
    }
    with pytest.raises(RuntimeError):
        runner.execute(run_id, options)  # a finished run cannot run again


def test_an_item_error_is_recorded_by_class_and_the_run_continues():
    suite = FakeSuite(fail_on="E-002")
    detail = runner_for([suite]).run(RunOptions(suite="retrieval", retriever="search"))
    assert detail["status"] == "succeeded"
    by_item = {r["item_id"]: r["actual"] for r in detail["items"]["rows"]}
    assert by_item["E-002"]["outcome"] == "error" and by_item["E-002"]["error_class"] == "RuntimeError"
    assert by_item["E-001"]["outcome"] == by_item["E-003"]["outcome"] == "correct"
    assert QUESTION not in json.dumps(detail)


def test_an_item_over_its_timeout_becomes_a_timeout_row():
    clock = FakeClock()
    suite = FakeSuite(
        items=("E-001", "E-002"), on_item=lambda ctx, item: item == "E-001" and clock.sleep(25.0)
    )
    detail = runner_for([suite], clock=clock, item_timeout_s=20.0).run(
        RunOptions(suite="retrieval", retriever="search")
    )
    actual = {r["item_id"]: r["actual"] for r in detail["items"]["rows"]}
    assert actual["E-001"]["error_class"] == "TimeoutError" and actual["E-002"]["outcome"] == "correct"


def test_a_hung_item_is_abandoned_after_the_real_timeout():
    release = threading.Event()
    suite = FakeSuite(items=("E-001", "E-002"), on_item=lambda ctx, item: item == "E-001" and release.wait(5))
    runner = EvalRunner(
        make_settings(),
        fake_adapters(FakeClock()),
        InMemoryEvalStore(),
        {"retrieval": suite},
        item_timeout_s=0.2,
    )
    try:
        detail = runner.run(RunOptions(suite="retrieval", retriever="search"))
    finally:
        release.set()
    actual = {r["item_id"]: r["actual"] for r in detail["items"]["rows"]}
    assert actual["E-001"]["error_class"] == "TimeoutError" and actual["E-002"]["outcome"] == "correct"


def test_a_run_over_eval_run_timeout_s_becomes_interrupted():
    clock = FakeClock()
    items = tuple(f"E-{i:03d}" for i in range(1, 6))
    suite = FakeSuite(items=items, on_item=lambda ctx, item: clock.sleep(0.6))
    runner = runner_for([suite], clock=clock, settings=make_settings(eval_run_timeout_s=1))
    detail = runner.run(RunOptions(suite="retrieval", retriever="search"))
    assert detail["status"] == "interrupted" and detail["error_class"] == "TimeoutError"
    assert detail["progress"] == {"done": 2, "total": 5} and detail["verdict"] is None
    assert detail["ended_at"] is not None and errors(detail, "eval.run.detail.json") == []


def test_a_stop_request_interrupts_the_run_before_the_next_item():
    holder = {}
    suite = FakeSuite(on_item=lambda ctx, item: item == "E-002" and holder["runner"].request_stop())
    holder["runner"] = runner = runner_for([suite])
    detail = runner.run(RunOptions(suite="retrieval", retriever="search"))
    assert detail["status"] == "interrupted" and detail["progress"] == {"done": 2, "total": 3}


def test_an_unregistered_suite_cannot_be_queued():
    runner = runner_for([FakeSuite()])
    with pytest.raises(LookupError):
        runner.create(RunOptions(suite="all"))
    with pytest.raises(LookupError):
        core.build_suites(["grading"], make_settings(), None, factories={})


@pytest.mark.parametrize(
    "kw",
    [
        {"repeats": 0},
        {"repeats": 11},
        {"item_ids": ()},
        {"item_ids": ("E-1",)},
        {"item_ids": ("E-001", "E-001")},
        {"item_ids": (QUESTION,)},
        {"suite": "ab"},
        {"retriever": "bm25"},
    ],
)
def test_run_options_reject_bad_requests(kw):
    with pytest.raises(ValueError):
        RunOptions(**{"suite": "retrieval", **kw})


# ---------------------------------------------------------------- rows and traces (no text)


def _spans(monkeypatch) -> InMemorySpanExporter:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(core, "_tracer", provider.get_tracer("test"))
    return exporter


def test_rows_and_spans_hold_ids_scores_and_timings_only(monkeypatch):
    exporter = _spans(monkeypatch)
    clock = FakeClock()
    retrieval = FakeSuite(leak=True)
    grading = FakeSuite("grading", items=("PA-001", "PA-002"), calls=("grader", "coach"), leak=True)
    runner = runner_for([retrieval, grading], clock=clock, pace_waits=True)
    runner.pacer.admit(40)
    for _ in range(40):
        runner.pacer.charge()  # force one pacer wait span
    detail = runner.run(RunOptions(suite="retrieval", retriever="both"))
    detail2 = runner_for([retrieval, grading], clock=clock).run(RunOptions(suite="grading"))
    rows = detail["items"]["rows"] + detail2["items"]["rows"]
    assert len(rows) == 3 * 2 + 2
    for row in rows:
        assert errors(row, "eval.result.json") == [], row
    grading_rows = detail2["items"]["rows"]
    assert all(r["retriever"] is None and r["part"] is None and r["ok_strict"] is None for r in grading_rows)
    spans = exporter.get_finished_spans()
    assert {s.name for s in spans} == {"eval.run", "eval.item", "eval.pacer.wait"}
    dumped = json.dumps([detail, detail2]) + repr([dict(s.attributes) for s in spans])
    dumped += repr([e.attributes for s in spans for e in s.events]) + repr(
        [s.status.description for s in spans]
    )
    for text in TEXTS:
        assert text not in dumped
    stored = json.dumps(rows)
    assert "rationale" not in stored and "question" not in stored and "note" not in stored


def test_a_free_text_value_fails_the_run_by_class_and_stores_nothing(monkeypatch):
    exporter = _spans(monkeypatch)
    store = InMemoryEvalStore()
    detail = runner_for([FakeSuite(free_text_value=True)], store=store).run(
        RunOptions(suite="retrieval", retriever="search")
    )
    assert detail["status"] == "failed" and detail["error_class"] == "ValueError"
    assert detail["items"]["total"] == 0 and errors(detail, "eval.run.detail.json") == []
    dumped = json.dumps(detail, default=str) + repr(
        [dict(s.attributes) for s in exporter.get_finished_spans()]
    )
    assert INTERNAL not in dumped
    (run,) = [s for s in exporter.get_finished_spans() if s.name == "eval.run"]
    assert run.attributes["error.type"] == "ValueError" and run.status.description is None


# ---------------------------------------------------------------- config snapshot (C-S1)

SENTINEL = "denylist-sentinel-7f3a"
CONFIG_KEYS = set(load("eval.common.json")["$defs"]["config"]["required"])


def _sentinel_settings() -> Settings:
    overrides = {}
    for name, info in Settings.model_fields.items():
        if info.annotation is str and name not in CONFIG_KEYS and name != "data_dir":
            overrides[name] = f"https://{SENTINEL}.example/{name}" if "endpoint" in name else SENTINEL
    return make_settings(
        mock_azure=False,
        auth_mode="easyauth",
        chat_deployment="chat-dep",
        embedding_deployment="embed-dep",
        **overrides,
    )


def test_config_snapshot_is_the_allowlist_and_never_carries_other_settings():
    settings = _sentinel_settings()
    assert sum(SENTINEL in str(v) for v in settings.model_dump().values()) >= 10  # the sentinel is out there
    snap = core.config_snapshot(settings, live_speed=2, live_clock="virtual")
    assert set(snap) == CONFIG_KEYS
    assert SENTINEL not in json.dumps(snap)
    assert errors(snap, "eval.common.json", "/$defs/config") == []
    assert (snap["chat_deployment"], snap["embedding_deployment"], snap["mock_azure"]) == (
        "chat-dep",
        "embed-dep",
        False,
    )
    assert (snap["live_speed"], snap["live_clock"]) == (2, "virtual")
    mock = core.config_snapshot(make_settings())
    assert (mock["chat_deployment"], mock["live_speed"], mock["live_clock"]) == (None, None, None)
    # what a run stores is that snapshot
    store = InMemoryEvalStore()
    run_id = runner_for([FakeSuite()], settings=settings, store=store).create(RunOptions(suite="retrieval"))
    assert store.get_run(run_id)["config"] == core.config_snapshot(settings)


def test_baseline_label_needs_the_full_item_set_and_matching_data_hashes():
    snap = core.config_snapshot(make_settings())
    assert snap["eval_set_sha256"] == BASELINE["eval_set"]["sha256"]
    assert snap["practice_answers_sha256"] == BASELINE["practice_answers"]["sha256"]
    assert snap["live_script_sha256"] == BASELINE["live_script"]["sha256"]
    assert core.baseline_label(snap, None) == "m7-v1"
    assert core.baseline_label(snap, ["E-001"]) is None
    assert core.baseline_label({**snap, "eval_set_sha256": "0" * 64}, None) is None


# ---------------------------------------------------------------- metrics, determinism, report


class MockPickerSuite(FakeSuite):
    """Retrieval-shaped suite on the real mock picker (deterministic), with a wrong answer and an abstain."""

    def run_item(self, ctx, item_id):
        n = int(item_id[2:])
        cands = [
            Candidate(f"FQ-{n:03d}", 0.9 - n / 100, "t", "block", None),
            Candidate("FQ-099", 0.5, "t", "block", None),
        ]
        t0 = ctx.clock()
        pick = ctx.adapters.picker.pick(QUESTION, cands)
        ctx.clock.now += 0.25 * n  # a stage time that differs per item
        outcome = "wrong" if n == 2 else "abstain" if pick.confidence < 0.7 else "correct"
        actual = part_actual(outcome, pick.block_id)
        actual["confidence"] = pick.confidence
        return [
            {
                "item_id": item_id,
                "part": 0,
                "expected": dict(PART_EXPECTED),
                "actual": actual,
                "ok": outcome == "correct",
                "ok_strict": outcome == "correct",
                "timings": {"pick_ms": (ctx.clock() - t0) * 1000},
            }
        ]

    def metrics(self, rows, *, repeats, retrievers):
        out = super().metrics(rows, repeats=repeats, retrievers=retrievers)
        for retriever in retrievers:
            ms = [
                sample(
                    None, len(rows), max(r["timings"]["pick_ms"] for r in rows if r["retriever"] == retriever)
                )
            ]
            out["rows"].append(
                metric_row(
                    suite="retrieval",
                    retriever=retriever,
                    name="stage_p95_ms",
                    unit="ms",
                    per_repeat=ms * repeats,
                    stage="pick_ms",
                )
            )
        out["flags"] = [
            {
                "code": "confident_wrong",
                "retriever": r,
                "item_id": "E-002",
                "part": 0,
                "k": repeats,
                "n": repeats,
            }
            for r in retrievers
        ]
        return out


def _mock_run() -> dict:
    clock = FakeClock()
    adapters = build_adapters(make_settings())
    suite = MockPickerSuite(items=tuple(f"E-{i:03d}" for i in range(1, 41)))
    return runner_for([suite], clock=clock, adapters=adapters).run(
        RunOptions(suite="retrieval", retriever="both", repeats=3)
    )


def test_two_mock_runs_give_identical_metrics():
    first, second = _mock_run(), _mock_run()
    assert first["run_id"] != second["run_id"]
    assert first["metrics"] == second["metrics"]
    assert errors(first["metrics"], "eval.common.json", "/$defs/metrics") == []
    assert (
        first["confident_wrong"] == 6 and first["verdict"] == "fail"
    )  # E-002 is wrong in 3 repeats x 2 retrievers


def test_ratio_metrics_are_undefined_on_a_zero_denominator():
    row = metric_row(
        suite="retrieval",
        retriever="search",
        name="abstain_precision",
        unit="ratio",
        per_repeat=[sample(0, 0), sample(0, 0)],
        target={"op": ">=", "value": 0.95, "judged_on": "mean", "scope": "azure"},
    )
    assert (row["mean"], row["min"], row["max"], row["verdict"]) == (None, None, None, "n/a")
    assert row["per_repeat"][0] == {"value": None, "num": 0, "den": 0}
    every = metric_row(
        suite="retrieval",
        retriever="search",
        name="confident_wrong",
        unit="count",
        per_repeat=[sample(0, 10, 0), sample(1, 10, 1)],
        target={"op": "==", "value": 0, "judged_on": "every_repeat", "scope": "mock"},
    )
    assert every["verdict"] == "fail" and every["mean"] == 0.5
    gate = metric_row(
        suite="live",
        retriever="search",
        name="gate_single_close_p95_ms",
        unit="ms",
        per_repeat=[sample(None, 40, 900.0)],
        pooled=sample(None, 80, 1200.0),
        target={"op": "<=", "value": 2500, "judged_on": "pooled", "scope": "azure"},
        min_den=100,
    )
    assert gate["verdict"] == "invalid"
    for r in (row, every, gate):
        assert errors(r, "eval.common.json", "/$defs/metric_row") == []


def test_report_writes_json_and_markdown_with_na_and_invalid(tmp_path):
    detail = _mock_run()
    detail["metrics"]["rows"].append(
        metric_row(
            suite="retrieval",
            retriever="search",
            name="abstain_precision",
            unit="ratio",
            per_repeat=[sample(0, 0)],
        )
    )
    detail["metrics"]["rows"].append(
        metric_row(
            suite="live",
            retriever="search",
            name="gate_single_close_p95_ms",
            unit="ms",
            per_repeat=[sample(None, 5, 900.0)],
            pooled=sample(None, 5, 900.0),
            target={"op": "<=", "value": 2500, "judged_on": "pooled", "scope": "azure"},
            min_den=100,
        )
    )
    json_path, md_path = core.write_report(detail, tmp_path / "out" / "run")
    assert json.loads(json_path.read_text("utf-8"))["run_id"] == detail["run_id"]
    md = md_path.read_text("utf-8")
    assert "| retrieval | search | abstain_precision | - | - | - | n/a | n/a | n/a | - | n/a |" in md
    assert "invalid (sample too small)" in md and "`confident_wrong` search E-002 part 0 (3/3)" in md
    assert "baseline: m7-v1" in md and QUESTION not in md  # full pinned item set on the pinned data


# ---------------------------------------------------------------- CLI


@pytest.fixture
def cli_env(monkeypatch, tmp_path):
    monkeypatch.setenv("MOCK_AZURE", "true")
    monkeypatch.setenv("AUTH_MODE", "mock")
    clock = FakeClock()
    monkeypatch.setattr("app.adapters.factory.build_adapters", lambda s: fake_adapters(clock))
    monkeypatch.setitem(core.SUITE_FACTORIES, "retrieval", lambda settings, adapters: FakeSuite())
    return tmp_path


def test_cli_runs_a_registered_suite_and_writes_the_report(cli_env, monkeypatch):
    store = InMemoryEvalStore()
    monkeypatch.setattr(cli, "eval_store", lambda settings, adapters, persist: store)
    out = cli_env / "r"
    argv = ["--suite", "retrieval", "--retriever", "search", "--repeats", "2", "--items", "E-001,E-003"]
    code = cli.main([*argv, "--out", str(out)])
    detail = json.loads(out.with_suffix(".json").read_text("utf-8"))
    assert code == 0 and detail["status"] == "succeeded" and detail["verdict"] == "pass"
    assert detail["item_ids"] == ["E-001", "E-003"] and detail["repeats"] == 2
    assert detail["items"]["total"] == 4 and detail["baseline"] is None
    assert errors(detail, "eval.run.detail.json") == []
    assert "| retrieval | search | top1 |" in out.with_suffix(".md").read_text("utf-8")


@pytest.mark.parametrize("path", [[], ["running"]])
def test_a_second_store_run_is_refused_while_another_is_unfinished(cli_env, monkeypatch, capsys, path):
    store = InMemoryEvalStore()
    store.create_run(run_record("first"))
    for to in path:
        assert store.transition("first", to)
    before = store.get_run("first")
    monkeypatch.setattr(cli, "eval_store", lambda settings, adapters, persist: store)
    code = cli.main(["--suite", "retrieval", "--store", "--out", str(cli_env / "r")])
    assert code == 2 and capsys.readouterr().err.strip() == "eval_busy"
    assert (
        store.get_run("first") == before and len(store.list_runs()) == 1
    )  # and no recovery without --recover
    assert not cli_env.joinpath("r.json").exists()
    assert store.transition("first", "running" if not path else "succeeded")  # the first run carries on


@pytest.mark.parametrize("path", [[], ["running"]])
def test_recover_moves_queued_and_running_runs_to_interrupted(cli_env, monkeypatch, capsys, path):
    store = InMemoryEvalStore()
    for run_id, done in (("s", ["running", "succeeded"]), ("u", path)):
        store.create_run(run_record(run_id))
        for to in done:
            assert store.transition(run_id, to)
    persisted = []

    def fake_store(settings, adapters, persist):
        persisted.append(persist)
        return store

    monkeypatch.setattr(cli, "eval_store", fake_store)
    assert cli.main(["--recover"]) == 0
    assert persisted == [True]  # recovery acts on the app store, never a throwaway one
    assert {r["id"]: r["status"] for r in store.list_runs()} == {"u": "interrupted", "s": "succeeded"}
    assert "1 run(s)" in capsys.readouterr().out


class InterruptedElsewhereStore(InMemoryEvalStore):
    """Another process's recovery marks the run `interrupted` while it is still executing."""

    def add_results(self, run_id, rows):
        self.interrupt_unfinished(utc_now())
        super().add_results(run_id, rows)


def test_a_rejected_final_transition_is_reported_by_class(cli_env, monkeypatch, capsys, caplog):
    exporter = _spans(monkeypatch)
    store = InterruptedElsewhereStore()
    monkeypatch.setattr(cli, "eval_store", lambda settings, adapters, persist: store)
    out = cli_env / "r"
    with caplog.at_level("ERROR", logger="app.eval"):
        code = cli.main(
            ["--suite", "retrieval", "--retriever", "search", "--items", "E-001", "--out", str(out)]
        )
    assert code == 3 and capsys.readouterr().err.strip() == "EvalTransitionRejected"
    assert [r.getMessage() for r in caplog.records] == [
        "eval run final transition rejected (EvalTransitionRejected)"
    ]
    assert json.loads(out.with_suffix(".json").read_text("utf-8"))["status"] == "interrupted"
    (span,) = [s for s in exporter.get_finished_spans() if s.name == "eval.run"]
    assert span.attributes["error.type"] == "EvalTransitionRejected"
    assert span.status.status_code.name == "ERROR" and not span.status.description


def test_cli_rejects_unavailable_suites_and_bad_arguments(cli_env, capsys):
    assert cli.main(["--suite", "grading"]) == 2
    assert "not available" in capsys.readouterr().err
    for argv in (
        [],
        ["--suite", "retrieval", "--items", "E-1"],
        ["--suite", "retrieval", "--repeats", "11"],
        ["--suite", "retrieval", "--items", f"E-001,{QUESTION}"],
    ):
        with pytest.raises(SystemExit):
            cli.parse(argv)


def test_cli_store_uses_postgres_only_when_asked_on_azure():
    db = object()
    settings = SimpleNamespace(mock_azure=False)
    store = cli.eval_store(settings, SimpleNamespace(store=SimpleNamespace(db=db)), persist=True)
    assert isinstance(store, PostgresEvalStore) and store.db is db
    assert isinstance(
        cli.eval_store(settings, SimpleNamespace(store=SimpleNamespace(db=db)), persist=False),
        InMemoryEvalStore,
    )
    assert isinstance(
        cli.eval_store(
            SimpleNamespace(mock_azure=True), SimpleNamespace(store=SimpleNamespace(db=db)), persist=True
        ),
        InMemoryEvalStore,
    )


def test_suite_protocol_names_the_hooks_suites_implement():
    hooks = {n for n, v in vars(core.Suite).items() if callable(v) and not n.startswith("_")}
    assert hooks == {"item_ids", "max_chat_calls", "run_item", "error_rows", "metrics"}
    assert set(typing.get_type_hints(core.Suite)) >= {"name", "paced", "uses_retriever"}
