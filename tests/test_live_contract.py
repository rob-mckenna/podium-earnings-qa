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
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS_DIR = ROOT / "tests" / "contracts"
BOOTSTRAP = (ROOT / "SQUAD_BOOTSTRAP.md").read_text(encoding="utf-8")
DATA_FILES = {"live_allowlist.json", "ws_close_codes.json"}
SCHEMA_FILES = sorted(p.name for p in CONTRACTS_DIR.glob("*.json") if p.name not in DATA_FILES)


def load(name: str) -> Any:
    return json.loads((CONTRACTS_DIR / name).read_text(encoding="utf-8"))


REGISTRY = Registry().with_resources(
    (name, Resource.from_contents(load(name), default_specification=DRAFT202012)) for name in SCHEMA_FILES
)


def errors(instance: Any, name: str, pointer: str = "") -> list[str]:
    """Validation errors of `instance` against schema file `name` (optionally a `/$defs/...` pointer)."""
    validator = Draft202012Validator({"$ref": f"{name}#{pointer}"}, registry=REGISTRY)
    return [e.message for e in validator.iter_errors(instance)]


# D5: the only event types an Executive receives; `heartbeat` is the guard's liveness frame on both streams.
EXEC_D5 = {"session.state", "exec.display", "reminder.triggered"}
EXEC_ALLOWED = EXEC_D5 | {"heartbeat"}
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
    assert errors(example, name) == []


def test_every_event_type_has_a_documented_example():
    documented = {e["type"] for e in EXAMPLES if "seq" in e}
    assert documented == set(EVENT_TYPES)


def test_examples_cover_the_executive_reminder_variant_and_select_errors():
    reminders = [e for e in EXAMPLES if e.get("type") == "reminder.triggered"]
    assert any(
        errors(r["data"], "event.reminder.triggered.json", "/$defs/exec_data") == [] for r in reminders
    )
    details = {e["detail"] for e in EXAMPLES if "detail" in e}
    assert {"question_closed", "unknown_question", "forbidden"} <= details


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
    assert errors(bad, "event.exec.display.json")


def test_candidates_part_requires_low_retrieval_support_and_guard_fields():
    event = next(e for e in EXAMPLES if e.get("type") == "candidates.updated")
    for key in ("low_retrieval_support", "guard_swapped", "picked_block_id"):
        bad = json.loads(json.dumps(event))
        bad["data"]["result"].pop(key)
        assert errors(bad, "event.candidates.updated.json"), key


def test_exec_display_requires_a_block_id():
    event = next(e for e in EXAMPLES if e.get("type") == "exec.display")
    bad = json.loads(json.dumps(event))
    bad["data"]["block_id"] = None
    assert errors(bad, "event.exec.display.json")


def test_select_request_rules():
    schema = "select.request.json"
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


def test_executive_allowlist_is_exactly_the_d5_set_plus_heartbeat():
    exec_types = {t for t, rule in ALLOWLIST["event_types"].items() if rule["exec"] != "never"}
    assert exec_types == EXEC_ALLOWED
    assert ALLOWLIST["event_types"]["reminder.triggered"]["exec"] == "after_ir_show"
    assert set(EVENT_TYPES) >= EXEC_FORBIDDEN
    assert all(ALLOWLIST["event_types"][t]["exec"] == "never" for t in EXEC_FORBIDDEN)


def test_bootstrap_allowlist_table_matches_the_json():
    rows = re.findall(r"^\| `([a-z]+(?:\.[a-z_]+)*)` \|[^|]*\| ([^|]+) \| ([^|]+) \|$", LIVE_TEXT, flags=re.M)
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
    ir_example = next(e for e in EXAMPLES if e.get("type") == "reminder.triggered" and "keyword" in e["data"])
    assert errors(ir_example["data"], "event.reminder.triggered.json", "/$defs/exec_data")


# --- reconciliation with Rob's #75 answers, S1 (#74) and S7 (#76) -------------------------------------------


@pytest.mark.parametrize("name", SCHEMA_FILES)
def test_every_contract_schema_is_valid_draft_2020_12(name):
    Draft202012Validator.check_schema(load(name))


def test_heartbeat_is_an_enveloped_frame_that_repeats_the_current_seq():
    """S1's guard sends a heartbeat every WS_HEARTBEAT_S; on live sockets it is enveloped, carries no data and
    repeats the stream's current seq (like a snapshot), so a client can also spot a gap from it."""
    for label in ("ir-stream", "exec-stream"):
        events = next(objs for lbl, objs in BLOCKS if lbl == label)
        for i, event in enumerate(events):
            if event["type"] == "heartbeat":
                assert i > 0 and event["seq"] == events[i - 1]["seq"], label
                break
        else:
            raise AssertionError(f"no heartbeat in {label}")
    good = next(e for e in EXAMPLES if e.get("type") == "heartbeat")
    assert good["data"] == {}
    assert errors({**good, "data": {"text": "x"}}, "event.heartbeat.json")


def test_close_codes_match_the_shared_guard_and_the_bootstrap_table():
    codes = load("ws_close_codes.json")["codes"]
    assert codes == {
        "1000": "session_ended",
        "1008": "session_unavailable",
        "1009": "too_big",
        "1013": "rate_limited",
    }
    rows = dict(re.findall(r"^\| (10\d\d) \| `([a-z_]+)` \|", LIVE_TEXT, flags=re.M))
    assert rows == codes
    for retired in ("message_too_big", "try_again_later"):
        assert retired not in BOOTSTRAP, retired


def test_select_errors_allow_any_open_question():
    """Q3: /select accepts any question still open; 409 only for closed or unknown questions."""
    enum = set(load("live.error.json")["properties"]["detail"]["enum"])
    assert {"question_closed", "unknown_question"} <= enum
    assert "stale_question" not in enum
    assert "stale_question" not in BOOTSTRAP
    assert re.search(r"^\| 409 \| `question_closed` \|", LIVE_TEXT, flags=re.M)
    assert re.search(r"^\| 409 \| `unknown_question` \|", LIVE_TEXT, flags=re.M)


def _state(display: dict[str, Any]) -> dict[str, Any]:
    event = next(e for e in EXAMPLES if e.get("type") == "session.state")
    return {**event, "data": {**event["data"], "display": display}}


def test_blind_confirm_shows_the_question_but_never_the_block():
    """Q2: with gate=exec the iPad shows the question number and "Podium proposal ready"; the block ID (and so
    the approved text) arrives only in exec.display after the tap."""
    waiting = {
        "status": "awaiting_confirm",
        "display_id": None,
        "question_id": "Q-2",
        "part": 0,
        "block_id": None,
    }
    assert errors(_state(waiting), "event.session.state.json") == []
    assert errors(_state({**waiting, "block_id": "FQ-001"}), "event.session.state.json")
    assert errors(_state({**waiting, "question_id": None}), "event.session.state.json")
    showing = {"status": "showing", "display_id": 1, "question_id": "Q-1", "part": 0, "block_id": "FQ-001"}
    assert errors(_state(showing), "event.session.state.json") == []
    assert errors(_state({**showing, "block_id": None}), "event.session.state.json")
    assert errors(_state({**waiting, "status": "cleared"}), "event.session.state.json")
    exec_states = [e for e in EXAMPLES if e.get("type") == "session.state" and e["data"]["gate"] == "exec"]
    assert any(e["data"]["display"]["status"] == "awaiting_confirm" for e in exec_states)
    assert "Podium proposal ready" in LIVE_TEXT


def test_offline_clears_the_executive_view_quietly():
    """Q6: the Executive stream never says "offline"; taking an answer offline shows as a plain clear."""
    cleared = {"status": "cleared", "display_id": None, "question_id": None, "part": None, "block_id": None}
    offline = {**cleared, "status": "offline"}
    assert errors(_state(offline)["data"], "event.session.state.json", "/$defs/data") == []
    assert errors(_state(offline)["data"], "event.session.state.json", "/$defs/exec_data")
    assert errors(_state(cleared)["data"], "event.session.state.json", "/$defs/exec_data") == []
    exec_trace = next(objs for lbl, objs in BLOCKS if lbl == "exec-stream")
    assert "offline" not in json.dumps(exec_trace)
    assert any(
        e["type"] == "session.state" and e["data"]["display"]["status"] == "cleared" for e in exec_trace
    )


def _settings_rows() -> dict[str, str]:
    """§8 table: variable name → default cell (a `A` / `B` row yields both names with their defaults)."""
    section = _section("## 8. Configuration", "\n---\n")
    out = {}
    for names, defaults in re.findall(r"^\| ((?:`[A-Z0-9_]+`(?: / )?)+) \| ([^|]*) \|", section, flags=re.M):
        keys = re.findall(r"`([A-Z0-9_]+)`", names)
        vals = [v.strip().strip("`") for v in defaults.split(" / ")]
        for i, key in enumerate(keys):
            out[key] = vals[i] if len(vals) == len(keys) else defaults.strip()
    return out


def test_settings_match_s1_guard_and_s7_floors():
    rows = _settings_rows()
    assert {
        "WS_ALLOWED_ORIGINS": '""',
        "WS_HEARTBEAT_S": "20",
        "WS_MAX_FRAME_BYTES": "1048576",
        "WS_MAX_FRAMES_PER_S": "50",
        "WS_FRAME_BURST": "100",
        "WS_MAX_BYTES_PER_S": "524288",
        "LIVE_WS_MAX_FRAME_BYTES": "4096",
        "LIVE_WS_MAX_FRAMES_PER_S": "10",
        "LIVE_AUDIO_MAX_FRAME_BYTES": "65536",
        "LIVE_AUDIO_MAX_FRAMES_PER_S": "50",
        "LOW_RETRIEVAL_FLOOR_SEARCH": "0.50",
        "LOW_RETRIEVAL_FLOOR_PGVECTOR": "0.60",
    }.items() <= rows.items()
    assert not [k for k in rows if k.endswith("_MSGS_PER_S")]
