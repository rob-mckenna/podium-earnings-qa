"""Retrieval core shared by Ask, Flash cards, Rehearsal tools and Live (SQUAD_BOOTSTRAP.md 3.4).

normalise -> split (heuristics first; chat model only when ambiguous) -> per sub-question: IR rules (no model
call) | embed -> retrieve -> aggregate by block ID
(+ children of the context block) -> top K -> picker chooses among candidate IDs -> threshold -> approved
block text read verbatim from the store by ID. Models only split and pick IDs; answer text is never generated.
IR rules also run on the full question: a hit that no split part carries answers the whole question.
Live mode (M6 option D, `LIVE_SPECULATIVE_PART0`): while the model splitter runs, part 0 is answered on
guesses of its text (`speculate.part0_guesses`); a guess's answer is used only if the split's part 0 has the
same words (`speculate.same_part`), otherwise part 0 is answered on the real text as before.
"""

from __future__ import annotations

import contextvars
import logging
import math
import threading
import time
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from opentelemetry import trace

from app.adapters.factory import Adapters
from app.config import Settings
from app.ingest.search_docs import block_to_candidate
from app.models import Candidate, PickResult, SearchContext, SubQuestion, family_id
from app.resilience import LIVE_BUDGET, call_budget
from app.retrieval.normalize import normalise
from app.retrieval.rules import IRRule, load_ir_rules, match_rule
from app.retrieval.schemas import PICK_CALL_FAILED, valid_spans
from app.retrieval.speculate import part0_guesses, same_part
from app.retrieval.split_rules import single_question
from app.retrieval.topic import (
    GENERIC_TOPIC_WORDS,
    coverage,
    load_synonym_terms,
    topic_concepts,
    topic_matches,
    topic_mentions,
    topic_vocabulary,
)

log = logging.getLogger(__name__)
FETCH_FACTOR = 3  # retrievers return several docs per block; ask for more than K, then aggregate


class UnknownRetrieverError(ValueError):
    pass


_match_log_sink: ContextVar[list[dict[str, Any]] | None] = ContextVar("podium_match_log_sink", default=None)


@contextmanager
def deferred_match_log(records: list[dict[str, Any]]) -> Iterator[list[dict[str, Any]]]:
    """Collect the block's `match_log` records in `records` instead of writing them. Live early start (M6
    option J): a speculative run's rows are written only if its result is used."""
    token = _match_log_sink.set(records)
    try:
        yield records
    finally:
        _match_log_sink.reset(token)


def _write_match_log(store: Any, record: dict[str, Any]) -> None:
    sink = _match_log_sink.get()
    try:
        if sink is not None:
            sink.append(record)
        else:
            store.log_match(record)
    except Exception as exc:  # noqa: BLE001 - the audit trail must never turn a found answer into an error
        # Error type only: the exception may echo the question, which can carry internal text.
        log.warning("match log write failed (%s)", type(exc).__name__)
        span = trace.get_current_span()
        span.set_attribute("podium.match_log_failed", True)
        span.add_event("match_log_failed", {"error.type": type(exc).__name__})


_tracer = trace.get_tracer("podium.retrieval")

# Set on a guess's thread: a pick whose call failed (error, timeout, 429) then fails the guess instead of
# becoming its abstain, so part 0 reruns on the real text. A model abstain is still the guess's answer.
_in_guess: ContextVar[bool] = ContextVar("podium_in_speculative_guess", default=False)


class _GuessPickFailed(Exception):
    pass


class _SpeculativePart0:
    """One guess of part 0, answered on its own daemon thread while the model splitter runs (option D). The
    thread runs in a copy of the caller's context, so the live call budget and the trace span carry over. Its
    `match_log` row is held and written only if the answer is used; a run that is not used is never waited
    for (an HTTP call in flight cannot be cancelled, so its tokens are spent). A discarded run is never
    published and writes no `match_log` row, but its trace spans and DEBUG pick rationale are still emitted
    (spoken question text and redacted candidates only, never internal-only text)."""

    def __init__(self, guess: SubQuestion) -> None:
        self.guess = guess
        self.records: list[dict[str, Any]] = []
        self.result: PartResult | None = None
        self.failed = False
        self.done = threading.Event()

    def start(self, answer: Callable[[SubQuestion], PartResult], kind: str) -> None:
        context = contextvars.copy_context()
        threading.Thread(
            target=context.run, args=(self._run, answer, kind), name="retrieval-spec-part0", daemon=True
        ).start()

    def _run(self, answer: Callable[[SubQuestion], PartResult], kind: str) -> None:
        with _tracer.start_as_current_span(
            "retrieval.speculative_part0", record_exception=False, set_status_on_exception=False
        ) as span:
            span.set_attribute("podium.speculative_guess", kind)
            _in_guess.set(True)  # this thread's own context copy only
            try:
                with deferred_match_log(self.records):
                    self.result = answer(self.guess)
            except Exception as exc:  # noqa: BLE001 - a failed guess is not used; part 0 reruns on the real text
                self.failed = True
                span.set_attribute("error.type", type(exc).__name__)
            finally:
                self.done.set()


class _Clock:
    """Accumulates per-stage wall time in milliseconds."""

    def __init__(self) -> None:
        self.start = time.perf_counter()
        self.ms: dict[str, float] = defaultdict(float)

    def stage(self, name: str):
        return _Stage(self, name)

    def timings(self, split_ms: float) -> dict[str, int]:
        keys = ("rules_ms", "split_ms", "embed_ms", "search_ms", "pick_ms", "pg_ms")
        out = {k: round(self.ms.get(k, 0.0)) for k in keys}
        out["split_ms"] = round(split_ms)
        out["total_ms"] = round((time.perf_counter() - self.start) * 1000 + split_ms)
        return out


class _Stage:
    def __init__(self, clock: _Clock, name: str) -> None:
        self._clock, self._name = clock, name

    def __enter__(self) -> None:
        self._t = time.perf_counter()

    def __exit__(self, *exc: object) -> None:
        self._clock.ms[self._name] += (time.perf_counter() - self._t) * 1000


@dataclass
class PartResult:
    text: str
    deterministic: bool = False
    rule_id: str | None = None
    abstained: bool = True
    match: dict[str, Any] | None = None
    alternatives: list[dict[str, Any]] = field(default_factory=list)
    timings: dict[str, int] = field(default_factory=dict)
    # #46 option C: set only on an answered part whose block a guard swapped; ID only, never the block's text.
    guard_swapped: bool = False
    picked_block_id: str | None = None
    # #65 (D3): an answered retrieval part whose block's retrieval score is below the retriever's floor.
    # A label for IR only; confidence and abstain are unchanged.
    low_retrieval_support: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "deterministic": self.deterministic,
            "rule_id": self.rule_id,
            "abstained": self.abstained,
            "match": self.match,
            "alternatives": self.alternatives,
            "timings": self.timings,
            "guard_swapped": self.guard_swapped,
            "picked_block_id": self.picked_block_id,
            "low_retrieval_support": self.low_retrieval_support,
        }


@dataclass
class AskResult:
    question: str
    retriever: str
    parts: list[PartResult]

    @property
    def abstained(self) -> bool:
        return all(p.abstained for p in self.parts)

    def to_dict(self) -> dict[str, Any]:
        return {
            "question": self.question,
            "retriever": self.retriever,
            "abstained": self.abstained,
            "parts": [p.to_dict() for p in self.parts],
        }


def _safe_confidence(value: float) -> float:
    return (
        0.0 if not isinstance(value, int | float) or math.isnan(value) else min(max(float(value), 0.0), 1.0)
    )


@dataclass(frozen=True)
class PartQuery:
    """#66/#76: what one part is retrieved with, and the carried topic words the picker gets as labelled
    context (None when nothing was carried). Never logged: the carried words are question text."""

    retrieval: str
    context: str | None = None
    # TOPIC_CARRY_PART0: a first part searched with a dropped preamble's topic (guard 1 checks its bare
    # search).
    part0_carry: bool = False


class RetrievalCore:
    def __init__(
        self,
        adapters: Adapters,
        settings: Settings,
        rules: Sequence[IRRule] | None = None,
        synonyms: Sequence[Sequence[str]] | None = None,
    ) -> None:
        self._a = adapters
        self._s = settings
        self._rules = list(rules) if rules is not None else load_ir_rules(settings.data_path)
        self._synonyms = [
            list(g) for g in (synonyms if synonyms is not None else load_synonym_terms(settings.data_path))
        ]

    def ask(
        self,
        question: str,
        context_block_id: str | None = None,
        retriever: str | None = None,
        *,
        mode: str = "ask",
        session_id: str | None = None,
        on_split: Callable[[list[str]], None] | None = None,
        on_part: Callable[[int, PartResult], None] | None = None,
    ) -> AskResult:
        """Live mode streams the result: `on_split` gets the part texts once, before any part is retrieved,
        and `on_part` each part as soon as it is answered, in order. Parts stay sequential (Guard 1 reads the
        earlier parts' answers). An exception raised by either callback stops the call. Live lookups run under
        `LIVE_BUDGET` (shorter attempts, one retry): a lookup that runs out abstains instead of stalling."""
        with call_budget(LIVE_BUDGET if mode == "live" else None):
            return self._ask(question, context_block_id, retriever, mode, session_id, on_split, on_part)

    def _ask(
        self,
        question: str,
        context_block_id: str | None,
        retriever: str | None,
        mode: str,
        session_id: str | None,
        on_split: Callable[[list[str]], None] | None,
        on_part: Callable[[int, PartResult], None] | None,
    ) -> AskResult:
        name = retriever or self._s.retriever
        if name not in self._a.retrievers:
            raise UnknownRetrieverError(name)
        text = normalise(question)
        speculative: list[_SpeculativePart0] = []

        def speculate() -> None:
            if mode == "live" and self._s.live_speculative_part0:
                speculative.extend(self._speculate(text, question, context_block_id, name, mode, session_id))

        t = time.perf_counter()
        parts = self._split(text, before_model=speculate)
        split_ms = (time.perf_counter() - t) * 1000
        parts = self._rule_on_full_question(text, parts)
        queries = self._with_topic_context(text, parts)
        if on_split is not None:
            on_split([p.text for p in parts])
        results: list[PartResult] = []
        for i, (part, query) in enumerate(zip(parts, queries, strict=True)):
            answered = frozenset(r.match["block_id"] for r in results if r.match and not r.abstained)
            used = self._use_speculative(speculative, part, query, t, split_ms) if i == 0 else None
            results.append(
                used
                or self._answer(
                    part, query, question, i, context_block_id, name, split_ms, mode, session_id, answered
                )
            )
            if on_part is not None:
                on_part(i, results[-1])
        return AskResult(question=question, retriever=name, parts=results)

    def _speculate(
        self,
        text: str,
        question: str,
        context_id: str | None,
        retriever_name: str,
        mode: str,
        session_id: str | None,
    ) -> list[_SpeculativePart0]:
        """Option D: start part 0 on each guess of its text (a guess an IR rule matches needs no model, so it
        is not guessed). Without TOPIC_CARRY_PART0 a guess is retrieved as itself; when part 0 is searched
        with carried topic words, _use_speculative discards the guess and part 0 runs on its own query."""
        runs = []
        for kind, guess in zip(("clause", "body"), part0_guesses(text), strict=False):
            if match_rule(guess.text, self._rules) is not None:
                continue
            run = _SpeculativePart0(guess)
            try:
                run.start(
                    lambda g: self._answer(
                        g, PartQuery(g.text), question, 0, context_id, retriever_name, 0.0, mode, session_id
                    ),
                    kind,
                )
            except Exception as exc:  # noqa: BLE001 - a guess that cannot start is skipped; part 0 runs as before
                trace.get_current_span().add_event(
                    "speculative_part0_not_started", {"error.type": type(exc).__name__}
                )
                break
            runs.append(run)
        return runs

    def _use_speculative(
        self,
        runs: list[_SpeculativePart0],
        part: SubQuestion,
        query: PartQuery,
        started: float,
        split_ms: float,
    ) -> PartResult | None:
        """The answer of the guess with exactly part 0's words, once it is ready; None (answer part 0 on its
        own text) when no guess matches, the part takes an IR rule or the topic carry, or the guess failed."""
        if not runs:
            return None
        span = trace.get_current_span()
        run = next((r for r in runs if same_part(r.guess.text, part.text)), None)
        if run is None or query != PartQuery(part.text) or match_rule(part.text, self._rules) is not None:
            span.set_attribute("podium.speculative", "discarded")
            return None
        run.done.wait()  # bounded: each of its calls runs under the caller's call budget (LIVE_BUDGET)
        if run.failed or run.result is None:
            span.set_attribute("podium.speculative", "discarded")
            return None
        result = run.result
        # Published as the split's part: the guess differs from it only in case, punctuation or a connective.
        result.text = part.text
        result.timings = {
            **result.timings,
            "split_ms": round(split_ms),
            "total_ms": round((time.perf_counter() - started) * 1000),
        }
        for record in run.records:
            record["timings"] = result.timings
            _write_match_log(self._a.store, record)
        span.set_attribute("podium.speculative", "used")
        return result

    def _with_topic_context(self, text: str, parts: list[SubQuestion]) -> list[PartQuery]:
        """#66: retrieval text per part. A part after the first that names no collateral topic of its own
        (e.g. "is acuity stabilizing?") is retrieved with the topic words said earlier in the question ("On
        Medicaid - ..."), including a preamble the splitter dropped. The picker still gets the part text, with
        those words as separate labelled context; guards, IR rules and the displayed part use the part text
        (#76 R2b). A single-part question is never rewritten (its dropped preamble is usually a pleasantry),
        and generic call words ("quarter", "results") are never carried.

        The first part is never rewritten (R2b), except under TOPIC_CARRY_PART0 (E-116, Rob option A): when
        it names no topic of its own and the splitter dropped a preamble that does ("On medical cost, was the
        88.9 in line with plan?"), it is SEARCHED with those words. Search only: its text, the picker
        question and context, guards and IR rules are unchanged, except that guard 1 does not swap to a parent
        only the carry brought into the candidates (Rob option 1, Azure re-run 3).
        """
        if len(parts) < 2:
            return [PartQuery(p.text) for p in parts]
        topics = [b.get("topic") for b in self._a.store.list_blocks(kind="focus_question")]
        vocabulary = topic_vocabulary(topics)
        carried = vocabulary - GENERIC_TOPIC_WORDS
        first = min(p.start for p in parts)
        queries = []
        for p in parts:
            earlier: list[str] = []
            is_first = p.start == first
            may_carry = not is_first or (self._s.topic_carry_part0 and p.start > 0)
            if may_carry and not topic_mentions(p.text, vocabulary, self._synonyms):
                # The nearest earlier stretch that names a topic: the previous part first, then further back.
                for start in sorted({0, *(q.start for q in parts if q.start < p.start)}, reverse=True):
                    if start < p.start and (
                        earlier := topic_mentions(text[start : p.start], carried, self._synonyms)
                    ):
                        break
            if earlier:
                trace.get_current_span().set_attribute("podium.topic_context", True)
                words = " ".join(earlier)
                queries.append(PartQuery(f"{words}: {p.text}", None if is_first else words, is_first))
            else:
                queries.append(PartQuery(p.text))
        return queries

    def _split(self, text: str, before_model: Callable[[], None] | None = None) -> list[SubQuestion]:
        whole = [SubQuestion(text, 0, len(text))]
        if not text:
            return whole
        if (single := single_question(text)) is not None:
            trace.get_current_span().set_attribute("podium.split_heuristic", True)
            return [single]
        if before_model is not None:
            before_model()
        try:
            parts = self._a.splitter.split(text)
        except ValueError:
            return whole
        return parts if valid_spans(text, parts) else whole

    def _rule_on_full_question(self, text: str, parts: list[SubQuestion]) -> list[SubQuestion]:
        """A rule hit on the full question that no part carries (dropped or cut by the split) wins."""
        rule = match_rule(text, self._rules) if text else None
        if rule is None:
            return parts
        part_rules = {r.id for p in parts if (r := match_rule(p.text, self._rules)) is not None}
        if rule.id in part_rules:
            return parts
        # Flag only: the question and the rule's keywords may carry sensitive text.
        trace.get_current_span().set_attribute("podium.ir_rule_full_question", True)
        return [SubQuestion(text, 0, len(text))]

    def _answer(
        self,
        part: SubQuestion,
        query: PartQuery,
        question: str,
        index: int,
        context_id: str | None,
        retriever_name: str,
        split_ms: float,
        mode: str,
        session_id: str | None,
        answered: frozenset[str] = frozenset(),
    ) -> PartResult:
        clock = _Clock()
        result = PartResult(text=part.text)
        candidates: list[Candidate] = []
        rationale = ""
        confidence = 0.0
        picker_confidence: float | None = None
        picked_id: str | None = None
        final_id: str | None = None

        with clock.stage("rules_ms"):
            rule = match_rule(part.text, self._rules) if part.text else None
        if rule is not None:
            result.deterministic, result.rule_id = True, rule.id
            with clock.stage("pg_ms"):
                block = self._a.store.get_block(rule.redirect_to)
            if block is not None and block.get("kind") == "redirect":
                result.abstained, confidence = False, 1.0
                result.match = self._match(block, 1.0, [])
        elif part.text:
            candidates, blocks = self._candidates(query.retrieval, context_id, retriever_name, clock)
            if candidates:
                with clock.stage("pick_ms"):
                    pick = self._pick(part.text, candidates, query.context)
                rationale, confidence = pick.rationale, _safe_confidence(pick.confidence)
                picked_id, picker_confidence = pick.block_id, confidence
                bare_ids = None
                if query.part0_carry:

                    def bare_ids() -> set[str]:
                        bare, _ = self._candidates(part.text, context_id, retriever_name, clock)
                        return {c.block_id for c in bare}

                final_id = self._guarded(
                    picked_id, candidates, blocks, context_id, part.text, retriever_name, answered, bare_ids
                )
                if final_id is not None and confidence >= self._s.match_confidence_threshold:
                    with clock.stage("pg_ms"):
                        children = self._children(final_id)
                    result.abstained = False
                    result.match = self._match(blocks[final_id], confidence, children)
                    if final_id != picked_id:
                        result.guard_swapped, result.picked_block_id = True, picked_id
                    floor = getattr(self._s, f"low_retrieval_floor_{retriever_name}", 0.0)
                    score = next(c.score for c in candidates if c.block_id == final_id)
                    result.low_retrieval_support = score < floor
                    result.alternatives = [
                        {"block_id": c.block_id, "topic": blocks[c.block_id].get("topic"), "score": c.score}
                        for c in candidates
                        if c.block_id != final_id
                    ]
        result.timings = clock.timings(split_ms)
        self._log(
            question,
            index,
            retriever_name,
            result,
            candidates,
            confidence,
            rationale,
            mode,
            session_id,
            picked_id,
            final_id,
            picker_confidence,
        )
        return result

    def _guarded(
        self,
        picked_id: str | None,
        candidates: list[Candidate],
        blocks: dict[str, dict[str, Any]],
        context_id: str | None,
        text: str,
        retriever_name: str,
        answered: frozenset[str] = frozenset(),
        bare_ids: Callable[[], set[str]] | None = None,
    ) -> str | None:
        """Guard 1 leaves a child alone when the question is asked in its parent's context: a follow-up of the
        parent (`context_id`) or a parent answered by an earlier part of the same question (`answered`).

        For a first part searched with a carried topic (TOPIC_CARRY_PART0), `bare_ids` returns the candidates
        of the uncarried part; it is called only when guard 1 would swap, and guard 1 does not swap to a
        parent that only the carry brought in (SIM-A S-19, Azure re-run 3)."""
        if picked_id is None:
            return None
        scores = {c.block_id: c.score for c in candidates}
        picked_id = self._topic_tiebreak(picked_id, scores, blocks, text)
        block = blocks[picked_id]
        parent_id = block.get("parent_id")
        child_margin = getattr(self._s, f"child_over_parent_margin_{retriever_name}", 0.0)
        if (
            block.get("kind") == "if_pressed"
            and not context_id
            and parent_id not in answered
            and parent_id in scores
            and scores[picked_id] - scores[parent_id] < child_margin
            and not self._carry_only(parent_id, bare_ids)
        ):
            picked_id = parent_id
        if self._s.min_retrieval_score > 0 and scores[picked_id] < self._s.min_retrieval_score:
            return None
        margin = getattr(self._s, f"family_margin_{retriever_name}", 0.0)
        if margin > 0:
            family: dict[str, float] = {}
            for block_id, score in scores.items():
                key = family_id(block_id)
                family[key] = max(family.get(key, 0.0), score)
            own = family[family_id(picked_id)]
            others = [s for k, s in family.items() if k != family_id(picked_id)]
            if others and own - max(others) < margin:
                return None
        return picked_id

    def _carry_only(self, parent_id: str, bare_ids: Callable[[], set[str]] | None) -> bool:
        if bare_ids is None:
            return False
        try:
            only = parent_id not in bare_ids()
        except Exception as exc:  # noqa: BLE001 - the check failed: guard 1 swaps as without it
            trace.get_current_span().add_event("carry_guard_check_failed", {"error.type": type(exc).__name__})
            return False
        trace.get_current_span().set_attribute("podium.carry_only_parent", only)
        return only

    def _topic_tiebreak(
        self, picked_id: str, scores: dict[str, float], blocks: dict[str, dict[str, Any]], text: str
    ) -> str:
        picked = blocks[picked_id]
        named = topic_concepts(text, self._synonyms, synonyms_only=True)
        if picked.get("kind") != "focus_question" or not named or topic_matches(picked.get("topic"), named):
            return picked_id
        concepts = topic_concepts(text, self._synonyms)

        def covered(block: dict[str, Any]) -> int:
            body = " ".join([block.get("topic") or "", block.get("question") or "", *block["answer_bullets"]])
            return coverage(body, concepts)

        window = self._s.topic_score_window
        matching = [
            (-score, block_id)
            for block_id, score in scores.items()
            if blocks[block_id].get("kind") == "focus_question"
            and score >= scores[picked_id] - window
            and topic_matches(blocks[block_id].get("topic"), named)
            and covered(blocks[block_id]) >= covered(picked)
        ]
        return min(matching)[1] if matching else picked_id

    def _candidates(
        self, text: str, context_id: str | None, retriever_name: str, clock: _Clock
    ) -> tuple[list[Candidate], dict[str, dict[str, Any]]]:
        k = self._s.candidate_top_k
        with clock.stage("embed_ms"):
            vector = self._a.embedder.embed([text])[0]
        with clock.stage("search_ms"):
            hits = self._a.retriever(retriever_name).search(
                text, k * FETCH_FACTOR, SearchContext(context_id), query_vector=vector
            )
        best: dict[str, float] = {}
        for h in hits:
            best[h.block_id] = max(best.get(h.block_id, 0.0), _safe_confidence(h.score))
        with clock.stage("pg_ms"):
            if context_id:
                for child_id in self._children_ids(context_id):
                    best.setdefault(child_id, 0.0)
            ranked = sorted(best.items(), key=lambda kv: (-kv[1], kv[0]))
            candidates: list[Candidate] = []
            blocks: dict[str, dict[str, Any]] = {}
            for block_id, score in ranked:
                if len(candidates) == k:
                    break
                block = self._a.store.get_block(block_id)
                if block is None or block.get("kind") == "placemat":
                    continue
                candidates.append(block_to_candidate(block, round(score, 6)))
                blocks[block_id] = block
        return candidates, blocks

    def _pick(self, text: str, candidates: list[Candidate], context: str | None = None) -> PickResult:
        pick = self._a.picker.pick(text, candidates, context=context)
        if pick.block_id is None and pick.rationale == PICK_CALL_FAILED and _in_guess.get():
            raise _GuessPickFailed
        if pick.block_id is not None and pick.block_id not in {c.block_id for c in candidates}:
            return PickResult(None, 0.0, "picker chose an id outside the candidate set")
        return pick

    def _children_ids(self, block_id: str) -> list[str]:
        return [c["id"] for c in self._a.store.list_blocks(kind="if_pressed") if c["parent_id"] == block_id]

    def _children(self, block_id: str) -> list[dict[str, Any]]:
        return [
            {"block_id": c["id"], "trigger": c["trigger"]}
            for c in self._a.store.list_blocks(kind="if_pressed")
            if c["parent_id"] == block_id
        ]

    @staticmethod
    def _match(
        block: Mapping[str, Any], confidence: float, if_pressed: list[dict[str, Any]]
    ) -> dict[str, Any]:
        return {
            "block_id": block["id"],
            "kind": block["kind"],
            "topic": block.get("topic"),
            "speaker": block.get("speaker"),
            "question": block.get("question"),
            "approved_answer": list(block.get("answer_bullets", [])),
            "if_pressed": if_pressed,
            "pages": list(block.get("pages", [])),
            "regions": [dict(r) for r in block.get("regions", [])],
            "placemat_ref": block.get("placemat_ref"),
            "confidence": round(confidence, 4),
        }

    def _log(
        self,
        question: str,
        index: int,
        retriever_name: str,
        result: PartResult,
        candidates: list[Candidate],
        confidence: float,
        rationale: str,
        mode: str,
        session_id: str | None,
        picked_id: str | None = None,
        final_id: str | None = None,
        picker_confidence: float | None = None,
    ) -> None:
        # Per candidate: `picked` = the model's choice, `final` = the block after the guards (set even
        # when the part then abstains), `picker_confidence` on the picked entry. With `score` (the swapped
        # block's score on the final entry) and `confidence` (effective), a swap is auditable from IDs and
        # numbers alone, without a schema change.
        entries = []
        for c in candidates:
            entry: dict[str, Any] = {
                "block_id": c.block_id,
                "score": c.score,
                "picked": c.block_id == picked_id,
                "final": c.block_id == final_id,
            }
            if c.block_id == picked_id and picker_confidence is not None:
                entry["picker_confidence"] = round(picker_confidence, 4)
            entries.append(entry)
        record = {
            "ts": datetime.now(UTC).isoformat(),
            "mode": mode,
            "session_id": session_id,
            "question": question,
            "sub_index": index,
            "retriever": retriever_name,
            "result_block_id": result.match["block_id"] if result.match else None,
            "abstained": result.abstained,
            "rule_id": result.rule_id,
            "confidence": round(confidence, 4),
            "candidates": entries,
            "timings": result.timings,
        }
        _write_match_log(self._a.store, record)
        if rationale:
            log.debug("pick rationale", extra={"sub_index": index, "rationale": rationale})
