# Backend: M3 retrieval guards (approved by Rob McKenna)

- **Guard 1** (approved): picker prompt prefers the main block over its if-pressed child and the block whose topic
  is the question's subject over a passing mention (unverified offline). Code guard: no `context_block_id`, picked
  child with its parent among the candidates, child score - parent score < `CHILD_OVER_PARENT_MARGIN` (0.10) ->
  answer the parent. Cold children (parent not a candidate, e.g. lab 4.4) and children asked in their parent's
  context are untouched.
- **Guard 2** (approved as settings): `MIN_RETRIEVAL_SCORE` (0 = off) and per-retriever `FAMILY_MARGIN_SEARCH` (0 = off)
  / `FAMILY_MARGIN_PGVECTOR` (0.02, enabled by Rob below). 0.70 threshold and abstain semantics unchanged.
- **Guard 3** (approved): `match_log.candidates` jsonb entries gain `picked` (the model's choice, before Guard 1).
  Block IDs and scores only; no schema change.
- **`--force`** (approved, CLI only): `python -m app.ingest --force` skips the unchanged-sha256 shortcut and creates a
  new current version. No API/schema change.
- **pgvector lexical side**: multi-word synonyms are now phrase terms (`days <-> claims <-> payable`) in the tsquery
  (lab 4.4 fix attempt; needs Azure re-check).

## Rob's follow-up decisions (approved by Rob McKenna)
- **Guard 2 enabled for pgvector only:** `FAMILY_MARGIN_PGVECTOR` = 0.02 (default). `FAMILY_MARGIN_SEARCH` = 0 (off),
  `MIN_RETRIEVAL_SCORE` = 0 (off). The single `FAMILY_MARGIN` setting was replaced by the two per-retriever ones.
- **Topic-match tiebreak (lab 4.8):** after the model picks, a focus_question pick whose topic names none of the
  question's synonym-group concepts is swapped for a candidate (within `TOPIC_SCORE_WINDOW` = 0.15 of its score) whose
  topic does, provided that candidate covers at least as many question concepts (topic + canonical question +
  bullets) as the pick. Confidence is the model's and unchanged, so it cannot lift a pick over 0.70; the result is
  always a candidate ID. A broader rule (any topic word) broke correct answers in the replay (E-007, E-028, E-053,
  E-118), so synonym groups only plus the coverage condition.
- **Demo default retriever:** `RETRIEVER=search` (code default already `search`; set the app setting to `search`).

## Final review fix-up (Lead + Security reviews on PR #28)
- **H1 span hygiene:** `app.resilience` no longer calls `record_exception`; it adds an `exception` event with only
  `exception.type` and `podium.error_code` (`http_<n>` or `error`), error status without description.
  `app.telemetry.ExceptionScrubber` (span processor passed to the distro) strips `exception.message`,
  `exception.stacktrace` and status descriptions from every exported span (FastAPI/ASGI records 500s itself).
  Log handlers added by the distro are wrapped (`scrub_handler`) so exported log records carry no traceback text.
  Also set: `instrumentation_options={"psycopg2": {"enabled": False}}`, and `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT`
  / `AZURE_TRACING_GEN_AI_CONTENT_RECORDING_ENABLED` default to `false` (setdefault, an explicit env wins).
- **H2/N3 guardrail 19:** one retry layer. Search/Search index/DI/DI admin clients: `retry_total=0`,
  `connection_timeout=10`, `read_timeout=30`; DI `begin_analyze_document` per-request connect 10 s / read 60 s;
  OpenAI `max_retries=0` with `httpx.Timeout(30, connect=10)`. PostgreSQL attempts use `pool.connection(timeout=)` and
  `set_config('statement_timeout', ..., true)` (120 s for `save_document`). 4xx other than 408/429 are not retried.
  `save_document` remembers `MAX(document.id)` on its first attempt; a retry that finds a matching row above it
  (same sha256 + filename) returns it instead of inserting a second version. No schema change.
- **NB2:** pick rationale logged at DEBUG only.
- **N8:** HANDS_ON_LAB.md points to `/readyz`, `/api/diag/network`, `/api/admin/*` and `python -m app.ingest [--force]`
  (no `admin.html`); data/README.md abstain wording is "route to IR" (the app does not alert anyone).

## 2026-11-21 Tester lockout revision (PR #28 telemetry logs)
- Replaced dead distro-handler wrapping with a distro-supported `log_record_processors` scrubber in
  `configure_azure_monitor(...)` that removes `exception.message` / `exception.stacktrace` and leaves
  `exception.type` intact.
- Added a real-distro offline test that exercises `configure_telemetry` with `azure-monitor-opentelemetry`
  and proves sentinel exception text does not appear in exported log record body/attributes.
