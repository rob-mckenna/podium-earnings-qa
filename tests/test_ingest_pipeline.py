"""Ingestion pipeline: mock DI, detection, chunker, PDF/page images/blocks in the store, idempotent by sha256;
internal-only text never reaches search documents, embeddings or prompts."""

import dataclasses
import hashlib
import json

import pytest

from app.adapters.factory import build_adapters
from app.ingest.pipeline import ingest_collateral
from app.ingest.search_docs import block_to_candidate, build_search_documents
from tests.conftest import make_settings


class SpyDI:
    def __init__(self, inner):
        self.inner, self.calls = inner, 0

    def analyze_layout(self, pdf_bytes):
        self.calls += 1
        return self.inner.analyze_layout(pdf_bytes)


class SpyEmbedder:
    def __init__(self, inner):
        self.inner, self.dimensions, self.texts = inner, inner.dimensions, []

    def embed(self, texts):
        self.texts.extend(texts)
        return self.inner.embed(texts)


def _all_internal_texts(internal_paragraphs):
    return [p["text"] for p in internal_paragraphs]


def test_report_has_counts_spans_and_detection_method(ingested):
    _, report = ingested
    r = report.to_dict()
    assert r["status"] == "ingested"
    assert r["page_count"] == 43
    assert r["version"] == 1
    assert r["internal_detection"] == "style"
    assert r["blocks"] == {"focus_question": 26, "redirect": 6, "if_pressed": 30, "placemat": 5, "total": 67}
    assert r["internal_spans"] == 12
    assert r["internal_notes"] == 11
    assert r["sha256"] and r["document_id"]


def test_report_contains_no_internal_text(ingested, internal_paragraphs):
    flat = json.dumps(ingested[1].to_dict())
    for text in _all_internal_texts(internal_paragraphs):
        assert text not in flat


def test_pdf_bytes_and_document_metadata_are_stored(ingested, pdf_bytes):
    adapters, report = ingested
    store = adapters.store
    docs = store.list_documents()
    assert len(docs) == 1
    d = docs[0]
    assert d["id"] == report.document_id
    assert d["sha256"] == hashlib.sha256(pdf_bytes).hexdigest()
    assert d["filename"] == "focus_questions.pdf"
    assert d["page_count"] == 43 and d["version"] == 1
    assert d["internal_detection"] == "style"
    assert "pdf_bytes" not in d
    assert store.get_pdf(d["id"]) == pdf_bytes


def test_block_internal_holds_only_the_twelve_internal_paragraphs(ingested, internal_paragraphs):
    adapters, report = ingested
    rows = adapters.store.list_internal_spans(report.document_id)
    assert sorted(r["text"] for r in rows) == sorted(_all_internal_texts(internal_paragraphs))
    assert sum(1 for r in rows if r["block_id"] is None) == 1
    by_text = {r["text"]: r for r in rows}
    for p in internal_paragraphs:
        assert by_text[p["text"]]["regions"] == [{"page": p["page"], "polygon": p["polygon"]}]


def test_blocks_in_store_carry_document_id_and_no_internal_text(ingested, internal_paragraphs):
    adapters, report = ingested
    store = adapters.store
    listed = store.list_blocks()
    assert len(listed) == 67
    flat = json.dumps(listed) + json.dumps([store.get_block(b["id"]) for b in listed])
    for text in _all_internal_texts(internal_paragraphs):
        assert text not in flat
    assert "internal_notes" not in flat
    assert {b["document_id"] for b in listed} == {report.document_id}
    with_notes = store.get_block("FQ-003", include_internal=True)
    assert with_notes["internal_notes"] == ["Actuarial range for Q1 MBR is 85.8% to 86.4%; do not disclose."]


def test_page_images_stored_for_both_variants(ingested):
    adapters, report = ingested
    store = adapters.store
    for n in (1, 20, 43):
        full = store.get_page_image(report.document_id, n, "full")
        red = store.get_page_image(report.document_id, n, "redacted")
        assert full["png"].startswith(b"\x89PNG") and red["png"].startswith(b"\x89PNG")
        assert full["dpi"] == 110 and red["dpi"] == 110
        assert (full["width_in"], full["height_in"]) == (11.0, 8.5)
    assert store.get_page_image(report.document_id, 44, "full") is None
    assert store.get_page_image(report.document_id, 1, "bogus") is None


def test_redacted_variant_differs_only_on_pages_with_internal_text(ingested, internal_paragraphs):
    adapters, report = ingested
    internal_pages = {p["page"] for p in internal_paragraphs}
    for n in range(1, 44):
        full = adapters.store.get_page_image(report.document_id, n, "full")["png"]
        red = adapters.store.get_page_image(report.document_id, n, "redacted")["png"]
        assert (full != red) is (n in internal_pages), n


def test_force_reingests_an_unchanged_pdf_as_a_new_current_version(pdf_bytes):
    settings = make_settings()
    adapters = build_adapters(settings)
    first = ingest_collateral(pdf_bytes, "focus_questions.pdf", adapters, settings)
    forced = ingest_collateral(pdf_bytes, "focus_questions.pdf", adapters, settings, force=True)
    assert forced.status == "ingested" and forced.version == first.version + 1
    assert adapters.store.get_current_document()["id"] == forced.document_id
    assert forced.to_dict()["blocks"] == first.to_dict()["blocks"]


def test_cli_force_flag_reingests(monkeypatch, capsys):
    from app.config import get_settings
    from app.ingest.__main__ import main

    monkeypatch.setenv("MOCK_AZURE", "true")
    get_settings.cache_clear()
    assert main(["--force"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "ingested"
    get_settings.cache_clear()


def test_ingestion_is_idempotent_by_sha256_and_new_hash_is_a_new_version(pdf_bytes):
    settings = make_settings()
    adapters = build_adapters(settings)
    spy = SpyDI(adapters.di)
    adapters = dataclasses.replace(adapters, di=spy)

    first = ingest_collateral(pdf_bytes, "focus_questions.pdf", adapters, settings)
    second = ingest_collateral(pdf_bytes, "focus_questions.pdf", adapters, settings)
    assert first.status == "ingested" and second.status == "unchanged"
    assert second.document_id == first.document_id and second.version == 1
    assert second.to_dict()["blocks"] == first.to_dict()["blocks"]
    assert spy.calls == 1
    assert len(adapters.store.list_documents()) == 1
    assert len(adapters.store.list_blocks()) == 67

    changed = pdf_bytes + b"\n% revised collateral\n"
    third = ingest_collateral(changed, "focus_questions.pdf", adapters, settings)
    assert third.status == "ingested" and third.version == 2
    assert third.document_id != first.document_id
    assert third.sha256 == hashlib.sha256(changed).hexdigest()
    docs = adapters.store.list_documents()
    assert [d["version"] for d in docs] == [1, 2]
    assert adapters.store.get_pdf(first.document_id) == pdf_bytes
    assert adapters.store.get_pdf(third.document_id) == changed
    assert {b["document_id"] for b in adapters.store.list_blocks()} == {third.document_id}
    assert len(adapters.store.list_blocks()) == 67
    assert len(adapters.store.list_internal_spans(third.document_id)) == 12
    # Same approved text -> same block version; only the document version moved.
    assert {b["version"] for b in adapters.store.list_blocks()} == {1}

    # Latest ingest wins: re-ingesting the older PDF is a new version, not "unchanged".
    again = ingest_collateral(pdf_bytes, "focus_questions.pdf", adapters, settings)
    assert again.status == "ingested" and again.version == 3 and spy.calls == 3
    assert {b["document_id"] for b in adapters.store.list_blocks()} == {again.document_id}
    assert adapters.store.get_current_document()["id"] == again.document_id
    assert ingest_collateral(pdf_bytes, "focus_questions.pdf", adapters, settings).status == "unchanged"


def test_search_documents_are_redacted_and_exclude_placemats(ingested, internal_paragraphs):
    adapters, _ = ingested
    blocks = adapters.store.list_blocks()
    docs = build_search_documents(blocks)
    assert len(docs) == 62
    assert {d["doc_type"] for d in docs} == {"block"}
    assert not any(d["block_id"].startswith("PM-") for d in docs)
    children = [d for d in docs if d["kind"] == "if_pressed"]
    assert len(children) == 30 and all(d["parent_id"] == d["block_id"].rsplit("-P", 1)[0] for d in children)
    flat = json.dumps(docs)
    for text in _all_internal_texts(internal_paragraphs):
        assert text not in flat
    assert "[Internal]" not in flat


def test_embeddings_are_computed_from_redacted_text_only(pdf_bytes, internal_paragraphs):
    settings = make_settings()
    adapters = build_adapters(settings)
    spy = SpyEmbedder(adapters.embedder)
    adapters = dataclasses.replace(adapters, embedder=spy)
    ingest_collateral(pdf_bytes, "focus_questions.pdf", adapters, settings)

    assert len(spy.texts) == 62
    for text in _all_internal_texts(internal_paragraphs):
        assert not any(text in t or text.lower() in t.lower() for t in spy.texts)
    stored = adapters.store.list_retrieval_docs()
    assert len(stored) == 62 and all(len(d["embedding"]) == settings.embedding_dimensions for d in stored)
    flat = json.dumps([{k: v for k, v in d.items() if k != "embedding"} for d in stored])
    for text in _all_internal_texts(internal_paragraphs):
        assert text not in flat
    assert not any(d["block_id"].startswith("PM-") for d in stored)


def test_prompt_candidates_never_contain_internal_text_and_placemats_are_not_candidates(
    ingested, internal_paragraphs
):
    adapters, _ = ingested
    texts = []
    for b in adapters.store.list_blocks():
        if b["kind"] == "placemat":
            with pytest.raises(ValueError, match="placemat"):
                block_to_candidate(b)
            continue
        c = block_to_candidate(adapters.store.get_block(b["id"]))
        assert c.block_id == b["id"] and c.doc_type == "block"
        texts.append(c.text)
    assert len(texts) == 62
    for text in _all_internal_texts(internal_paragraphs):
        assert not any(text in t for t in texts)


def test_candidate_builder_refuses_a_block_that_carries_internal_notes(ingested):
    adapters, _ = ingested
    block = adapters.store.get_block("FQ-003", include_internal=True)
    with pytest.raises(ValueError, match="internal"):
        block_to_candidate(block)


class FlakyIndexWriter:
    """Fails the first `failures` syncs with an error whose message holds text that must never be logged."""

    def __init__(self, failures: int) -> None:
        self.failures, self.synced = failures, 0

    def ensure_index(self) -> None:
        if self.failures:
            self.failures -= 1
            raise RuntimeError("upload failed for: Hold the vote until the board meets")

    def replace_documents(self, docs):
        self.synced += 1
        return {"indexed": len(list(docs)), "deleted": 0}


def test_index_sync_failure_fails_the_ingest_and_a_retry_resyncs_the_unchanged_pdf(pdf_bytes, caplog):
    """#30 N4: a failed sync must surface, and re-ingesting the same PDF must not leave a stale index."""
    from app.index_sync import IndexSyncError

    settings = make_settings()
    writer = FlakyIndexWriter(failures=1)
    adapters = dataclasses.replace(build_adapters(settings), index_writer=writer)
    with caplog.at_level("WARNING"), pytest.raises(IndexSyncError):
        ingest_collateral(pdf_bytes, "focus_questions.pdf", adapters, settings)
    assert writer.synced == 0
    assert "Hold the vote" not in caplog.text and "RuntimeError" in caplog.text

    retry = ingest_collateral(pdf_bytes, "focus_questions.pdf", adapters, settings)
    assert retry.status == "unchanged" and writer.synced == 1


def test_admin_ingest_reports_index_sync_failure_as_503_without_detail(pdf_bytes):
    from tests.conftest import client_for

    settings = make_settings()
    adapters = dataclasses.replace(build_adapters(settings), index_writer=FlakyIndexWriter(failures=1))
    r = client_for(adapters, settings, "Admin").post("/api/admin/ingest")
    assert r.status_code == 503
    assert "Hold the vote" not in r.text and "index" in r.json()["detail"]


def test_admin_seed_reports_index_sync_failure_as_503_without_detail(caplog):
    """#30 review: the seed path surfaces a failed index sync like ingest (fixed message, type logged)."""
    from tests.conftest import client_for

    settings = make_settings()
    adapters = dataclasses.replace(build_adapters(settings), index_writer=FlakyIndexWriter(failures=1))
    with caplog.at_level("WARNING"):
        r = client_for(adapters, settings, "Admin").post("/api/admin/seed")
    assert r.status_code == 503 and "index" in r.json()["detail"]
    assert "Hold the vote" not in r.text and "Hold the vote" not in caplog.text
    assert "RuntimeError" in caplog.text
