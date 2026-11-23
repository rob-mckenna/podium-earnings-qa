"""Offline grading eval over data/practice_answers.jsonl (SQUAD_BOOTSTRAP.md 3.8, data/README.md).

    python -m app.practice.grading_eval            # mock grader, no network
    python -m app.practice.grading_eval --azure    # AzureGrader, serial, reference key points
    python -m app.practice.grading_eval --azure --coach --out eval.json   # also AzureCoach + figure guard

Reports `missing` recall, the false-incorrect rate (points labelled covered/partial judged incorrect) and
wrong-figure detection. Output carries counts, rates and IDs (plus, with `--coach`, the kept coaching tips
that state a figure), never answer text. In mock mode wrong-figure detection must be 100%, false-incorrect
<= 5% and missing recall >= 70% (lexical mock); the Azure grader is held to recall >= 90%.

With `--coach`, each answer is also coached and the coaching figure guard (`COACHING_FIGURE_POLICY`) applied.
The summary counts tips, tips dropped, kept tips that state a figure, and how many of those pair an approved
figure with a metric the block does not attach it to (heuristic: the clause around the figure shares no
content word with any key point that states that figure). Each row of `--out` lists its kept figure tips
(coaching text generated from approved key points; the coach never sees the answer) for a reviewer to check.
If the wrong-metric rate is above 0, set COACHING_FIGURE_POLICY=drop_all (#34).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from app.adapters.mock_grader import DEFAULT_DATA_DIR, MockGrader
from app.adapters.mock_llm import MockCoach, MockKeyPointExtractor
from app.adapters.protocols import Coach, Grader
from app.models import CoachTip, KeyPoint, PointVerdict
from app.practice.coaching import approved_figures, figure_is_approved, guard_tips, tip_figures
from app.practice.grading import GradedPoint, content_stems, grade_answer


def load_answers(data_dir: Path) -> list[dict[str, Any]]:
    lines = (data_dir / "practice_answers.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _rate(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 4) if denominator else 1.0


_CLAUSE = re.compile(r"[.;:!?](?:\s+|$)|,\s+(?!\d{3}\b)|\s+(?:and|but|while|whereas)\s+")


# Unit and scale words are part of the figure, not the metric it is attached to.
_FIGURE_WORDS = frozenset(["billi", "milli", "thous", "perce", "dolla", "cents", "times", "days"])


def _metric_words(text: str) -> set[str]:
    return content_stems(text) - _FIGURE_WORDS


def figure_tip_review(tips: Sequence[CoachTip], key_points: Sequence[KeyPoint]) -> list[dict[str, Any]]:
    """For each tip that states a figure: the figures and whether each approved figure sits in a clause that
    shares a content word with a key point stating that figure (False = suspected wrong metric)."""
    out = []
    for tip in tips:
        figures = tip_figures(tip.tip)
        if not figures:
            continue
        matches = True
        for clause in _CLAUSE.split(tip.tip):
            words = _metric_words(clause)
            for f in tip_figures(clause):
                owners = [kp for kp in key_points if figure_is_approved(f, approved_figures([kp]))]
                if owners and not any(words & _metric_words(kp.text) for kp in owners):
                    matches = False
        out.append({"tip": tip.tip, "figures": [f.text for f in figures], "metric_matches_block": matches})
    return out


def _blocks(data_dir: Path) -> dict[str, dict[str, Any]]:
    data = json.loads((data_dir / "focus_questions.json").read_text(encoding="utf-8"))
    return {
        fq["id"]: {"id": fq["id"], "pages": fq.get("pages") or [], "topic": fq.get("topic")}
        for fq in data.get("focus_questions", [])
    }


def evaluate(
    data_dir: Path = DEFAULT_DATA_DIR,
    grader: Grader | None = None,
    key_points_for: Any = None,
    coach: Coach | None = None,
    coaching_figure_policy: str = "approved_only",
) -> dict[str, Any]:
    grader = grader or MockGrader(data_dir)
    extractor = MockKeyPointExtractor(data_dir)
    key_points_for = key_points_for or (lambda block_id: extractor.extract(block_id, []))
    rows, confusion = [], {}
    missing_total = missing_hit = good_total = false_incorrect = 0
    wrong_total = wrong_hit = agree = points = 0
    blocks = _blocks(data_dir) if coach is not None else {}
    tips_total = tips_dropped = figure_tips_total = wrong_metric = 0
    for item in load_answers(data_dir):
        kps: list[KeyPoint] = key_points_for(item["focus_question_id"])
        graded: dict[str, GradedPoint] = {
            g.key_point_id: g for g in grade_answer(grader, kps, item["answer"])
        }
        coaching: dict[str, Any] | None = None
        if coach is not None:
            block = blocks.get(item["focus_question_id"], {"id": item["focus_question_id"]})
            verdicts = [PointVerdict(g.key_point_id, g.verdict, g.evidence_quote) for g in graded.values()]
            try:
                proposed = coach.coach(
                    block["id"], verdicts, kps, block.get("pages") or [], topic=block.get("topic")
                )
            except Exception:  # noqa: BLE001 - counted as no tips, as in the app
                proposed = []
            kept = guard_tips(proposed, kps, coaching_figure_policy, block.get("topic"))
            review = figure_tip_review(kept, kps)
            tips_total += len(proposed)
            tips_dropped += len(proposed) - len(kept)
            figure_tips_total += len(review)
            wrong_metric += sum(not r["metric_matches_block"] for r in review)
            coaching = {"tips": len(proposed), "dropped": len(proposed) - len(kept), "figure_tips": review}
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
        row = {
            "id": item["id"],
            "category": item["category"],
            "evidence_ok": evidence_ok,
            "errors": row_errors,
        }
        if coaching is not None:
            row["coaching"] = coaching
        rows.append(row)
    report: dict[str, Any] = {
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
    if coach is not None:
        report["coaching"] = {
            "policy": coaching_figure_policy,
            "tips": tips_total,
            "dropped": tips_dropped,
            "kept_with_figures": figure_tips_total,
            "wrong_metric_suspects": wrong_metric,
            "wrong_metric_rate": _rate(wrong_metric, figure_tips_total) if figure_tips_total else 0.0,
        }
    return report


def _azure_grader() -> Grader:
    from app.adapters.azure_grading import AzureGrader
    from app.config import get_settings

    return AzureGrader(get_settings())


def _coach(azure: bool) -> tuple[Coach, str]:
    from app.config import get_settings

    settings = get_settings()
    if azure:
        from app.adapters.azure_grading import AzureCoach

        return AzureCoach(settings), settings.coaching_figure_policy
    return MockCoach(), settings.coaching_figure_policy


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline grading eval (counts, rates and IDs only)")
    parser.add_argument(
        "--azure", action="store_true", help="grade with AzureGrader (serial; needs Azure access)"
    )
    parser.add_argument(
        "--out", type=Path, help="also write the full report (including per-row results) as JSON"
    )
    parser.add_argument(
        "--coach",
        action="store_true",
        help="also coach each answer and report the coaching figure guard (COACHING_FIGURE_POLICY)",
    )
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    grader = _azure_grader() if args.azure else MockGrader()
    coach, policy = _coach(args.azure) if args.coach else (None, "approved_only")
    started = time.monotonic()
    report = evaluate(grader=grader, coach=coach, coaching_figure_policy=policy)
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
