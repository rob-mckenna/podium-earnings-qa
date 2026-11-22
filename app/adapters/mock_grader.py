"""Mock grader (offline, deterministic): lexical key-point matching plus conservative contradiction cues.

It stands in for the chat model in `MOCK_AZURE=true` runs and is always wrapped by the same guards as the
Azure grader (`app.practice.grading.apply_guards`), which own the figure check and the false-incorrect rule.
It never sees internal-only text: key points and the executive's answer are its only inputs.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.adapters.mock_text import STOPWORDS
from app.models import KeyPoint, PointVerdict
from app.practice.figures import check_figures, normalize_spoken_numbers

DEFAULT_DATA_DIR = Path(__file__).resolve().parents[2] / "data"
COVERED_AT = 0.25
PARTIAL_AT = 0.25
FIGURE_BONUS = 0.6
WRONG_FIGURE_MIN_OVERLAP = 0.5
_SENTENCE = re.compile(r".+?(?:[.?!]+(?=\s|$)|$)", re.DOTALL)
_WORD = re.compile(r"[a-z][a-z'\-]*|\d{4}")
_DATED = re.compile(r"\b(?:in|by|until|through)\s+(?:fiscal\s+)?(20\d\d)\b")
_UNITS = frozenset(["million", "billion", "percent", "time", "dollar"])
_NEGATIONS = frozenset(["no", "not", "never", "without", "none", "nor", "cannot"])
_FILLER = frozenset(["year", "quarter", "fiscal", "um", "uh", "so", "just", "like", "very", "most", "all"])
_IRREGULAR = {
    "administer": "administrat",
    "up": "grow",
    "rose": "grow",
    "grew": "grow",
    "growth": "grow",
    "grown": "grow",
    "bought": "buy",
    "gains": "gain",
}
_ANTONYMS = {
    "flat": {"grow", "increas", "declin", "decreas", "fall", "drop", "shrink", "rise"},
    "grow": {"flat", "declin", "decreas", "fall", "drop", "shrink"},
    "declin": {"grow", "increas", "rise", "flat"},
    "increas": {"declin", "decreas", "fall", "drop", "flat"},
}
_SUFFIXES = ("ies", "ing", "ed", "es", "ship", "ion", "ly", "s")


@dataclass(frozen=True)
class _Sentence:
    start: int
    end: int
    text: str


def _stem(word: str) -> str:
    word = _IRREGULAR.get(word, word)
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            word = word[: -len(suffix)] + ("y" if suffix == "ies" else "")
            break
    if word.endswith("e") and len(word) > 4:
        word = word[:-1]
    return word


@lru_cache(maxsize=4)
def _synonym_pattern(data_dir: str) -> tuple[re.Pattern[str] | None, dict[str, str]]:
    path = Path(data_dir) / "synonyms.json"
    if not path.exists():
        return None, {}
    canonical: dict[str, str] = {}
    for i, group in enumerate(json.loads(path.read_text(encoding="utf-8")).get("groups", [])):
        for term in group.get("terms", []):
            canonical[term.lower()] = f"syn{chr(97 + i // 26)}{chr(97 + i % 26)}"
    terms = sorted(canonical, key=len, reverse=True)
    pattern = re.compile(r"(?<![a-z0-9])(?:" + "|".join(re.escape(t) for t in terms) + r")(?![a-z0-9])")
    return pattern, canonical


class MockGrader:
    def __init__(self, data_dir: Path | None = None) -> None:
        self._pattern, self._canonical = _synonym_pattern(str(data_dir or DEFAULT_DATA_DIR))

    # --- text helpers

    def _prepare(self, text: str) -> str:
        lowered = (
            normalize_spoken_numbers(text)
            .lower()
            .replace("break even", "breakeven")
            .replace("make money", "margin")
        )
        for word, quarter in (("first", "q1"), ("second", "q2"), ("third", "q3"), ("fourth", "q4")):
            lowered = re.sub(rf"\b{word}[ -]quarter\b", quarter, lowered)
        if self._pattern is not None:
            lowered = self._pattern.sub(lambda m: f" {self._canonical[m.group()]} ", lowered)
        return lowered

    def _tokens(self, text: str) -> list[str]:
        out: list[str] = []
        for w in _WORD.findall(self._prepare(text)):
            if w.isdigit() or w in STOPWORDS or w in _FILLER:
                continue
            out.append(w if w in _NEGATIONS or w.endswith("n't") else _stem(w.strip("'-")))
        return out

    @staticmethod
    def _sentences(text: str) -> list[_Sentence]:
        out = []
        for m in _SENTENCE.finditer(text):
            raw = m.group()
            stripped = raw.strip()
            if stripped:
                start = m.start() + raw.index(stripped)
                out.append(_Sentence(start, start + len(stripped), stripped))
        return out

    # --- matching

    def _overlap(self, kp_tokens: set[str], text: str) -> float:
        content = {t for t in kp_tokens if t not in _NEGATIONS and t not in _UNITS and not t.endswith("n't")}
        return len(content & set(self._tokens(text))) / max(len(content), 1)

    def _score(self, kp: KeyPoint, kp_tokens: set[str], text: str) -> float:
        if not kp_tokens:
            return 0.0
        score = self._overlap(kp_tokens, text)
        if kp.figures:
            found = sum(check_figures([f], text).result == "match" for f in kp.figures)
            score += FIGURE_BONUS * found / len(kp.figures)
        return score

    def _best_span(self, kp: KeyPoint, kp_tokens: set[str], answer: str, sentences: list[_Sentence]):
        best_score, best = 0.0, None
        for i in range(len(sentences)):
            for width in (1, 2):
                if i + width > len(sentences):
                    break
                start, end = sentences[i].start, sentences[i + width - 1].end
                score = self._score(kp, kp_tokens, answer[start:end]) - 0.1 * (width - 1)
                if score > best_score + 1e-9:
                    best_score, best = score, (start, end)
        return best_score, best

    def _contradiction(self, kp: KeyPoint, kp_tokens: set[str], sentences: list[_Sentence]) -> str:
        for s in sentences:
            tokens = self._tokens(s.text)
            sentence_tokens = set(tokens)
            shared = (kp_tokens & sentence_tokens) - _NEGATIONS
            if not shared:
                continue
            if self._negation_flip(kp, tokens) or self._antonym(kp_tokens, sentence_tokens, shared):
                return s.text
            if self._year_conflict(kp.text, s.text, shared):
                return s.text
        return ""

    def _negation_flip(self, kp: KeyPoint, sentence_tokens: list[str]) -> bool:
        """KP says 'no X' and the sentence asserts X (or the reverse), within one content word of the cue."""
        kp_tokens = self._tokens(kp.text)
        kp_negated = {t for t in kp_tokens if t in _NEGATIONS or t.endswith("n't")}
        sentence_negated = {t for t in sentence_tokens if t in _NEGATIONS or t.endswith("n't")}

        def heads(tokens: list[str]) -> set[str]:
            out = set()
            for i, t in enumerate(tokens):
                if t in _NEGATIONS or t.endswith("n't"):
                    out.update(tokens[i + 1 : i + 2])
            return out

        if kp_negated and not sentence_negated:
            return bool(heads(kp_tokens) & set(sentence_tokens))
        if sentence_negated and not kp_negated:
            return bool(heads(sentence_tokens) & set(kp_tokens))
        return False

    @staticmethod
    def _antonym(kp_tokens: set[str], sentence_tokens: set[str], shared: set[str]) -> bool:
        for word, opposites in _ANTONYMS.items():
            if (
                word in kp_tokens
                and word not in sentence_tokens
                and opposites & sentence_tokens
                and shared - {word} - opposites
            ):
                return True
        return False

    @staticmethod
    def _year_conflict(kp_text: str, sentence: str, shared: set[str]) -> bool:
        kp_years = set(_DATED.findall(kp_text))
        years = set(_DATED.findall(sentence))
        return bool(kp_years and years and not kp_years & years and shared)

    def grade(self, key_points: Sequence[KeyPoint], answer_text: str) -> list[PointVerdict]:
        sentences = self._sentences(answer_text)
        out: list[PointVerdict] = []
        for kp in key_points:
            kp_tokens = set(self._tokens(kp.text))
            contradiction = self._contradiction(kp, kp_tokens, sentences)
            if contradiction:
                out.append(PointVerdict(kp.id, "incorrect", contradiction))
                continue
            score, span = self._best_span(kp, kp_tokens, answer_text, sentences)
            if span is None or score < PARTIAL_AT:
                out.append(PointVerdict(kp.id, "missing", ""))
                continue
            quote = answer_text[span[0] : span[1]]
            if kp.figures and check_figures(kp.figures, quote).result == "mismatch":
                anchored = any(check_figures([f], quote).result == "match" for f in kp.figures)
                if not anchored and self._overlap(kp_tokens, quote) < WRONG_FIGURE_MIN_OVERLAP:
                    out.append(PointVerdict(kp.id, "missing", ""))
                    continue
            verdict = "covered" if score >= COVERED_AT else "partial"
            out.append(PointVerdict(kp.id, verdict, quote))
        return out
