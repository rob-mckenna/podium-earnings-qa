"""M6 latency option D: a speculative part-0 answer while the model splitter runs (live mode only).

The guess runs in parallel with the split; its answer is used only when the split's part 0 has the same words;
otherwise part 0 reruns on the real text and the guess's answer is never published and writes no match_log
row. Abstain, the IR rules and the live call budget (#106) still apply.
"""

from __future__ import annotations

import copy
import threading
import time

import pytest

from app.adapters.mock_llm import MockPicker
from app.models import PickResult, SubQuestion
from app.resilience import LIVE_BUDGET, current_budget
from app.retrieval import core as core_module
from app.retrieval.core import RetrievalCore, deferred_match_log
from app.retrieval.normalize import normalise
from app.retrieval.schemas import PICK_CALL_FAILED
from app.retrieval.speculate import canonical, part0_guesses, same_part
from tests.conftest import make_settings
from tests.live_fakes import Speaker, new_session
from tests.live_fakes import ingested as live_ingested

S11 = (
    "Hi, good morning. Two on medical cost. First, the 88.9 MBR in the quarter - is that the same "
    "outpatient and behavioral pressure you flagged in Q3? And second, how much of the excess trend was "
    "outpatient versus behavioral?"
)
S11_P0 = "the 88.9 MBR in the quarter - is that the same outpatient and behavioral pressure you flagged in Q3"
S11_P1 = "how much of the excess trend was outpatient versus behavioral"
SO_FAR = "So far this year, how has utilization trended, and is acuity stabilizing?"
S16 = (
    "Great, thanks. Two quick ones. Priya, how did the selling season shake out on retention and net new "
    "lives, and separately, how do the manufacturer restrictions on 340B contract pharmacy affect you?"
)


class Splitter:
    """Returns the given fragments as spans of the text. With `wait`, the split blocks until the event is set
    (or 5 s pass) and records whether it was: proof that work ran while the split was in flight."""

    def __init__(self, *fragments: str, wait: threading.Event | None = None, sleep_s: float = 0.0) -> None:
        self.fragments, self.wait, self.sleep_s = fragments, wait, sleep_s
        self.overlapped: bool | None = None
        self.budgets: list[object] = []

    def split(self, text: str) -> list[SubQuestion]:
        self.budgets.append(current_budget())
        if self.wait is not None:
            self.overlapped = self.wait.wait(5)
        time.sleep(self.sleep_s)
        return [SubQuestion(f, text.index(f), text.index(f) + len(f)) for f in self.fragments]


class Picker:
    """The mock picker, recording each question and the call budget it ran under. `override` maps a question
    to a fixed pick; `fail` lists questions whose pick raises; `sleep_s` delays every pick."""

    def __init__(self, sleep_s: float = 0.0) -> None:
        self.questions: list[str] = []
        self.budgets: list[object] = []
        self.started = threading.Event()
        self.override: dict[str, PickResult] = {}
        self.fail: set[str] = set()
        self.confident: set[str] = set()
        self.sleep_s = sleep_s
        self._lock = threading.Lock()

    def pick(self, question, candidates, *, context=None):
        with self._lock:
            self.questions.append(question)
            self.budgets.append(current_budget())
        self.started.set()
        time.sleep(self.sleep_s)
        if question in self.fail:
            raise RuntimeError("pick failed")
        if question in self.override:
            return self.override[question]
        if question in self.confident and candidates:
            return PickResult(candidates[0].block_id, 0.95, "confident")
        return MockPicker().pick(question, candidates, context=context)


@pytest.fixture
def adapters(ingested):
    base, _ = ingested
    a = copy.copy(base)
    a.retrievers = dict(base.retrievers)
    a.picker = Picker()
    return a


def live(adapters, question, *, settings=None, session_id="spec-test", **kwargs):
    core = RetrievalCore(adapters, settings or make_settings(live_speculative_part0=True))
    published: list[tuple[int, str, dict | None, bool]] = []

    def on_part(i, part):
        published.append((i, part.text, part.match, part.abstained))

    result = core.ask(
        question, mode=kwargs.pop("mode", "live"), session_id=session_id, on_part=on_part, **kwargs
    )
    return result, published


def rows(adapters, session_id):
    return [r for r in adapters.store.match_log if r["session_id"] == session_id]


def guess(question: str) -> list[str]:
    return [g.text for g in part0_guesses(normalise(question))]


# --- the guesses and the match rule ------------------------------------------------------------------------


def test_guesses_leave_out_pleasantries_preambles_and_leading_ordinals():
    assert guess(S11) == [
        f"{S11_P0}?",
        f"{S11_P0}? And second, {S11_P1}?",
    ]
    assert guess(S16)[0] == "Priya, how did the selling season shake out on retention and net new lives"
    assert guess(
        "Thanks, and congratulations on the year. Where did you land on stars, and how much is in the guide?"
    ) == [
        "Where did you land on stars",
        "Where did you land on stars, and how much is in the guide?",
    ]
    assert guess("Talk about the dividend raise") == ["Talk about the dividend raise"]
    assert guess(SO_FAR)[0].startswith("So far this year, how has utilization trended")


@pytest.mark.parametrize(
    "guessed, part, same",
    [
        (f"{S11_P0}?", S11_P0, True),  # the model drops the "?"
        (f"{S11_P0}?", f"First, {S11_P0}", True),  # a leading ordinal
        ("how are GLP-1s affecting trend", "and, how are GLP-1s affecting trend", True),
        (f"{S11_P0}?", f"Two on medical cost. First, {S11_P0}", False),  # lead-in words
        ("Priya, how did the selling season go", "how did the selling season go", False),  # a dropped name
        ("Where did you land on stars", "Where did you land on stars, and how much is in the guide", False),
        ("First quarter MBR, how did it trend?", "quarter MBR, how did it trend", False),  # no comma: content
        (
            "So far this year, how has utilization trended?",
            "far this year, how has utilization trended",
            False,
        ),
        ("So, how has utilization trended?", "how has utilization trended", True),
        ("?", "", False),
    ],
)
def test_a_guess_matches_only_the_same_words(guessed, part, same):
    assert same_part(guessed, part) is same


def test_canonical_keeps_every_content_word():
    assert canonical("And so, First, the 88.9 MBR?") == "the889mbr"
    assert canonical("Firstly the MBR") == "firstlythembr"


# --- the core ----------------------------------------------------------------------------------------------


def test_the_part0_guess_runs_in_parallel_with_the_model_split(adapters):
    adapters.splitter = Splitter(S11_P0, S11_P1, wait=adapters.picker.started)
    result, _ = live(adapters, S11)
    assert adapters.splitter.overlapped is True  # a pick started while the split was still in flight
    assert [p.text for p in result.parts] == [S11_P0, S11_P1]


def test_part0_ready_time_is_the_longer_of_split_and_guess_not_their_sum(adapters):
    adapters.splitter = Splitter(S11_P0, S11_P1, sleep_s=0.5)
    adapters.picker.sleep_s = 0.5
    result, _ = live(adapters, S11)
    timings = result.parts[0].timings
    assert timings["split_ms"] >= 500
    assert timings["total_ms"] < 900  # sequential: split 500 + pick 500


def test_a_matching_guess_is_used_and_part0_is_not_rerun(adapters):
    adapters.splitter = Splitter(S11_P0, S11_P1)
    result, published = live(adapters, S11)
    questions = adapters.picker.questions
    assert S11_P0 not in questions  # part 0 was answered once, on the guess
    assert f"{S11_P0}?" in questions and questions.count(S11_P1) == 1
    assert published[0][:2] == (0, S11_P0)  # published as the split's text
    adapters.picker = Picker()
    sequential, _ = live(
        adapters, S11, settings=make_settings(live_speculative_part0=False), session_id="seq"
    )
    assert [(p.text, p.match, p.abstained) for p in result.parts] == [
        (p.text, p.match, p.abstained) for p in sequential.parts
    ]


@pytest.mark.parametrize(
    "question, real_part0",
    [
        (S11, f"Two on medical cost. First, {S11_P0}"),  # the model kept the lead-in
        (S16, "how did the selling season shake out on retention and net new lives"),  # dropped the name
        (S11, "the 88.9 MBR in the quarter"),  # a shorter part
    ],
)
def test_a_mismatch_reruns_part0_and_never_publishes_the_guess(adapters, question, real_part0):
    text = normalise(question)
    rest = text[text.index(real_part0) + len(real_part0) :]
    adapters.splitter = Splitter(
        real_part0, rest.strip(" ,?.").split(", ")[-1] if rest.strip(" ,?.") else real_part0
    )
    # The real part abstains; every guess answers confidently. Only the rerun may be published.
    adapters.picker.confident = set(guess(question))
    adapters.picker.override[real_part0] = PickResult(None, 0.0, "decline")
    result, published = live(adapters, question, session_id=f"mismatch-{real_part0[:10]}")
    assert real_part0 in adapters.picker.questions
    assert published[0] == (0, real_part0, None, True)
    assert result.parts[0].abstained and result.parts[0].text == real_part0
    (row0,) = [r for r in rows(adapters, f"mismatch-{real_part0[:10]}") if r["sub_index"] == 0]
    assert row0["abstained"] is True and row0["result_block_id"] is None


@pytest.mark.parametrize("matched", [True, False])
def test_match_log_rows_are_the_published_decisions_only(adapters, matched):
    session_id = f"log-{matched}"
    part0 = S11_P0 if matched else f"Two on medical cost. First, {S11_P0}"
    adapters.splitter = Splitter(part0, S11_P1)
    adapters.picker.confident = set(guess(S11))  # a discarded guess would have been a confident answer
    adapters.picker.override[f"Two on medical cost. First, {S11_P0}"] = PickResult(None, 0.0, "decline")
    _, published = live(adapters, S11, session_id=session_id)
    assert (published[0][2] is not None) is matched
    logged = rows(adapters, session_id)
    assert sorted(r["sub_index"] for r in logged) == [0, 1]  # no row for a discarded guess
    by_index = {r["sub_index"]: r for r in logged}
    for i, _text, match, abstained in published:
        assert by_index[i]["result_block_id"] == (match["block_id"] if match else None)
        assert by_index[i]["abstained"] is abstained
    assert {r["question"] for r in logged} == {S11}


def test_a_used_guess_row_goes_to_the_early_start_sink_and_carries_the_live_timings(adapters):
    adapters.splitter = Splitter(S11_P0, S11_P1)
    held: list[dict] = []
    with deferred_match_log(held):
        result, _ = live(adapters, S11, session_id="sink")
    assert rows(adapters, "sink") == []
    assert S11_P0 not in adapters.picker.questions  # the guess was used
    assert [r["sub_index"] for r in held] == [0, 1]
    assert held[0]["timings"] == result.parts[0].timings
    assert held[0]["timings"]["total_ms"] >= held[0]["timings"]["split_ms"]


def test_a_used_guess_that_abstains_is_published_as_an_abstain(adapters):
    adapters.splitter = Splitter(S11_P0, S11_P1)
    for g in guess(S11):
        adapters.picker.override[g] = PickResult(None, 0.0, "decline")
    result, published = live(adapters, S11, session_id="abstain")
    assert published[0] == (0, S11_P0, None, True)
    assert S11_P0 not in adapters.picker.questions
    assert rows(adapters, "abstain")[0]["abstained"] is True
    assert result.parts[0].match is None


def test_a_failed_guess_falls_back_to_part0_on_the_real_text(adapters):
    adapters.splitter = Splitter(S11_P0, S11_P1)
    adapters.picker.fail = set(guess(S11))
    result, published = live(adapters, S11, session_id="failed")
    assert S11_P0 in adapters.picker.questions
    assert published[0][1] == S11_P0
    assert sorted(r["sub_index"] for r in rows(adapters, "failed")) == [0, 1]
    assert result.parts[0].text == S11_P0


def test_a_guess_whose_picker_call_failed_reruns_part0_on_the_real_text(adapters):
    # AzurePicker turns a 429, timeout or error into abstain(PICK_CALL_FAILED); that is no answer for a guess.
    adapters.splitter = Splitter(S11_P0, S11_P1)
    for g in guess(S11):
        adapters.picker.override[g] = PickResult(None, 0.0, PICK_CALL_FAILED)
    adapters.picker.confident = {S11_P0}
    result, published = live(adapters, S11, session_id="throttled")
    assert S11_P0 in adapters.picker.questions
    assert published[0][:2] == (0, S11_P0) and published[0][2] is not None and not published[0][3]
    logged = rows(adapters, "throttled")
    assert sorted(r["sub_index"] for r in logged) == [0, 1]
    assert logged[0]["result_block_id"] == result.parts[0].match["block_id"]


def test_a_guess_that_cannot_start_is_skipped_and_the_question_is_answered(adapters, monkeypatch):
    def no_thread(self, answer, kind):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(core_module._SpeculativePart0, "start", no_thread)
    adapters.splitter = Splitter(S11_P0, S11_P1)
    result, published = live(adapters, S11, session_id="no-thread")
    assert adapters.picker.questions == [S11_P0, S11_P1]
    assert [p[1] for p in published] == [S11_P0, S11_P1]
    assert sorted(r["sub_index"] for r in rows(adapters, "no-thread")) == [0, 1]


def test_every_guess_call_runs_under_the_live_call_budget(adapters, monkeypatch):
    # The unused guess (body) is never waited for by the core, so join every guess thread before asserting.
    runs: list[core_module._SpeculativePart0] = []
    start = core_module._SpeculativePart0.start

    def tracked_start(self, answer, kind):
        start(self, answer, kind)
        runs.append(self)

    monkeypatch.setattr(core_module._SpeculativePart0, "start", tracked_start)
    adapters.splitter = Splitter(S11_P0, S11_P1)
    live(adapters, S11)
    assert len(runs) == 2 and all(r.done.wait(5) for r in runs)
    assert len(adapters.picker.questions) == 3  # two guesses (clause, body) + part 1
    assert set(adapters.picker.budgets) == {LIVE_BUDGET}
    assert adapters.splitter.budgets == [LIVE_BUDGET]


@pytest.mark.parametrize("mode, on", [("ask", True), ("live", False)])
def test_no_guess_outside_live_mode_or_with_the_switch_off(adapters, mode, on):
    adapters.splitter = Splitter(S11_P0, S11_P1)
    settings = make_settings(live_speculative_part0=on)
    live(adapters, S11, settings=settings, mode=mode)
    assert adapters.picker.questions == [S11_P0, S11_P1]


def test_no_guess_in_live_mode_with_the_default_settings(adapters):
    adapters.splitter = Splitter(S11_P0, S11_P1)
    live(adapters, S11, settings=make_settings())
    assert adapters.picker.questions == [S11_P0, S11_P1]


def test_no_guess_when_the_heuristic_splits_without_the_model(adapters):
    adapters.splitter = None  # the model splitter must not be called
    live(adapters, "Thanks. What is the EPS range for fiscal 2027?")
    assert adapters.picker.questions == ["What is the EPS range for fiscal 2027?"]


def test_an_ir_rule_part0_is_never_guessed_and_stays_deterministic(adapters):
    question = "Any comment on the merger rumors, and what is the EPS range for fiscal 2027?"
    adapters.splitter = Splitter("Any comment on the merger rumors", "what is the EPS range for fiscal 2027")
    result, _ = live(adapters, question)
    assert result.parts[0].deterministic and result.parts[0].rule_id
    assert "Any comment on the merger rumors" not in adapters.picker.questions


def test_live_session_with_early_start_and_speculative_part0_logs_only_published_parts():
    """J + D together: nothing before the close, then one row per published part."""
    adapters, _ = live_ingested()
    settings = make_settings(live_speculative_part0=True)
    session, collector, clock, store = new_session(
        retrieve=RetrievalCore(adapters, settings).ask,
        store=adapters.store,
        settings=settings,
        speculate=lambda job: job(),
    )
    session.start()
    speaker = Speaker(session, clock)
    speaker.say(S11)
    assert [f for f in collector.stream("ir") if f["type"] == "candidates.updated"] == []
    assert speaker.pause() == ["Q-1"]
    parts = session.question("Q-1")["parts"]
    updates = [f["data"] for f in collector.stream("ir") if f["type"] == "candidates.updated"]
    assert [u["result"]["text"] for u in updates] == [p["text"] for p in parts]
    logged = [r for r in store.match_log if r["session_id"] == session.id]
    assert sorted(r["sub_index"] for r in logged) == list(range(len(parts)))
    for u in updates:
        (row,) = [r for r in logged if r["sub_index"] == u["part"]]
        assert row["result_block_id"] == ((u["result"]["match"] or {}).get("block_id"))
