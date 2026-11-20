"""Adapter factory: selects mock or Azure implementations from configuration."""

from __future__ import annotations

from dataclasses import dataclass

from app.adapters import azure_stubs as az
from app.adapters.mock_embed_di import MockDocumentIntelligence, MockEmbedder
from app.adapters.mock_llm import MockCoach, MockGrader, MockKeyPointExtractor, MockPicker, MockSplitter
from app.adapters.mock_search import MockBM25Retriever
from app.adapters.mock_store_speech import InMemoryStore, MockTranscriber, MockVoiceProvider
from app.adapters.protocols import (
    Coach,
    DocumentIntelligence,
    Embedder,
    Grader,
    KeyPointExtractor,
    Picker,
    Retriever,
    Splitter,
    Store,
    Transcriber,
    VoiceProvider,
)
from app.config import Settings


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
            voice=MockVoiceProvider(),
        )
    return Adapters(
        picker=az.AzurePicker(settings),
        splitter=az.AzureSplitter(settings),
        grader=az.AzureGrader(settings),
        coach=az.AzureCoach(settings),
        keypoints=az.AzureKeyPointExtractor(settings),
        embedder=az.AzureEmbedder(settings),
        di=az.AzureDocumentIntelligence(settings),
        retrievers={"search": az.AzureSearchRetriever(settings), "pgvector": az.PgVectorRetriever(settings)},
        store=az.PostgresStore(settings),
        transcriber=az.AzureTranscriber(settings),
        voice=az.AzureVoiceProvider(settings),
    )
