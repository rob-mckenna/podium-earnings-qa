"""Adapter factory: selects mock or Azure implementations from configuration."""

from __future__ import annotations

from dataclasses import dataclass

from app.adapters.azure_di import AzureDocumentIntelligence
from app.adapters.azure_grading import AzureCoach, AzureGrader, AzureKeyPointExtractor
from app.adapters.azure_openai import AzureEmbedder, AzurePicker, AzureSplitter, AzureTranscriber
from app.adapters.azure_search import AzureSearchRetriever, SearchIndexWriter
from app.adapters.mock_embed_di import MockDocumentIntelligence, MockEmbedder
from app.adapters.mock_grader import MockGrader
from app.adapters.mock_llm import MockCoach, MockKeyPointExtractor, MockPicker, MockSplitter
from app.adapters.mock_search import MockBM25Retriever
from app.adapters.mock_store_speech import InMemoryStore, MockTranscriber
from app.adapters.postgres import Database, PgVectorRetriever, PostgresStore
from app.adapters.protocols import (
    Coach,
    DocumentIntelligence,
    Embedder,
    Grader,
    IndexWriter,
    KeyPointExtractor,
    Picker,
    Retriever,
    Splitter,
    Store,
    Transcriber,
    VoiceProvider,
)
from app.config import Settings
from app.rehearsal.provider import RehearsalVoiceProvider


@dataclass
class Adapters:
    picker: Picker
    splitter: Splitter
    grader: Grader
    coach: Coach
    keypoints: KeyPointExtractor
    embedder: Embedder
    di: DocumentIntelligence
    retrievers: dict[str, Retriever]
    store: Store
    transcriber: Transcriber
    voice: VoiceProvider
    index_writer: IndexWriter | None = None

    def retriever(self, name: str) -> Retriever:
        return self.retrievers[name]


def build_adapters(settings: Settings) -> Adapters:
    if settings.mock_azure:
        data_dir = settings.data_path
        return Adapters(
            picker=MockPicker(),
            splitter=MockSplitter(),
            grader=MockGrader(),
            coach=MockCoach(),
            keypoints=MockKeyPointExtractor(data_dir),
            embedder=MockEmbedder(settings.embedding_dimensions),
            di=MockDocumentIntelligence(data_dir),
            retrievers={
                "search": MockBM25Retriever(data_dir, name="search"),
                "pgvector": MockBM25Retriever(data_dir, name="pgvector"),
            },
            store=InMemoryStore(),
            transcriber=MockTranscriber(),
            voice=RehearsalVoiceProvider(settings),
        )
    db = Database(settings)
    return Adapters(
        picker=AzurePicker(settings),
        splitter=AzureSplitter(settings),
        grader=AzureGrader(settings),
        coach=AzureCoach(settings),
        keypoints=AzureKeyPointExtractor(settings),
        embedder=AzureEmbedder(settings),
        di=AzureDocumentIntelligence(settings),
        retrievers={"search": AzureSearchRetriever(settings), "pgvector": PgVectorRetriever(settings, db)},
        store=PostgresStore(settings, db),
        transcriber=AzureTranscriber(settings),
        voice=RehearsalVoiceProvider(settings),
        index_writer=SearchIndexWriter(settings, settings.data_path),
    )
