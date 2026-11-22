# Backend — M3 Phase 2: Azure adapters, schema, seed, readiness

**Date:** 2026-11-20 · **Branch:** `squad/m3-azure-ask` (PR #28)

## Contract changes (approved by Rob 2026-11-20)
Additive only, documented in SQUAD_BOOTSTRAP §6/§7: `block_internal.regions` (jsonb), `document.internal_unclassified`
(int) and `internal_unclassified` in the `POST /api/admin/ingest` response. Also additive, same spirit: `document.is_current`,
`block_internal.document_id/paragraph_index/detected_by`, extra denormalised `retrieval_doc` columns. Reference tables
(`ir_rule`, ...) are `(id, data jsonb)`.

## Decisions
- **Current-version rule (#25):** latest ingest wins. `document.is_current` marks one document; `unchanged` only when the
  current document has the same sha256. Re-ingesting an older PDF is a new version. Blocks/internal spans/block retrieval
  docs are replaced wholesale in one transaction (block versions keep continuity via `content_hash`).
- **Placemat KeyError:** `IngestError` names the unknown executive label; endpoint returns 422, CLI exits 1.
- **IR rules from the DB** (`ir_rule`); mock mode falls back to `data/` when unseeded, Azure mode returns 503 until seeded.
  `POST /api/admin/seed` invalidates the cached rules.
- **Seed:** idempotent; replaces reference tables, builds `variant` retrieval docs (embeddings) for variants whose block
  exists (run ingest first; `variants_without_block` reports the rest), then syncs the Search index.
- **Search sync:** after ingest and seed the index is created/updated and documents replaced (merge-or-upload + delete
  stale). Documents are built through an allow-list; placemats and internal text cannot be indexed.
- **Postgres auth:** Entra token fetched per new pooled connection (OQ-04), pool max lifetime 45 min.
- **/readyz** caches 30 s (probes call paid deployments); failures expose the exception class only. Voice deployments are
  reported as configured/not_configured (no cheap call exists). `/api/diag/network` is Admin only.
- **DI background colour (#25 §3.2):** docs and SDK model (`DocumentStyle.background_color`, `styleFont` add-on) say it is
  returned; NOT yet confirmed at runtime. Proof = ingest report `internal_detection == "style"` on Azure in Phase 4.
  If it is `marker`, report back; do not loosen redaction.
- Deviation: tests were written together with the SDK-boundary code (fakes pin request shapes); committed tests-first
  in history order but could not be red-first for adapter wiring.

## Not verifiable here
No PostgreSQL/pgvector or Azure access locally: all SQL and SDK calls are unit-tested against fakes only. First Phase 4
smoke step must run DDL + ingest + seed and an Ask on both retrievers.

## Follow-up (2026-11-20)
- **Approved by Rob McKenna:** all extra additive items in b39cb90 (document.is_current; block_internal document_id/paragraph_index/detected_by + nullable block_id; retrieval_doc columns; jsonb data tables; ingest response document_id/version, latest-wins rule, 422 naming the label).
- **Security 1/3/4/5 folded into PR #28** (c61ba51 tests, 2a92008 fix). Orphan grey masked (whole-page fallback when layout has no word/line polygons), marker variants, more grey colour forms.
- **Guardrail 21 docs verification (mslearn):** all calls match Learn except reasoning-model token budgets (gpt-5.6-luna): max_completion_tokens raised to 4000 (ping 256). Runtime proof of DI backgroundColor, strict json_schema, semantic+vector query still pending Phase 4.
