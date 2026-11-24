"""Mock LLM-role adapters: picker, splitter, grader, coach, key-point extractor (SQUAD_BOOTSTRAP.md 3.9).

Deterministic and offline. The mock grader uses keyword overlap only; the deterministic figure check
(`app/practice/figures.py`) is M4 and will be layered on top of both the mock and the Azure grader.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path

from app.models import Candidate, CoachTip, KeyPoint, PickResult, PointVerdict, SubQuestion

_SENTENCE = re.compile(r".+?(?:[.?!]+(?=\s|$)|$)", re.DOTALL)
_QUESTION_JOIN = re.compile(
    r"\s*[,;]?\s*\b(?:and\s+(?:also|then|separately|second(?:ly)?|finally)|and|also"
    r"|then|separately|second(?:ly)?|finally)\b,?\s+"
    r"(?=(?:what(?:'s)?|how|can|could|will|do|does|are|is|why|when|where|talk|comment)\b)",
    re.IGNORECASE,
)


class MockPicker:
    """Top candidate; confidence is its retrieval score, lifted when it clearly beats the runner-up.
    `context` is accepted and ignored, so mock results do not depend on it."""

    def pick(
        self, question: str, candidates: Sequence[Candidate], *, context: str | None = None
    ) -> PickResult:
        if not candidates:
            return PickResult(None, 0.0, "no candidates")
        ranked = sorted(candidates, key=lambda c: (-c.score, c.block_id))
        best = ranked[0]
        runner_up = ranked[1].score if len(ranked) > 1 else 0.0
        confidence = best.score
        if best.score >= 0.5 and best.score - runner_up >= 0.1:
            confidence = min(1.0, best.score + 0.2)  # clear lexical winner: mimic a confident model
        return PickResult(best.block_id, round(confidence, 4), "mock: top candidate")


class MockSplitter:
    """Heuristic splitter: sentence boundaries, then ', and <interrogative>' joins. Spans are substrings."""

    def split(self, text: str) -> list[SubQuestion]:
        parts: list[SubQuestion] = []
        for m in _SENTENCE.finditer(text):
            sentence = m.group()
            if not sentence.strip().endswith("?"):
                continue
            base = m.start()
            bounds = [0]
            for join in _QUESTION_JOIN.finditer(sentence):
                bounds += [join.start(), join.end()]
            bounds.append(len(sentence))
            for lo, hi in zip(bounds[::2], bounds[1::2], strict=True):
                raw = sentence[lo:hi]
                lead = len(raw) - len(raw.lstrip())
                trail = len(raw) - len(raw.rstrip())
                if raw.strip():
                    start, end = base + lo + lead, base + hi - trail
                    parts.append(SubQuestion(text[start:end], start, end))

        if parts:
            return parts
        stripped = text.strip()
        if not stripped:
            return []
        start = text.index(stripped)
        return [SubQuestion(stripped, start, start + len(stripped))]


class MockCoach:
    """Templated AI coaching: names the gap by topic and page only. No key-point wording, no figures."""

    def coach(
        self,
        block_id: str,
        verdicts: Sequence[PointVerdict],
        key_points: Sequence[KeyPoint] = (),
        pages: Sequence[int] = (),
        topic: str | None = None,
    ) -> list[CoachTip]:
        cite: dict[str, object] = {"block_id": block_id}
        where = "the approved answer"
        if pages:
            cite["page"] = pages[0]
            where += f" on page {pages[0]}"
        subject = topic or "this question"
        actions = {
            "missing": f"You left out a key point on {subject}. Review {where}.",
            "incorrect": f"Something you said on {subject} does not match {where}. Check it there.",
            "partial": f"Be more specific on {subject}. Review {where}.",
        }
        kinds = dict.fromkeys(v.verdict for v in verdicts if v.verdict in actions)
        return [CoachTip(tip=actions[kind], cites=(cite,)) for kind in kinds]


class MockKeyPointExtractor:
    """Uses the labelled reference in data/focus_questions.json; falls back to one point per bullet."""

    def __init__(self, data_dir: Path) -> None:
        self._path = data_dir / "focus_questions.json"
        self._reference: dict[str, list[KeyPoint]] | None = None

    def _load(self) -> dict[str, list[KeyPoint]]:
        if self._reference is None:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            self._reference = {
                fq["id"]: [
                    KeyPoint(
                        id=kp["id"],
                        text=kp["text"],
                        required=kp.get("required", True),
                        figures=tuple(kp.get("figures", [])),
                        source="reference",
                    )
                    for kp in fq.get("key_points", [])
                ]
                for fq in data.get("focus_questions", [])
            }
        return self._reference

    def extract(self, block_id: str, answer_bullets: Sequence[str]) -> list[KeyPoint]:
        reference = self._load().get(block_id)
        if reference:
            return list(reference)
        return [KeyPoint(f"{block_id}-KP{i}", b) for i, b in enumerate(answer_bullets, start=1)]
