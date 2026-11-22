"""Offline grading eval over data/practice_answers.jsonl (SQUAD_BOOTSTRAP.md 3.8, data/README.md).

    python -m app.practice.grading_eval            # mock grader, no network
    python -m app.practice.grading_eval --azure    # AzureGrader, serial, reference key points

Reports `missing` recall, the false-incorrect rate (points labelled covered/partial judged incorrect) and
wrong-figure detection. Output carries counts, rates and IDs only, never answer text. In mock mode
wrong-figure detection must be 100%, false-incorrect <= 5% and missing recall >= 70% (lexical mock); the
Azure grader is held to recall >= 90%.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from app.adapters.mock_grader import DEFAULT_DATA_DIR, MockGrader
from app.adapters.mock_llm import MockKeyPointExtractor
from app.adapters.protocols import Grader
from app.models import KeyPoint
from app.practice.grading import GradedPoint, grade_answer


def load_answers(data_dir: Path) -> list[dict[str, Any]]:
    lines = (data_dir / "practice_answers.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _rate(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 4) if denominator else 1.0


def evaluate(
    data_dir: Path = DEFAULT_DATA_DIR,
    grader: Grader | None = None,
    key_points_for: Any = None,
) -> dict[str, Any]:
    grader = grader or MockGrader(data_dir)
    extractor = MockKeyPointExtractor(data_dir)
    key_points_for = key_points_for or (lambda block_id: extractor.extract(block_id, []))
    rows, confusion = [], {}
    missing_total = missing_hit = good_total = false_incorrect = 0
    wrong_total = wrong_hit = agree = points = 0
    for item in load_answers(data_dir):
        kps: list[KeyPoint] = key_points_for(item["focus_question_id"])
        graded: dict[str, GradedPoint] = {
            g.key_point_id: g for g in grade_answer(grader, kps, item["answer"])
        }
        evidence_ok = all(g.evidence_quote in item["answer"] for g in graded.values())
        wrong = item.get("wrong_figure")
        row_errors = []
        for exp in item["expected"]:
            got = graded[exp["key_point_id"]]
            points += 1
            agree += got.verdict == exp["verdict"]
            confusion[(exp["verdict"], got.verdict)] = confusion.get((exp["verdict"], got.verdict), 0) + 1
            if got.verdict != exp["verdict"]:
                row_errors.append(f"{exp['key_point_id']}: expected {exp['verdict']}, got {got.verdict}")
            if exp["verdict"] == "missing":
                missing_total += 1
                missing_hit += got.verdict == "missing"
            if exp["verdict"] in ("covered", "partial"):
                good_total += 1
                false_incorrect += got.verdict == "incorrect"
        if wrong:
            wrong_total += 1
            got = graded[wrong["key_point_id"]]
            wrong_hit += got.verdict == "incorrect" and got.figure_check.result == "mismatch"
        rows.append(
            {"id": item["id"], "category": item["category"], "evidence_ok": evidence_ok, "errors": row_errors}
        )
    return {
        "answers": len(rows),
        "points": points,
        "verdict_accuracy": _rate(agree, points),
        "missing": {"support": missing_total, "recall": _rate(missing_hit, missing_total)},
        "false_incorrect_rate": _rate(false_incorrect, good_total),
        "false_incorrect": {"count": false_incorrect, "support": good_total},
        "wrong_figure": {
            "support": wrong_total,
            "detected": wrong_hit,
            "detection_rate": _rate(wrong_hit, wrong_total),
        },
        "confusion": {f"{a}->{b}": n for (a, b), n in sorted(confusion.items())},
        "rows": rows,
    }


def _azure_grader() -> Grader:
    from app.adapters.azure_grading import AzureGrader
    from app.config import get_settings

    return AzureGrader(get_settings())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline grading eval (counts, rates and IDs only)")
    parser.add_argument(
        "--azure", action="store_true", help="grade with AzureGrader (serial; needs Azure access)"
    )
    parser.add_argument(
        "--out", type=Path, help="also write the full report (including per-row results) as JSON"
    )
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    grader = _azure_grader() if args.azure else MockGrader()
    started = time.monotonic()
    report = evaluate(grader=grader)
    report["grader"] = type(grader).__name__
    report["elapsed_s"] = round(time.monotonic() - started)
    if args.out:
        args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    summary = {k: v for k, v in report.items() if k != "rows"}
    summary["rows_with_errors"] = [r["id"] for r in report["rows"] if r["errors"]]
    print(json.dumps(summary, indent=2))
    recall_target = 0.9 if args.azure else 0.7
    ok = (
        report["wrong_figure"]["detection_rate"] == 1.0
        and report["false_incorrect_rate"] <= 0.05
        and report["missing"]["recall"] >= recall_target
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
