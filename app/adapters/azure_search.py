"""Azure AI Search: index, document mapping, hybrid retriever, index writer (SQUAD_BOOTSTRAP.md section 6).

Keyless (`DefaultAzureCredential`; data-plane RBAC), vectors pushed by the app (no indexer, no integrated
vectorizer). Only redacted text is ever sent: placemats and internal text are never indexed, and document
mapping copies an allow-list of fields so nothing else can slip in.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from app.adapters.azure_common import CONNECT_TIMEOUT_S, call, credential, sdk_client_kwargs
from app.config import Settings
from app.models import Candidate, SearchContext, parent_block_id

CONTEXT_BOOST = 0.15
RERANKER_MAX = 4.0
UPLOAD_BATCH = 100
VECTOR_PROFILE = "podium-vector-profile"
VECTOR_ALGORITHM = "podium-hnsw"
SEMANTIC_CONFIG = "podium-semantic"
_SELECT = ["id", "doc_type", "block_id", "parent_id", "text"]


def build_index(settings: Settings) -> Any:
    from azure.search.documents.indexes.models import (
        HnswAlgorithmConfiguration,
        HnswParameters,
        SearchableField,
        SearchField,
        SearchFieldDataType,
        SearchIndex,
        SemanticConfiguration,
        SemanticField,
        SemanticPrioritizedFields,
        SemanticSearch,
        SimpleField,
        VectorSearch,
        VectorSearchAlgorithmMetric,
        VectorSearchProfile,
    )

    string = SearchFieldDataType.String
    fields = [
        SimpleField(name="id", type=string, key=True, filterable=True),
        SimpleField(name="doc_type", type=string, filterable=True),
        SimpleField(name="block_id", type=string, filterable=True),
        SimpleField(name="parent_id", type=string, filterable=True),
        SimpleField(name="kind", type=string, filterable=True, facetable=True),
        SimpleField(name="section", type=string, filterable=True, facetable=True),
        SimpleField(name="executive_id", type=string, filterable=True, facetable=True),
        SearchableField(name="topic", type=string, analyzer_name="en.microsoft"),
        SearchableField(
            name="text",
            type=string,
            analyzer_name="en.microsoft",
            synonym_map_names=[settings.search_synonym_map],
        ),
        SimpleField(
            name="pages", type=SearchFieldDataType.Collection(SearchFieldDataType.Int32), filterable=True
        ),
        SearchField(
            name="text_vector",
            type=SearchFieldDataType.Collection(SearchFieldDataType.Single),
            searchable=True,
            vector_search_dimensions=settings.embedding_dimensions,
            vector_search_profile_name=VECTOR_PROFILE,
        ),
    ]
    return SearchIndex(
        name=settings.search_index,
        fields=fields,
        vector_search=VectorSearch(
            algorithms=[
                HnswAlgorithmConfiguration(
                    name=VECTOR_ALGORITHM,
                    parameters=HnswParameters(metric=VectorSearchAlgorithmMetric.COSINE),
                )
            ],
            profiles=[
                VectorSearchProfile(name=VECTOR_PROFILE, algorithm_configuration_name=VECTOR_ALGORITHM)
            ],
        ),
        semantic_search=SemanticSearch(
            default_configuration_name=SEMANTIC_CONFIG,
            configurations=[
                SemanticConfiguration(
                    name=SEMANTIC_CONFIG,
                    prioritized_fields=SemanticPrioritizedFields(
                        title_field=SemanticField(field_name="topic"),
                        content_fields=[SemanticField(field_name="text")],
                        keywords_fields=[SemanticField(field_name="section")],
                    ),
                )
            ],
        ),
    )


def synonym_map_rules(data_dir: Path) -> str:
    """Solr-format synonym rules from data/synonyms.json."""
    return json.loads((data_dir / "synonyms.json").read_text(encoding="utf-8"))["synonyms"]


def build_synonym_map(settings: Settings, data_dir: Path) -> Any:
    from azure.search.documents.indexes.models import SynonymMap

    return SynonymMap(name=settings.search_synonym_map, synonyms=synonym_map_rules(data_dir))


def to_search_document(doc: Mapping[str, Any]) -> dict[str, Any]:
    """Allow-listed fields only. Placemats are rejected; internal text has no field to travel in."""
    if doc.get("kind") == "placemat":
        raise ValueError("placemat blocks are never indexed")
    doc_id = doc.get("id") or doc["block_id"]
    parent = doc.get("parent_id")
    if parent is None:
        parent = parent_block_id(doc["block_id"])
    return {
        "id": doc_id,
        "doc_type": doc["doc_type"],
        "block_id": doc["block_id"],
        "parent_id": parent,
        "kind": doc.get("kind"),
        "section": doc.get("section"),
        "executive_id": doc.get("executive_id"),
        "topic": doc.get("topic"),
        "text": doc["text"],
        "pages": list(doc.get("pages") or []),
        "text_vector": [float(x) for x in doc["embedding"]],
    }


def normalise_score(hit: Mapping[str, Any], max_score: float) -> float:
    reranker = hit.get("@search.reranker_score")
    if reranker is not None:
        return min(max(float(reranker) / RERANKER_MAX, 0.0), 1.0)
    return min(max(float(hit.get("@search.score") or 0.0) / max_score, 0.0), 1.0) if max_score > 0 else 0.0


class AzureSearchRetriever:
    name = "search"

    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self._settings = settings
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            if not self._settings.search_endpoint:
                raise RuntimeError("SEARCH_ENDPOINT is not set")
            from azure.search.documents import SearchClient

            self._client = SearchClient(
                endpoint=self._settings.search_endpoint,
                index_name=self._settings.search_index,
                credential=credential(),
                **sdk_client_kwargs(),
            )
        return self._client

    def search(
        self,
        query: str,
        k: int,
        context: SearchContext | None = None,
        query_vector: Sequence[float] | None = None,
    ) -> list[Candidate]:
        client = self._get_client()
        kwargs: dict[str, Any] = {"search_text": query, "top": k, "select": _SELECT}
        if query_vector is not None:
            from azure.search.documents.models import VectorizedQuery

            kwargs["vector_queries"] = [
                VectorizedQuery(
                    vector=list(query_vector), k_nearest_neighbors=max(k, 50), fields="text_vector"
                )
            ]
        kwargs.update(query_type="semantic", semantic_configuration_name=SEMANTIC_CONFIG)

        def op(timeout_s: float) -> list[dict[str, Any]]:
            # `timeout` alone is azure-core's RetryPolicy absolute timeout, which only lowers the connect
            # timeout; the read timeout must be passed per request to bound a slow response (#106 B2).
            return list(
                client.search(
                    timeout=timeout_s,
                    connection_timeout=min(CONNECT_TIMEOUT_S, timeout_s),
                    read_timeout=timeout_s,
                    **kwargs,
                )
            )

        hits = call("search.query", op)
        max_score = max((float(h.get("@search.score") or 0.0) for h in hits), default=0.0)
        boost_parent = context.context_block_id if context else None
        out = []
        for h in hits:
            score = normalise_score(h, max_score)
            if boost_parent and h.get("parent_id") == boost_parent:
                score = min(1.0, score + CONTEXT_BOOST)
            out.append(
                Candidate(
                    h["block_id"], round(score, 6), h.get("text", ""), h["doc_type"], h.get("parent_id")
                )
            )
        return sorted(out, key=lambda c: (-c.score, c.block_id))[:k]

    def ping(self) -> None:
        """A cheap read on the query client (GET docs/$count), so the live warm-up warms the connection pool
        and token that `search` uses."""
        client = self._get_client()
        call(
            "search.ping",
            lambda t: client.get_document_count(
                timeout=t, connection_timeout=min(CONNECT_TIMEOUT_S, t), read_timeout=t
            ),
        )


class SearchIndexWriter:
    """Creates/updates the synonym map and index and replaces the indexed documents (idempotent)."""

    def __init__(
        self,
        settings: Settings,
        data_dir: Path,
        index_client: Any | None = None,
        search_client: Any | None = None,
    ) -> None:
        self._settings = settings
        self._data_dir = data_dir
        self._index_client = index_client
        self._search_client = search_client

    def _indexes(self) -> Any:
        if self._index_client is None:
            from azure.search.documents.indexes import SearchIndexClient

            self._index_client = SearchIndexClient(
                endpoint=self._settings.search_endpoint, credential=credential(), **sdk_client_kwargs()
            )
        return self._index_client

    def _docs(self) -> Any:
        if self._search_client is None:
            from azure.search.documents import SearchClient

            self._search_client = SearchClient(
                endpoint=self._settings.search_endpoint,
                index_name=self._settings.search_index,
                credential=credential(),
                **sdk_client_kwargs(),
            )
        return self._search_client

    def ping(self) -> None:
        indexes = self._indexes()
        call("search.ping", lambda t: indexes.get_index(self._settings.search_index, timeout=t))

    def ensure_index(self) -> None:
        indexes = self._indexes()
        call(
            "search.synonym_map",
            lambda t: indexes.create_or_update_synonym_map(
                build_synonym_map(self._settings, self._data_dir), timeout=t
            ),
        )
        call("search.index", lambda t: indexes.create_or_update_index(build_index(self._settings), timeout=t))

    def replace_documents(self, docs: Iterable[Mapping[str, Any]]) -> dict[str, int]:
        payload = [to_search_document(d) for d in docs]
        client = self._docs()
        for i in range(0, len(payload), UPLOAD_BATCH):
            batch = payload[i : i + UPLOAD_BATCH]
            call("search.upload", lambda t, b=batch: client.merge_or_upload_documents(documents=b, timeout=t))
        keep = {d["id"] for d in payload}
        existing = call(
            "search.list_ids", lambda t: [r["id"] for r in client.search("*", select=["id"], timeout=t)]
        )
        stale = [{"id": i} for i in existing if i not in keep]
        for i in range(0, len(stale), UPLOAD_BATCH):
            batch = stale[i : i + UPLOAD_BATCH]
            call("search.delete", lambda t, b=batch: client.delete_documents(documents=b, timeout=t))
        return {"indexed": len(payload), "deleted": len(stale)}
