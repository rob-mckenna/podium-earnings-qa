"""`python -m app.eval --suite live ...` (SQUAD_BOOTSTRAP.md §3.8). Only the live suite exists so far; the
retrieval, grading and A/B suites are M7."""

from __future__ import annotations

import argparse
import sys


def parse(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m app.eval", description=__doc__)
    p.add_argument("--suite", choices=["live"], required=True)
    p.add_argument("--retriever", choices=["search", "pgvector", "both"], default="both")
    p.add_argument(
        "--runs",
        type=int,
        default=6,
        help="replays of each script per retriever (6 x 17 = 102; use 7 on Azure for gate headroom)",
    )
    p.add_argument("--scripts", default="SIM-A,SIM-B")
    p.add_argument("--speed", type=int, choices=[1, 2, 4], default=1)
    p.add_argument("--clock", choices=["real", "virtual"], default="real")
    p.add_argument("--out", help="report path without suffix (default eval-results/live-<UTC stamp>)")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse(argv)
    from app.eval.live import run_cli

    return run_cli(args)


if __name__ == "__main__":
    sys.exit(main())
