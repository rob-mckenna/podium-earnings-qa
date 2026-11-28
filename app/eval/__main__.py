"""`python -m app.eval --suite retrieval|grading|live|all ...` (SQUAD_BOOTSTRAP.md §3.8, §7 Eval contract).

Runs through the M7 eval core (app/eval/core.py): an `eval_run` with one `eval_result` row per part per
repeat and a JSON + Markdown report; with `--store` the run is kept in the app store (PostgreSQL when
MOCK_AZURE is off). Until S4 registers the live suite in the core, `--suite live` runs the M6 harness
(app/eval/live.py) with its `--runs/--scripts/--speed/--clock` options.

`--store` refuses to start (`eval_busy`) while any stored run is `queued` or `running`; the store creates
the run atomically, so a CLI run and an API run (or two CLI runs) can never both be created. `python -m
app.eval --recover` is the explicit recovery (every `queued`/`running` run becomes `interrupted`); the app
runs the same recovery at startup. A run marked `interrupted` by another process stops before its next item.
Exit codes: 0 succeeded without a failing verdict, 1 otherwise, 2 bad request or `eval_busy`, 3 the run's
status could not be recorded: it could not start (`queued -> running` rejected or failed) or its final status
was rejected (another process already finished it). Exit 3 prints the error class only on stderr.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path
from typing import Any

import app.eval.retrieval  # noqa: F401  (registers the retrieval suite with the core)
from app.eval.core import REQUEST_ITEM_ID, RETRIEVER_CHOICES, ROW_SUITES

REPO_ROOT = Path(__file__).resolve().parents[2]


def _repeats(value: str) -> int:
    n = int(value)
    if not 1 <= n <= 10:
        raise argparse.ArgumentTypeError("--repeats must be between 1 and 10")
    return n


def _items(value: str) -> tuple[str, ...]:
    ids = tuple(v.strip() for v in value.split(",") if v.strip())
    if not ids or len(set(ids)) != len(ids) or not all(REQUEST_ITEM_ID.match(i) for i in ids):
        raise argparse.ArgumentTypeError("--items takes distinct comma-separated IDs such as E-018,PA-002")
    return ids


def parse(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m app.eval", description=__doc__)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--suite", choices=[*ROW_SUITES, "all"])
    mode.add_argument(
        "--recover",
        action="store_true",
        help="startup recovery: mark every queued/running run in the app store interrupted, then exit",
    )
    p.add_argument("--retriever", choices=RETRIEVER_CHOICES, default="both")
    p.add_argument("--repeats", type=_repeats, help="repeats per item, 1-10 (default EVAL_DEFAULT_REPEATS)")
    p.add_argument("--items", type=_items, help="comma-separated item IDs (default: the full pinned set)")
    p.add_argument("--store", action="store_true", help="keep the run in the app store (PostgreSQL on Azure)")
    p.add_argument(
        "--runs",
        type=int,
        default=6,
        help="live: replays of each script per retriever (6 x 17 = 102; use 7 on Azure for gate headroom)",
    )
    p.add_argument("--scripts", default="SIM-A,SIM-B")
    p.add_argument("--speed", type=int, choices=[1, 2, 4], default=1)
    p.add_argument("--clock", choices=["real", "virtual"], default="real")
    p.add_argument("--out", help="report path without suffix (default eval-results/<suite>-<UTC stamp>)")
    return p.parse_args(argv)


def git_sha() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short=12", "HEAD"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return out if out and all(c in "0123456789abcdef" for c in out) else None


def eval_store(settings: Any, adapters: Any, persist: bool) -> Any:
    from app.eval.store import InMemoryEvalStore, PostgresEvalStore

    db = getattr(adapters.store, "db", None)
    if persist and not settings.mock_azure and db is not None:
        return PostgresEvalStore(db)
    return InMemoryEvalStore()


def recover() -> int:
    """Startup recovery: a run left `queued`/`running` by a crash is not running any more.

    Only safe when no eval can be running elsewhere. The app lifespan calls the same store method at
    startup (single instance, app/eval/api.py); for the CLI it stays an explicit action.
    """
    from app.adapters.factory import build_adapters
    from app.config import Settings
    from app.eval.store import utc_now

    settings = Settings()
    store = eval_store(settings, build_adapters(settings), True)
    print(f"eval recovery: {store.interrupt_unfinished(utc_now())} run(s) marked interrupted")
    return 0


def run_core(args: argparse.Namespace) -> int:
    from app.adapters.factory import build_adapters
    from app.config import Settings
    from app.eval.core import EvalRunner, EvalStartError, RunOptions, build_suites, write_report
    from app.eval.store import EvalBusy, utc_now

    settings = Settings()
    live = args.suite in ("live", "all")
    options = RunOptions(
        suite=args.suite,
        retriever=args.retriever,
        repeats=args.repeats or settings.eval_default_repeats,
        item_ids=args.items,
        live_speed=args.speed if live else None,
        live_clock=args.clock if live else None,
    )
    adapters = build_adapters(settings)
    try:
        suites = build_suites(options.suites, settings, adapters)
    except LookupError as exc:
        print(f"{exc} (the retrieval, grading and core live suites arrive in M7 S2-S4)", file=sys.stderr)
        return 2
    store = eval_store(settings, adapters, args.store)
    if args.store and store.has_unfinished():  # §7 one run at a time; never touch the other run
        print("eval_busy", file=sys.stderr)
        return 2
    runner = EvalRunner(settings, adapters, store, suites, git_sha=git_sha())
    try:
        run_id = runner.create(options)  # atomic: the busy check above can be stale
    except EvalBusy:
        print("eval_busy", file=sys.stderr)
        return 2
    try:
        detail = runner.execute(run_id, options)
    except EvalStartError as exc:
        print(exc.error_class, file=sys.stderr)
        return 3
    stamp = utc_now().strftime("%Y%m%dT%H%M%SZ")
    out = Path(args.out) if args.out else REPO_ROOT / "eval-results" / f"{args.suite}-{stamp}"
    json_path, md_path = write_report(detail, out)
    progress = detail["progress"]
    print(
        f"eval {detail['suite']}: run {detail['run_id']} {detail['status']}"
        f" verdict={detail['verdict'] or 'n/a'} progress={progress['done']}/{progress['total']}"
        f" chat_calls={runner.pacer.calls} pacer_waits={runner.pacer.waits}"
    )
    print(f"report: {json_path} and {md_path}")
    if runner.final_error:
        print(runner.final_error, file=sys.stderr)
        return 3
    return 0 if detail["status"] == "succeeded" and detail["verdict"] != "fail" else 1


def main(argv: list[str] | None = None) -> int:
    args = parse(argv)
    if args.recover:
        return recover()
    from app.eval.core import SUITE_FACTORIES

    if args.suite == "live" and "live" not in SUITE_FACTORIES:
        from app.eval.live import run_cli

        return run_cli(args)
    return run_core(args)


if __name__ == "__main__":
    sys.exit(main())
