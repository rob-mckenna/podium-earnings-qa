# Backend M3 Phase 1: retrieval core and Ask API (mock mode)

- **Pipeline:** normalise, split (invalid spans fall back to the whole question), IR rules per sub-question
  (lowest priority number wins, ties by id; hit = `deterministic: true` + `rule_id`, no model call), embed,
  retrieve `CANDIDATE_TOP_K * 3`, aggregate by block_id (max score), add children of `context_block_id`, keep
  top K, rebuild every candidate from the store (internal/placemat blocks refused), pick, threshold 0.70.
- **Abstain** returns `alternatives: []` (never guess). A picker ID outside the candidate set abstains.
  `AskResult.abstained` is true only when every part abstained. `match.question` is null for if_pressed children
  (§7 has no trigger key; no keys added).
- **Contract change (additive, internal):** `Retriever.search(query, k, context=None, query_vector=None)`.
  The core embeds once and passes the vector so pgvector can reuse it. Phase 2 Search/pgvector retrievers must
  accept it.
- **Schema validation:** `app/retrieval/schemas.py` (`parse_pick`, `parse_split`, JSON schemas). Phase 2 Azure
  chat adapters must route raw model output through these.
- **Mock calibration:** mock retriever score = IDF-weighted share of query concepts found in the variant
  (synonym groups count as one concept). Mock picker lifts confidence by 0.2 for a clear lexical winner
  (score >= 0.5 and margin >= 0.1). Splitter also splits on "second/separately/then/finally".
  Mock results: redirect 12/12 and out-of-scope 10/10 abstain; paraphrase/follow-up/synonym recall is low
  (lexical only) and not an Azure target. Multi-part items E-115..E-123 all split into the labelled number of
  parts; redirect parts are deterministic; >= 60% of parts match (E-117/E-118/E-119/E-115b still miss).
- **API:** `POST /api/practice/ask` (any role, 422 on bad input/unknown retriever, no-store). `POST
  /api/practice/transcribe` takes a raw `audio/*` body (no multipart, so no `python-multipart`), 10 MB cap,
  415/422/413, no audio logged.
- **Phase 2 needs:** `block_internal.regions` jsonb (#22), `document.internal_unclassified` int (#23), IR rules
  loaded from the DB, Search + pgvector retrievers, Azure adapters using `parse_pick`/`parse_split`, add #25 to
  the PR body.
