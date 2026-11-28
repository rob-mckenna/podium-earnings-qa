"""Adapter Protocols (SQUAD_BOOTSTRAP.md sections 3.4, 3.9). Each has a mock and an Azure implementation.

Rules every Azure implementation must follow: keyless `DefaultAzureCredential`, a timeout, at most 2 jittered
retries and an OpenTelemetry span on every external call (use `app.resilience`), no logging of tokens, audio
or internal text. Model output is schema-validated JSON; a block ID outside the candidate set means abstain.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from app.models import (
    Candidate,
    CoachTip,
    KeyPoint,
    PickResult,
    PointVerdict,
    SearchContext,
    SubQuestion,
    VoiceConfig,
    VoiceEvent,
)


@runtime_checkable
class Picker(Protocol):
    """Chooses among candidate IDs only. Candidates carry redacted text; never internal-only text.
    `context` is topic words the analyst said earlier in the same turn (#66), as a labelled hint, or None."""

    def pick(
        self, question: str, candidates: Sequence[Candidate], *, context: str | None = None
    ) -> PickResult: ...


@runtime_checkable
class Splitter(Protocol):
    """Splits a multi-part question. Returned spans must be substrings of the input."""

    def split(self, text: str) -> list[SubQuestion]: ...


@runtime_checkable
class Grader(Protocol):
    """Judges each key point against the executive's answer (Practice only; never used in Live)."""

    def grade(self, key_points: Sequence[KeyPoint], answer_text: str) -> list[PointVerdict]: ...


@runtime_checkable
class Coach(Protocol):
    """Generates labelled AI coaching that cites approved blocks (Practice/Rehearsal only)."""

    def coach(
        self,
        block_id: str,
        verdicts: Sequence[PointVerdict],
        key_points: Sequence[KeyPoint] = (),
        pages: Sequence[int] = (),
        topic: str | None = None,
    ) -> list[CoachTip]: ...


@runtime_checkable
class KeyPointExtractor(Protocol):
    """Decomposes an approved block into key points at ingestion time."""

    def extract(self, block_id: str, answer_bullets: Sequence[str]) -> list[KeyPoint]: ...


@runtime_checkable
class Embedder(Protocol):
    dimensions: int

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


@runtime_checkable
class DocumentIntelligence(Protocol):
    """Returns a Document Intelligence prebuilt-layout shaped dict (paragraphs, styles, pages)."""

    def analyze_layout(self, pdf_bytes: bytes) -> dict[str, Any]: ...


@runtime_checkable
class Retriever(Protocol):
    """Shared by the Azure AI Search and pgvector retrievers; scores are normalised 0..1."""

    name: str

    def search(
        self,
        query: str,
        k: int,
        context: SearchContext | None = None,
        query_vector: Sequence[float] | None = None,
    ) -> list[Candidate]: ...


@runtime_checkable
class Store(Protocol):
    """Authoritative approved collateral. Internal-only text is exposed only when explicitly requested."""

    def put_blocks(
        self, blocks: Sequence[Mapping[str, Any]], internal: Mapping[str, Sequence[str]] | None = None
    ) -> None: ...

    def get_block(self, block_id: str, include_internal: bool = False) -> dict[str, Any] | None: ...

    def list_blocks(
        self, section: str | None = None, executive_id: str | None = None, kind: str | None = None
    ) -> list[dict[str, Any]]: ...

    def log_match(self, record: Mapping[str, Any]) -> None: ...

    # --- collateral documents (M1). Internal-only spans are returned only by `list_internal_spans` and by
    # `get_block(..., include_internal=True)`; every other method returns redacted data.

    def get_document_by_sha256(self, sha256: str) -> dict[str, Any] | None: ...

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
        """Store a new document version and make its blocks, internal spans and retrieval docs current."""
        ...

    def list_documents(self) -> list[dict[str, Any]]: ...

    def list_pages(self, document_id: int) -> list[dict[str, Any]]: ...

    def get_pdf(self, document_id: int) -> bytes | None: ...

    def get_page_image(self, document_id: int, page_number: int, variant: str) -> dict[str, Any] | None: ...

    def list_internal_spans(self, document_id: int) -> list[dict[str, Any]]: ...

    def list_retrieval_docs(self) -> list[dict[str, Any]]: ...

    # --- M3: current-version rule, seeded reference data and variant docs

    def get_current_document(self) -> dict[str, Any] | None:
        """The document whose blocks are live: the most recently ingested one."""
        ...

    def replace_retrieval_docs(self, doc_type: str, docs: Sequence[Mapping[str, Any]]) -> None: ...

    def replace_reference(self, table: str, rows: Sequence[Mapping[str, Any]]) -> None:
        """Replace a whole reference table (`ir_rule`, `reminder`, `executive`, `analyst_persona`,
        `synonym_group`, `question_variant`)."""
        ...

    def list_reference(self, table: str) -> list[dict[str, Any]]: ...

    # --- M4: key points (IR-reviewable) and Practice attempts

    def replace_key_points(self, block_id: str, key_points: Sequence[KeyPoint]) -> None: ...

    def list_key_points(self, block_id: str) -> list[KeyPoint]: ...

    def update_key_point(self, block_id: str, key_point: KeyPoint) -> bool: ...

    def add_attempt(self, record: Mapping[str, Any]) -> None:
        """Store one graded Practice attempt (`practice_attempt`, SQUAD_BOOTSTRAP.md section 6)."""
        ...

    def list_attempts(self, user_oid: str, block_id: str | None = None) -> list[dict[str, Any]]:
        """The user's attempts, oldest first."""
        ...

    # --- M5: rehearsal sessions and their per-turn transcript

    def add_rehearsal_session(self, record: Mapping[str, Any]) -> None:
        """`id`, `user_oid`, `persona_id`, `provider`, `sections`, `started_at`."""
        ...

    def end_rehearsal_session(self, session_id: str, ended_at: str) -> bool: ...

    def get_rehearsal_session(self, session_id: str) -> dict[str, Any] | None: ...

    def add_rehearsal_turn(self, record: Mapping[str, Any]) -> None:
        """`session_id`, `idx`, `role` (analyst|executive|coach), `text`, `block_id`, `scorecard`, `ts`."""
        ...

    def list_rehearsal_turns(self, session_id: str) -> list[dict[str, Any]]:
        """The session's turns ordered by `idx`."""
        ...

    # --- M6: live call assist (SQUAD_BOOTSTRAP.md §6)

    def add_live_session(self, record: Mapping[str, Any]) -> None:
        """`id`, `created_at`, `status`, `source`, `script_id`, `speed`, `gate`, `retriever`,
        `created_by_oid`, `created_by_role`."""
        ...

    def update_live_session(self, session_id: str, fields: Mapping[str, Any]) -> None:
        """Set any of `status`, `started_at`, `ended_at`, `ended_reason`."""
        ...

    def get_live_session(self, session_id: str) -> dict[str, Any] | None: ...

    def add_live_event(self, record: Mapping[str, Any]) -> None:
        """`session_id`, `seq`, `exec_seq`, `ts`, `type`, `data` (the `ir` frame's data)."""
        ...

    def list_live_events(self, session_id: str) -> list[dict[str, Any]]:
        """The session's events ordered by `seq`."""
        ...

    def add_selection_audit(self, record: Mapping[str, Any]) -> None: ...

    def list_selection_audit(self, session_id: str) -> list[dict[str, Any]]: ...

    def purge_before(self, cutoff: datetime) -> dict[str, int]:
        """Retention: delete `practice_attempt` rows with `ts` and `rehearsal_session` rows with `started_at`
        before `cutoff` (open or ended), plus their `rehearsal_turn` rows, `match_log` rows with `ts`
        before `cutoff` unless `mode` is `eval`, and `live_session` rows with `created_at` before `cutoff`
        with their `live_event` and `selection_audit` rows. Returns per-table counts."""
        ...


@runtime_checkable
class IndexWriter(Protocol):
    """Pushes redacted block/variant documents (with vectors) to the search index. Idempotent."""

    def ensure_index(self) -> None: ...

    def replace_documents(self, docs: Sequence[Mapping[str, Any]]) -> dict[str, int]: ...


@runtime_checkable
class Transcriber(Protocol):
    def transcribe(self, audio: bytes, content_type: str, hint_text: str | None = None) -> str: ...


@runtime_checkable
class VoiceSession(Protocol):
    """One rehearsal voice session (realtime or gpt-live adapter behind the same interface)."""

    async def start(self, persona_id: str) -> None: ...

    async def send_audio(self, pcm16_24khz_mono: bytes) -> None: ...

    async def send_text(self, text: str) -> None: ...

    def events(self) -> AsyncIterator[VoiceEvent]: ...

    async def close(self) -> None: ...


@runtime_checkable
class VoiceProvider(Protocol):
    def open_session(self, config: VoiceConfig | None = None) -> VoiceSession: ...
