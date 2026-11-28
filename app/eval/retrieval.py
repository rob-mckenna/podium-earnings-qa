"""M7 retrieval suite (plan v2 S2, app/eval/METRICS.md §3): `data/eval_set.jsonl` through `RetrievalCore.ask`
with `mode="eval"` (ask semantics), scored per part, with the search-vs-pgvector A/B and the #84 floor sweep.

Rows hold IDs, scores, flags and timings only. The candidates and scores of every part (abstains included)
come from the core's own `match_log` records, read through a pass-through store: the records are still written
(`mode='eval'`, §6) and their question text never leaves this module.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from app.config import Settings
from app.eval import core
from app.eval.core import ItemContext, metric_row, register_suite, sample
from app.eval.live import _ensure_collateral, percentile
from app.retrieval.core import AskResult, RetrievalCore
from app.retrieval.rules import load_rules_from_store
from app.retrieval.schemas import MAX_PARTS

SUITE = "retrieval"
ABSTAIN = "ABSTAIN"
TOP1_KINDS = ("paraphrase", "synonym", "follow_up", "redirect")
STAGES = ("rules_ms", "split_ms", "embed_ms", "search_ms", "pick_ms", "pg_ms", "total_ms")
FLOORS = tuple(round(0.30 + 0.05 * i, 2) for i in range(11))
MULTI_PART_FLAG_RATIO = 7 / 9  # D5e: any repeat below 7/9 multi-part coverage is flagged for Rob
MAX_CANDIDATES = 10
# METRICS.md §7 (Rob, #8): the only items a mock retrieval run may answer wrongly (lexical-mock artefacts).
# A mock run passes `confident_wrong` only if its wrong items are a subset of these; the list never grows
# without Rob's approval, and the mocks are never tuned to the eval set. The Azure target stays 0.
MOCK_CONFIDENT_WRONG_CEILING = frozenset({"E-032", "E-049", "E-059", "E-094", "E-095", "E-101"})
PREVIOUS_FAMILY_MARGIN_PGVECTOR = 0.02  # METRICS.md §8: the value a margin-caused wrong answer reverts to
# Stages a part did not run are left out of its stage percentiles (RetrievalCore reports them as 0 ms).
_RULE_SKIPPED_STAGES = frozenset({"embed_ms", "search_ms", "pick_ms"})
E018 = "E-018"  # #68

CoreFactory = Callable[[Any, Settings], Any]


def load_items(data_dir: Path) -> dict[str, dict[str, Any]]:
    items: dict[str, dict[str, Any]] = {}
    with (data_dir / "eval_set.jsonl").open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                item = json.loads(line)
                items[item["id"]] = item
    return items


def labelled_parts(item: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The item's labelled parts (IDs only): one for a single-answer item, one per `parts` entry otherwise."""
    if item["kind"] == "multi_part":
        return [
            {
                "expected_id": p["expected_id"],
                "acceptable_ids": list(p.get("acceptable_ids") or []),
                "kind": "multi_part",
                "context_id": None,
            }
            for p in item["parts"]
        ]
    return [
        {
            "expected_id": item["expected_id"],
            "acceptable_ids": list(item.get("acceptable_ids") or []),
            "kind": item["kind"],
            "context_id": item.get("context_id") if item["kind"] == "follow_up" else None,
        }
    ]


def _lenient(expected: Mapping[str, Any]) -> set[str]:
    return {expected["expected_id"], *expected["acceptable_ids"]}


def _post_guard(entries: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The final (post-guard) block first, then the rest by retrieval score.

    When the guards left no final block (the picker's choice was rejected or retrieval abstained before the
    guards), nothing is promoted, so the top candidate, and `top_score`, is the highest-scoring candidate
    (METRICS.md §3).
    """
    ranked = sorted(entries, key=lambda e: -float(e["score"]))
    return [e for e in ranked if e.get("final")] + [e for e in ranked if not e.get("final")]


def _score(value: Any) -> float:
    return round(float(value), 4)


def _actual(
    part: Mapping[str, Any] | None, record: Mapping[str, Any] | None, published: int
) -> dict[str, Any]:
    if part is None:  # a labelled part with no published part: not answered
        return {
            "abstained": True,
            "block_id": None,
            "confidence": None,
            "deterministic": False,
            "rule_id": None,
            "guard_swapped": False,
            "picked_block_id": None,
            "low_retrieval_support": False,
            "top_block_id": None,
            "top_score": None,
            "candidates": [],
            "missing_part": True,
            "detected": None,
            "published_parts": published or None,
            "error_class": None,
        }
    match = part.get("match")
    entries = _post_guard((record or {}).get("candidates") or [])
    deterministic = bool(part.get("deterministic"))
    top = entries[0] if entries and not deterministic else None
    confidence = match.get("confidence") if match is not None else (record or {}).get("confidence")
    picked = next((e["block_id"] for e in entries if e.get("picked")), None)
    return {
        "abstained": bool(part.get("abstained")),
        "block_id": match["block_id"] if match else None,
        "confidence": None if confidence is None else min(max(_score(confidence), 0.0), 1.0),
        "deterministic": deterministic,
        "rule_id": part.get("rule_id"),
        "guard_swapped": bool(part.get("guard_swapped")),
        "picked_block_id": part.get("picked_block_id") or picked,
        "low_retrieval_support": bool(part.get("low_retrieval_support")),
        "top_block_id": top["block_id"] if top else None,
        "top_score": _score(top["score"]) if top else None,
        "candidates": [
            {"block_id": e["block_id"], "score": _score(e["score"])} for e in entries[:MAX_CANDIDATES]
        ],
        "missing_part": False,
        "detected": None,
        "published_parts": published or None,
        "error_class": None,
    }


def _judge(
    expected: Mapping[str, Any] | None, actual: dict[str, Any]
) -> tuple[str, bool | None, bool | None]:
    """(outcome, ok, ok_strict) per METRICS.md §2."""
    if expected is None:
        return "unlabelled", None, None
    block = actual["block_id"]
    answered = not actual["abstained"] and block is not None
    if expected["expected_id"] == ABSTAIN:
        ok = actual["abstained"] and block is None
        return ("correct" if ok else "wrong"), ok, ok
    if not answered:
        return "abstain", False, False
    if block in _lenient(expected):
        return "correct", True, block == expected["expected_id"]
    return "wrong", False, False


def score_item(
    item: Mapping[str, Any], result: Mapping[str, Any], records: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """Rows for one asked item from the AskResult payload (`AskResult.to_dict()` or the `/api/practice/ask`
    response) and its match_log records. Labelled part i is scored against published part i."""
    by_index = {r.get("sub_index"): r for r in records}
    parts = list(result.get("parts") or [])
    labels = labelled_parts(item)
    rows = []
    for i in range(max(len(labels), len(parts))):
        expected = labels[i] if i < len(labels) else None
        part = parts[i] if i < len(parts) else None
        actual = _actual(part, by_index.get(i) if part is not None else None, len(parts))
        outcome, ok, ok_strict = _judge(expected, actual)
        actual["outcome"] = outcome
        rows.append(
            {
                "item_id": item["id"],
                "part": i,
                "expected": expected
                or {"expected_id": None, "acceptable_ids": [], "kind": None, "context_id": None},
                "actual": actual,
                "ok": ok,
                "ok_strict": ok_strict,
                "timings": (part or {}).get("timings"),
            }
        )
    return rows


class _TeeStore:
    """Forwards everything to the real store; keeps a copy of each match_log record for scoring."""

    def __init__(self, inner: Any, records: list[dict[str, Any]]) -> None:
        self._inner, self._records = inner, records

    def log_match(self, record: dict[str, Any]) -> None:
        self._records.append(copy.deepcopy(record))
        self._inner.log_match(record)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


class RetrievalSuite:
    name = SUITE
    paced = True
    uses_retriever = True

    def __init__(
        self, settings: Settings, *, items: Mapping[str, dict[str, Any]], core_factory: CoreFactory
    ) -> None:
        self.settings = settings
        self.items = dict(items)
        self.core_factory = core_factory

    # --- running

    def item_ids(self, selected: Sequence[str] | None) -> list[str]:
        if selected is None:
            return list(self.items)
        return [i for i in selected if i in self.items]

    def max_chat_calls(self, item_id: str) -> int:
        return 1 + MAX_PARTS  # one split, one pick per part

    def ask(
        self, adapters: Any, settings: Settings, item: Mapping[str, Any], retriever: str | None
    ) -> tuple[AskResult, list[dict[str, Any]]]:
        """`/api/practice/ask` semantics with `mode="eval"`; follow-ups carry their `context_id`."""
        records: list[dict[str, Any]] = []
        tee = copy.copy(adapters)
        tee.store = _TeeStore(adapters.store, records)
        context = item.get("context_id") if item["kind"] == "follow_up" else None
        result = self.core_factory(tee, settings).ask(item["question"], context, retriever, mode="eval")
        return result, records

    def run_item(self, ctx: ItemContext, item_id: str) -> list[dict[str, Any]]:
        item = self.items[item_id]
        result, records = self.ask(ctx.adapters, ctx.settings, item, ctx.retriever)
        return score_item(item, result.to_dict(), records)

    def error_rows(self, ctx: ItemContext, item_id: str, error_class: str) -> list[dict[str, Any]]:
        rows = []
        for i, expected in enumerate(labelled_parts(self.items[item_id])):
            actual = _actual(None, None, 0)
            actual.update(outcome="error", abstained=False, missing_part=False, error_class=error_class)
            rows.append(
                {
                    "item_id": item_id,
                    "part": i,
                    "expected": expected,
                    "actual": actual,
                    "ok": False,
                    "ok_strict": False,
                    "timings": None,
                }
            )
        return rows

    # --- metrics

    def metrics(
        self, rows: Sequence[Mapping[str, Any]], *, repeats: int, retrievers: Sequence[str]
    ) -> dict[str, Any]:
        goals = targets(mock_azure=self.settings.mock_azure)
        out: dict[str, Any] = {"rows": [], "stability": [], "flags": [], "ab_diffs": [], "floor_sweep": []}
        summaries: dict[str, dict[tuple[str, int], dict[str, Any]]] = {}
        for retriever in retrievers:
            mine = [r for r in rows if r["retriever"] == retriever]
            by_repeat = [[r for r in mine if r["repeat"] == k] for k in range(1, repeats + 1)]
            out["rows"] += _metric_rows(retriever, by_repeat, goals)
            stability = _stability(retriever, mine)
            out["stability"] += stability
            summaries[retriever] = {(s["item_id"], s["part"]): _summary(mine, s) for s in stability}
            out["flags"] += _flags(retriever, stability, by_repeat)
            out["floor_sweep"] += floor_sweep(retriever, mine)
        if set(retrievers) == set(core.RETRIEVERS):
            search, pgvector = summaries["search"], summaries["pgvector"]
            out["ab_diffs"] = [
                {"item_id": key[0], "part": key[1], "search": search[key], "pgvector": pgvector[key]}
                for key in search
                if key in pgvector and search[key] != pgvector[key]
            ]
        return out


def targets(*, mock_azure: bool) -> dict[tuple[str, str | None], dict[str, Any]]:
    """METRICS.md §7. Strict variants are shown, never judged; the mock binds only the two hard ones (the rest
    are regression floors held by the tests)."""
    scope = "mock" if mock_azure else "azure"

    def t(op: str, value: float, on: str) -> dict[str, Any]:
        return {"op": op, "value": value, "judged_on": on, "scope": scope}

    if mock_azure:  # the count bound; `_metric_rows` also fails any wrong item outside the named ceiling
        return {
            ("confident_wrong", None): t("<=", len(MOCK_CONFIDENT_WRONG_CEILING), "every_repeat"),
            ("redirect_recall", None): t("==", 1, "every_repeat"),
        }
    return {
        ("confident_wrong", None): t("==", 0, "every_repeat"),
        ("redirect_recall", None): t("==", 1, "every_repeat"),
        ("no_answer_on_abstain", None): t("==", 1, "every_repeat"),
        ("top1", "lenient"): t(">=", 0.9, "mean"),
        ("abstain_precision", None): t(">=", 0.95, "mean"),
        ("multi_part_coverage", "lenient"): t(">=", 0.8, "mean"),
    }


def _labelled(rows: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [r for r in rows if r["expected"].get("expected_id") is not None]


def _ranked(actual: Mapping[str, Any]) -> list[str]:
    block = actual.get("block_id")
    if block is not None and not actual.get("abstained"):
        return [block, *(c["block_id"] for c in actual.get("candidates") or [] if c["block_id"] != block)]
    return [c["block_id"] for c in actual.get("candidates") or []]


def _ratio(parts: Sequence[Mapping[str, Any]], hit: Callable[[Mapping[str, Any]], bool]) -> dict[str, Any]:
    return sample(sum(1 for p in parts if hit(p)), len(parts))


def _strict_ok(r: Mapping[str, Any]) -> bool:
    return r["ok_strict"] is True


def _lenient_ok(r: Mapping[str, Any]) -> bool:
    return r["ok"] is True


def _redirect_hit(r: Mapping[str, Any]) -> bool:
    a = r["actual"]
    return bool(a["deterministic"]) and not a["abstained"] and a["block_id"] in _lenient(r["expected"])


def _coverage(rows: Sequence[Mapping[str, Any]], ok: Callable[[Mapping[str, Any]], bool]) -> dict[str, Any]:
    items: dict[str, list[Mapping[str, Any]]] = {}
    for r in rows:
        if r["expected"]["kind"] == "multi_part":
            items.setdefault(r["item_id"], []).append(r)
    return sample(sum(1 for parts in items.values() if all(ok(p) for p in parts)), len(items))


def _ran(actual: Mapping[str, Any], stage: str) -> bool:
    """A rule redirect runs no embed, search or pick; a part retrieval found nothing for runs no pick."""
    if actual.get("deterministic"):
        return stage not in _RULE_SKIPPED_STAGES
    return stage != "pick_ms" or bool(actual.get("candidates"))


def _stage_values(rows: Sequence[Mapping[str, Any]], stage: str) -> list[float]:
    return [
        r["timings"][stage]
        for r in rows
        if r["actual"].get("outcome") != "error"
        and stage in (r.get("timings") or {})
        and _ran(r["actual"], stage)
    ]


def _metric_rows(
    retriever: str,
    by_repeat: Sequence[Sequence[Mapping[str, Any]]],
    goals: Mapping[tuple[str, str | None], Any],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def add(name: str, unit: str, per_repeat: list[dict[str, Any]], *, variant=None, stage=None, pooled=None):
        out.append(
            metric_row(
                suite=SUITE,
                retriever=retriever,
                name=name,
                unit=unit,
                per_repeat=per_repeat,
                variant=variant,
                stage=stage,
                pooled=pooled,
                target=goals.get((name, variant)) if stage is None else None,
            )
        )

    labelled = [_labelled(rows) for rows in by_repeat]

    def single(kinds: Sequence[str]) -> list[list[Mapping[str, Any]]]:
        return [[r for r in rows if r["expected"]["kind"] in kinds and r["part"] == 0] for rows in labelled]

    wrong = [sum(1 for r in rows if r["actual"]["outcome"] == "wrong") for rows in labelled]
    add(
        "confident_wrong", "count", [sample(w, len(rows), w) for w, rows in zip(wrong, labelled, strict=True)]
    )
    if (out[-1]["target"] or {}).get("scope") == "mock" and out[-1]["verdict"] == "pass":
        wrong_items = {r["item_id"] for rows in labelled for r in rows if r["actual"]["outcome"] == "wrong"}
        if wrong_items - MOCK_CONFIDENT_WRONG_CEILING:
            out[-1]["verdict"] = "fail"
    top1 = single(TOP1_KINDS)
    for variant, ok in (("lenient", _lenient_ok), ("strict", _strict_ok)):
        add("top1", "ratio", [_ratio(p, ok) for p in top1], variant=variant)
    for variant, allowed in (("lenient", _lenient), ("strict", lambda e: {e["expected_id"]})):

        def top3(r: Mapping[str, Any], allowed=allowed) -> bool:
            return bool(set(_ranked(r["actual"])[:3]) & allowed(r["expected"]))

        add("top3", "ratio", [_ratio(p, top3) for p in top1], variant=variant)
    for name, kind in (("synonym_recall", "synonym"), ("follow_up_accuracy", "follow_up")):
        parts = single((kind,))
        for variant, ok in (("lenient", _lenient_ok), ("strict", _strict_ok)):
            add(name, "ratio", [_ratio(p, ok) for p in parts], variant=variant)
    redirects = [
        [r for r in rows if str(r["expected"]["expected_id"]).startswith("FQ-R")] for rows in labelled
    ]
    add("redirect_recall", "ratio", [_ratio(p, _redirect_hit) for p in redirects])
    abstained = [[r for r in rows if r["actual"]["abstained"]] for rows in labelled]
    add(
        "abstain_precision",
        "ratio",
        [_ratio(p, lambda r: r["expected"]["expected_id"] == ABSTAIN) for p in abstained],
    )
    oos = [[r for r in rows if r["expected"]["expected_id"] == ABSTAIN] for rows in labelled]
    no_answer = [
        _ratio(p, lambda r: r["actual"]["abstained"] and r["actual"]["block_id"] is None) for p in oos
    ]
    add("no_answer_on_abstain", "ratio", no_answer)
    for variant, ok in (("lenient", _lenient_ok), ("strict", _strict_ok)):
        add("multi_part_coverage", "ratio", [_coverage(rows, ok) for rows in labelled], variant=variant)
    unlabelled = [sum(1 for r in rows if r["actual"]["outcome"] == "unlabelled") for rows in by_repeat]
    add(
        "unlabelled_parts",
        "count",
        [sample(u, len(rows), u) for u, rows in zip(unlabelled, by_repeat, strict=True)],
    )
    for name, p in (("stage_p50_ms", 50), ("stage_p95_ms", 95)):
        for stage in STAGES:
            per = [_stage_values(rows, stage) for rows in by_repeat]
            pooled = [v for values in per for v in values]
            add(
                name,
                "ms",
                [sample(None, len(v), percentile(v, p)) for v in per],
                stage=stage,
                pooled=sample(None, len(pooled), percentile(pooled, p)),
            )
    return out


def _stability(retriever: str, rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    out: dict[tuple[str, int], dict[str, Any]] = {}
    for r in _labelled(rows):
        s = out.setdefault(
            (r["item_id"], r["part"]),
            {
                "retriever": retriever,
                "item_id": r["item_id"],
                "part": r["part"],
                "n": 0,
                "correct_k": 0,
                "correct_strict_k": 0,
                "abstain_k": 0,
                "wrong_k": 0,
            },
        )
        outcome = r["actual"]["outcome"]
        s["n"] += 1
        s["correct_k"] += outcome == "correct"
        s["correct_strict_k"] += r["ok_strict"] is True
        s["abstain_k"] += outcome == "abstain"
        s["wrong_k"] += outcome == "wrong"
    return list(out.values())


def _summary(rows: Sequence[Mapping[str, Any]], s: Mapping[str, Any]) -> dict[str, Any]:
    """eval.common.json#/$defs/stability_summary: k/N and every block answered (ABSTAIN for no answer)."""
    blocks: set[str] = set()
    for r in rows:
        if (r["item_id"], r["part"]) == (s["item_id"], s["part"]) and r["actual"]["outcome"] != "error":
            answered = not r["actual"]["abstained"] and r["actual"]["block_id"] is not None
            blocks.add(r["actual"]["block_id"] if answered else ABSTAIN)
    return {
        "n": s["n"],
        "correct_k": s["correct_k"],
        "abstain_k": s["abstain_k"],
        "wrong_k": s["wrong_k"],
        "block_ids": sorted(blocks),
    }


def _flags(
    retriever: str, stability: Sequence[Mapping[str, Any]], by_repeat: Sequence[Sequence[Mapping[str, Any]]]
) -> list[dict[str, Any]]:
    out = []
    for s in stability:
        if s["wrong_k"]:
            where = {
                "retriever": retriever,
                "item_id": s["item_id"],
                "part": s["part"],
                "k": s["wrong_k"],
                "n": s["n"],
            }
            out.append({"code": "confident_wrong", **where})
            if s["item_id"] == E018:
                out.append({"code": "e018_confident_wrong", **where})
    for rows in by_repeat:
        cov = _coverage(_labelled(rows), _lenient_ok)
        if cov["den"] and cov["num"] / cov["den"] < MULTI_PART_FLAG_RATIO:
            out.append(
                {
                    "code": "multi_part_below_7_of_9",
                    "retriever": retriever,
                    "item_id": None,
                    "part": None,
                    "k": cov["num"],
                    "n": cov["den"],
                }
            )
    return out


def floor_sweep(retriever: str, rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """#84 (advisory, in-sample): every labelled part with a top score, pooled across repeats; positive = the
    post-guard top candidate is not in the part's lenient set (every ABSTAIN part is positive)."""
    scored = [
        (
            r["actual"]["top_score"],
            r["expected"]["expected_id"] == ABSTAIN
            or r["actual"]["top_block_id"] not in _lenient(r["expected"]),
        )
        for r in _labelled(rows)
        if r["actual"].get("top_score") is not None
    ]
    positives = sum(1 for _, positive in scored if positive)
    out = []
    for floor in FLOORS:
        flagged = [positive for score, positive in scored if score < floor]
        tp = sum(1 for positive in flagged if positive)
        out.append(
            {
                "retriever": retriever,
                "floor": floor,
                "flagged": len(flagged),
                "positives": positives,
                "true_positives": tp,
                "precision": tp / len(flagged) if flagged else None,
                "recall": tp / positives if positives else None,
                "in_sample": True,
            }
        )
    return out


# ---------------------------------------------------------------- report sections


def _delta(a: float | None, b: float | None, unit: str) -> str:
    if a is None or b is None:
        return "n/a"
    d = b - a
    if unit == "ratio":
        return f"{d * 100:+.1f} pp"
    if unit == "ms":
        return f"{d:+.0f} ms"
    return f"{d:+g}"


def _k(s: Mapping[str, Any]) -> str:
    return (
        f"{s['correct_k']}/{s['n']} correct, {s['abstain_k']} abstain, {s['wrong_k']} wrong"
        f" ({', '.join(s['block_ids']) or '-'})"
    )


def _ab_section(detail: Mapping[str, Any]) -> list[str]:
    metrics = detail.get("metrics") or {}
    rows = [r for r in metrics.get("rows", []) if r["suite"] == SUITE]
    by_key = {(r["retriever"], r["name"], r["variant"], r["stage"]): r for r in rows}
    if not any(k[0] == "pgvector" for k in by_key) or not any(k[0] == "search" for k in by_key):
        return []
    lines = [
        "",
        "## A/B: search vs pgvector",
        "",
        "| Metric | Variant | Stage | search | pgvector | Δ (pgvector − search) |",
        "|---|---|---|---|---|---|",
    ]
    for (retriever, name, variant, stage), s in by_key.items():
        g = by_key.get(("pgvector", name, variant, stage))
        if retriever != "search" or g is None:
            continue
        lines.append(
            f"| {name} | {variant or '-'} | {stage or '-'} | {core._fmt(s['mean'], s['unit'])} "
            f"| {core._fmt(g['mean'], g['unit'])} | {_delta(s['mean'], g['mean'], s['unit'])} |"
        )
    diffs = metrics.get("ab_diffs") or []
    lines += ["", "## A/B disagreements", ""]
    if not diffs:
        lines.append("- none: both retrievers agree on every part")
    for d in diffs:
        flip = " · **flip**" if d["search"]["correct_k"] != d["pgvector"]["correct_k"] else ""
        lines.append(
            f"- {d['item_id']} part {d['part']}: search {_k(d['search'])}"
            f" · pgvector {_k(d['pgvector'])}{flip}"
        )
    return lines


def _floor_section(detail: Mapping[str, Any]) -> list[str]:
    sweep = (detail.get("metrics") or {}).get("floor_sweep") or []
    if not sweep:
        return []
    lines = [
        "",
        f"## #84 floor sweep (advisory, in-sample, pooled across all {detail.get('repeats')} repeats; "
        "D8: low_retrieval_support stays indicator-only)",
        "",
        "| Retriever | Floor | Flagged | Positives | True positives | Precision | Recall |",
        "|---|---|---|---|---|---|---|",
    ]
    for f in sweep:
        lines.append(
            f"| {f['retriever']} | {f['floor']:.2f} | {f['flagged']} | {f['positives']} "
            f"| {f['true_positives']} "
            f"| {core._fmt(f['precision'], 'ratio')} | {core._fmt(f['recall'], 'ratio')} |"
        )
    return lines


# ---------------------------------------------------------------- registration


def retrieval_suite(settings: Settings, adapters: Any) -> RetrievalSuite:
    """The registered factory: the same core `/api/practice/ask` builds (store rules, default synonyms)."""
    _ensure_collateral(adapters, settings)
    rules = load_rules_from_store(adapters.store, settings.data_path, allow_files=settings.mock_azure)
    return RetrievalSuite(
        settings,
        items=load_items(settings.data_path),
        core_factory=lambda a, s: RetrievalCore(a, s, rules=rules),
    )


def rerun_item(
    settings: Settings,
    adapters: Any,
    item_id: str,
    *,
    repeats: int,
    retriever: str = "pgvector",
    suite_factory: Callable[[Settings, Any], RetrievalSuite] = retrieval_suite,
    **overrides: Any,
) -> list[list[dict[str, Any]]]:
    """Ask one item `repeats` times with settings overridden (e.g. `family_margin_pgvector=0.02`): the scored
    rows of each repeat. A diagnostic for the METRICS.md §8 revert rule; it changes no default."""
    patched = settings.model_copy(update=overrides)
    suite = suite_factory(patched, adapters)
    item = suite.items[item_id]
    out = []
    for _ in range(repeats):
        result, records = suite.ask(adapters, patched, item, retriever)
        out.append(score_item(item, result.to_dict(), records))
    return out


def margin_revert_check(
    settings: Settings,
    adapters: Any,
    s8_run: Mapping[str, Any],
    item_id: str,
    *,
    suite_factory: Callable[[Settings, Any], RetrievalSuite] = retrieval_suite,
) -> dict[str, Any]:
    """METRICS.md §8, rule G (Rob, #154): is an S8 `pgvector` wrong answer on `item_id` caused by
    `FAMILY_MARGIN_PGVECTOR`?

    `s8_run` is the S8 run detail (eval.run.detail.json; its `items.rows` must include the item's rows). The
    evidence is the S8 wrong answer itself; the item is not rerun at the current margin. It is rerun at 0.02
    as many times as S8 repeated it, and is caused by the margin only if no repeat at 0.02 is wrong (a
    different wrong block still counts). Either way the S8 verdict stays `fail`: a caused wrong answer means
    revert the margin to 0.02 (a §8 settings change for Rob; nothing here changes it), any other needs its own
    root-cause issue."""
    repeats = s8_run.get("repeats")
    if not isinstance(repeats, int) or isinstance(repeats, bool) or repeats < 1:
        raise ValueError("s8_repeats")
    evidence = [
        {
            "repeat": r["repeat"],
            "part": r["part"],
            "block_id": r["actual"].get("block_id"),
            "expected_id": (r.get("expected") or {}).get("expected_id"),
        }
        for r in (s8_run.get("items") or {}).get("rows") or []
        if r["item_id"] == item_id and r["retriever"] == "pgvector" and r["actual"]["outcome"] == "wrong"
    ]
    if not evidence:
        raise ValueError("no_s8_wrong_answer")
    runs = rerun_item(
        settings,
        adapters,
        item_id,
        repeats=repeats,
        retriever="pgvector",
        suite_factory=suite_factory,
        family_margin_pgvector=PREVIOUS_FAMILY_MARGIN_PGVECTOR,
    )
    wrong_at_margin = [
        {"repeat": k, "part": r["part"], "block_id": r["actual"]["block_id"]}
        for k, rows in enumerate(runs, 1)
        for r in rows
        if r["actual"]["outcome"] == "wrong"
    ]
    caused = not wrong_at_margin
    return {
        "item_id": item_id,
        "s8_run_id": s8_run.get("run_id"),
        "repeats": repeats,
        "margin": PREVIOUS_FAMILY_MARGIN_PGVECTOR,
        "s8_wrong": evidence,
        "wrong_at_margin": wrong_at_margin,
        "caused_by_margin": caused,
        "action": "revert_margin" if caused else "root_cause_issue",
        "revert_family_margin_pgvector_to": PREVIOUS_FAMILY_MARGIN_PGVECTOR if caused else None,
        "needs_root_cause_issue": not caused,
        "s8_verdict": "fail",
    }


register_suite(SUITE, retrieval_suite)
for _section in (_ab_section, _floor_section):
    if _section not in core.REPORT_SECTIONS:
        core.REPORT_SECTIONS.append(_section)
