# Backend: M3 retrieval guards (approved by Rob McKenna)

- **Guard 1** (approved): picker prompt prefers the main block over its if-pressed child and the block whose topic
  is the question's subject over a passing mention (unverified offline). Code guard: no `context_block_id`, picked
  child with its parent among the candidates, child score - parent score < `CHILD_OVER_PARENT_MARGIN` (0.10) ->
  answer the parent. Cold children (parent not a candidate, e.g. lab 4.4) and children asked in their parent's
  context are untouched.
- **Guard 2** (approved as settings, OFF): `MIN_RETRIEVAL_SCORE` and `FAMILY_MARGIN`, both 0 = disabled. Values await Rob.
  0.70 threshold and abstain semantics unchanged.
- **Guard 3** (approved): `match_log.candidates` jsonb entries gain `picked` (the model's choice, before Guard 1).
  Block IDs and scores only; no schema change.
- **`--force`** (approved, CLI only): `python -m app.ingest --force` skips the unchanged-sha256 shortcut and creates a
  new current version. No API/schema change.
- **pgvector lexical side**: multi-word synonyms are now phrase terms (`days <-> claims <-> payable`) in the tsquery
  (lab 4.4 fix attempt; needs Azure re-check).
