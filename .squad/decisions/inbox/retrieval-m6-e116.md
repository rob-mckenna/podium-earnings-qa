### 2026-11-26: E-116 pgvector part 0 misses FQ-003: the dropped topic preamble is never carried to part 0 (M6)
**By:** Retrieval · **Requested by:** Rob · **Branch:** `squad/m6-live-e116-recall` (base `squad/m6-live`)

**Finding (Azure, read-only, deployed 9b7ee5c, 2026-11-26 ~12:40 UTC).** Diagnostic scripts ran in the app container
(`az webapp exec --mode execute`, results read over Kudu VFS): 1 split call, 8 embedding calls, read-only SQL. Only IDs,
offsets and scores were printed.
- The live splitter returns E-116 part 0 as the span 17–47 of the normalised question, `was the 88.9 in line with plan`.
  It **drops `on medical cost, `**. Retrieving that span reproduces re-run 2's part-0 candidates exactly:
  FQ-005-P2 0.929577, FQ-011 0.896289, FQ-001-P1 0.896104, FQ-016 0.882961, FQ-013 0.870547.
- The pgvector retriever is not the cause:
  - With the topic in the text (eval part `on medical cost, was the 88.9 in line with plan`), FQ-003 is first in
    full text (ts_rank_cd 0.6), first by vector (distance 0.476), RRF 1.0, and candidate 1 of 5.
  - For the bare span (measured on the near-identical `Was the 88.9 in line with plan?`), FQ-003 is full-text rank 4 (only `88.9` matches) and vector rank 76 of 287 (distance 0.719).
    That gives RRF 0.477, doc rank 13 and about block rank 10, so it is outside k = 5.
- Ruled out:
  - **HNSW:** the `hnsw.ef_search` = 40 index scan returns the same order as an exact scan for every query tried.
  - **k / FETCH_FACTOR (5 × 3):** not the cause.
  - **Per-block aggregation:** not the cause.
  - **Family margin (0.005):** not the cause. It is applied after the pick, and FQ-003 never reaches the candidates.
  - **Embedding:** 1536 dims; all 287 docs (62 block, 225 variant) are embedded.
- **Root cause:** `_with_topic_context` never rewrites the first part (#76 R2b, Lead decision 7135613205). The topic
  carry was added for exactly this case, a preamble the splitter dropped. The splitter dropped "on medical cost", so
  part 0 is retrieved with no topic word. The picker then sees five wrong-family candidates. Abstain is the usual
  outcome (20/21 in re-run 2). In one case it picked FQ-005-P2 at 0.72, and the family gap of 0.033 is above the 0.005 margin.

**Proposed fix (not made: it reverses a Lead decision; needs Lead and Rob).** Let `_with_topic_context` carry into part 0
when the text before it (`text[0:part0.start]`, the dropped preamble) names a non-generic collateral topic and part 0
names none. Retrieval would use `medical: was the 88.9 in line with plan`, and the picker would still see the bare part
plus a labelled context (as in #76).
- **Recorded result:** the candidates are FQ-003 0.984127, FQ-003-P2 0.940465, FQ-006 0.939351, FQ-005-P2 0.896104,
  FQ-005 0.877878. The FQ-003 family gap is 0.044, above the 0.005 margin.
- **Prior Azure evidence, R2 (#76 issuecomment-7135344220, C3), the only data with part-1 carry ON:**
  - E-116 p1: abstain → FQ-003 on pgvector, unchanged on search.
  - SIM-A-19 p1: FQ-019-P1 → FQ-019 (acceptable, strict miss).
  - P6 and P12: part 1 carried; no wrong answer was attributed to it.
  - C3 failed as "outside the allowed set", not on correctness.
- **Trial in mock:** with the fix, the new strict-xfail test XPASSes. `test_t1_*` (2) and `test_t2_*` fail by design,
  because they pin "part 1 is never carried".
- **Cost of the fix:**
  - Revise t1/t2.
  - Update the SQUAD_BOOTSTRAP §3.4 / HANDS_ON_LAB carry text.
  - Option D discards its guess whenever part 0 is carried (`_use_speculative` already requires an uncarried query).
  - Re-run the carry eval on Azure: 10+ runs, gate 0 confident-wrong, and SIM-A-19 p1 strict reported.
- **Alternatives:**
  - (b) A splitter prompt rule that keeps a lead-in topic ("On X,") with the part it introduces. This is a prompt
    change, so it needs Rai's review. It would also need Azure eval, because the split is model output.
  - (c) Raise `CANDIDATE_TOP_K` to about 10. This is a setting change and not recommended: FQ-003 would enter at
    0.48 against 0.93, so it does not address the cause.
  - I recommend the fix above, or (b), not (c).

**What this PR does.** It adds tests only, with no code, threshold, §8, setting or Terraform change.
- `test_e116_part0_pgvector_candidates_include_fq003_when_the_splitter_drops_the_topic` replays the recorded split
  and pgvector candidates. It is `xfail(strict=True)` and fails on the cause, because FQ-003 is not in part 0's
  candidates. When a fix lands, it XPASSes and breaks the suite until the marker is removed.
- `test_e116_candidate_selection_keeps_fq003_once_retrieval_sees_the_topic` passes now. It pins that candidate
  selection (k, aggregation, family margin) keeps FQ-003 once retrieval sees the topic.
- **Limit:** a deterministic mock cannot reproduce the live splitter's span choice. The tests use recorded split
  offsets and recorded Azure scores as fixtures.
