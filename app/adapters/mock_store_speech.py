"""Mock store (in-memory), mock transcription and the mock fake-voice session."""

from __future__ import annotations

import asyncio
import copy
import threading
from collections.abc import AsyncIterator, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from app.adapters.pg_schema import MATCH_LOG_EVAL_MODE, REFERENCE_TABLES
from app.models import KeyPoint, VoiceEvent

_CLOSED = object()


class InMemoryStore:
    """Approved blocks keyed by ID. Internal-only text is kept apart and returned only on request."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._blocks: dict[str, dict[str, Any]] = {}
        self._internal: dict[str, list[str]] = {}
        self.match_log: list[dict[str, Any]] = []
        self._documents: dict[int, dict[str, Any]] = {}
        self._pdfs: dict[int, bytes] = {}
        self._pages: dict[int, dict[int, dict[str, Any]]] = {}
        self._internal_spans: dict[int, list[dict[str, Any]]] = {}
        self._retrieval_docs: list[dict[str, Any]] = []
        self._reference: dict[str, list[dict[str, Any]]] = {}
        self._key_points: dict[str, list[KeyPoint]] = {}
        self._attempts: list[dict[str, Any]] = []
        self._rehearsal_sessions: dict[str, dict[str, Any]] = {}
        self._rehearsal_turns: dict[str, list[dict[str, Any]]] = {}
        self._live_sessions: dict[str, dict[str, Any]] = {}
        self._live_events: dict[str, list[dict[str, Any]]] = {}
        self._selection_audit: dict[str, list[dict[str, Any]]] = {}

    def put_blocks(
        self, blocks: Sequence[Mapping[str, Any]], internal: Mapping[str, Sequence[str]] | None = None
    ) -> None:
        with self._lock:
            for b in blocks:
                self._blocks[b["id"]] = copy.deepcopy(dict(b))
            for block_id, texts in (internal or {}).items():
                self._internal[block_id] = list(texts)

    def get_block(self, block_id: str, include_internal: bool = False) -> dict[str, Any] | None:
        with self._lock:
            block = self._blocks.get(block_id)
            if block is None:
                return None
            out = copy.deepcopy(block)
            if include_internal:
                out["internal_notes"] = list(self._internal.get(block_id, []))
            return out

    def list_blocks(
        self, section: str | None = None, executive_id: str | None = None, kind: str | None = None
    ) -> list[dict[str, Any]]:
        with self._lock:
            return [
                copy.deepcopy(b)
                for b in self._blocks.values()
                if (section is None or b.get("section") == section)
                and (executive_id is None or b.get("executive_id") == executive_id)
                and (kind is None or b.get("kind") == kind)
            ]

    def log_match(self, record: Mapping[str, Any]) -> None:
        with self._lock:
            self.match_log.append(dict(record))

    # --- collateral documents (M1)

    def get_document_by_sha256(self, sha256: str) -> dict[str, Any] | None:
        with self._lock:
            for d in self._documents.values():
                if d["sha256"] == sha256:
                    return dict(d)
            return None

    def save_document(
        self,
        *,
        meta: Mapping[str, Any],
        pdf_bytes: bytes,
        pages: Sequence[Mapping[str, Any]],
        blocks: Sequence[Mapping[str, Any]],
        internal_spans: Sequence[Mapping[str, Any]],
        retrieval_docs: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        with self._lock:
            doc_id = len(self._documents) + 1
            version = 1 + max(
                (d["version"] for d in self._documents.values() if d["filename"] == meta["filename"]),
                default=0,
            )
            doc = {**meta, "id": doc_id, "version": version, "is_current": True}
            for other in self._documents.values():
                other["is_current"] = False
            self._documents[doc_id] = doc
            self._pdfs[doc_id] = bytes(pdf_bytes)
            self._pages[doc_id] = {
                p["page"]: {
                    "page": p["page"],
                    "width_in": p["width_in"],
                    "height_in": p["height_in"],
                    "dpi": p["dpi"],
                    "full": bytes(p["full_png"]),
                    "redacted": bytes(p["redacted_png"]),
                }
                for p in pages
            }
            self._internal_spans[doc_id] = [copy.deepcopy(dict(s)) for s in internal_spans]
            previous = self._blocks
            self._blocks, self._internal = {}, {}
            for b in blocks:
                row = copy.deepcopy(dict(b))
                prior = previous.get(row["id"])
                if prior is None:
                    row["version"] = 1
                elif prior.get("content_hash") == row.get("content_hash"):
                    row["version"] = prior["version"]
                else:
                    row["version"] = prior["version"] + 1
                row["document_id"] = doc_id
                self._blocks[row["id"]] = row
            for s in internal_spans:
                if s.get("block_id"):
                    self._internal.setdefault(s["block_id"], []).append(s["text"])
            self._retrieval_docs = [copy.deepcopy(dict(d)) for d in retrieval_docs]
            return dict(doc)

    def list_documents(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(d) for d in sorted(self._documents.values(), key=lambda d: d["id"])]

    def list_pages(self, document_id: int) -> list[dict[str, Any]]:
        with self._lock:
            pages = self._pages.get(document_id, {})
            return [{k: pages[n][k] for k in ("page", "width_in", "height_in", "dpi")} for n in sorted(pages)]

    def get_pdf(self, document_id: int) -> bytes | None:
        with self._lock:
            return self._pdfs.get(document_id)

    def get_page_image(self, document_id: int, page_number: int, variant: str) -> dict[str, Any] | None:
        if variant not in ("full", "redacted"):
            return None
        with self._lock:
            page = self._pages.get(document_id, {}).get(page_number)
            if page is None:
                return None
            return {
                "png": page[variant],
                "dpi": page["dpi"],
                "width_in": page["width_in"],
                "height_in": page["height_in"],
            }

    def list_internal_spans(self, document_id: int) -> list[dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self._internal_spans.get(document_id, []))

    def list_retrieval_docs(self) -> list[dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self._retrieval_docs)

    def get_current_document(self) -> dict[str, Any] | None:
        with self._lock:
            current = [d for d in self._documents.values() if d.get("is_current")]
            return dict(max(current, key=lambda d: d["id"])) if current else None

    def replace_retrieval_docs(self, doc_type: str, docs: Sequence[Mapping[str, Any]]) -> None:
        with self._lock:
            kept = [d for d in self._retrieval_docs if d.get("doc_type") != doc_type]
            self._retrieval_docs = kept + [copy.deepcopy({**d, "doc_type": doc_type}) for d in docs]

    def replace_reference(self, table: str, rows: Sequence[Mapping[str, Any]]) -> None:
        if table not in REFERENCE_TABLES and table != "question_variant":
            raise ValueError(f"unknown reference table: {table}")
        with self._lock:
            self._reference[table] = [copy.deepcopy(dict(r)) for r in rows]

    def list_reference(self, table: str) -> list[dict[str, Any]]:
        if table not in REFERENCE_TABLES and table != "question_variant":
            raise ValueError(f"unknown reference table: {table}")
        with self._lock:
            return copy.deepcopy(self._reference.get(table, []))

    def replace_key_points(self, block_id: str, key_points: Sequence[KeyPoint]) -> None:
        with self._lock:
            self._key_points[block_id] = list(key_points)

    def list_key_points(self, block_id: str) -> list[KeyPoint]:
        with self._lock:
            return list(self._key_points.get(block_id, []))

    def update_key_point(self, block_id: str, key_point: KeyPoint) -> bool:
        with self._lock:
            points = self._key_points.get(block_id, [])
            for i, kp in enumerate(points):
                if kp.id == key_point.id:
                    points[i] = key_point
                    return True
            return False

    def add_attempt(self, record: Mapping[str, Any]) -> None:
        with self._lock:
            self._attempts.append(copy.deepcopy(dict(record)))

    def list_attempts(self, user_oid: str, block_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            return [
                copy.deepcopy(a)
                for a in self._attempts
                if a["user_oid"] == user_oid and (block_id is None or a["block_id"] == block_id)
            ]

    def add_rehearsal_session(self, record: Mapping[str, Any]) -> None:
        with self._lock:
            self._rehearsal_sessions[record["id"]] = {"ended_at": None, **copy.deepcopy(dict(record))}

    def end_rehearsal_session(self, session_id: str, ended_at: str) -> bool:
        with self._lock:
            session = self._rehearsal_sessions.get(session_id)
            if session is None:
                return False
            session["ended_at"] = ended_at
            return True

    def get_rehearsal_session(self, session_id: str) -> dict[str, Any] | None:
        with self._lock:
            session = self._rehearsal_sessions.get(session_id)
            return copy.deepcopy(session) if session else None

    def add_rehearsal_turn(self, record: Mapping[str, Any]) -> None:
        with self._lock:
            self._rehearsal_turns.setdefault(record["session_id"], []).append(copy.deepcopy(dict(record)))

    def list_rehearsal_turns(self, session_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return sorted(copy.deepcopy(self._rehearsal_turns.get(session_id, [])), key=lambda t: t["idx"])

    def add_live_session(self, record: Mapping[str, Any]) -> None:
        with self._lock:
            row = {"started_at": None, "ended_at": None, "ended_reason": None, **copy.deepcopy(dict(record))}
            self._live_sessions.setdefault(record["id"], row)

    def update_live_session(self, session_id: str, fields: Mapping[str, Any]) -> None:
        with self._lock:
            if session_id in self._live_sessions:
                self._live_sessions[session_id].update(copy.deepcopy(dict(fields)))

    def get_live_session(self, session_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._live_sessions.get(session_id)
            return copy.deepcopy(row) if row else None

    def add_live_event(self, record: Mapping[str, Any]) -> None:
        with self._lock:
            self._live_events.setdefault(record["session_id"], []).append(copy.deepcopy(dict(record)))

    def list_live_events(self, session_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return sorted(copy.deepcopy(self._live_events.get(session_id, [])), key=lambda e: e["seq"])

    def add_selection_audit(self, record: Mapping[str, Any]) -> None:
        with self._lock:
            self._selection_audit.setdefault(record["session_id"], []).append(copy.deepcopy(dict(record)))

    def list_selection_audit(self, session_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self._selection_audit.get(session_id, []))

    def purge_before(self, cutoff: datetime) -> dict[str, int]:
        """Retention: drop attempts (`ts`) and sessions (`started_at`) before `cutoff`, turns with them,
        `match_log` rows (`ts`) except evaluation rows, and live sessions (`created_at`) with their events and
        audit rows."""
        with self._lock:
            kept = [a for a in self._attempts if not _older(a.get("ts"), cutoff)]
            attempts = len(self._attempts) - len(kept)
            self._attempts = kept
            old = [sid for sid, s in self._rehearsal_sessions.items() if _older(s.get("started_at"), cutoff)]
            turns = 0
            for sid in old:
                del self._rehearsal_sessions[sid]
                turns += len(self._rehearsal_turns.pop(sid, []))
            kept_log = [
                r
                for r in self.match_log
                if r.get("mode") == MATCH_LOG_EVAL_MODE or not _older(r.get("ts"), cutoff)
            ]
            matches = len(self.match_log) - len(kept_log)
            self.match_log[:] = kept_log
            old_live = [sid for sid, s in self._live_sessions.items() if _older(s.get("created_at"), cutoff)]
            events = audits = 0
            for sid in old_live:
                del self._live_sessions[sid]
                events += len(self._live_events.pop(sid, []))
                audits += len(self._selection_audit.pop(sid, []))
            return {
                "practice_attempt": attempts,
                "rehearsal_session": len(old),
                "rehearsal_turn": turns,
                "match_log": matches,
                "live_session": len(old_live),
                "live_event": events,
                "selection_audit": audits,
            }


def _older(value: Any, cutoff: datetime) -> bool:
    """A row without a readable timestamp is kept: it cannot be aged."""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return False
    if not isinstance(value, datetime):
        return False
    return (value if value.tzinfo else value.replace(tzinfo=UTC)) < cutoff


class MockTranscriber:
    """Typed/script text in, text out: returns `hint_text`, else decodes the clip bytes as UTF-8 text."""

    def transcribe(self, audio: bytes, content_type: str, hint_text: str | None = None) -> str:
        if hint_text is not None:
            return hint_text
        return audio.decode("utf-8", errors="ignore").strip()


class MockVoiceSession:
    """Text-driven stand-in for a voice model (M5 adds the persona/coach behaviour). Audio is discarded."""

    def __init__(self) -> None:
        self._queue: asyncio.Queue[Any] = asyncio.Queue()
        self._persona_id: str | None = None

    async def start(self, persona_id: str) -> None:
        self._persona_id = persona_id
        await self._queue.put(VoiceEvent("session.started", {"persona_id": persona_id}))

    async def send_audio(self, pcm16_24khz_mono: bytes) -> None:
        return None

    async def send_text(self, text: str) -> None:
        await self._queue.put(VoiceEvent("transcript.final", {"speaker": "executive", "text": text}))

    async def events(self) -> AsyncIterator[VoiceEvent]:
        while True:
            item = await self._queue.get()
            if item is _CLOSED:
                return
            yield item

    async def close(self) -> None:
        await self._queue.put(_CLOSED)


class MockVoiceProvider:
    """Config-less echo session for the M0 adapter tests; rehearsal uses `RehearsalVoiceProvider`."""

    def open_session(self, config: Any = None) -> MockVoiceSession:
        return MockVoiceSession()
