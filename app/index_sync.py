"""Keeps the Azure AI Search index in step with the store's retrieval docs (redacted text only)."""

from __future__ import annotations

import logging
from typing import Any

from app.adapters.factory import Adapters

log = logging.getLogger(__name__)


class IndexSyncError(RuntimeError):
    """The search index could not be brought in step with the store; it may be stale until a re-run.

    The message is fixed: the underlying error (which may echo document text) is chained, never copied.
    """

    def __init__(self) -> None:
        super().__init__("search index sync failed; the index may be stale, re-run the ingest")


def sync_index(adapters: Adapters) -> dict[str, int] | None:
    """Create/update the index and replace its documents. No-op in mock mode (no index writer)."""
    writer = adapters.index_writer
    if writer is None:
        return None
    docs: list[dict[str, Any]] = [d for d in adapters.store.list_retrieval_docs() if d.get("embedding")]
    writer.ensure_index()
    return writer.replace_documents(docs)


def sync_index_or_raise(adapters: Adapters) -> dict[str, int] | None:
    """`sync_index`, turning any failure into `IndexSyncError` after logging the error type only."""
    try:
        return sync_index(adapters)
    except Exception as exc:
        log.warning("search index sync failed (%s)", type(exc).__name__)
        raise IndexSyncError() from exc
