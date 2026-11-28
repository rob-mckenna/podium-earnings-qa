"""Heuristic split (SQUAD_BOOTSTRAP.md 3.4: "heuristics; chat model JSON splitter when ambiguous").

`single_question` recognises an utterance that is plainly one question, so the core can skip the chat-model
splitter for it. Anything that might hold two questions returns None and still goes to the model: more than
one "?", text after the question, a second interrogative, a conjunction joining clauses (", and", "and is",
"or does", "and any", ...), ";", a multi-question cue ("two", "first,", "separately", "also", ...), an earlier
sentence that is not a bare acknowledgement ("Talk about Medicaid.", "On Europe.", or a question that
speech-to-text ended with "."), or comma-joined questions ("Is MBR improving, is utilization slowing?").
Only the acknowledgements in `ACKNOWLEDGEMENTS` are dropped, so the rule never drops content (#106 B1). The
part kept is the question sentence without them (and without a leading "And"), exactly what `MockSplitter`
returns, so mock results are unchanged.
"""

from __future__ import annotations

import re

from app.models import SubQuestion

SENTENCE = re.compile(r".+?(?:[.?!]+(?=\s|$)|$)", re.DOTALL)
QUESTION_JOIN = re.compile(
    r"\s*[,;]?\s*\b(?:and\s+(?:also|then|separately|second(?:ly)?|finally)|and|also"
    r"|then|separately|second(?:ly)?|finally)\b,?\s+"
    r"(?=(?:what(?:'s)?|how|can|could|will|do|does|are|is|why|when|where|talk|comment)\b)",
    re.IGNORECASE,
)
_WH = re.compile(r"\b(?:what|how|why|when|where|which|who)\b", re.IGNORECASE)
_CONJOINED = re.compile(
    r",\s*(?:and|or|but|plus)\b|\b(?:and|or|plus)\s+(?:is|are|was|were|do|does|did|can|could|will|would"
    r"|should|has|have|what|how|why|when|where|which|who|any|anything)\b",
    re.IGNORECASE,
)
_AUX = r"(?:is|are|was|were|do|does|did|can|could|will|would|should|has|have|had)"
_COMMA_JOINED = re.compile(rf"^{_AUX}\b.*,\s*{_AUX}\b", re.IGNORECASE)
# Content-free acknowledgements allowed before the question; any other earlier sentence goes to the model.
ACKNOWLEDGEMENTS = frozenset(
    {
        "ok",
        "okay",
        "thanks",
        "thank you",
        "great",
        "got it",
        "understood",
        "fair enough",
        "makes sense",
        "that makes sense",
        "helpful",
        "very helpful",
        "that's helpful",
        "that's very helpful",
        "that's great",
        "perfect",
        "thanks for taking my question",
        "thanks for taking the question",
    }
)
_MULTI_CUE = re.compile(
    r";|\b(?:two|couple|another|separately|also|finally|lastly|secondly)\b|\b(?:first|second)\s*,",
    re.IGNORECASE,
)


def _is_acknowledgement(sentence: str) -> bool:
    """True when every comma-separated piece of `sentence` is in ACKNOWLEDGEMENTS ("Okay, thanks.")."""
    pieces = sentence.lower().replace("\u2019", "'").split(",")
    return all(re.sub(r"[.!]+$", "", piece.strip()).strip() in ACKNOWLEDGEMENTS for piece in pieces)


def single_question(text: str) -> SubQuestion | None:
    """The one question in `text` as a span of it, or None when the utterance is not plainly one question."""
    sentences = [m for m in SENTENCE.finditer(text) if m.group().strip()]
    if not sentences or text.count("?") != 1:
        return None
    last = sentences[-1]
    start = last.start() + (len(last.group()) - len(last.group().lstrip()))
    question = last.group().strip()
    if not question.endswith("?") or _MULTI_CUE.search(text):
        return None
    if not all(_is_acknowledgement(s.group()) for s in sentences[:-1]):
        return None
    joins = list(QUESTION_JOIN.finditer(question))
    if joins and joins[0].start() == 0:  # a leading "And what ..." links to the previous turn, not a 2nd part
        start += joins[0].end()
        question = question[joins[0].end() :]
        joins = joins[1:]
    if (
        joins
        or len(_WH.findall(question)) > 1
        or _CONJOINED.search(question)
        or _COMMA_JOINED.search(question)
    ):
        return None
    return SubQuestion(question, start, start + len(question))
