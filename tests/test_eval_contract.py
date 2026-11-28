"""M7 S0 — eval contract freeze (SQUAD_BOOTSTRAP.md §3.8, §6, §7, §8; app/eval/METRICS.md; #8 plan v2, D1–D9).

The JSON Schemas `tests/contracts/eval.*.json` are the frozen eval API (D1) and the public shape of the
`eval_run` / `eval_result` rows (D3). `app/eval/baseline.json` pins the M7 baseline (D9): the exact item lists
and denominators on the committed data. These tests tie both to the bootstrap and to `data/`, and prove the
#82 rule that no eval request or response field can carry free text.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS_DIR = ROOT / "tests" / "contracts"
BOOTSTRAP = (ROOT / "SQUAD_BOOTSTRAP.md").read_text(encoding="utf-8")
METRICS = (ROOT / "app" / "eval" / "METRICS.md").read_text(encoding="utf-8")
BASELINE = json.loads((ROOT / "app" / "eval" / "baseline.json").read_text(encoding="utf-8"))
EVAL_SCHEMAS = sorted(p.name for p in CONTRACTS_DIR.glob("eval.*.json"))


def load(name: str) -> Any:
    return json.loads((CONTRACTS_DIR / name).read_text(encoding="utf-8"))


REGISTRY = Registry().with_resources(
    (name, Resource.from_contents(load(name), default_specification=DRAFT202012))
    for name in [*EVAL_SCHEMAS, "common.json"]
)


def errors(instance: Any, name: str, pointer: str = "") -> list[str]:
    validator = Draft202012Validator({"$ref": f"{name}#{pointer}"}, registry=REGISTRY)
    return [e.message for e in validator.iter_errors(instance)]


def _section(start: str, end: str) -> str:
    begin = BOOTSTRAP.index(start)
    return BOOTSTRAP[begin : BOOTSTRAP.index(end, begin)]


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


EVAL_TEXT = _section("### Eval contract (M7, frozen in S0)", "## 8. ")
EXAMPLES = [
    (label, json.loads(body))
    for label, body in re.findall(r"```json (eval\.[a-z.]+)\n(.*?)```", EVAL_TEXT, flags=re.S)
]


def _example(label: str) -> Any:
    return copy.deepcopy(next(obj for lbl, obj in EXAMPLES if lbl == label))


# --- schemas and documented examples ----------------------------------------------------------------------


def test_one_schema_per_eval_contract_file():
    assert EVAL_SCHEMAS == [
        "eval.common.json",
        "eval.error.json",
        "eval.result.json",
        "eval.run.detail.json",
        "eval.run.request.json",
        "eval.run.response.json",
        "eval.runs.response.json",
    ]


@pytest.mark.parametrize("name", EVAL_SCHEMAS)
def test_every_eval_schema_is_valid_draft_2020_12(name):
    Draft202012Validator.check_schema(load(name))
    assert load(name)["$id"] == name


def test_every_route_body_has_a_documented_example():
    documented = {label for label, _ in EXAMPLES}
    assert {Path(n).stem for n in EVAL_SCHEMAS} - {"eval.common"} <= documented


@pytest.mark.parametrize("label,example", EXAMPLES, ids=[label for label, _ in EXAMPLES])
def test_every_documented_eval_example_validates(label, example):
    assert errors(example, f"{label}.json") == []


# --- D1 request: committed IDs only, never free text (#82) ------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        {"suite": "retrieval", "retriever": "search"},
        {"suite": "retrieval", "retriever": "both", "repeats": 7, "item_ids": ["E-001", "E-122"]},
        {"suite": "grading", "retriever": "search", "repeats": 3, "item_ids": ["PA-006"]},
        {"suite": "live", "retriever": "pgvector", "repeats": 7},
        {"suite": "all", "retriever": "both", "repeats": 1, "item_ids": ["E-001", "PA-001"]},
    ],
)
def test_run_request_accepts_committed_id_shapes(body):
    assert errors(body, "eval.run.request.json") == []


@pytest.mark.parametrize(
    "body",
    [
        {"suite": "retrieval", "retriever": "search", "question": "What is the EPS guide?"},
        {"suite": "retrieval", "retriever": "search", "item_ids": ["What is the EPS guide?"]},
        {"suite": "retrieval", "retriever": "search", "item_ids": ["E-001 or anything"]},
        {"suite": "retrieval", "retriever": "search", "item_ids": ["E-1"]},
        {"suite": "retrieval", "retriever": "search", "item_ids": ["e-001"]},
        {"suite": "retrieval", "retriever": "search", "item_ids": [{"id": "E-001", "question": "x"}]},
        {"suite": "retrieval", "retriever": "search", "item_ids": ["E-001", "E-001"]},
        {"suite": "retrieval", "retriever": "search", "item_ids": []},
        {"suite": "retrieval", "retriever": "search", "item_ids": ["PA-001"]},
        {"suite": "grading", "retriever": "search", "item_ids": ["E-001"]},
        {"suite": "live", "retriever": "search", "item_ids": ["E-001"]},
        {"suite": "retrieval", "retriever": "search", "repeats": 0},
        {"suite": "retrieval", "retriever": "search", "repeats": 11},
        {"suite": "retrieval", "retriever": "search", "origin": "eval"},
        {"suite": "retrieval", "retriever": "search", "context_block_id": "FQ-001"},
        {"suite": "ab", "retriever": "both"},
        {"suite": "retrieval", "retriever": "bm25"},
        {"suite": "retrieval"},
    ],
)
def test_run_request_rejects_free_text_and_unknown_shapes(body):
    assert errors(body, "eval.run.request.json") != []


def test_item_id_patterns_cover_every_committed_id():
    """The request patterns accept every committed eval and practice-answer ID (the 422 for an unknown but
    well-formed ID is the server's membership check, S5)."""
    ids = [r["id"] for r in _jsonl("data/eval_set.jsonl")] + [
        r["id"] for r in _jsonl("data/practice_answers.jsonl")
    ]
    for item_id in ids:
        suite = "retrieval" if item_id.startswith("E-") else "grading"
        assert (
            errors({"suite": suite, "retriever": "search", "item_ids": [item_id]}, "eval.run.request.json")
            == []
        )


def test_errors_are_codes_that_never_echo_input():
    for detail in ["eval_busy", "live_active", "unknown_item", "invalid_request", "run_not_found"]:
        assert errors({"detail": detail}, "eval.error.json") == []
    assert errors({"detail": "unknown item E-001; What is the EPS guide?"}, "eval.error.json") != []
    assert (
        errors({"detail": [{"loc": ["body", "item_ids", 0], "input": "free text"}]}, "eval.error.json") != []
    )


# --- D3 stored rows: IDs, scores, flags and timings only --------------------------------------------------

# Keys that would carry question, transcript, approved, internal, rationale or coaching text.
TEXT_KEYS = {
    "question",
    "text",
    "answer",
    "answer_text",
    "approved_answer",
    "answer_bullets",
    "internal_notes",
    "rationale",
    "evidence_quote",
    "coaching",
    "tip",
    "trigger",
    "transcript",
    "notes",
    "topic",
    "speaker",
    "message",
    "error",
}


def _walk(schema: Any, doc_name: str, seen: set[str] | None = None):
    """Every (sub)schema reachable from `schema`, following $ref across the eval contract files."""
    seen = set() if seen is None else seen
    if not isinstance(schema, dict):
        return
    yield schema
    ref = schema.get("$ref")
    if ref:
        file_part, _, pointer = ref.partition("#")
        target = file_part or doc_name
        key = f"{target}#{pointer}"
        if key not in seen:
            seen.add(key)
            node: Any = load(target)
            for token in [t for t in pointer.split("/") if t]:
                node = node[token]
            yield from _walk(node, target, seen)
    for sub in schema.get("properties", {}).values():
        yield from _walk(sub, doc_name, seen)
    for key in ("items", "additionalProperties", "if", "then", "else", "not"):
        if isinstance(schema.get(key), dict):
            yield from _walk(schema[key], doc_name, seen)
    for key in ("oneOf", "anyOf", "allOf", "prefixItems"):
        for sub in schema.get(key, []):
            yield from _walk(sub, doc_name, seen)
    for sub in schema.get("$defs", {}).values():
        yield from _walk(sub, doc_name, seen)


@pytest.mark.parametrize("name", [n for n in EVAL_SCHEMAS if n != "eval.error.json"])
def test_no_eval_shape_has_a_text_field_and_every_object_is_closed(name):
    for sub in _walk(load(name), name):
        assert not (set(sub.get("properties", {})) & TEXT_KEYS), (name, set(sub["properties"]) & TEXT_KEYS)
        if sub.get("type") == "object" and "properties" in sub:
            assert sub.get("additionalProperties") is False, (name, sorted(sub["properties"]))


@pytest.mark.parametrize("key", sorted(TEXT_KEYS))
def test_a_result_row_with_a_text_field_is_rejected(key):
    row = _example("eval.result")
    row["actual"][key] = "Contoso Health EPS guide is $7.40 to $7.60."
    assert errors(row, "eval.result.json") != []
    row = _example("eval.result")
    row[key] = "free text"
    assert errors(row, "eval.result.json") != []


def test_result_rows_carry_the_top_score_for_every_part_including_abstains():
    """B10 (#84): every retrieved part stores the post-guard top candidate's score, abstains included."""
    row = _example("eval.result")
    row["actual"].update(abstained=True, block_id=None, confidence=0.41, outcome="abstain")
    row["ok"] = row["ok_strict"] = False
    assert errors(row, "eval.result.json") == []
    row["actual"].pop("top_score")
    assert errors(row, "eval.result.json") != []


def test_a_guard_swapped_wrong_answer_below_threshold_is_storable_as_confident_wrong():
    """A3: confident-wrong has no confidence clause; the row shape must allow it at any stored confidence."""
    row = _example("eval.result")
    row["actual"].update(
        block_id="FQ-005", confidence=0.69, guard_swapped=True, picked_block_id="FQ-005-P2", outcome="wrong"
    )
    row["ok"] = row["ok_strict"] = False
    assert errors(row, "eval.result.json") == []


def test_config_snapshot_is_an_allowlist():
    detail = _example("eval.run.detail")
    assert errors(detail, "eval.run.detail.json") == []
    for key, value in [
        ("applicationinsights_connection_string", "InstrumentationKey=00000000"),
        ("pghost", "server.postgres.database.azure.com"),
        ("azure_openai_endpoint", "https://x.openai.azure.com/"),
        ("token", "eyJ0eXAiOi"),
    ]:
        bad = copy.deepcopy(detail)
        bad["config"][key] = value
        assert errors(bad, "eval.run.detail.json") != [], key


def test_undefined_metrics_are_null_never_zero_or_one():
    """S6/C-S6: a zero denominator is 'n/a' (null), never 0% or 100%."""
    ok = {"value": None, "num": 0, "den": 0}
    assert errors(ok, "eval.common.json", "/$defs/sample") == []
    for value in (0, 0.0, 1, 1.0):
        assert errors({"value": value, "num": 0, "den": 0}, "eval.common.json", "/$defs/sample") != []
    assert errors({"value": None, "num": 3, "den": 4}, "eval.common.json", "/$defs/sample") != []


def test_gate_verdict_distinguishes_invalid_from_fail():
    detail = _example("eval.run.detail")
    verdicts = load("eval.common.json")["$defs"]["verdict"]["enum"]
    assert {"pass", "fail", "n/a", "invalid", "report"} == set(verdicts)
    assert any(r["verdict"] == "invalid" for r in detail["metrics"]["rows"])


# --- §6 / §7 / §8 text ------------------------------------------------------------------------------------


def test_section_7_routes_are_admin_only_with_the_d1_shape():
    api = _section("## 7. API contract", "`AskResult`:")
    assert re.search(r"^\| POST \| `/api/eval/run` \| Admin \|", api, flags=re.M)
    assert re.search(r"^\| GET \| `/api/eval/runs` · `/api/eval/runs/\{id\}` \| Admin \|", api, flags=re.M)
    flat = _flat(EVAL_TEXT)
    for phrase in ["409 `eval_busy`", "409 `live_active`", "`origin='eval'`", "never echo", "202"]:
        assert phrase in flat, phrase


def test_section_6_defines_both_eval_tables_and_keeps_them_out_of_retention():
    model = _flat(_section("## 6. Data model", "## 7. "))
    for column in [
        "eval_run(id, suite, retriever, status, repeats, item_ids, created_at, started_at, ended_at,",
        "git_sha, config jsonb, metrics jsonb, error_class)",
        "eval_result(id, run_id, suite, retriever, repeat, item_id, part, expected jsonb, actual jsonb, ok,",
        "ok_strict, timings jsonb)",
    ]:
        assert _flat(column) in model, column
    assert "never purged" in model


def _settings_rows() -> dict[str, str]:
    section = _section("## 8. Configuration", "\n---\n")
    return {
        name: default
        for name, default in re.findall(r"^\| `([A-Z0-9_]+)` \| `([^`|]*)` \|", section, flags=re.M)
    }


def test_section_8_has_the_d2_eval_settings():
    rows = _settings_rows()
    assert {
        "EVAL_MAX_CHAT_PER_MIN": "40",
        "EVAL_RUN_TIMEOUT_S": "14400",
        "EVAL_DEFAULT_REPEATS": "1",
    }.items() <= (rows.items())


# --- D9: the M7 baseline is pinned on the committed data --------------------------------------------------


def _jsonl(rel: str) -> list[dict[str, Any]]:
    return [
        json.loads(line) for line in (ROOT / rel).read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _parts(items: list[dict[str, Any]]) -> list[tuple[str, int, dict[str, Any]]]:
    out = []
    for item in items:
        if item["kind"] == "multi_part":
            out += [(item["id"], i, p) for i, p in enumerate(item["parts"])]
        else:
            out.append((item["id"], 0, item))
    return out


def test_baseline_hashes_match_the_committed_data():
    eval_set = _jsonl("data/eval_set.jsonl")
    answers = _jsonl("data/practice_answers.jsonl")
    script = json.loads((ROOT / "data" / "live_simulation_script.json").read_text(encoding="utf-8"))
    assert BASELINE["eval_set"]["sha256"] == _sha("\n".join(_canonical(r) for r in eval_set))
    assert BASELINE["practice_answers"]["sha256"] == _sha("\n".join(_canonical(r) for r in answers))
    assert BASELINE["live_script"]["sha256"] == _sha(_canonical(script))


def test_baseline_pins_the_retrieval_item_lists_and_denominators():
    items = _jsonl("data/eval_set.jsonl")
    parts = _parts(items)
    pin = BASELINE["eval_set"]
    by_kind = {k: [i["id"] for i in items if i["kind"] == k] for k in {i["kind"] for i in items}}
    single = by_kind["paraphrase"] + by_kind["synonym"] + by_kind["follow_up"] + by_kind["redirect"]
    assert (pin["items"], pin["parts"]) == (len(items), len(parts)) == (123, 133)
    assert pin["kinds"] == {k: len(v) for k, v in sorted(by_kind.items())}
    assert sorted(pin["top1_items"]) == sorted(single) and len(single) == 104
    assert pin["synonym_items"] == by_kind["synonym"] and len(by_kind["synonym"]) == 12
    assert pin["follow_up_items"] == by_kind["follow_up"] and len(by_kind["follow_up"]) == 28
    assert pin["multi_part_items"] == by_kind["multi_part"] and len(by_kind["multi_part"]) == 9
    assert pin["multi_part_parts"] == sum(len(i["parts"]) for i in items if i["kind"] == "multi_part") == 19
    redirect_parts = [[i, n] for i, n, p in parts if p["expected_id"].startswith("FQ-R")]
    assert pin["redirect_parts"] == redirect_parts and len(redirect_parts) == 13
    assert ["E-122", 0] in redirect_parts
    abstain_parts = [[i, n] for i, n, p in parts if p["expected_id"] == "ABSTAIN"]
    assert pin["abstain_parts"] == abstain_parts and len(abstain_parts) == 10
    assert all(i["context_id"] for i in items if i["kind"] == "follow_up")


def test_baseline_pins_the_grading_and_live_denominators():
    answers = _jsonl("data/practice_answers.jsonl")
    verdicts = [p["verdict"] for a in answers for p in a["expected"]]
    pin = BASELINE["practice_answers"]
    assert pin["answers"] == len(answers) == 60
    assert pin["key_points"] == len(verdicts) == 196
    assert pin["missing_key_points"] == verdicts.count("missing") == 24
    assert pin["incorrect_key_points"] == verdicts.count("incorrect") == 18
    assert (
        pin["covered_or_partial_key_points"] == verdicts.count("covered") + verdicts.count("partial") == 154
    )
    para = [a for a in answers if a["category"] == "paraphrase_correct"]
    assert (
        (pin["paraphrase_answers"], pin["paraphrase_key_points"])
        == (
            len(para),
            sum(len(a["expected"]) for a in para),
        )
        == (15, 49)
    )
    assert pin["wrong_figure_items"] == [a["id"] for a in answers if a.get("wrong_figure")]
    assert len(pin["wrong_figure_items"]) == 15

    script = json.loads((ROOT / "data" / "live_simulation_script.json").read_text(encoding="utf-8"))
    segments = [g for s in script["sessions"] for g in s["segments"]]
    questions = [g for g in segments if (g.get("expected") or {}).get("is_question")]
    live = BASELINE["live_script"]
    assert live["scripts"] == [s["id"] for s in script["sessions"]] == ["SIM-A", "SIM-B"]
    assert live["segments"] == len(segments) == 51
    assert live["questions"] == len(questions) == 17
    assert live["sub_questions"] == sum(len(g["expected"]["parts"]) for g in questions) == 20
    assert live["multi_part_questions"] == sum(len(g["expected"]["parts"]) > 1 for g in questions) == 3
    assert (
        live["reminders"] == sum(len((g.get("expected") or {}).get("reminders") or []) for g in segments) == 9
    )


def test_metrics_spec_states_the_pinned_baseline_and_keeps_m6_as_history():
    flat = _flat(METRICS)
    assert BASELINE["baseline"] == "m7-v1"
    for phrase in [
        "`m7-v1`",
        "133 parts",
        "/104",
        "13 redirect parts",
        "10 `ABSTAIN` parts",
        "9 multi-part items",
        "140.86",
        "136.71",
        "not compared",
        "ask semantics",
        "no confidence clause",
    ]:
        assert phrase in flat, phrase
    assert "Lab /9" in flat and "IR /12" in flat
