"""Question normalisation: strip call filler and line-noise tags before splitting and matching.

See SQUAD_BOOTSTRAP.md 3.4.

Only conversational filler is removed; no question content is ever rewritten. The result is what the splitter
sees, so splitter spans are validated against this text.
"""

from __future__ import annotations

import re

_NOISE_TAG = re.compile(
    r"[\[(]\s*(?:line noise|noise|crosstalk|inaudible|static|background noise|laughter|pause)\s*[\])]",
    re.IGNORECASE,
)
_FILLER_PHRASES = (
    r"(?:thanks?|thank you)(?: so much| very much)?,? (?:for taking|for letting me ask)"
    r"(?: (?:the|my|our) (?:question|questions))?",
    r"good (?:morning|afternoon|evening)(?: everyone| all)?",
    r"great,? thank(?:s| you)(?: so much)?",
    r"appreciate it",
    r"hi(?: there| everyone| all)?",
    r"hello(?: everyone| all)?",
    r"thank(?:s| you)(?: so much| very much)?",
    r"a couple (?:of (?:questions|ones) )?from me",
    r"(?:two|three|a few|a couple of) quick (?:ones|questions)",
    r"just (?:a |one |two |three )?(?:quick )?questions?",
)
_LEADING_FILLER = re.compile(
    rf"(?:(?<=^)|(?<=[.!?]\s)|(?<=[.!?]))\s*(?:{'|'.join(_FILLER_PHRASES)})\b[\s,.:;!\-\u2013\u2014]*",
    re.IGNORECASE,
)
_SPACES = re.compile(r"\s+")


def normalise(text: str) -> str:
    out = _NOISE_TAG.sub(" ", text)
    out = _SPACES.sub(" ", out).strip()
    previous = None
    while previous != out:
        previous = out
        out = _LEADING_FILLER.sub("", out, count=1).strip()
    return out
