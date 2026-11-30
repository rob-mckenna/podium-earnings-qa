"""Tell an analyst question from grading feedback (#161, #165).

The server looks up every analyst question itself, so it must not look up a reaction such as "Thanks, that's
helpful." or "You didn't mention the range.", and must not send that feedback to the retrieval core either: an
IR keyword in it ("You're leaving out the range.") would redirect the whole turn (#165 B1). Each sentence is
checked on its own; only the question sentences are looked up.

A sentence is feedback when it is an acknowledgement (`split_rules.ACKNOWLEDGEMENTS`), a bare reaction
("Really?"), hindsight ("Would have liked more ...", "... next time", "Update noted."), or opens as a
statement about the answer ("You ...", "That's ...", "Does not ...") without an interrogative clause and
without naming a collateral topic other than the current block's (`topic_mentions`). Anything else is a
question: when unsure, the sentence is looked up, because a missed question leaves the previous answer on
screen. Text only: nothing
here is logged.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from app.retrieval.split_rules import ACKNOWLEDGEMENTS, SENTENCE
from app.retrieval.topic import GENERIC_TOPIC_WORDS, topic_mentions

_FILLERS = re.compile(
    r"^(?:(?:and|so|now|then|also|okay|ok|great|good|thanks|thank\s+you|right|well|but|sorry|hmm|look"
    r"|moving\s+on|just\s+to\s+clarify|just)\b[\s,.!:;-]*)+",
    re.IGNORECASE,
)
_ASK = (
    r"(?:what(?:'s)?|how|why|when|where|which|who|can|could|would|will|do|does|did|is|are|should|has|have"
    r"|any|walk|talk|help|give|tell|comment|update|share)\b"
)
_ASKS = re.compile(rf"^{_ASK}", re.IGNORECASE)
# "Does not quite address ...", "Is not ...": a negated auxiliary opens a statement, not a question.
_NEGATED = re.compile(
    r"^(?:do|does|did|is|are|was|were|has|have|can|could|would|should)\s+not\b", re.IGNORECASE
)
# An interrogative clause after a comma ("You covered the range, but how does that ...?"); 3+ words after the
# interrogative, so a tag ("..., is it?", "..., did you?") is not one.
_ASK_CLAUSE = re.compile(rf"[,;:\u2014-]\s*(?:and\s+|but\s+|so\s+)?{_ASK}(?:\W+\w+){{3,}}", re.IGNORECASE)
_REACTION = re.compile(
    r"^(?:really|right|seriously|sure|oh|no|yes|is\s+that\s+(?:right|so|it|all|true)|are\s+you\s+sure)$",
    re.IGNORECASE,
)
_HINDSIGHT = re.compile(
    r"\b(?:would|could|should|might)(?:\s+not|n't)?\s+have\b|\b(?:would|could|should)'ve\b|\bnext\s+time\b"
    r"|^\w+(?:\s+\w+)?\s+(?:noted|taken)$",
    re.IGNORECASE,
)
_FEEDBACK_START = re.compile(
    r"^(?:you|you're|you've|you'd|your|that|that's|this|it|it's|there's|i\s+think|i\s+thought|i\s+was\s+hoping"
    r"|i\s+didn't|i'd\s+have|i\s+would\s+have|i'm\s+not\s+sure|not|no|nice|fair|noted|interesting|appreciate"
    r"|appreciated|helpful|clear|glad|solid|sounds|makes\s+sense|got\s+it|good\s+answer|great\s+answer"
    r"|(?:doesn't|didn't|don't|isn't|wasn't|aren't|hasn't|haven't))\b",
    re.IGNORECASE,
)


def _is_acknowledgement(sentence: str) -> bool:
    pieces = sentence.lower().split(",")
    return all(re.sub(r"[.!]+$", "", p.strip()).strip() in ACKNOWLEDGEMENTS for p in pieces)


def _names_other_topic(
    text: str, vocabulary: frozenset[str], synonyms: Sequence[Sequence[str]], current_topic: str | None
) -> bool:
    named = {t.lower() for t in topic_mentions(text, vocabulary, synonyms)} - GENERIC_TOPIC_WORDS
    if current_topic:
        named -= {t.lower() for t in topic_mentions(current_topic, vocabulary, synonyms)}
        named -= set(re.findall(r"[a-z0-9]+", current_topic.lower()))
    return bool(named)


def is_question(
    sentence: str,
    vocabulary: frozenset[str] = frozenset(),
    synonyms: Sequence[Sequence[str]] = (),
    current_topic: str | None = None,
) -> bool:
    text = sentence.strip().replace("\u2019", "'")
    if not text or _is_acknowledgement(text):
        return False
    body = _FILLERS.sub("", text).strip()
    bare = body.rstrip(".?!").strip()
    if not bare:
        return False
    if _REACTION.match(bare):
        return False
    if not text.endswith("?") and _HINDSIGHT.search(bare):
        return False
    if _ASKS.match(body) and not _NEGATED.match(body):
        return True
    if _ASK_CLAUSE.search(body):
        return True
    if _FEEDBACK_START.match(body) or _NEGATED.match(body):
        return _names_other_topic(body, vocabulary, synonyms, current_topic)
    return True  # unsure: look it up rather than leave the previous answer on screen


def question_text(
    text: str,
    vocabulary: frozenset[str] = frozenset(),
    synonyms: Sequence[Sequence[str]] = (),
    current_topic: str | None = None,
) -> str:
    """The question sentences of an analyst turn, in order ("" for a turn that is only feedback)."""
    sentences = [m.group().strip() for m in SENTENCE.finditer(text or "")]
    return " ".join(s for s in sentences if is_question(s, vocabulary, synonyms, current_topic))
