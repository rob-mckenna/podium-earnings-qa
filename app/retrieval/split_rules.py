"""Heuristic split (SQUAD_BOOTSTRAP.md 3.4: "heuristics; chat model JSON splitter when ambiguous").

`single_question` recognises an utterance that is plainly one question, so the core can skip the chat-model
splitter for it. Anything that might hold two questions returns None and still goes to the model: more than
one "?", text after the question, a second interrogative, a conjunction joining clauses (", and", "and is",
"or does", "and any", ...), ";", or a multi-question cue ("two", "first,", "separately", "also", ...). The
part kept is the question sentence without the pleasantries before it (and without a leading "And"),
exactly what `MockSplitter` returns, so mock results are unchanged.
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
_MULTI_CUE = re.compile(
    r";|\b(?:two|couple|another|separately|also|finally|lastly|secondly)\b|\b(?:first|second)\s*,",
    re.IGNORECASE,
)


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
    joins = list(QUESTION_JOIN.finditer(question))
    if joins and joins[0].start() == 0:  # a leading "And what ..." links to the previous turn, not a 2nd part
        start += joins[0].end()
        question = question[joins[0].end() :]
        joins = joins[1:]
    if joins or len(_WH.findall(question)) > 1 or _CONJOINED.search(question):
        return None
    return SubQuestion(question, start, start + len(question))
