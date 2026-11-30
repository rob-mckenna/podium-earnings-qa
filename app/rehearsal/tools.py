"""Backend tools of the rehearsal voice session (SQUAD_BOOTSTRAP.md 3.6).

`doc_search` goes through the retrieval core and `grade_answer` through the guarded grader (3.5). Both return
a compact result for the model and events for the browser. Everything is read from PostgreSQL by block ID, so
the model never sees internal-only text, and the figures panel shows the approved block, never what was said.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.models import KeyPoint, PointVerdict, VoiceEvent
from app.practice.coaching import coach_with_guard
from app.practice.figures import extract_figures
from app.practice.flashcards import build_scorecard
from app.practice.grading import grade_answer as run_grader

TOOL_SPECS: list[dict[str, Any]] = [
    {
        "type": "function",
        "name": "doc_search",
        "description": (
            "Find the block ID for the question you just asked. "
            "Returns block IDs, topics and follow-up triggers only."
        ),
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "The question text."}},
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "grade_answer",
        "description": "Grade the executive's last answer against the approved key points of a block.",
        "parameters": {
            "type": "object",
            "properties": {
                "block_id": {"type": "string", "description": "A block ID returned by doc_search."},
                "transcript": {"type": "string", "description": "Ignored; the app uses the captured speech."},
            },
            "required": ["block_id"],
            "additionalProperties": False,
        },
    },
]

_ANSWER_KINDS = ("focus_question", "if_pressed")


@dataclass
class ToolResult:
    output: dict[str, Any]
    events: list[VoiceEvent] = field(default_factory=list)


class RehearsalTools:
    def __init__(
        self, core: Any, adapters: Any, session_id: str, coaching_figure_policy: str = "approved_only"
    ) -> None:
        self._core = core
        self._a = adapters
        self._coaching_figure_policy = coaching_figure_policy
        self._session_id = session_id
        self.candidate_ids: set[str] = set()
        self.current_block: str | None = None
        self._derived: dict[str, list[KeyPoint]] = {}

    def _follow_ups(self, block_id: str) -> list[dict[str, str]]:
        """Triggers of the block's "if pressed" children: question text for the analyst, never answers."""
        children = [c for c in self._a.store.list_blocks(kind="if_pressed") if c.get("parent_id") == block_id]
        return [{"block_id": c["id"], "trigger": c["trigger"]} for c in children if c.get("trigger")]

    def doc_search(self, query: str) -> ToolResult:
        result = self._core.ask(query, self.current_block, mode="rehearsal", session_id=self._session_id)
        matches: list[dict[str, Any]] = []
        for part in result.parts:
            m = part.match
            if part.abstained or not m or m["kind"] not in _ANSWER_KINDS:
                continue
            if any(x["block_id"] == m["block_id"] for x in matches):
                continue
            matches.append(
                {
                    "block_id": m["block_id"],
                    "topic": m["topic"],
                    "if_pressed": self._follow_ups(m["block_id"]),
                }
            )
        if not matches:
            # #158: replace the previous question's panel with a "no approved answer" state, never leave it.
            no_answer = VoiceEvent(
                "figures.panel",
                {"block_id": None, "abstained": True, "bullets": [], "figures": [], "pages": []},
            )
            return ToolResult({"abstained": True, "matches": []}, [no_answer])
        self.candidate_ids.update(m["block_id"] for m in matches)
        panel = self.select(matches[0]["block_id"])
        return ToolResult({"abstained": False, "matches": matches}, panel.events)

    def select(self, block_id: str) -> ToolResult:
        """Make an approved block the current one (the mock persona already knows the block it asks about)."""
        event = self.panel(block_id)
        if event is None:
            return ToolResult({"error": "unknown_block"})
        self.candidate_ids.add(block_id)
        self.current_block = block_id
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
