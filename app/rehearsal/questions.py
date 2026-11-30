"""Tell an analyst question from grading feedback (#161).

The server looks up every analyst question itself, so it must not look up a reaction such as "Thanks,
that's helpful." or "You didn't mention the range." A sentence is a question when it ends with "?" or opens
(after fillers such as "Okay," or "And") with an interrogative or a request ("Walk us through ..."). Output
transcripts are the model's own punctuated text, so the "?" carries most of the weight; the opening words
cover a question spoken as a request. Text only: nothing here is logged.
"""

from __future__ import annotations

import re

from app.retrieval.split_rules import SENTENCE

_FILLERS = re.compile(
    r"^(?:(?:and|so|now|then|also|okay|ok|great|good|thanks|thank\s+you|right|well|but)\b[\s,.!:;-]*)+",
    re.IGNORECASE,
)
_ASKS = re.compile(
    r"^(?:what(?:'s)?|how|why|when|where|which|who|can|could|would|will|do|does|did|is|are|should|has|have"
    r"|any|walk|talk|help|give|tell|comment|update|share)\b",
    re.IGNORECASE,
)


def is_question(sentence: str) -> bool:
    text = sentence.strip().replace("\u2019", "'")
    if not text:
        return False
    return text.endswith("?") or bool(_ASKS.match(_FILLERS.sub("", text)))


def asks_question(text: str) -> bool:
    """True when any sentence of the analyst's turn is a question (feedback-only turns are False)."""
    return any(is_question(m.group()) for m in SENTENCE.finditer(text or ""))
