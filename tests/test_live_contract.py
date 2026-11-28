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
    "turn.updated",
    "question.detected",
    "candidates.updated",
    "tracker.updated",
    "latency.sample",
    "selection.made",
    "reminder.shown",
    "viewers.updated",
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
    "actor_name",
    "speaker_id",
    "segment_id",
    "related_ids",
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


def test_select_rate_limit_is_a_contract_row_and_an_error_detail():
    """Rob, S3: /select answers 429 `rate_limited` per user per session (LIVE_SELECT_MAX_PER_S)."""
    assert "rate_limited" in load("live.error.json")["properties"]["detail"]["enum"]
    row = re.search(r"^\| 429 \| `rate_limited` \| (.+) \|$", LIVE_TEXT, flags=re.M)
    assert row and "LIVE_SELECT_MAX_PER_S" in row.group(1)
    assert {"detail": "rate_limited"} in EXAMPLES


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
        "LIVE_MAX_VIEWERS": "10",
        "LIVE_IR_RESERVED_VIEWERS": "2",
        "LIVE_MAX_SOCKETS_PER_USER": "3",
        "LIVE_VIEWERS_COALESCE_MS": "1000",
        "LIVE_SELECT_MAX_PER_S": "5",
        "LIVE_MIC_COMMIT_SILENCE_MS": "700",
        "LIVE_MIC_FORCE_COMMIT_MS": "3000",
    }.items() <= rows.items()
    assert not [k for k in rows if k.endswith("_MSGS_PER_S")]


# --- revision (Lead) after the #75 reviews: Security B1-B3, Lead 1-4, Fact Checker, Rob's S4 and gate ---

DATA_MODEL = _section("## 6. Data model", "## 7. ")
SETTINGS = _section("## 8. Configuration", "\n---\n")


def _flat(text: str) -> str:
    """Markdown with line breaks folded, so a phrase can be found wherever the text wraps."""
    return re.sub(r"\s+", " ", text)


def _trace(label: str) -> list[dict[str, Any]]:
    return next(objs for lbl, objs in BLOCKS if lbl == label)


def test_guard_rate_state_is_keyed_and_survives_reconnects():
    """Security B1 / #74: buckets belong to (endpoint, session ID, user OID), not to one socket, and a
    reconnect within RECONNECT_MIN_S of a guard close is refused 1013."""
    text = _flat(LIVE_TEXT)
    assert "(endpoint, session ID, user OID)" in text
    assert "survives reconnects" in text
    assert "`RECONNECT_MIN_S` = 1 s" in text
    assert re.search(r"less than 1 s after a guard close[^.]*refused with 1013", text)


def test_clients_back_off_with_jitter_after_1009_and_1013():
    text = _flat(LIVE_TEXT)
    assert re.search(r"after 1009 or 1013[^.]*exponential backoff with jitter", text)
    assert "any 1009" in text, "uvicorn's own 1009 reason (before --ws-max-size) is still a resumable drop"


def test_viewers_updated_is_coalesced_and_only_the_merged_event_is_stored():
    text = _flat(LIVE_TEXT)
    assert re.search(r"`viewers\.updated` per `LIVE_VIEWERS_COALESCE_MS`", text)
    assert "only the merged event is stored" in text


def test_socket_caps_reserve_ir_slots_cap_each_user_and_allow_one_audio_socket():
    """Rob B2: 2 of 10 slots for IR/Admin, at most 3 sockets per user, one audio socket per session outside
    the cap; the cap close reuses 1013 rate_limited."""
    caps = ALLOWLIST["connections"]
    rows = _settings_rows()
    assert caps["viewer_cap"] == "LIVE_MAX_VIEWERS"
    assert caps["reserved_for_ir"] == "LIVE_IR_RESERVED_VIEWERS"
    assert caps["per_user"] == "LIVE_MAX_SOCKETS_PER_USER"
    assert int(rows["LIVE_IR_RESERVED_VIEWERS"]) < int(rows["LIVE_MAX_VIEWERS"])
    assert caps["cap_close"] == {"code": 1013, "reason": load("ws_close_codes.json")["codes"]["1013"]}
    assert {k: caps["audio"][k] for k in ("max_per_session", "roles", "counts_towards_caps")} == {
        "max_per_session": 1,
        "roles": ["Admin", "IR"],
        "counts_towards_caps": False,
    }
    assert set(caps["counted_streams"]) == {"ir", "exec"}
    text = _flat(LIVE_TEXT)
    for name in caps["viewer_cap"], caps["reserved_for_ir"], caps["per_user"]:
        assert f"`{name}`" in text, name
    assert "at most one audio socket" in text


def test_match_log_live_question_text_is_purged_and_53_is_an_m6_prerequisite():
    """Rob B3: live mode keeps writing match_log.question (analyst speech); #53 purges it after
    ATTEMPT_RETENTION_DAYS (eval rows exempt) and must land before M6."""
    row = next(line for line in DATA_MODEL.splitlines() if line.startswith("| `match_log` |"))
    assert "ATTEMPT_RETENTION_DAYS" in row and "#53" in row and "`eval`" in row
    model = _flat(DATA_MODEL)
    assert re.search(r"prerequisite for M6", model)
    d8 = model[model.index("**Live transcripts (D8):**") :]
    assert "`match_log.question`" in d8
    assert "stored only as `live_event.data`" not in model
    m6 = next(line for line in BOOTSTRAP.splitlines() if line.startswith("| M6 |"))
    assert "#53" in m6
    retention = next(
        line for line in SETTINGS.splitlines() if line.startswith("| `ATTEMPT_RETENTION_DAYS` |")
    )
    assert "`match_log`" in retention
    reason = (
        "`eval` rows are kept because the evaluation suite (§3.8) writes only synthetic questions from "
        "`data/`; no API can set `mode`."
    )
    assert _flat(BOOTSTRAP).count(reason) == 1, "#81 review: the eval exemption reason lives once, in §6"
    assert "(reason: §6 **Retention**)" in row and "(reason: §6 **Retention**)" in retention
    assert model.count("except `mode = 'eval'`") == 1


def test_reconnect_snapshots_rebuild_the_ir_console_and_the_ipad():
    """Lead finding 1: a reconnecting client gets every frame it needs to redraw, all repeating the stream's
    current seq; the Executive snapshot stays within the exec shapes."""
    ir, ex = _trace("ir-snapshot"), _trace("exec-snapshot")
    for snap in ir, ex:
        assert len({e["seq"] for e in snap}) == 1
        assert snap[0]["type"] == "session.state"
    assert [e["type"] for e in ir] == [
        "session.state",
        "viewers.updated",
        "tracker.updated",
        "exec.display",
        "candidates.updated",
        "reminder.triggered",
    ]
    assert [e["type"] for e in ex] == ["session.state", "exec.display", "reminder.triggered"]
    for event in ex:
        _assert_exec_shape(event)
    shown = ir[0]["data"]["display"]
    assert ex[1]["data"] == {k: shown[k] for k in ("question_id", "part", "block_id", "display_id")}
    on_display = {e["data"]["question_id"] for e in ir if e["type"] == "candidates.updated"}
    assert shown["question_id"] in on_display, "the question on display is still selectable (finding 3)"
    text = _flat(LIVE_TEXT)
    assert "reminder card stays on the iPad until" in text


def _assert_exec_shape(event: dict[str, Any]) -> None:
    doc = load(f"event.{event['type']}.json")
    pointer = "/$defs/exec_data" if "exec_data" in doc.get("$defs", {}) else ""
    target = event["data"] if pointer else event
    assert errors(target, f"event.{event['type']}.json", pointer) == [], event


def _project(event: dict[str, Any], triggered: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    """Reference Executive projection of one stored `ir` event (§7, `exec_projection.events`); None when
    nothing reaches the iPad."""
    rule = ALLOWLIST["exec_projection"]["events"].get(event["type"])
    if rule is None:
        return None
    data = json.loads(json.dumps(event["data"]))
    if "data_from" in rule:
        source = triggered[data["reminder_event_id"]]
        keys = load(f"event.{rule['data_from']}.json")["$defs"][rule["keys"]]["required"]
        data = {k: source[k] for k in keys}
    if "display_status" in rule:
        status = data["display"]["status"]
        data["display"]["status"] = rule["display_status"].get(status, status)
    return {"type": rule["exec_type"], "data": data}


def test_exec_projection_covers_exactly_the_exec_stream_types():
    projection = {t: rule["exec_type"] for t, rule in ALLOWLIST["exec_projection"]["events"].items()}
    assert set(projection.values()) | {"heartbeat"} == EXEC_ALLOWED
    assert projection["reminder.shown"] == "reminder.triggered"
    assert ALLOWLIST["exec_projection"]["events"]["session.state"]["display_status"] == {"offline": "cleared"}
    assert "reminder.triggered" not in projection, "a triggered reminder reaches the iPad only via IR's tap"
    assert all(ALLOWLIST["event_types"][t]["ir"] == "always" for t in projection)


def test_exec_stream_is_the_projection_of_the_stored_ir_events():
    """Lead finding 2: live_event stores the IR frame; the exec_seq row's projection is what the iPad got. The
    shown reminder comes from reminder.shown, and offline is sent as cleared."""
    ir, ex = _trace("ir-stream"), _trace("exec-stream")
    joined = ex[0]["ts"]
    triggered = {e["data"]["reminder_event_id"]: e["data"] for e in ir if e["type"] == "reminder.triggered"}
    projected = [p for e in ir if e["ts"] > joined and (p := _project(e, triggered))]
    received = [{"type": e["type"], "data": e["data"]} for e in ex[1:] if e["type"] != "heartbeat"]
    assert projected == received
    for event in ex:
        _assert_exec_shape(event)
    shown = next(p for p in received if p["type"] == "reminder.triggered")
    assert shown["data"]["reminder_event_id"] == "R-1"
    offline_rows = [
        e for e in ir if e["type"] == "session.state" and e["data"]["display"]["status"] == "offline"
    ]
    assert offline_rows
    assert all(_project(e, triggered)["data"]["display"]["status"] == "cleared" for e in offline_rows)
    row = next(line for line in DATA_MODEL.splitlines() if line.startswith("| `live_event` |"))
    assert "`reminder.shown`" in row and "projection" in row


def test_selectable_questions_and_the_exec_gate_queue_are_defined():
    """Lead findings 3 and 4."""
    text = _flat(LIVE_TEXT)
    assert 'tracker `status == "open"` or `question_id ==` the `session.state` display' in text
    assert re.search(r"earliest open part, in detection order", text)


def test_awaiting_confirm_shows_question_number_and_part_never_the_analysts_words():
    """Rob: with gate=exec, before the tap the iPad shows only the question number and part plus
    "Podium proposal ready"."""
    text = _flat(LIVE_TEXT)
    assert "Question 2 · Part 1 · Podium proposal ready" in text
    assert "never the analyst's words" in text
    display = load("common.json")["$defs"]["exec_display"]
    assert "text" not in json.dumps(display)


def test_frame_rate_caps_follow_the_guard_and_only_lower_the_shared_values():
    """Fact Checker R3: #74 takes max_frames_per_s; the burst keeps the shared window."""
    text = _flat(LIVE_TEXT + SETTINGS)
    assert "can only lower" in text
    assert "`WS_FRAME_BURST` × rate / `WS_MAX_FRAMES_PER_S`" in text


def test_reranker_band_is_quoted_from_learn():
    assert "partially relevant" not in BOOTSTRAP
    assert BOOTSTRAP.count('"somewhat relevant"') >= 2


def test_mic_mode_commits_on_app_side_silence_without_server_vad():
    """Rob S4: gpt-realtime-whisper has no server VAD; the app commits at each >= 700 ms pause and forces a
    commit after 3 s."""
    live = _flat(_section("### 3.7 Live call assist", "### 3.8 "))
    m6 = next(line for line in BOOTSTRAP.splitlines() if line.startswith("| M6 |"))
    for text in live, m6:
        assert "`turn_detection: null`" in text
        assert "server VAD" not in text.replace("no server VAD", "")
        assert "server-side VAD" not in text
    assert "`LIVE_MIC_COMMIT_SILENCE_MS`" in live and "`LIVE_MIC_FORCE_COMMIT_MS`" in live
    assert ".delta" in live and "#78" in live and "#79" in live


def test_acks_and_audit_never_leak_or_drop_on_a_stale_render():
    """Security (non-blocking): a stale or duplicate ack is ignored, not 1008; /audit sends no OIDs."""
    text = _flat(LIVE_TEXT)
    assert re.search(r"stale or duplicate[^.]*is ignored", text)
    assert "first ack per `display_id` per session" in text
    audit = next(line for line in LIVE_TEXT.splitlines() if "`/audit`" in line)
    assert "`actor_name`" in audit and "never `actor_oid`" in audit


def test_jsonschema_is_a_dev_dependency_only():
    def pins(name: str) -> set[str]:
        lines = (ROOT / name).read_text(encoding="utf-8").splitlines()
        return {line.split("==")[0].strip().lower() for line in lines if "==" in line}

    assert "jsonschema" not in pins("requirements.txt")
    assert "jsonschema" in pins("requirements-dev.txt")


# --- Rob's answers to Lead's #75 open questions (comment 7133727748): Q1 and Q2 --------------------------

IPAD = ALLOWLIST["exec_projection"].get("ipad", {})


def _ipad(frames: list[dict[str, Any]]) -> tuple[tuple[str, int] | None, str | None]:
    """Reference iPad (`exec_projection.ipad`) after `frames`: (block shown and its display_id, banner)."""
    answer: tuple[str, int] | None = None
    banner: str | None = None
    for frame in frames:
        data = frame["data"]
        if frame["type"] == IPAD["answer_from"]:
            answer = (data["block_id"], data["display_id"])
        elif frame["type"] == "session.state":
            display = data["display"]
            if (
                data["status"] in IPAD["clears_answer_on_session_status"]
                or display["status"] in IPAD["clears_answer_on_display_status"]
            ):
                answer = None
            else:
                assert display["status"] in IPAD["keeps_answer_on_display_status"], display
            banner = None
            if display["status"] == IPAD["banner_on_display_status"]:
                number = int(display["question_id"].removeprefix("Q-"))
                banner = IPAD["banner"].format(n=number, m=display["part"] + 1)
    return answer, banner


def _gate_traces() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    return _trace("ir-gate"), _trace("exec-gate")


def test_gate_exec_trace_is_the_projection_of_the_ir_gate_trace():
    """The gate=exec example is one session on both streams: gap-free seq per stream, and every Executive
    frame is the projection of one stored `ir` event."""
    ir, ex = _gate_traces()
    for events in ir, ex:
        seqs = [e["seq"] for e in events]
        assert all(b - a == 1 for a, b in zip(seqs, seqs[1:], strict=False)), seqs
        assert len({e["session_id"] for e in events} | {ir[0]["session_id"]}) == 1
    projected = [p for e in ir if (p := _project(e, {}))]
    assert projected == [{"type": e["type"], "data": e["data"]} for e in ex]
    for event in ex:
        _assert_exec_shape(event)


def test_q1_ipad_keeps_the_previous_block_under_a_small_banner_while_awaiting_confirm():
    """Rob Q1: while a new proposal awaits the Executive's tap, the iPad keeps the previous block and shows
    only "Question N · Part M · Podium proposal ready"; the proposed block arrives only after the tap."""
    assert IPAD["answer_from"] == "exec.display"
    assert "awaiting_confirm" in IPAD["keeps_answer_on_display_status"]
    assert "awaiting_confirm" not in IPAD["clears_answer_on_display_status"]
    assert IPAD["banner"] == "Question {n} · Part {m} · Podium proposal ready"
    assert IPAD["banner_fields"] == ["question_id", "part"]
    ir, ex = _gate_traces()
    waiting = next(
        k
        for k, e in enumerate(ex)
        if e["type"] == "session.state" and e["data"]["display"]["status"] == "awaiting_confirm"
    )
    question, part = ex[waiting]["data"]["display"]["question_id"], ex[waiting]["data"]["display"]["part"]
    proposal = next(
        e["data"]["result"]["match"]["block_id"]
        for e in ir
        if e["type"] == "candidates.updated"
        and (e["data"]["question_id"], e["data"]["part"]) == (question, part)
    )
    previous = _ipad(ex[:waiting])
    assert previous[0] is not None and previous[1] is None
    assert _ipad(ex[: waiting + 1]) == (previous[0], "Question 2 · Part 1 · Podium proposal ready")
    assert f'"{proposal}"' not in json.dumps(ex[: waiting + 1]), (
        "the proposal reaches the iPad only after the tap"
    )
    shown = next(k for k, e in enumerate(ex) if k > waiting and e["type"] == "exec.display")
    assert ex[shown]["data"]["block_id"] == proposal
    assert _ipad(ex[: shown + 2]) == ((proposal, previous[0][1] + 1), None)
    snapshot = _trace("exec-gate-snapshot")
    assert [e["type"] for e in snapshot] == ["session.state", "exec.display"]
    assert len({e["seq"] for e in snapshot}) == 1
    assert _ipad(snapshot) == _ipad(ex[: waiting + 1]), "a reload while awaiting redraws the kept block"
    text = _flat(LIVE_TEXT)
    assert "keeps the previous block" in text and "Rob, #75 Lead Q1" in text
    assert "small banner" in text


def _on_display(ir: list[dict[str, Any]]) -> tuple[str, int] | None:
    """(question_id, part) whose block is on the iPad after the `ir` events, from `session.state`."""
    part = None
    for event in ir:
        if event["type"] == "session.state":
            display = event["data"]["display"]
            if display["status"] == "showing":
                part = (display["question_id"], display["part"])
            elif display["status"] != "awaiting_confirm":
                part = None
    return part


def test_q2_clear_or_offline_changes_the_ipad_only_for_the_part_on_display():
    """Rob Q2: IR's clear or offline changes the iPad only when it targets the part on display; any other part
    only closes (tracker). A pending banner stays when the block under it is cleared."""
    assert IPAD["clear_offline_changes_answer"] == "only_part_on_display"
    ir, _ = _gate_traces()

    def view(upto: int) -> tuple[tuple[str, int] | None, str | None]:
        return _ipad([p for e in ir[:upto] if (p := _project(e, {}))])

    acts = [
        k
        for k, e in enumerate(ir)
        if e["type"] == "selection.made" and e["data"]["action"] in {"clear", "offline"}
    ]
    seen = set()
    for k in acts:
        target = (ir[k]["data"]["question_id"], ir[k]["data"]["part"])
        end = next((m for m in range(k + 1, len(ir)) if ir[m]["type"] == "selection.made"), len(ir))
        before, after = view(k), view(end)
        if target == _on_display(ir[:k]):
            assert after == (None, before[1]), (ir[k], before, after)
            seen.add("on_display")
        else:
            assert after == before, (ir[k], before, after)
            assert not [e for e in ir[k + 1 : end] if e["type"] == "session.state"]
            seen.add("other_part")
        assert before[1] is not None, "each drill runs while a proposal awaits the Executive"
    assert seen == {"on_display", "other_part"}
    text = _flat(LIVE_TEXT)
    assert "only when that part is the one on display" in text and "Rob, #75 Lead Q2" in text


# --- Rob's answers to Lead's #75 open questions (comment 7134594801): Q3 and Q4 --------------------------

CLOSE_CODES = load("ws_close_codes.json")["codes"]
CLOSE_ROWS = dict(re.findall(r"^\| (10\d\d) \| `[a-z_]+` \| (.*) \|$", LIVE_TEXT, flags=re.M))
PRODUCTION = _section("## 14. From demo to production", "Out of scope for the demo")


def test_q3_a_second_audio_socket_gets_1008_and_only_the_same_user_resumes_with_1013():
    """Rob Q3: one audio socket per session; any second one is refused 1008 (stop). The retryable 1013 of Q7
    is only for the same user (same guard key) reconnecting after a guard close."""
    audio = ALLOWLIST["connections"]["audio"]
    assert audio["second_socket_close"] == {"code": 1008, "reason": CLOSE_CODES["1008"]}
    assert audio["same_user_resume_close"] == {
        "code": 1013,
        "reason": CLOSE_CODES["1013"],
        "only_for": "same_user_after_guard_close",
    }
    text = _flat(LIVE_TEXT)
    assert "or 1013 if the first was closed by the guard" not in text
    assert text.count("(Rob, #75 Lead Q3)") >= 2, "§3.7 microphone mode and §7 socket caps"
    mic = _flat(BOOTSTRAP[BOOTSTRAP.index("- **Microphone mode (Rob, S4):**") :].split("\n- **", 1)[0])
    assert "one audio socket" in mic and "1008" in mic
    route = next(
        line for line in LIVE_TEXT.splitlines() if line.startswith("| WS | `/ws/live/{session_id}/audio`")
    )
    assert "1008" in route and "Q3" in route
    assert "a second audio socket for the session" in CLOSE_ROWS["1008"]
    assert "same user" in CLOSE_ROWS["1013"]
    assert "audio socket" in _flat(PRODUCTION)


def test_s4_1_audio_frames_are_binary_pcm16le_mono_24_khz():
    """Rob S4-1 (2026-11-24): the audio socket's frame format is frozen in §7 and the allow-list."""
    AUDIO_ROUTE = "| WS | `/ws/live/{session_id}/audio`"  # noqa: N806
    frame = ALLOWLIST["connections"]["audio"]["frame"]
    assert {k: frame[k] for k in ("type", "format", "rate", "channels", "recommended_bytes")} == {
        "type": "binary",
        "format": "pcm16le",
        "rate": 24000,
        "channels": 1,
        "recommended_bytes": 4800,
    }
    assert frame["invalid_close"] == {"code": 1008, "reason": CLOSE_CODES["1008"]}
    assert frame["too_big_close"] == {"code": 1009, "reason": CLOSE_CODES["1009"]}
    assert int(_settings_rows()[frame["max_bytes"]]) == 65536
    route = _flat(next(line for line in LIVE_TEXT.splitlines() if line.startswith(AUDIO_ROUTE)))
    phrases = ("binary frames only", "PCM16 little endian", "mono", "24 kHz", "even length", "4,800 bytes")
    for phrase in phrases:
        assert phrase in route, phrase
    assert "1008" in route and "1009" in route and f"`{frame['max_bytes']}`" in route


def test_q4_viewer_cap_refusals_rely_on_client_backoff_and_the_1_s_hold_off():
    """Rob Q4: a cap refusal (1013) is retried only with the client backoff, and RECONNECT_MIN_S also holds
    off the same key after a cap refusal (implementation tracked in #60)."""
    caps = ALLOWLIST["connections"]
    assert caps["cap_refusal_retry"] == "client_backoff"
    assert caps["reconnect_hold_off"] == {
        "constant": "RECONNECT_MIN_S",
        "seconds": 1,
        "after": ["guard_close", "cap_refusal"],
        "key": ["endpoint", "session_id", "user_oid"],
    }
    text = _flat(LIVE_TEXT)
    assert "(Rob, #75 Lead Q4" in text and "#60" in text
    assert re.search(r"less than 1 s after a guard close or a cap refusal[^.]*refused with 1013", text)
    assert "after a guard close or a cap refusal" in CLOSE_ROWS["1013"]
    rows = [line for line in PRODUCTION.splitlines() if line.startswith("| Live socket limits |")]
    assert len(rows) == 1 and "backoff" in rows[0]
