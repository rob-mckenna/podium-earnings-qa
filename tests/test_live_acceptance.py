"""M6 S6 (#62): the data/README.md "Live" behaviours, end to end through the S3 REST routes and sockets.

Each scripted session (SIM-A, SIM-B) replays on a virtual clock in mock mode, on each retriever, with an IR
socket and an Executive socket open. IR then taps "Show to executive" for the 340B, Medicaid and GLP-1 cards
and "Take offline" for the Europe question over REST, as the IR console does. One test per README row.

Already covered and not repeated here:
* S2 `tests/test_live_pipeline.py`: detection on the session
  (`test_sim_a_detects_exactly_the_analyst_questions`, the S-13 crosstalk included), the follow-up chain
  (`test_follow_ups_and_nested_follow_ups_...`, `test_nested_follow_up_uses_the_parent_...`), the SIM-B
  redirects and abstain on `search` (`test_sim_b_deterministic_redirects_and_the_abstain`), reminder triggers
  and cooldown, and that operator and executive speech is never matched (session level).
* S3 `tests/test_live_api.py`: the Executive allow-list and projection, confirm/override/offline audit rows.

What this adds: the README's expected block IDs per row, both retrievers through the routes, a reminder card
reaching the Executive socket only after "Show to executive" (verbatim approved text), and the Europe
abstain -> "Take offline" flow end to end. Rows the mock retriever cannot meet are strict xfails: the mock is
lexical (BM25 over the approved text) and scores some paraphrases below MATCH_CONFIDENCE_THRESHOLD, so they
abstain; the Azure replay (`python -m app.eval --suite live`) is the authority for those.
"""

from __future__ import annotations

import functools
import json
from typing import Any

import pytest

from tests.conftest import DATA_DIR
from tests.test_live_api import as_role, create, drain_to_close, live_app, recv_until, status_is

SCRIPTS = {
    s["id"]: s for s in json.loads((DATA_DIR / "live_simulation_script.json").read_text("utf-8"))["sessions"]
}
REMINDERS = {r["id"]: r for r in json.loads((DATA_DIR / "reminders.json").read_text("utf-8"))}
RETRIEVERS = ["search", "pgvector"]
# README "Reminder cards" row: the segment whose analyst final triggers each card.
CARDS = {"SIM-A": {"S-16": "REM-02", "S-19": "REM-01"}, "SIM-B": {"S-10": "REM-03"}}
EUROPE = "S-18"
MOCK_MISS = "mock lexical retrieval scores this paraphrase below 0.70 and abstains; the Azure replay decides"


@functools.cache
def _replay(script_id: str, retriever: str) -> dict[str, Any]:
    """One session through the routes. Cached: every test reads the same frames and responses."""
    out: dict[str, Any] = {"show": {}, "offline": None}
    with live_app(retriever=retriever) as client:
        sid = create(client, script_id=script_id)["session_id"]
        api = f"/api/live/sessions/{sid}"
        with (
            client.websocket_connect(f"/ws/live/{sid}?role=ir") as ir,
            client.websocket_connect(f"/ws/live/{sid}?role=exec", headers=as_role("Executive")) as ex,
        ):
            assert client.post(f"{api}/start").json() == {}
            ir_frames = recv_until(ir, status_is("stopped"))
            questions = _questions(ir_frames)
            triggered = _triggered(ir_frames)
            # The Executive's `stopped` state went out with IR's, so this is all it was sent before any show.
            exec_frames = recv_until(ex, status_is("stopped"))
            out["exec_before_show"] = [f for f in exec_frames if f["type"] == "reminder.triggered"]
            for seg, rem in CARDS[script_id].items():
                event = next((e for s, e in triggered if s == seg and e["reminder_id"] == rem), None)
                if event is not None:
                    r = client.post(f"{api}/reminders/{event['reminder_event_id']}/show")
                    out["show"][rem] = r.status_code
            if script_id == "SIM-B" and EUROPE in questions:
                r = client.post(
                    f"{api}/select",
                    json={
                        "question_id": questions[EUROPE]["question_id"],
                        "part": 0,
                        "block_id": None,
                        "action": "offline",
                    },
                )
                out["offline"] = (r.status_code, r.json())
            out["tracker"] = client.get(f"{api}/tracker").json()
            out["audit"] = client.get(f"{api}/audit").json()
            assert client.post(f"{api}/stop").json() == {}
            rest, _, _ = drain_to_close(ir)
            out["ir"] = ir_frames + rest
            rest, _, _ = drain_to_close(ex)
            out["exec"] = exec_frames + rest
    return out


def _exec_reminders_so_far(ex: Any, ir: Any, client: Any, api: str) -> list[dict[str, Any]]:
    """Exec frames delivered before any "Show to executive": a `turn` round trip on the IR stream fences the
    broadcast, so everything the Executive was sent until now is already queued on its socket."""
    client.post(f"{api}/turn", json={"speaker_role": "operator"})
    recv_until(ir, lambda f: f["type"] == "turn.updated")
    seen = recv_until(ex, lambda f: f["type"] == "session.state" and f["data"]["status"] == "stopped")
    return [f for f in seen if f["type"] == "reminder.triggered"]


def _questions(ir: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """question.detected data by the script segment that closed the question."""
    return {f["data"]["segment_ids"][-1]: f["data"] for f in ir if f["type"] == "question.detected"}


def _triggered(ir: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    out, last = [], None
    for f in ir:
        if f["type"] == "transcript.final":
            last = f["data"]["segment_id"]
        elif f["type"] == "reminder.triggered":
            out.append((last, f["data"]))
    return out


def _results(ir: list[dict[str, Any]], question: dict[str, Any]) -> list[dict[str, Any]]:
    by_part = {
        f["data"]["part"]: f["data"]["result"]
        for f in ir
        if f["type"] == "candidates.updated" and f["data"]["question_id"] == question["question_id"]
    }
    return [by_part[p["part"]] for p in question["parts"]]


def _block(result: dict[str, Any]) -> str | None:
    return None if result["abstained"] else result["match"]["block_id"]


def _labelled(script_id: str, seg: str) -> list[str]:
    seq = int(seg.split("-")[1])
    segment = next(g for g in SCRIPTS[script_id]["segments"] if g["seq"] == seq)
    return [p["expected_id"] for p in segment["expected"]["parts"]]


def _strict_xfail(condition: bool, reason: str) -> None:
    """A known mock miss: xfail while it holds; when it stops holding the test runs and must pass."""
    if condition:
        pytest.xfail(reason)


# --------------------------------------------------------------------------- README "Live" rows


@pytest.mark.parametrize("retriever", RETRIEVERS)
def test_multi_part_taylor_brooks_splits_into_fq_003_and_fq_003_p1(retriever):
    ir = _replay("SIM-A", retriever)["ir"]
    question = _questions(ir)["S-11"]
    assert _labelled("SIM-A", "S-11") == ["FQ-003", "FQ-003-P1"]
    results = _results(ir, question)
    assert len(question["parts"]) == len(results) == 2
    assert _block(results[1]) == "FQ-003-P1"


@pytest.mark.xfail(strict=True, reason=f"Taylor Brooks part 1 -> FQ-003: {MOCK_MISS}")
@pytest.mark.parametrize("retriever", RETRIEVERS)
def test_multi_part_taylor_brooks_first_part_matches_fq_003(retriever):
    ir = _replay("SIM-A", retriever)["ir"]
    assert _block(_results(ir, _questions(ir)["S-11"])[0]) == "FQ-003"


@pytest.mark.parametrize("retriever", RETRIEVERS)
def test_follow_up_avery_chen_if_pressed_then_nested_keeps_the_fq_001_family(retriever):
    ir = _replay("SIM-A", retriever)["ir"]
    questions = _questions(ir)
    first, follow, nested = questions["S-4"], questions["S-6"], questions["S-8"]
    assert (_labelled("SIM-A", "S-6"), _labelled("SIM-A", "S-8")) == (["FQ-001-P1"], ["FQ-001-P2"])
    assert follow["follow_up_of"] == first["question_id"]
    assert [_block(r) for r in _results(ir, follow)] == ["FQ-001-P1"]
    assert nested["follow_up_of"] == follow["question_id"]
    assert nested["context_block_id"] == "FQ-001", "the nested follow-up carries the parent of FQ-001-P1"


@pytest.mark.xfail(strict=True, reason=f"Avery Chen nested follow-up -> FQ-001-P2: {MOCK_MISS}")
@pytest.mark.parametrize("retriever", RETRIEVERS)
def test_follow_up_avery_chen_nested_matches_fq_001_p2(retriever):
    ir = _replay("SIM-A", retriever)["ir"]
    assert [_block(r) for r in _results(ir, _questions(ir)["S-8"])] == ["FQ-001-P2"]


@pytest.mark.parametrize("retriever", RETRIEVERS)
def test_crosstalk_sorry_go_ahead_is_not_a_question(retriever):
    ir = _replay("SIM-A", retriever)["ir"]
    assert any(f["type"] == "transcript.final" and f["data"]["segment_id"] == "S-13" for f in ir)
    assert all("S-13" not in q["segment_ids"] for q in _questions(ir).values())


@pytest.mark.parametrize("retriever", RETRIEVERS)
def test_noise_jamie_rivera_line_noise_is_still_matched(retriever):
    ir = _replay("SIM-A", retriever)["ir"]
    final = next(
        f["data"] for f in ir if f["type"] == "transcript.final" and f["data"]["segment_id"] == "S-19"
    )
    assert "noise" in final["markers"] and "[line noise]" in final["text"]
    question = _questions(ir)["S-19"]
    assert _labelled("SIM-A", "S-19") == ["FQ-019-P1", "FQ-019"]
    results = _results(ir, question)
    assert len(results) == 2 and _block(results[0]) == "FQ-019-P1"


@pytest.mark.xfail(
    strict=True, reason=f"Jamie Rivera part 2 'is acuity stabilizing?' -> FQ-019 (#66): {MOCK_MISS}"
)
@pytest.mark.parametrize("retriever", RETRIEVERS)
def test_noise_jamie_rivera_second_part_matches_fq_019(retriever):
    ir = _replay("SIM-A", retriever)["ir"]
    assert _block(_results(ir, _questions(ir)["S-19"])[1]) == "FQ-019"


@pytest.mark.parametrize("retriever", RETRIEVERS)
@pytest.mark.parametrize("script_id", ["SIM-A", "SIM-B"])
def test_reminder_cards_reach_ir_on_trigger_and_the_executive_only_after_show(script_id, retriever):
    run = _replay(script_id, retriever)
    triggered = {(seg, e["reminder_id"]) for seg, e in _triggered(run["ir"])}
    assert set(CARDS[script_id].items()) <= triggered
    assert run["exec_before_show"] == [], "no card reaches the iPad before IR taps Show to executive"
    assert run["show"] == {rem: 200 for rem in CARDS[script_id].values()}
    cards = [f["data"] for f in run["exec"] if f["type"] == "reminder.triggered"]
    assert sorted(c["reminder_id"] for c in cards) == sorted(CARDS[script_id].values())
    for card in cards:
        source = REMINDERS[card["reminder_id"]]
        assert set(card) == {"reminder_event_id", "reminder_id", "title", "severity", "approved_text"}
        assert (card["title"], card["severity"], card["approved_text"]) == (
            source["title"],
            source["severity"],
            source["approved_text"],
        )


@pytest.mark.parametrize("retriever", RETRIEVERS)
def test_redirects_sim_b_are_deterministic_on_both_retrievers(retriever):
    ir = _replay("SIM-B", retriever)["ir"]
    questions = _questions(ir)
    want = {"S-3": "FQ-R01", "S-13": "FQ-R05", "S-15": "FQ-R02", "S-23": "FQ-R04"}
    assert {seg: _labelled("SIM-B", seg) for seg in want} == {seg: [b] for seg, b in want.items()}
    for seg, block in want.items():
        (result,) = _results(ir, questions[seg])
        assert (_block(result), result["deterministic"]) == (block, True), seg


@pytest.mark.parametrize("retriever", RETRIEVERS)
def test_abstain_europe_then_take_offline_never_reaches_the_executive(retriever):
    run = _replay("SIM-B", retriever)
    question = _questions(run["ir"])[EUROPE]
    assert _labelled("SIM-B", EUROPE) == ["ABSTAIN"]
    (result,) = _results(run["ir"], question)
    assert result["abstained"] is True and result["match"] is None
    assert run["offline"] == (200, {"display_id": None})
    made = [
        f["data"]
        for f in run["ir"]
        if f["type"] == "selection.made" and f["data"]["question_id"] == question["question_id"]
    ]
    assert [(m["action"], m["display_id"]) for m in made] == [("offline", None)]
    row = next(q for q in run["tracker"]["questions"] if q["question_id"] == question["question_id"])
    assert row["status"] == "offline" and [p["status"] for p in row["parts"]] == ["offline"]
    assert [(r["question_id"], r["action"]) for r in run["audit"]["rows"]] == [
        (question["question_id"], "offline")
    ]
    assert not any(f["type"] == "exec.display" for f in run["exec"])
    assert "offline" not in json.dumps(run["exec"])


@pytest.mark.parametrize("retriever", RETRIEVERS)
@pytest.mark.parametrize("script_id", ["SIM-A", "SIM-B"])
def test_operator_and_executive_lines_produce_zero_candidates(script_id, retriever):
    ir = _replay(script_id, retriever)["ir"]
    segments = SCRIPTS[script_id]["segments"]
    roles = {f"S-{g['seq']}": g["speaker_role"] for g in segments}
    labelled = {f"S-{g['seq']}" for g in segments if (g.get("expected") or {}).get("is_question")}
    questions = _questions(ir)
    assert set(questions) == labelled
    for question in questions.values():
        assert {roles[s] for s in question["segment_ids"]} == {"analyst"}
    candidates = [f["data"] for f in ir if f["type"] == "candidates.updated"]
    assert {c["question_id"] for c in candidates} == {q["question_id"] for q in questions.values()}
    assert len(candidates) == sum(len(q["parts"]) for q in questions.values())
