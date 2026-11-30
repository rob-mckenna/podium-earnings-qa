"""Backend tools of the rehearsal voice session (SQUAD_BOOTSTRAP.md 3.6).

`analyst_question` is run by the server on each analyst question transcript (#161, option B): it goes
through the retrieval core and makes the matched block current, or abstains. The model has no lookup tool any
more; its only tool is `grade_answer`, which goes through the guarded grader (3.5). Results are a compact dict
plus events for the browser. Everything is read from PostgreSQL by block ID, so the model never sees
internal-only text, and the figures panel shows the approved block, never what was said.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from opentelemetry import trace

from app.models import KeyPoint, PointVerdict, VoiceEvent
from app.practice.coaching import coach_with_guard
from app.practice.figures import extract_figures
from app.practice.flashcards import build_scorecard
from app.practice.grading import grade_answer as run_grader
from app.rehearsal import questions
from app.retrieval.topic import topic_vocabulary

TOOL_SPECS: list[dict[str, Any]] = [
    {
        "type": "function",
        "name": "grade_answer",
        "description": (
            "Grade the executive's last answer. The app knows which question was answered and uses the "
            "captured speech."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "block_id": {
                    "type": "string",
                    "description": "Ignored; the app grades the current question.",
                },
            },
            "required": [],
            "additionalProperties": False,
        },
    },
]

_ANSWER_KINDS = ("focus_question", "if_pressed")
NO_ANSWER_PANEL: dict[str, Any] = {
    "block_id": None,
    "abstained": True,
    "bullets": [],
    "figures": [],
    "pages": [],
}
_tracer = trace.get_tracer("podium.rehearsal")


@dataclass
class ToolResult:
    output: dict[str, Any]
    events: list[VoiceEvent] = field(default_factory=list)


class RehearsalTools:
    def __init__(
        self,
        core: Any,
        adapters: Any,
        session_id: str,
        coaching_figure_policy: str = "approved_only",
        synonyms: Sequence[Sequence[str]] = (),
    ) -> None:
        self._core = core
        self._a = adapters
        self._coaching_figure_policy = coaching_figure_policy
        self._session_id = session_id
        self._synonyms = synonyms
        self._vocabulary: frozenset[str] | None = None
        self.candidate_ids: set[str] = set()
        self.current_block: str | None = None  # the block on screen, None after an abstain (nothing to grade)
        self._context: str | None = None  # the last matched block: retrieval context for a follow-up
        self._derived: dict[str, list[KeyPoint]] = {}

    def question_text(self, text: str) -> str:
        """The question sentences of an analyst turn ("" for feedback only), judged against the current
        block."""
        if self._vocabulary is None:
            topics = [b.get("topic") for b in self._a.store.list_blocks(kind="focus_question")]
            self._vocabulary = topic_vocabulary(topics)
        current = self._a.store.get_block(self.current_block) if self.current_block else None
        topic = current.get("topic") if current else None
        return questions.question_text(text, self._vocabulary, self._synonyms, topic)

    def analyst_question(self, text: str) -> ToolResult | None:
        """#161: look up the question in an analyst turn and make its block current. None for a turn with no
        question (grading feedback or a bare pushback): no lookup, and the panel stays. Only the question
        sentences reach the retrieval core, so feedback text cannot trigger an IR rule (#165 B1). Rob's
        decision (b): the first question decides the panel and the grading block. A question that matches the
        current block is a pushback, not a new question, and is skipped; the first other question shows its
        block, or "No approved answer" when it has none (decision c), even if a later question matches. A turn
        of pushbacks only shows the current block again."""
        asked = self.question_text(text)
        if not asked:
            return None
        with _tracer.start_as_current_span("rehearsal.analyst_question") as span:
            try:
                result = self._core.ask(
                    asked, self.current_block or self._context, mode="rehearsal", session_id=self._session_id
                )
                parts = list(result.parts)
            except Exception as exc:  # noqa: BLE001 - a failed lookup abstains; it never keeps the old panel
                span.set_attribute("error.type", type(exc).__name__)
                parts = []
            blocks = [
                None
                if p.abstained or not p.match or p.match.get("kind") not in _ANSWER_KINDS
                else p.match["block_id"]
                for p in parts
            ]
            first = next((b for b in blocks if b is None or b != self.current_block), self.current_block)
            chosen = first if parts else None
            span.set_attribute("podium.abstained", chosen is None)
            if chosen is not None:
                shown = self.select(chosen)
                if shown.events:
                    topic = shown.events[0].data.get("topic")
                    return ToolResult({"abstained": False, "block_id": chosen, "topic": topic}, shown.events)
            # #158: replace the previous question's panel with a "no approved answer" state, never leave it.
            self.current_block = None
            return ToolResult(
                {"abstained": True, "block_id": None, "topic": None},
                [VoiceEvent("figures.panel", dict(NO_ANSWER_PANEL))],
            )

    def select(self, block_id: str) -> ToolResult:
        """Make an approved block the current one (the mock persona already knows the block it asks about)."""
        event = self.panel(block_id)
        if event is None:
            return ToolResult({"error": "unknown_block"})
        self.candidate_ids.add(block_id)
        self.current_block = self._context = block_id
        return ToolResult({"block_id": block_id}, [event])

    def panel(self, block_id: str) -> VoiceEvent | None:
        """`figures.panel`: the approved bullets and the figures in them, from PostgreSQL."""
        block = self._a.store.get_block(block_id)
        if block is None or block.get("kind") not in _ANSWER_KINDS:
            return None
        bullets = list(block.get("answer_bullets") or [])
        figures: list[dict[str, Any]] = []
        for i, bullet in enumerate(bullets):
            for f in extract_figures(bullet):
                if not any(x["text"] == f.text for x in figures):
                    figures.append({"text": f.text, "kind": f.kind, "bullet": i})
        return VoiceEvent(
            "figures.panel",
            {
                "block_id": block_id,
                "kind": block["kind"],
                "topic": block.get("topic"),
                "question": block.get("question"),
                "trigger": block.get("trigger"),
                "speaker": block.get("speaker"),
                "bullets": bullets,
                "figures": figures,
                "pages": list(block.get("pages") or []),
            },
        )

    def _key_points(self, block: dict[str, Any]) -> list[KeyPoint]:
        stored = self._a.store.list_key_points(block["id"])
        if stored or block.get("kind") != "if_pressed":
            return stored
        # Follow-ups carry no stored key points: derive them from the approved bullets (not persisted).
        if block["id"] not in self._derived:
            self._derived[block["id"]] = self._a.keypoints.extract(block["id"], block["answer_bullets"])
        return self._derived[block["id"]]

    def grade_answer(self, block_id: str, transcript: str) -> ToolResult:
        block = self._a.store.get_block(block_id) if block_id in self.candidate_ids else None
        if block is None:
            return ToolResult({"error": "unknown_block"})
        key_points = self._key_points(block)
        if not key_points:
            return ToolResult({"error": "no_key_points"})
        try:
            graded = run_grader(self._a.grader, key_points, transcript)
        except Exception:  # noqa: BLE001 - never return a guessed grade
            return ToolResult({"error": "grading_unavailable"})
        verdicts = [PointVerdict(g.key_point_id, g.verdict, g.evidence_quote) for g in graded]
        coaching = coach_with_guard(self._a.coach, block, verdicts, key_points, self._coaching_figure_policy)
        card = build_scorecard(block, key_points, graded, coaching)
        output = {
            "block_id": block_id,
            "score": card["score"],
            "points": [{"key_point_id": p["key_point_id"], "verdict": p["verdict"]} for p in card["points"]],
        }
        return ToolResult(output, [VoiceEvent("scorecard", card)])
