"""Speculative part 0 (M6 latency option D, Rob): guesses of the first part's text, made while the model
splitter runs, and the conservative rule that decides whether a guess's answer may stand in for part 0.

A guess is a span of the normalised question: the question body (from the first sentence that ends with "?",
so pleasantry and preamble sentences such as "Two on medical cost." are left out) and its first clause (up to
the first join `split_rules.QUESTION_JOIN` knows, such as ", and separately, how"). A leading connective or
ordinal ("And", "So,", "First,", "Secondly,") is left out too; every marker but "And" needs a comma.

`same_part` accepts a guess only when it has exactly the real part 0's words, in order. Case, spacing,
punctuation and a leading connective or ordinal may differ; nothing else may. So the picker never sees words
the real part does not have, beyond those connectives (Rai review, PR I).
"""

from __future__ import annotations

import re

from app.models import SubQuestion
from app.retrieval.split_rules import QUESTION_JOIN, SENTENCE

# Only a bare "And" may drop without a comma (as in `split_rules`). Every other marker needs one, so content
# words stay: "First quarter MBR?" keeps "First" and "So far this year, ..." keeps "So" (Rai, PR I).
_LEAD_MARKER = re.compile(
    r"^(?:\s*(?:and\b,?\s+|(?:so|also|then|first|second|firstly|secondly|finally|lastly)\s*,\s*))+",
    re.IGNORECASE,
)


def _without_lead(text: str, start: int) -> tuple[str, int]:
    m = _LEAD_MARKER.match(text)
    return (text[m.end() :], start + m.end()) if m else (text, start)


def canonical(text: str) -> str:
    """The words of `text` without a leading connective or ordinal: lower-case letters and digits only."""
    stripped, _ = _without_lead(text.strip(), 0)
    return "".join(ch.lower() for ch in stripped if ch.isalnum())


def same_part(guess: str, part: str) -> bool:
    key = canonical(part)
    return bool(key) and canonical(guess) == key


def _span(text: str, start: int, end: int) -> SubQuestion | None:
    raw = text[start:end]
    lead = len(raw) - len(raw.lstrip())
    start, end = start + lead, end - (len(raw) - len(raw.rstrip()))
    body, start = _without_lead(text[start:end], start)
    return SubQuestion(body, start, end) if canonical(body) else None


def part0_guesses(text: str) -> list[SubQuestion]:
    """At most two guesses of part 0, as spans of `text`: the first clause, then the whole body (when it
    differs). Empty when there is nothing to guess."""
    sentences = [m for m in SENTENCE.finditer(text) if m.group().strip()]
    if not sentences:
        return []
    first = next((m for m in sentences if m.group().strip().endswith("?")), sentences[0])
    body = _span(text, first.start(), len(text))
    if body is None:
        return []
    sentence_end = body.start + len(text[body.start : first.end()].rstrip())
    join = next(
        (j for j in QUESTION_JOIN.finditer(text, body.start, sentence_end) if j.start() > body.start), None
    )
    clause = _span(text, body.start, join.start() if join else sentence_end)
    guesses = [g for g in (clause, body) if g is not None]
    if len(guesses) == 2 and canonical(guesses[0].text) == canonical(guesses[1].text):
        guesses = guesses[:1]
    return guesses
