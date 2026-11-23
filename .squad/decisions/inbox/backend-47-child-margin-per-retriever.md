### 2026-11-23: Guard 1 margin is per retriever (#47, E-047)
**By:** Backend

- **Root cause:** Guard 1 compared an absolute 0.10 child-over-parent gap on both retrievers, but the scores are
  on different scales. Search scores are the semantic reranker score / 4, so 0.10 is only 0.4 of one documented
  relevance band (https://learn.microsoft.com/azure/search/semantic-search-overview#how-results-are-scored).
  E-047 on search: FQ-019-P1 0.8086 vs FQ-019 0.5955 (gap 0.213, under one band), picker 0.98 -> no swap ->
  confident wrong. pgvector gaps for the same items are 0.016-0.031, so the guard always swapped there.
- **Change:** `CHILD_OVER_PARENT_MARGIN` is replaced by `CHILD_OVER_PARENT_MARGIN_SEARCH` (0.25 = one reranker
  band) and `CHILD_OVER_PARENT_MARGIN_PGVECTOR` (0.10, unchanged), the same pattern as Guard 2's family margins.
  Not in SQUAD_BOOTSTRAP §8 or Terraform. The threshold, confidence, abstain semantics and API are unchanged; the
  guard can only swap a child to its own parent, never to another family.
- **Replay on the #45 Azure logs (8 runs + eval5):** search changes only E-047 (-> FQ-019, correct) and E-116
  part 2 (FQ-003-P1 -> FQ-003, listed acceptable). Cold children (lab 4.4, E-095) and context follow-ups are
  untouched. pgvector is unchanged.
