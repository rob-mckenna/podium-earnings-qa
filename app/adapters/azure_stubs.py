"""Azure adapter stubs. Real implementations land in M3 (M5 for voice).

Do NOT import Azure SDKs at module level: mock mode and `/healthz` must work without them being imported.
Import them inside methods/constructors of the real implementations. Each external call must use
`app.resilience.retry_call` / `aretry_call` (timeout, at most 2 jittered retries, OTel span), authenticate
with `DefaultAzureCredential` only, and never log tokens, audio or internal text.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from typing import Any

from app.config import Settings
from app.models import (
    Candidate,
    CoachTip,
    KeyPoint,
    PickResult,
    PointVerdict,
    SearchContext,
    SubQuestion,
    VoiceEvent,
)


def _m3(what: str) -> NotImplementedError:
    return NotImplementedError(f"M3: Azure {what} adapter is not implemented yet")


class AzurePicker:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def pick(self, question: str, candidates: Sequence[Candidate]) -> PickResult:
        raise _m3("chat picker")


class AzureSplitter:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def split(self, text: str) -> list[SubQuestion]:
        raise _m3("chat splitter")


class AzureGrader:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def grade(self, key_points: Sequence[KeyPoint], answer_text: str) -> list[PointVerdict]:
        raise NotImplementedError("M4: Azure grader adapter is not implemented yet")


class AzureCoach:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def coach(self, block_id: str, verdicts: Sequence[PointVerdict]) -> list[CoachTip]:
        raise NotImplementedError("M4: Azure coach adapter is not implemented yet")


class AzureKeyPointExtractor:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def extract(self, block_id: str, answer_bullets: Sequence[str]) -> list[KeyPoint]:
        raise _m3("key-point extraction")


class AzureEmbedder:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self.dimensions = settings.embedding_dimensions

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        raise _m3("embeddings")


class AzureDocumentIntelligence:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def analyze_layout(self, pdf_bytes: bytes) -> dict[str, Any]:
        raise _m3("Document Intelligence")


class AzureSearchRetriever:
    name = "search"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def search(
        self,
        query: str,
        k: int,
        context: SearchContext | None = None,
        query_vector: Sequence[float] | None = None,
    ) -> list[Candidate]:
        raise _m3("AI Search")


class PgVectorRetriever:
    name = "pgvector"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def search(
        self,
        query: str,
        k: int,
        context: SearchContext | None = None,
        query_vector: Sequence[float] | None = None,
    ) -> list[Candidate]:
        raise _m3("pgvector")


class PostgresStore:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def put_blocks(
        self, blocks: Sequence[Mapping[str, Any]], internal: Mapping[str, Sequence[str]] | None = None
    ) -> None:
        raise _m3("PostgreSQL store")

    def get_block(self, block_id: str, include_internal: bool = False) -> dict[str, Any] | None:
        raise _m3("PostgreSQL store")

    def list_blocks(
        self, section: str | None = None, executive_id: str | None = None, kind: str | None = None
    ) -> list[dict[str, Any]]:
        raise _m3("PostgreSQL store")

    def log_match(self, record: Mapping[str, Any]) -> None:
        raise _m3("PostgreSQL store")

    def get_document_by_sha256(self, sha256: str) -> dict[str, Any] | None:
        raise _m3("PostgreSQL store")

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
        raise _m3("PostgreSQL store")

    def list_documents(self) -> list[dict[str, Any]]:
        raise _m3("PostgreSQL store")

    def list_pages(self, document_id: int) -> list[dict[str, Any]]:
        raise _m3("PostgreSQL store")

    def get_pdf(self, document_id: int) -> bytes | None:
        raise _m3("PostgreSQL store")

    def get_page_image(self, document_id: int, page_number: int, variant: str) -> dict[str, Any] | None:
        raise _m3("PostgreSQL store")

    def list_internal_spans(self, document_id: int) -> list[dict[str, Any]]:
        raise _m3("PostgreSQL store")

    def list_retrieval_docs(self) -> list[dict[str, Any]]:
        raise _m3("PostgreSQL store")


class AzureTranscriber:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def transcribe(self, audio: bytes, content_type: str, hint_text: str | None = None) -> str:
        raise _m3("transcription")


class AzureVoiceSession:
    async def start(self, persona_id: str) -> None:
        raise NotImplementedError("M5: Azure voice adapter is not implemented yet")

    async def send_audio(self, pcm16_24khz_mono: bytes) -> None:
        raise NotImplementedError("M5: Azure voice adapter is not implemented yet")

    async def send_text(self, text: str) -> None:
        raise NotImplementedError("M5: Azure voice adapter is not implemented yet")

    async def events(self) -> AsyncIterator[VoiceEvent]:
        raise NotImplementedError("M5: Azure voice adapter is not implemented yet")
        yield  # pragma: no cover

    async def close(self) -> None:
        return None


class AzureVoiceProvider:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def open_session(self) -> AzureVoiceSession:
        return AzureVoiceSession()
