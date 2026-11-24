"""M6 S0 — live contract freeze (SQUAD_BOOTSTRAP.md §3.7, §6, §7, §8).

The JSON Schemas and the per-stream allow-list in tests/contracts/ are the frozen contract. These tests tie
them to the bootstrap text: every example in §3.7/§7 validates, every event type has a schema, a documented
example and an allow-list entry, and the Executive stream can only ever carry the three D5 event types with
closed shapes that hold no IR-only keys.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from tests.contracts.schema_lite import CONTRACTS_DIR, errors, load

ROOT = Path(__file__).resolve().parents[1]
BOOTSTRAP = (ROOT / "SQUAD_BOOTSTRAP.md").read_text(encoding="utf-8")

EXEC_ALLOWED = {"session.state", "exec.display", "reminder.triggered"}
EXEC_FORBIDDEN = {
    "transcript.partial",
    "transcript.final",
    "question.detected",
    "candidates.updated",
    "tracker.updated",
    "latency.sample",
    "selection.made",
}
# Keys that must never appear anywhere in a frame an Executive can receive (#61, #46, D3).
EXEC_FORBIDDEN_KEYS = {
    "guard_swapped",
    "picked_block_id",
    "confidence",
    "alternatives",
    "low_retrieval_support",
    "score",
    "rationale",
    "internal_notes",
    "actor_oid",
    "keyword",
    "text",
}


def _section(start: str, end: str) -> str:
    begin = BOOTSTRAP.index(start)
    return BOOTSTRAP[begin : BOOTSTRAP.index(end, begin)]


LIVE_TEXT = _section("### 3.7 Live call assist", "### 3.8 ") + _section("## 7. API contract", "## 8. ")


def _blocks() -> list[tuple[str, list[dict[str, Any]]]]:
    """Every ```jsonl block in §3.7 and §7 as (label, objects); the label is the fence's info word."""
    out = []
    for label, block in re.findall(r"```jsonl(?: ([a-z-]+))?\n(.*?)```", LIVE_TEXT, flags=re.S):
        out.append((label, [json.loads(line) for line in block.splitlines() if line.strip()]))
    return out


BLOCKS = _blocks()
EXAMPLES = [obj for _, objs in BLOCKS for obj in objs]
ALLOWLIST = load("live_allowlist.json")
EVENT_TYPES = sorted(ALLOWLIST["event_types"])
SCHEMA_TYPES = sorted(p.name[len("event.") : -len(".json")] for p in CONTRACTS_DIR.glob("event.*.json"))


def _schema_for(example: dict[str, Any]) -> str:
    if "type" in example and "seq" in example:
        return f"event.{example['type']}.json"
    if example.get("type") == "ack":
        return "frame.ack.json"
    if "detail" in example:
        return "live.error.json"
    if "action" in example:
        return "select.request.json"
    if set(example) == {"display_id"}:
        return "select.response.json"
    raise AssertionError(f"example matches no contract schema: {example}")


def _walk(schema: dict[str, Any], doc: dict[str, Any], seen: set[int] | None = None):
    """Yield every (sub)schema reachable from `schema`, following $ref."""
    seen = set() if seen is None else seen
    if id(schema) in seen:
        return
    seen.add(id(schema))
    yield schema
    if "$ref" in schema:
        file_part, _, pointer = schema["$ref"].partition("#")
        target_doc = load(file_part) if file_part else doc
        node: Any = target_doc
        for token in [t for t in pointer.split("/") if t]:
            node = node[token]
        yield from _walk(node, target_doc, seen)
    for key in ("properties",):
        for sub in schema.get(key, {}).values():
            yield from _walk(sub, doc, seen)
    for key in ("items", "additionalProperties"):
        if isinstance(schema.get(key), dict):
            yield from _walk(schema[key], doc, seen)
    for key in ("oneOf", "anyOf", "allOf"):
        for sub in schema.get(key, []):
            yield from _walk(sub, doc, seen)


# --- examples -------------------------------------------------------------------------------------------


def test_bootstrap_has_live_examples():
    assert len(EXAMPLES) >= len(EVENT_TYPES) + 4


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda e: e.get("type") or next(iter(e)))
def test_every_documented_example_validates(example):
    name = _schema_for(example)
    assert (CONTRACTS_DIR / name).exists(), f"no schema {name}"
    assert errors(example, load(name)) == []


def test_every_event_type_has_a_documented_example():
    documented = {e["type"] for e in EXAMPLES if "seq" in e}
    assert documented == set(EVENT_TYPES)


def test_examples_cover_the_executive_reminder_variant_and_select_errors():
    reminders = [e for e in EXAMPLES if e.get("type") == "reminder.triggered"]
    doc = load("event.reminder.triggered.json")
    assert any(errors(r["data"], doc["$defs"]["exec_data"], doc=doc) == [] for r in reminders)
    details = {e["detail"] for e in EXAMPLES if "detail" in e}
    assert {"stale_question", "forbidden"} <= details


def test_stream_traces_keep_seq_per_stream_and_the_exec_trace_is_filtered():
    """`ir-stream` / `exec-stream` blocks are traces of one session: seq never goes back and never skips (a
    connect snapshot repeats the current seq), and the Executive trace holds only allowed types."""
    traces = {label: objs for label, objs in BLOCKS if label in {"ir-stream", "exec-stream"}}
    assert set(traces) == {"ir-stream", "exec-stream"}
    for label, events in traces.items():
        seqs = [e["seq"] for e in events]
        assert all(0 <= b - a <= 1 for a, b in zip(seqs, seqs[1:], strict=False)), (label, seqs)
        assert len({e["session_id"] for e in events}) == 1, label
    assert {e["type"] for e in traces["exec-stream"]} <= EXEC_ALLOWED


# --- schemas ----------------------------------------------------------------------------------------------


def test_one_schema_per_event_type():
    assert SCHEMA_TYPES == EVENT_TYPES


@pytest.mark.parametrize("event_type", EVENT_TYPES)
def test_event_schema_pins_type_and_reuses_the_envelope(event_type):
    schema = load(f"event.{event_type}.json")
    assert schema["properties"]["type"] == {"const": event_type}
    assert {"$ref": "envelope.json"} in schema["allOf"]


@pytest.mark.parametrize(
    "mutate",
    [
        lambda e: e.pop("seq"),
        lambda e: e.update(seq=-1),
        lambda e: e.update(ts="2027-01-29 13:00:00"),
        lambda e: e.update(extra=1),
        lambda e: e.update(session_id="short"),
    ],
    ids=["missing-seq", "negative-seq", "non-utc-ts", "extra-key", "guessable-session-id"],
)
def test_envelope_rejects_malformed_frames(mutate):
    event = next(e for e in EXAMPLES if e.get("type") == "exec.display")
    bad = json.loads(json.dumps(event))
    mutate(bad)
    assert errors(bad, load("event.exec.display.json"))


def test_candidates_part_requires_low_retrieval_support_and_guard_fields():
    event = next(e for e in EXAMPLES if e.get("type") == "candidates.updated")
    schema = load("event.candidates.updated.json")
    for key in ("low_retrieval_support", "guard_swapped", "picked_block_id"):
        bad = json.loads(json.dumps(event))
        bad["data"]["result"].pop(key)
        assert errors(bad, schema), key


def test_exec_display_requires_a_block_id():
    event = next(e for e in EXAMPLES if e.get("type") == "exec.display")
    bad = json.loads(json.dumps(event))
    bad["data"]["block_id"] = None
    assert errors(bad, load("event.exec.display.json"))


def test_select_request_rules():
    schema = load("select.request.json")
    ok = {"question_id": "Q-1", "part": 0, "block_id": None, "action": "confirm"}
    assert errors(ok, schema) == []
    assert errors({**ok, "action": "override"}, schema), "override needs a block_id"
    assert errors({**ok, "action": "clear", "block_id": "FQ-001"}, schema), "clear takes no block_id"
    assert errors({**ok, "action": "generate"}, schema)
    assert errors({**ok, "text": "free text"}, schema), "no free text can reach the display"


# --- allow-list ---------------------------------------------------------------------------------------------


def test_allowlist_is_complete_for_every_event_type_and_stream():
    assert set(ALLOWLIST["roles"]) == {"Executive", "IR", "Admin"}
    assert ALLOWLIST["roles"]["Executive"] == "exec"
    assert ALLOWLIST["roles"]["IR"] == ALLOWLIST["roles"]["Admin"] == "ir"
    for event_type, rule in ALLOWLIST["event_types"].items():
        assert set(rule) == {"ir", "exec"}, event_type
        assert rule["ir"] in {"always"}, event_type
        assert rule["exec"] in {"always", "never", "after_ir_show"}, event_type


def test_executive_allowlist_is_exactly_the_d5_set():
    exec_types = {t for t, rule in ALLOWLIST["event_types"].items() if rule["exec"] != "never"}
    assert exec_types == EXEC_ALLOWED
    assert ALLOWLIST["event_types"]["reminder.triggered"]["exec"] == "after_ir_show"
    assert set(EVENT_TYPES) >= EXEC_FORBIDDEN
    assert all(ALLOWLIST["event_types"][t]["exec"] == "never" for t in EXEC_FORBIDDEN)


def test_bootstrap_allowlist_table_matches_the_json():
    rows = re.findall(r"^\| `([a-z]+\.[a-z_.]+)` \|[^|]*\| ([^|]+) \| ([^|]+) \|$", LIVE_TEXT, flags=re.M)
    table = {}
    for event_type, ir, ex in rows:
        exec_cell = ex.strip()
        exec_rule = {"✓": "always", "—": "never"}.get(exec_cell)
        if exec_rule is None and "Show to executive" in exec_cell:
            exec_rule = "after_ir_show"
        table[event_type] = {"ir": "always" if ir.strip() == "✓" else "never", "exec": exec_rule or exec_cell}
    assert table == ALLOWLIST["event_types"]


@pytest.mark.parametrize("event_type", sorted(EXEC_ALLOWED))
def test_executive_shapes_are_closed_and_hold_no_ir_only_keys(event_type):
    doc = load(f"event.{event_type}.json")
    data = doc["$defs"].get("exec_data", doc["$defs"]["data"])
    for sub in _walk(data, doc):
        props = sorted(sub.get("properties", {}))
        if sub.get("type") == "object" or props:
            assert sub.get("additionalProperties") is False, f"{event_type}: open object {props}"
        assert not EXEC_FORBIDDEN_KEYS & set(props), event_type


def test_executive_reminder_shape_rejects_ir_fields():
    doc = load("event.reminder.triggered.json")
    ir_example = next(e for e in EXAMPLES if e.get("type") == "reminder.triggered" and "keyword" in e["data"])
    assert errors(ir_example["data"], doc["$defs"]["exec_data"], doc=doc)
