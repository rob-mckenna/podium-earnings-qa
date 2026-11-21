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
