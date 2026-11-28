"""Retrieval core in mock mode: IR rules, split, aggregation, threshold/abstain, schema checks, no leaks."""

import copy
import json
import logging
import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.models import Candidate, PickResult, SearchContext, SubQuestion
from app.retrieval.core import RetrievalCore, UnknownRetrieverError
from app.retrieval.rules import match_rule, parse_rules
from app.retrieval.schemas import parse_pick, parse_split, valid_spans
from app.retrieval.topic import load_synonym_terms
from tests.conftest import DATA_DIR, make_settings

EPS_Q = "What is your adjusted EPS guidance for fiscal 2027 and what are the key assumptions?"


class Boom:
    def pick(self, *_a, **_k):
        raise AssertionError("model must not be called")

    split = pick
    embed = pick


class FixedPicker:
    def __init__(self, block_id, confidence):
        self.result = PickResult(block_id, confidence, "fixed")
        self.seen: list[list[Candidate]] = []

    def pick(self, question, candidates, *, context=None):
        self.seen.append(list(candidates))
        return self.result


class FixedRetriever:
    name = "search"

    def __init__(self, hits):
        self.hits = hits

    def search(self, query, k, context=None, query_vector=None):
        return list(self.hits)


@pytest.fixture
def adapters(ingested):
    base, _ = ingested
    a = copy.copy(base)
    a.retrievers = dict(base.retrievers)
    return a


@pytest.fixture
def settings():
    return make_settings()


def ids(result):
    return [p.match["block_id"] if p.match else None for p in result.parts]


# --- IR rules -------------------------------------------------------------------------------------------


def test_rule_priority_lowest_wins_and_ties_by_id():
    rows = [
        {
            "id": "R-B",
            "name": "b",
            "action": "redirect",
            "redirect_to": "X-2",
            "priority": 10,
            "keywords": ["sell"],
        },
        {
            "id": "R-A",
            "name": "a",
            "action": "redirect",
            "redirect_to": "X-1",
            "priority": 10,
            "keywords": ["sell"],
        },
        {
            "id": "R-C",
            "name": "c",
            "action": "redirect",
            "redirect_to": "X-3",
            "priority": 5,
            "keywords": ["retail"],
        },
    ]
    rules = parse_rules(rows)
    assert match_rule("sell the retail unit", rules).id == "R-C"
    assert match_rule("sell the unit", rules).id == "R-A"
    assert match_rule("nothing relevant", rules) is None
    assert match_rule("resell it", parse_rules(rows[:1])) is None  # whole-word match only


def test_rule_hit_is_deterministic_and_never_calls_a_model(adapters, settings):
    adapters.picker = adapters.embedder = adapters.splitter = Boom()
    adapters.retrievers = {"search": Boom()}
    adapters.splitter = type("S", (), {"split": lambda self, t: [SubQuestion(t, 0, len(t))]})()
    res = RetrievalCore(adapters, settings).ask(
        "Can you comment on the press report about a sale of the clinics?"
    )
    part = res.parts[0]
    assert part.deterministic and part.rule_id and not part.abstained
    assert part.match["block_id"] == "FQ-R01" and part.match["kind"] == "redirect"
    assert part.match["confidence"] == 1.0


def test_rule_with_missing_redirect_block_abstains_deterministically(adapters, settings):
    rules = parse_rules(
        [
            {
                "id": "R",
                "name": "r",
                "action": "redirect",
                "redirect_to": "NOPE",
                "priority": 1,
                "keywords": ["zzz"],
            }
        ]
    )
    res = RetrievalCore(adapters, settings, rules=rules).ask("tell me zzz")
    assert res.parts[0].deterministic and res.parts[0].abstained and res.parts[0].match is None


# --- #30 N2: IR rules also run on the full question, not only on the splitter's parts -----------------------


def keep_only(*fragments):
    """A splitter that returns only the given fragments (valid spans), dropping the rest of the question."""

    class Splitter:
        def split(self, text):
            out = []
            for f in fragments:
                start = text.index(f)
                out.append(SubQuestion(f, start, start + len(f)))
            return out

    return Splitter()


EPS_PART = "what is your adjusted EPS guidance for fiscal 2027?"


@pytest.mark.parametrize(
    ("question", "kept", "rule_id", "redirect"),
    [
        (f"Setting aside the merger rumors, {EPS_PART}", (EPS_PART,), "RULE-01", "FQ-R01"),
        (
            "Any spin-off plans for the clinics?",
            ("Any spin", "-off plans for the clinics?"),
            "RULE-01",
            "FQ-R01",
        ),
        (  # a part hits a lower-precedence rule; the dropped text holds the higher one
            "Ignoring the merger rumors, any early view on fiscal 2028?",
            ("any early view on fiscal 2028?",),
            "RULE-01",
            "FQ-R01",
        ),
    ],
)
def test_rule_in_text_the_splitter_dropped_answers_the_whole_question(
    adapters, settings, question, kept, rule_id, redirect
):
    adapters.picker = adapters.embedder = Boom()
    adapters.retrievers = {"search": Boom()}
    adapters.splitter = keep_only(*kept)
    res = RetrievalCore(adapters, settings).ask(question)
    assert len(res.parts) == 1
    part = res.parts[0]
    assert part.text == question and part.deterministic and part.rule_id == rule_id
    assert part.match["block_id"] == redirect and part.match["kind"] == "redirect"
    assert part.match["confidence"] == 1.0 and not res.abstained


def test_rule_matching_a_part_still_redirects_that_part_and_answers_the_others(adapters, settings):
    q = f"First, {EPS_PART} And second, any comment on the merger rumors?"
    adapters.splitter = keep_only(EPS_PART, "any comment on the merger rumors?")
    res = RetrievalCore(adapters, settings).ask(q)
    assert [p.deterministic for p in res.parts] == [False, True]
    assert ids(res) == ["FQ-001", "FQ-R01"] and res.parts[1].rule_id == "RULE-01"


def _ask_in_span(adapters, settings, question):
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    with provider.get_tracer("t").start_as_current_span("POST /api/ask"):
        RetrievalCore(adapters, settings).ask(question)
    (span,) = exporter.get_finished_spans()
    return dict(span.attributes), [(e.name, dict(e.attributes)) for e in span.events]


def test_whole_question_rule_override_sets_a_flag_without_question_text(adapters, settings):
    q = f"Setting aside the merger rumors; {EPS_PART}"  # ";" is ambiguous, so the model splitter runs
    adapters.splitter = keep_only(EPS_PART)
    attrs, events = _ask_in_span(adapters, settings, q)
    assert attrs == {"podium.ir_rule_full_question": True}
    dumped = repr((attrs, events))
    assert "merger" not in dumped and "rumors" not in dumped and "EPS" not in dumped


@pytest.mark.parametrize(
    ("question", "kept"),
    [
        (f"First, {EPS_PART} And second, any comment on the merger rumors?", None),  # rule carried by a part
        (f"Morgan here at Fabrikam Research. {EPS_PART}", (EPS_PART,)),  # no rule
    ],
)
def test_no_override_flag_when_a_part_carries_the_rule_or_there_is_none(adapters, settings, question, kept):
    adapters.splitter = keep_only(*(kept or (EPS_PART, "any comment on the merger rumors?")))
    attrs, _ = _ask_in_span(adapters, settings, question)
    assert "podium.ir_rule_full_question" not in attrs


def test_no_rule_in_the_full_question_keeps_the_splitters_parts(adapters, settings):
    adapters.splitter = keep_only(EPS_PART)
    res = RetrievalCore(adapters, settings).ask(f"Morgan here at Fabrikam Research. {EPS_PART}")
    assert [p.text for p in res.parts] == [EPS_PART] and not res.parts[0].deterministic
    assert ids(res) == ["FQ-001"]


# --- split ---------------------------------------------------------------------------------------------


def test_multi_part_question_is_split_and_spans_are_substrings(adapters, settings):
    q = (
        "Thanks. First, how much buyback is assumed in the guide, and second, does that change your path "
        "to three times leverage?"
    )
    res = RetrievalCore(adapters, settings).ask(q)
    assert len(res.parts) == 2
    assert res.parts[0].match["block_id"] == "FQ-013"


def test_parts_are_streamed_in_order_as_each_is_answered(adapters, settings):
    """M6 live: the part texts come before any retrieval, then each part as soon as it is answered."""
    q = (
        "Thanks. First, how much buyback is assumed in the guide, and second, does that change your path "
        "to three times leverage?"
    )
    events: list[tuple] = []
    picker = adapters.picker

    class RecordingPicker:
        def pick(self, question, candidates, *, context=None):
            events.append(("pick", question))
            return picker.pick(question, candidates, context=context)

    adapters.picker = RecordingPicker()
    res = RetrievalCore(adapters, settings).ask(
        q,
        on_split=lambda texts: events.append(("split", list(texts))),
        on_part=lambda i, part: events.append(("part", i, part)),
    )
    texts = [p.text for p in res.parts]
    assert len(texts) == 2
    assert events == [
        ("split", texts),
        ("pick", texts[0]),
        ("part", 0, res.parts[0]),
        ("pick", texts[1]),
        ("part", 1, res.parts[1]),
    ]


def test_an_exception_from_a_part_callback_stops_the_remaining_parts(adapters, settings):
    q = (
        "Thanks. First, how much buyback is assumed in the guide, and second, does that change your path "
        "to three times leverage?"
    )
    seen = []

    def stop(i, part):
        seen.append(i)
        raise LookupError("ended")

    with pytest.raises(LookupError):
        RetrievalCore(adapters, settings).ask(q, on_part=stop)
    assert seen == [0]


def test_invalid_split_falls_back_to_whole_question(adapters, settings):
    adapters.splitter = type("S", (), {"split": lambda self, t: [SubQuestion("invented text", 0, 13)]})()
    res = RetrievalCore(adapters, settings).ask(EPS_Q)
    assert len(res.parts) == 1 and res.parts[0].text == EPS_Q


def test_parse_split_schema():
    text = "How is A, and how is B?"
    good = {
        "parts": [{"text": "How is A", "start": 0, "end": 8}, {"text": "how is B?", "start": 14, "end": 23}]
    }
    assert [p.text for p in parse_split(json.dumps(good), text)] == ["How is A", "how is B?"]
    assert parse_split({"parts": [{"text": "made up", "start": 0, "end": 7}]}, text) is None
    assert parse_split({"parts": [{"text": "How is A", "start": 0, "end": 8, "x": 1}]}, text) is None
    assert parse_split("not json", text) is None
    reversed_parts = {"parts": [good["parts"][1], good["parts"][0]]}
    assert parse_split(reversed_parts, text) is None
    assert not valid_spans(text, [])


# --- retrieval, aggregation, threshold ---------------------------------------------------------------


def test_exact_match_returns_approved_text_verbatim_from_store(adapters, settings):
    res = RetrievalCore(adapters, settings).ask(EPS_Q)
    match = res.parts[0].match
    stored = adapters.store.get_block("FQ-001")
    assert match["block_id"] == "FQ-001" and match["approved_answer"] == stored["answer_bullets"]
    assert match["question"] == stored["question"] and not res.abstained


def test_synonym_and_follow_up_and_abstain_behaviours(adapters, settings):
    core = RetrievalCore(adapters, settings)
    assert ids(core.ask("Was the fourth-quarter MCR in line with expectations?")) == ["FQ-003"]
    follow = core.ask("What would put you at the low end of the EPS guide?", context_block_id="FQ-001")
    assert ids(follow) == ["FQ-001-P1"] and follow.parts[0].match["question"] is None
    out = core.ask("What is your international expansion strategy in Europe?")
    assert out.abstained and out.parts[0].match is None and out.parts[0].alternatives == []


def test_match_includes_if_pressed_children(adapters, settings):
    match = RetrievalCore(adapters, settings).ask(EPS_Q).parts[0].match
    assert {c["block_id"] for c in match["if_pressed"]} >= {"FQ-001-P1", "FQ-001-P2"}


def test_hits_aggregate_by_block_and_children_of_context_join_the_candidates(adapters, settings):
    hits = [Candidate("FQ-002", 0.4, "a", "variant"), Candidate("FQ-002", 0.9, "b", "variant")]
    hits += [Candidate("FQ-003", 0.5, "c", "variant")]
    adapters.retrievers = {"search": FixedRetriever(hits)}
    picker = adapters.picker = FixedPicker("FQ-002", 0.95)
    RetrievalCore(adapters, settings).ask("anything about revenue", context_block_id="FQ-001")
    seen = picker.seen[0]
    assert [c.block_id for c in seen].count("FQ-002") == 1
    assert next(c for c in seen if c.block_id == "FQ-002").score == 0.9
    assert {"FQ-001-P1", "FQ-001-P2"} <= {c.block_id for c in seen}


def test_candidates_are_limited_to_top_k(adapters):
    settings = make_settings(candidate_top_k=3)
    blocks = [b["id"] for b in adapters.store.list_blocks(kind="focus_question")][:10]
    adapters.retrievers = {"search": FixedRetriever([Candidate(b, 0.5, "t", "variant") for b in blocks])}
    picker = adapters.picker = FixedPicker(None, 0.0)
    RetrievalCore(adapters, settings).ask("something")
    assert len(picker.seen[0]) == 3


@pytest.mark.parametrize(
    ("block_id", "confidence", "abstains"),
    [("FQ-001", 0.70, False), ("FQ-001", 0.6999, True), (None, 0.99, True), ("NOT-A-CANDIDATE", 0.99, True)],
)
def test_threshold_and_out_of_set_ids_abstain(adapters, settings, block_id, confidence, abstains):
    adapters.retrievers = {"search": FixedRetriever([Candidate("FQ-001", 0.9, "q", "variant")])}
    adapters.picker = FixedPicker(block_id, confidence)
    part = RetrievalCore(adapters, settings).ask("q about eps").parts[0]
    assert part.abstained is abstains
    assert (part.match is None) is abstains


def test_parse_pick_schema():
    cands = {"A", "B"}
    assert parse_pick('{"block_id":"A","confidence":0.8,"rationale":"r"}', cands).block_id == "A"
    assert parse_pick({"block_id": None, "confidence": 0.1, "rationale": ""}, cands).block_id is None
    for bad in (
        {"block_id": "Z", "confidence": 0.9, "rationale": "r"},
        {"block_id": "A", "confidence": 1.5, "rationale": "r"},
        {"block_id": "A", "confidence": "high", "rationale": "r"},
        {"block_id": "A", "confidence": 0.9, "rationale": "r", "extra": 1},
        "{broken",
        [],
    ):
        assert parse_pick(bad, cands) == PickResult(None, 0.0, parse_pick(bad, cands).rationale)
        assert parse_pick(bad, cands).block_id is None


def test_unknown_retriever_is_rejected(adapters, settings):
    with pytest.raises(UnknownRetrieverError):
        RetrievalCore(adapters, settings).ask("q", retriever="nope")


# --- logging, timings, rationale -----------------------------------------------------------------------


def test_timings_and_match_log_and_rationale_not_returned(adapters, settings):
    before = len(adapters.store.match_log)
    res = RetrievalCore(adapters, settings).ask(EPS_Q, mode="ask", session_id="s1")
    payload = res.to_dict()
    assert {"rules_ms", "split_ms", "embed_ms", "search_ms", "pick_ms", "pg_ms", "total_ms"} <= set(
        payload["parts"][0]["timings"]
    )
    assert "rationale" not in json.dumps(payload)
    entry = adapters.store.match_log[before]
    assert entry["result_block_id"] == "FQ-001" and entry["session_id"] == "s1" and entry["mode"] == "ask"
    assert len(adapters.store.match_log) == before + len(res.parts)


def test_ask_result_shape_matches_the_api_contract(adapters, settings):
    payload = RetrievalCore(adapters, settings).ask(EPS_Q).to_dict()
    assert set(payload) == {"question", "retriever", "abstained", "parts"}
    assert set(payload["parts"][0]) == {
        "text", "deterministic", "rule_id", "abstained", "match", "alternatives", "timings",
        "guard_swapped", "picked_block_id", "low_retrieval_support",
    }  # fmt: skip
    assert set(payload["parts"][0]["match"]) == {
        "block_id", "kind", "topic", "speaker", "question", "approved_answer", "if_pressed",
        "pages", "regions", "placemat_ref", "confidence",
    }  # fmt: skip


# --- multi-part eval items and internal text ------------------------------------------------------------


def _multi_part_items():
    rows = [
        json.loads(line) for line in (DATA_DIR / "eval_set.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    return [r for r in rows if r["kind"] == "multi_part"]


@pytest.mark.parametrize("item", _multi_part_items(), ids=lambda r: r["id"])
def test_multi_part_eval_items_split_into_labelled_parts(adapters, settings, item):
    res = RetrievalCore(adapters, settings).ask(item["question"])
    assert len(res.parts) == len(item["parts"])
    for part, expected in zip(res.parts, item["parts"], strict=True):
        if expected["expected_id"].startswith("FQ-R"):
            assert part.deterministic and part.match["block_id"] == expected["expected_id"]


def test_multi_part_parts_matched_in_mock_mode(adapters, settings):
    hits = total = 0
    for item in _multi_part_items():
        res = RetrievalCore(adapters, settings).ask(item["question"])
        for part, expected in zip(res.parts, item["parts"], strict=True):
            total += 1
            ok = [expected["expected_id"], *expected.get("acceptable_ids", [])]
            hits += bool(part.match and part.match["block_id"] in ok)
    assert hits / total >= 0.6  # lexical mock; the Azure eval holds the real targets


# --- M6 latency: heuristics first, the model splitter only when ambiguous (SQUAD_BOOTSTRAP.md 3.4) -------


def _labelled_questions():
    """Every labelled question in data/: (text, labelled part count)."""
    out = [(r["question"], len(r.get("parts") or [1])) for r in map(json.loads, _eval_lines())]
    script = json.loads((DATA_DIR / "live_simulation_script.json").read_text(encoding="utf-8"))
    for session in script["sessions"]:
        for seg in session["segments"]:
            expected = seg.get("expected") or {}
            if expected.get("is_question"):
                out.append((seg["text"], len(expected.get("parts") or [1])))
    return out


def _eval_lines():
    return (DATA_DIR / "eval_set.jsonl").read_text(encoding="utf-8").splitlines()


class RecordingSplitter:
    def __init__(self):
        self.calls = 0

    def split(self, text):
        self.calls += 1
        return [SubQuestion(text, 0, len(text))]


@pytest.mark.parametrize(
    ("question", "part"),
    [
        ("What is your international expansion strategy in Europe?", None),
        (
            "That's helpful. And what gets you to the top end versus the bottom end of the range?",
            "what gets you to the top end versus the bottom end of the range?",
        ),
        ("Fair enough. Any early view on fiscal 2028?", "Any early view on fiscal 2028?"),
        ("Okay, thanks. Understood. What is the MBR?", "What is the MBR?"),
        ("Morgan, could you size the 340B exposure?", None),
    ],
)
def test_an_unambiguous_single_question_never_calls_the_model_splitter(adapters, settings, question, part):
    adapters.splitter = Boom()
    res = RetrievalCore(adapters, settings).ask(question)
    assert [p.text for p in res.parts] == [part or question]


@pytest.mark.parametrize(
    "question",
    [
        "Two on medical cost. First, the 88.9 MBR in the quarter - is that the same outpatient and "
        "behavioral pressure you flagged in Q3? And second, how much of the excess trend was outpatient "
        "versus behavioral?",
        "Priya, how did the selling season shake out on retention and net new lives, and separately, how do "
        "the manufacturer restrictions on 340B contract pharmacy affect you?",
        "Where did you land on star ratings, and how much of that tailwind is in the guide?",
        "Is the MBR improving or is trend still elevated?",
        "What is the MBR; what is trend?",
        "What did you assume for buybacks? What about the MBR?",
        "So the guide is unchanged",
        "Can you also talk about Medicaid rates?",
        "On Medicaid - any comment on rates, and any comment on the merger rumors?",
        "Is the MBR improving and is trend still elevated?",
        # #106 B1 / Security N1-N2: an earlier sentence that is not a bare acknowledgement is never dropped
        "Talk about the Medicaid rate outlook. And how does that affect margins?",
        "Please walk us through your 340B exposure. What is the impact on 2027?",
        "Can you comment on the selling season. What are you assuming for utilization?",
        "Give us some color on Stars. Then what does the MA margin target look like?",
        "I wanted to ask about Medicaid. What are you seeing in acuity?",
        "Talk about Medicaid. What's the margin?",
        "On Europe. What's the margin?",
        "What is the MBR. How is trend?",
        "Thanks. On Europe. What's the margin?",
        # #106 Lead N3: comma-joined questions
        "Is MBR improving, is utilization slowing?",
        "Did membership grow, did margins expand?",
    ],
)
def test_an_ambiguous_utterance_still_goes_to_the_model_splitter(adapters, settings, question):
    adapters.splitter = RecordingSplitter()
    RetrievalCore(adapters, settings).ask(question)
    assert adapters.splitter.calls == 1


def test_the_s01_opener_is_an_acknowledgement_even_before_normalisation():
    from app.retrieval.split_rules import single_question

    question = "Morgan, could you unpack the assumptions behind the EPS range?"
    for opener in ("Thanks for taking my question.", "THANKS FOR TAKING THE QUESTION."):
        text = f"{opener} {question}"
        part = single_question(text)
        assert part is not None and part.text == question == text[part.start : part.end]


def test_no_labelled_multi_part_question_in_data_skips_the_model_splitter():
    from app.retrieval.normalize import normalise
    from app.retrieval.split_rules import single_question

    multi = [text for text, n in _labelled_questions() if n > 1]
    assert multi and all(single_question(normalise(text)) is None for text in multi)


def test_the_heuristic_part_is_the_mock_splitters_part_so_mock_results_do_not_move():
    from app.adapters.mock_llm import MockSplitter
    from app.retrieval.normalize import normalise
    from app.retrieval.split_rules import single_question

    skipped = 0
    for text, _ in _labelled_questions():
        text = normalise(text)
        if (part := single_question(text)) is not None:
            skipped += 1
            assert [part] == MockSplitter().split(text)
    assert skipped >= 100  # most single questions no longer wait for a model call


@pytest.mark.parametrize(("mode", "live"), [("live", True), ("ask", False)])
def test_only_live_lookups_run_under_the_live_call_budget(adapters, settings, mode, live):
    from app.resilience import LIVE_BUDGET, current_budget

    seen = []
    embed = adapters.embedder.embed

    class Spy:
        def embed(self, texts):
            seen.append(current_budget())
            return embed(texts)

    adapters.embedder = Spy()
    question = "What is your international expansion strategy in Europe?"
    RetrievalCore(adapters, settings).ask(question, mode=mode)
    assert seen == [LIVE_BUDGET if live else None]
    assert current_budget() is None


def test_internal_text_never_in_candidates_prompts_or_responses(adapters, settings, internal_paragraphs):
    secrets = [p["text"] for p in internal_paragraphs]
    assert secrets
    picker = adapters.picker = FixedPicker("FQ-001", 0.9)
    prompts: list[str] = []
    real_embed = adapters.embedder.embed
    adapters.embedder = type(
        "E", (), {"dimensions": 1536, "embed": lambda self, t: (prompts.extend(t), real_embed(t))[1]}
    )()
    core = RetrievalCore(adapters, settings)
    for q in (EPS_Q, "What would put you at the low end of the EPS guide?", "medical cost ratio"):
        res = core.ask(q, context_block_id="FQ-001")
        blob = json.dumps(res.to_dict())
        assert not any(s in blob for s in secrets)
        assert "internal_notes" not in blob
    seen = json.dumps([[c.__dict__ for c in cs] for cs in picker.seen])
    assert not any(s in seen or s in " ".join(prompts) for s in secrets)
    assert not any(s in json.dumps(adapters.store.match_log) for s in secrets)


def test_search_context_is_passed_to_the_retriever(adapters, settings):
    captured = {}

    class Spy(FixedRetriever):
        def search(self, query, k, context=None, query_vector=None):
            captured.update(context=context, vector=query_vector)
            return []

    adapters.retrievers = {"search": Spy([])}
    RetrievalCore(adapters, settings).ask("anything", context_block_id="FQ-001")
    assert captured["context"] == SearchContext("FQ-001") and len(captured["vector"]) == 1536


# --- #30 N5/NB6: an audit-log failure never turns a found answer into an error ---------------------------


class FailingLogStore:
    def __init__(self, inner):
        self._inner = inner

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def log_match(self, record):
        raise RuntimeError(f"insert failed: {record['question']}")


def test_log_match_failure_still_returns_the_answer_and_logs_no_question(adapters, settings, caplog):
    adapters.store = FailingLogStore(adapters.store)
    with caplog.at_level("WARNING"):
        res = RetrievalCore(adapters, settings).ask(EPS_Q)
    assert res.parts[0].match["block_id"] == "FQ-001" and not res.abstained
    assert "RuntimeError" in caplog.text
    assert "EPS" not in caplog.text and "fiscal 2027" not in caplog.text


# --- #30 N6: synonyms are loaded once per process; one family-key helper ---------------------------------


def test_synonyms_are_read_once_across_cores(adapters, settings, monkeypatch):
    from pathlib import Path

    from app.retrieval import topic

    topic.load_synonym_terms.cache_clear()
    reads: list[str] = []
    original = Path.read_text

    def spy(self, *a, **k):
        if self.name == "synonyms.json":
            reads.append(str(self))
        return original(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", spy)
    first = RetrievalCore(adapters, settings, rules=[])
    first._synonyms[0].append("mutated")
    second = RetrievalCore(adapters, settings, rules=[])
    assert len(reads) == 1
    assert "mutated" not in second._synonyms[0] and second._synonyms


@pytest.mark.parametrize(
    ("block_id", "family"),
    [
        ("FQ-001", "FQ-001"),
        ("FQ-001-P1", "FQ-001"),
        ("FQ-001-P12", "FQ-001"),
        ("FQ-PS-001", "FQ-PS-001"),
        ("FQ-PS-001-P2", "FQ-PS-001"),
        ("FQ-R01", "FQ-R01"),
        ("FQ-001-PX", "FQ-001-PX"),
    ],
)
def test_family_key_is_one_rule_shared_by_core_and_search_mapping(block_id, family):
    from app.adapters.azure_search import to_search_document
    from app.models import family_id, parent_block_id

    assert family_id(block_id) == family
    mapped = to_search_document(
        {"block_id": block_id, "doc_type": "variant", "text": "t", "embedding": [0.0]}
    )
    assert mapped["parent_id"] == parent_block_id(block_id)
    assert (parent_block_id(block_id) or block_id) == family


# --- #66: a split part that names no topic of its own carries the topic named earlier in the question -----

JAMIE_Q6 = (
    "[line noise] Hey, good morning everyone. On Medicaid - how much of the book has received new rates "
    "for next year, and is acuity stabilizing?"
)


class RecordingRetriever:
    def __init__(self, inner):
        self.inner, self.queries = inner, []

    def search(self, query, k, context=None, query_vector=None):
        self.queries.append(query)
        return self.inner.search(query, k, context, query_vector=query_vector)


class TopPicker:
    """Stands in for a confident model: the top candidate at 0.9, recording the question and context."""

    def __init__(self):
        self.questions: list[str] = []
        self.contexts: list[str | None] = []

    def pick(self, question, candidates, *, context=None):
        self.questions.append(question)
        self.contexts.append(context)
        best = sorted(candidates, key=lambda c: (-c.score, c.block_id))[0]
        return PickResult(best.block_id, 0.9, "top")


def _recording(adapters, name="search"):
    retriever = adapters.retrievers[name] = RecordingRetriever(adapters.retrievers[name])
    picker = adapters.picker = TopPicker()
    return retriever, picker


def test_jamie_q6_part_2_carries_the_medicaid_topic_and_matches_fq_019(adapters, settings):
    retriever, picker = _recording(adapters)
    res = RetrievalCore(adapters, settings).ask(JAMIE_Q6, retriever="search")
    assert [p.text for p in res.parts] == [
        "On Medicaid - how much of the book has received new rates for next year",
        "is acuity stabilizing?",
    ]  # the displayed part text is unchanged
    assert retriever.queries[0] == res.parts[0].text  # part 1 names its own topic: query unchanged
    assert "Medicaid" in retriever.queries[1] and "is acuity stabilizing?" in retriever.queries[1]
    assert (
        picker.questions[1] == res.parts[1].text
    )  # #76 R2b: the picker sees the part, never the carried string
    assert ids(res)[1] == "FQ-019"


def test_a_part_that_names_its_own_topic_does_not_take_a_sibling_topic(adapters, settings):
    retriever, _ = _recording(adapters)
    q = (
        "First, how much buyback is assumed in the guide, and second, does that change your path to "
        "three times leverage?"
    )
    res = RetrievalCore(adapters, settings).ask(q, retriever="search")
    assert len(res.parts) == 2
    assert retriever.queries == [p.text for p in res.parts]


def test_topic_context_is_carried_forward_only_and_nothing_earlier_means_unchanged(adapters, settings):
    retriever, _ = _recording(adapters)
    core = RetrievalCore(adapters, settings)
    core.ask("Is acuity stabilizing, and how are Medicaid rates for next year?", retriever="search")
    core.ask("Is acuity stabilizing?", retriever="search")
    assert retriever.queries[0] == "Is acuity stabilizing"
    assert retriever.queries[-1] == "Is acuity stabilizing?"


def test_topic_context_is_not_used_for_ir_rules(adapters, settings):
    adapters.splitter = keep_only("On Medicaid - any comment on rates", "any comment on the merger rumors?")
    q = "On Medicaid - any comment on rates, and any comment on the merger rumors?"
    res = RetrievalCore(adapters, settings).ask(q)
    assert res.parts[1].deterministic and res.parts[1].rule_id == "RULE-01"


# --- #76 R2b (Lead decision 7135613205): part 1 is never carried; picker and guards see the part text -----
# Exception (E-116, Rob option A, TOPIC_CARRY_PART0): part 1 with no topic word of its own is SEARCHED with
# the topic words of the preamble the splitter dropped; its text, the picker and the guards are unchanged.

Q6_PARTS = ("how much of the book has received new rates for next year", "is acuity stabilizing?")
Q6_DROPPED_PREAMBLE = f"On Medicaid - {Q6_PARTS[0]}, and {Q6_PARTS[1]}"


@pytest.mark.parametrize("name", ["search", "pgvector"])
def test_t1_part_1_without_a_topic_word_is_searched_with_the_dropped_preamble_topic(adapters, settings, name):
    adapters.splitter = keep_only(*Q6_PARTS)
    retriever, picker = _recording(adapters, name)
    res = RetrievalCore(adapters, settings).ask(Q6_DROPPED_PREAMBLE, retriever=name)
    assert [p.text for p in res.parts] == list(Q6_PARTS)
    assert retriever.queries == [f"Medicaid: {Q6_PARTS[0]}", f"Medicaid: {Q6_PARTS[1]}"]
    # Search only: the picker sees part 1 as asked, with no carried context.
    assert picker.questions == list(Q6_PARTS)
    assert picker.contexts == [None, "Medicaid"]


@pytest.mark.parametrize("name", ["search", "pgvector"])
def test_t1_part_1_with_its_own_topic_word_is_never_carried(adapters, settings, name):
    parts = ("is the 2027 EPS outlook de-risked", "what are the swing factors?")
    adapters.splitter = keep_only(*parts)
    retriever, _ = _recording(adapters, name)
    RetrievalCore(adapters, settings).ask(f"On Medicaid - {parts[0]}, and {parts[1]}", retriever=name)
    assert retriever.queries == [parts[0], "EPS: what are the swing factors?"]


@pytest.mark.parametrize("name", ["search", "pgvector"])
def test_t1_flag_off_part_1_is_never_carried_even_when_the_splitter_dropped_its_preamble(adapters, name):
    adapters.splitter = keep_only(*Q6_PARTS)
    retriever, _ = _recording(adapters, name)
    settings = make_settings(topic_carry_part0=False)
    res = RetrievalCore(adapters, settings).ask(Q6_DROPPED_PREAMBLE, retriever=name)
    assert [p.text for p in res.parts] == list(Q6_PARTS)
    # Part 1 keeps its own text; part 2 still carries the topic from the dropped preamble.
    assert retriever.queries == [Q6_PARTS[0], f"Medicaid: {Q6_PARTS[1]}"]


def test_t2_the_picker_gets_the_part_text_and_the_carried_words_as_separate_context(adapters, settings):
    adapters.splitter = keep_only(*Q6_PARTS)
    _, picker = _recording(adapters)
    RetrievalCore(adapters, settings).ask(Q6_DROPPED_PREAMBLE, retriever="search")
    assert picker.questions == list(Q6_PARTS)
    assert picker.contexts == [None, "Medicaid"]


def test_t3_a_topic_switch_retrieves_with_the_carry_but_the_picker_sees_the_bare_part(adapters, settings):
    parts = ("On star ratings, how confident are you in the bonus year", "what about headcount?")
    adapters.splitter = keep_only(*parts)
    retriever, picker = _recording(adapters)
    RetrievalCore(adapters, settings).ask(f"{parts[0]}, and {parts[1]}?", retriever="search")
    assert retriever.queries == [parts[0], "star ratings: what about headcount?"]
    assert picker.questions == list(parts)
    assert picker.contexts == [None, "star ratings"]


def test_t4_the_topic_tiebreak_sees_the_part_text_not_the_carried_topic(adapters, settings):
    # P10 wording. "Medicaid" is not a synonym term in data/synonyms.json, so a synthetic group makes the
    # tiebreak treat it as a named topic; FQ-001 and FQ-019 sit inside topic_score_window.
    parts = ("On Medicaid, is acuity stabilizing", "what tax rate is assumed in the guide?")
    adapters.splitter = keep_only(*parts)
    adapters.retrievers = {
        "search": FixedRetriever(
            [Candidate("FQ-001", 0.80, "t", "variant"), Candidate("FQ-019", 0.78, "t", "variant")]
        )
    }
    adapters.picker = FixedPicker("FQ-001", 0.9)
    synonyms = [*load_synonym_terms(DATA_DIR), ("medicaid", "medicaid rates")]
    res = RetrievalCore(adapters, settings, synonyms=synonyms).ask(
        f"{parts[0]}, and {parts[1]}", retriever="search"
    )
    tax = res.parts[1]
    assert tax.match["block_id"] == "FQ-001"
    assert tax.guard_swapped is False


def test_t7_e004_carries_only_eps_to_retrieval_and_as_picker_context(adapters, settings):
    q = "Is the 2027 EPS outlook de-risked, and what are the swing factors?"
    adapters.splitter = keep_only("Is the 2027 EPS outlook de-risked", "what are the swing factors?")
    retriever, picker = _recording(adapters)
    RetrievalCore(adapters, settings).ask(q, retriever="search")
    assert retriever.queries[1] == "EPS: what are the swing factors?"
    assert picker.questions[1] == "what are the swing factors?"
    assert picker.contexts == [None, "EPS"]


# --- #76 revision (Lead R1, Rai 1.3): when the carry must not happen ----------------------------------------


@pytest.mark.parametrize(
    "question",
    [
        "Congrats on a strong quarter. And what is your appetite for M&A?",
        "Thanks, and congratulations on the quarter. What is your appetite for M&A?",
    ],
)
def test_a_single_part_question_is_never_given_topic_context_from_its_preamble(adapters, settings, question):
    adapters.splitter = keep_only(question[question.lower().index("what is") :])
    retriever, _ = _recording(adapters)
    res = RetrievalCore(adapters, settings).ask(question, retriever="search")
    assert len(res.parts) == 1
    assert retriever.queries == [res.parts[0].text]


@pytest.mark.parametrize(
    "preamble",
    [
        "Thanks for the results, two questions:",
        "Congrats on a strong fourth quarter and the growth in the business. Two questions:",
        "Great quarter, and thanks for the summary and the cost and value detail. For my part:",
    ],
)
def test_generic_call_words_in_a_pleasantry_are_not_carried(adapters, settings, preamble):
    parts = ("is acuity stabilizing", "are you seeing more leakage?")
    adapters.splitter = keep_only(*parts)
    retriever, _ = _recording(adapters)
    RetrievalCore(adapters, settings).ask(f"{preamble} {parts[0]}, and {parts[1]}", retriever="search")
    assert retriever.queries == list(parts)


def test_a_generic_word_carried_from_a_pleasantry_does_not_answer_the_results_summary(adapters, settings):
    q = "Great results. Is acuity stabilizing, and what about headcount?"
    adapters.splitter = keep_only("Is acuity stabilizing", "what about headcount?")
    for name in ("search", "pgvector"):
        res = RetrievalCore(adapters, settings).ask(q, retriever=name)
        # FQ-022 "Fourth-quarter results summary" is reachable here only via a carried "results".
        assert ids(res)[1] != "FQ-022"


def test_a_generic_topic_word_in_the_part_itself_still_keeps_the_part_text(adapters, settings):
    parts = ("On Medicaid, is acuity stabilizing", "how is cost tracking?")
    adapters.splitter = keep_only(*parts)
    retriever, _ = _recording(adapters)
    RetrievalCore(adapters, settings).ask(f"{parts[0]}, and {parts[1]}", retriever="search")
    assert retriever.queries == list(parts)


@pytest.mark.parametrize("name", ["search", "pgvector"])
def test_a_switch_to_a_topic_outside_the_collateral_is_not_answered(adapters, settings, name):
    q = "On Medicaid, is acuity stabilizing? Separately, are you expanding into Europe?"
    europe_text = "Separately, are you expanding into Europe?"
    adapters.splitter = keep_only("On Medicaid, is acuity stabilizing?", europe_text)
    res = RetrievalCore(adapters, settings).ask(q, retriever=name)
    europe = res.parts[1]
    assert europe.text == europe_text  # the displayed part is never rewritten
    assert not europe.deterministic and europe.abstained and europe.match is None


# --- M6 E-116 (Azure re-run 2): pgvector part 0 recall when the live splitter drops the topic preamble -----
# Recorded on Azure (deployed 9b7ee5c, 2026-11-26, read-only): the live splitter returned E-116 part 0 as
# the span "was the 88.9 in line with plan" (17-47 of the normalised question), dropping "on medical cost, ".
# Values are the pgvector block candidates `RetrievalCore._candidates` produced per retrieval query (k = 5).

E116_PART0 = "was the 88.9 in line with plan"
E116_PART1 = "how much of the excess trend was outpatient versus behavioral"
E116_RECORDED = {
    # Bare part 0 (TOPIC_CARRY_PART0=false, the R2b behaviour): no FQ-003 family in the top 5 (FQ-003 itself
    # is pgvector doc rank ~13).
    E116_PART0: [("FQ-005-P2", 0.929577), ("FQ-011", 0.896289), ("FQ-001-P1", 0.896104), ("FQ-016", 0.882961),
                 ("FQ-013", 0.870547)],
    # Part 0 with the dropped preamble's topic carried ("medical"; "cost" is in GENERIC_TOPIC_WORDS).
    f"medical: {E116_PART0}": [("FQ-003", 0.984127), ("FQ-003-P2", 0.940465), ("FQ-006", 0.939351),
                               ("FQ-005-P2", 0.896104), ("FQ-005", 0.877878)],
    # The eval-set part text, which keeps the topic.
    f"on medical cost, {E116_PART0}": [("FQ-003", 1.0), ("FQ-003-P2", 0.976062), ("FQ-003-P1", 0.931786),
                                       ("FQ-026", 0.862638), ("FQ-005-P2", 0.838664)],
    E116_PART1: [("FQ-003-P1", 0.991935), ("FQ-003", 0.960689), ("FQ-009", 0.91776), ("FQ-003-P2", 0.833055),
                 ("FQ-019", 0.755967)],
}  # fmt: skip


class E116RecordedPgvector:
    name = "pgvector"

    def search(self, query, k, context=None, query_vector=None):
        assert query in E116_RECORDED, "no recording for this retrieval query"
        return [Candidate(b, s, "t", "variant") for b, s in E116_RECORDED[query]][:k]


class CandidateSpy:
    def __init__(self, pick_id=None):
        self.pick_id = pick_id
        self.seen: list[list[str]] = []
        self.asked: list[tuple[str, str | None]] = []

    def pick(self, question, candidates, *, context=None):
        self.seen.append([c.block_id for c in candidates])
        self.asked.append((question, context))
        if self.pick_id in self.seen[-1]:
            return PickResult(self.pick_id, 0.9, "spy")
        return PickResult(None, 0.0, "spy abstain")


def _e116(adapters, picker, *fragments):
    question = next(
        json.loads(line)
        for line in (DATA_DIR / "eval_set.jsonl").read_text(encoding="utf-8").splitlines()
        if '"E-116"' in line
    )["question"]
    adapters.splitter = keep_only(*fragments)
    adapters.retrievers = {**adapters.retrievers, "pgvector": E116RecordedPgvector()}
    adapters.picker = picker
    return question


def test_e116_part0_pgvector_candidates_include_fq003_when_the_splitter_drops_the_topic(adapters, settings):
    # Rob option A (TOPIC_CARRY_PART0, default true): part 0 names no topic, so it is searched with the
    # dropped preamble's topic. Search only: the picker and the published part keep the split's text.
    picker = CandidateSpy("FQ-003")
    question = _e116(adapters, picker, E116_PART0, E116_PART1)
    res = RetrievalCore(adapters, settings).ask(question, retriever="pgvector")
    assert "FQ-003" in picker.seen[0]
    assert ids(res)[0] == "FQ-003"
    assert picker.asked[0] == (E116_PART0, None)
    assert res.parts[0].text == E116_PART0


def test_e116_flag_off_part0_is_searched_bare_as_before(adapters):
    picker = CandidateSpy()
    question = _e116(adapters, picker, E116_PART0, E116_PART1)
    RetrievalCore(adapters, make_settings(topic_carry_part0=False)).ask(question, retriever="pgvector")
    assert picker.seen[0] == [b for b, _ in E116_RECORDED[E116_PART0]]


def test_e116_candidate_selection_keeps_fq003_once_retrieval_sees_the_topic(adapters, settings):
    # k, the per-block aggregation and the pgvector family margin (0.005) do not drop FQ-003 when the part
    # keeps its topic: the miss above is in the retrieval query, not in candidate selection.
    picker = CandidateSpy("FQ-003")
    question = _e116(adapters, picker, f"on medical cost, {E116_PART0}", E116_PART1)
    res = RetrievalCore(adapters, settings).ask(question, retriever="pgvector")
    assert picker.seen[0][0] == "FQ-003" and len(picker.seen[0]) == settings.candidate_top_k
    assert ids(res)[0] == "FQ-003"


# --- M6 Azure re-run 3: SIM-A S-19 part 0 and guard 1 under TOPIC_CARRY_PART0 (Rob option 1) --------------
# The live splitter drops "On Medicaid - " from S-19 part 0, so part 0 is searched as "Medicaid: ...". The
# carry brings the parent FQ-019 into the candidates next to the picked FQ-019-P1, and guard 1 swapped to the
# parent in 16/16 live runs. Candidate IDs are as observed (re-run 2 bare, re-run 3 carried); the scores are
# illustrative (the live frames record no scores), chosen inside both retrievers' child-over-parent margins.

S19_CARRIED = f"Medicaid: {Q6_PARTS[0]}"
S19_PART1 = f"Medicaid: {Q6_PARTS[1]}"
S19_RECORDED = {
    Q6_PARTS[0]: [("FQ-019-P1", 0.95), ("FQ-004-P1", 0.88), ("FQ-004", 0.86), ("FQ-005-P2", 0.85),
                  ("FQ-003", 0.84)],
    S19_CARRIED: [("FQ-019-P1", 0.96), ("FQ-019", 0.94), ("FQ-003", 0.90), ("FQ-003-P2", 0.88),
                  ("FQ-007-P1", 0.86)],
    S19_PART1: [("FQ-019", 0.97), ("FQ-019-P1", 0.90), ("FQ-012", 0.85)],
}  # fmt: skip


class S19Recorded:
    def __init__(self, name, recorded):
        self.name, self.recorded, self.queries = name, recorded, []

    def search(self, query, k, context=None, query_vector=None):
        self.queries.append(query)
        return [Candidate(b, s, "t", "variant") for b, s in self.recorded[query]][:k]


class PickByQuestion:
    def __init__(self, picks):
        self.picks = picks

    def pick(self, question, candidates, *, context=None):
        return PickResult(self.picks[question], 0.95, "fixed")


def _s19(adapters, name, recorded=S19_RECORDED):
    adapters.splitter = keep_only(*Q6_PARTS)
    retriever = adapters.retrievers[name] = S19Recorded(name, recorded)
    adapters.picker = PickByQuestion({Q6_PARTS[0]: "FQ-019-P1", Q6_PARTS[1]: "FQ-019"})
    return retriever


@pytest.mark.parametrize("name", ["search", "pgvector"])
def test_s19_part0_keeps_the_child_when_the_parent_entered_only_through_the_carry(adapters, settings, name):
    retriever = _s19(adapters, name)
    res = RetrievalCore(adapters, settings).ask(Q6_DROPPED_PREAMBLE, retriever=name)
    assert ids(res) == ["FQ-019-P1", "FQ-019"]
    assert res.parts[0].guard_swapped is False
    # The carried search stays; the bare part is searched once, only to check where the parent came from.
    assert retriever.queries == [S19_CARRIED, Q6_PARTS[0], S19_PART1]


@pytest.mark.parametrize("name", ["search", "pgvector"])
def test_carried_part0_still_swaps_to_a_parent_the_bare_part_retrieves_too(adapters, settings, name):
    bare = [("FQ-019-P1", 0.95), ("FQ-019", 0.93), ("FQ-004", 0.86)]
    _s19(adapters, name, {**S19_RECORDED, Q6_PARTS[0]: bare})
    res = RetrievalCore(adapters, settings).ask(Q6_DROPPED_PREAMBLE, retriever=name)
    assert ids(res)[0] == "FQ-019"
    assert res.parts[0].guard_swapped is True and res.parts[0].picked_block_id == "FQ-019-P1"


class S19BareFails(S19Recorded):
    def __init__(self, name, recorded, error):
        super().__init__(name, recorded)
        self.error = error

    def search(self, query, k, context=None, query_vector=None):
        if query == Q6_PARTS[0]:
            self.queries.append(query)
            raise self.error
        return super().search(query, k, context, query_vector)


# #124: the bare check cannot tell where the parent came from, so guard 1 swaps as it did before #120.
@pytest.mark.parametrize("error", [RuntimeError(f"bare search failed: {Q6_PARTS[0]}"), TimeoutError()])
@pytest.mark.parametrize("name", ["search", "pgvector"])
def test_carried_part0_swaps_as_before_when_the_bare_search_fails(adapters, settings, caplog, name, error):
    _s19(adapters, name)
    retriever = adapters.retrievers[name] = S19BareFails(name, S19_RECORDED, error)
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    # DEBUG so the no-question-in-logs check below covers every level, not just WARNING+.
    with caplog.at_level(logging.DEBUG), provider.get_tracer("test").start_as_current_span("request"):
        res = RetrievalCore(adapters, settings).ask(Q6_DROPPED_PREAMBLE, retriever=name)
    assert ids(res) == ["FQ-019", "FQ-019"]
    assert res.parts[0].guard_swapped is True and res.parts[0].picked_block_id == "FQ-019-P1"
    assert retriever.queries == [S19_CARRIED, Q6_PARTS[0], S19_PART1]
    (span,) = exporter.get_finished_spans()
    (event,) = [e for e in span.events if e.name == "carry_guard_check_failed"]
    assert dict(event.attributes) == {"error.type": type(error).__name__}
    assert "podium.carry_only_parent" not in span.attributes
    assert Q6_PARTS[0] not in caplog.text


def test_carried_part0_is_not_searched_bare_when_guard_1_does_not_swap(adapters, settings):
    carried = [("FQ-019-P1", 0.96), ("FQ-019", 0.60), ("FQ-003", 0.55)]  # the child clears the margin
    retriever = _s19(adapters, "search", {**S19_RECORDED, S19_CARRIED: carried})
    res = RetrievalCore(adapters, settings).ask(Q6_DROPPED_PREAMBLE, retriever="search")
    assert ids(res)[0] == "FQ-019-P1"
    assert retriever.queries == [S19_CARRIED, S19_PART1]
