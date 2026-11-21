"""Keeps the Azure AI Search index in step with the store's retrieval docs (redacted text only)."""

from __future__ import annotations

from typing import Any

from app.adapters.factory import Adapters


def sync_index(adapters: Adapters) -> dict[str, int] | None:
    """Create/update the index and replace its documents. No-op in mock mode (no index writer)."""
    writer = adapters.index_writer
    if writer is None:
        return None
    docs: list[dict[str, Any]] = [d for d in adapters.store.list_retrieval_docs() if d.get("embedding")]
    writer.ensure_index()
    return writer.replace_documents(docs)
