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

**Decision (Rob, option A, 2026-11-26) — implemented on #116.** `_with_topic_context` may now carry into the first
part (part 0) behind a new flag, `TOPIC_CARRY_PART0` (proposed default `true`; **new §8 setting, pending Rob's approval**).
- **Narrow:** only when part 0 names no collateral topic of its own and the text before it (`text[0:part0.start]`, the
  dropped preamble) names a non-generic one. Only the SEARCH query changes (`medical: was the 88.9 in line with plan`).
  `part.text`, the published text, the picker question (with **no** carried context for part 0), guards and IR rules are unchanged.
  Single-part questions are still never carried. `false` = R2b exactly.
- **Recorded result:** candidates FQ-003 0.984127, FQ-003-P2 0.940465, FQ-006 0.939351, FQ-005-P2 0.896104,
  FQ-005 0.877878. The FQ-003 family leads by 0.044, above the 0.005 margin.
- **Exception to R2b (#76):** recorded in `.squad/decisions.md` ("E-116 — exception to #76 R2b ...").
- **Wiring:** `app/config.py` (`topic_carry_part0`), `.env.example`, `infra/app.tf` (`TOPIC_CARRY_PART0 = "true"`),
  SQUAD_BOOTSTRAP §8 row and §3.4 bullet, HANDS_ON_LAB Ask section. No threshold, margin or k change.
- **Option D:** off by default (#114). If turned on, it discards its guess whenever part 0 is carried
  (`_use_speculative` requires an uncarried query).
- **Prior Azure evidence (R2, #76 issuecomment-7135344220, C3), carry into the first part ON (picker saw the carried text then):**
  E-116 p1 abstain → FQ-003 on pgvector; SIM-A-19 p1 FQ-019-P1 → FQ-019 (acceptable, strict miss); P6/P12 carried
  with no wrong answer attributed. This fix is narrower: search only, no picker context.
- **Gate after merge:** Azure eval re-run (search and pgvector), no new wrong answers and no accuracy drop; report SIM-A-19 p1 strict.

**Tests (tests first).**
- `test_e116_part0_pgvector_candidates_include_fq003_when_the_splitter_drops_the_topic`: was strict-xfail, now a
  **required pass**. Replays the recorded split and pgvector candidates; FQ-003 is in part 0's candidates and is
  answered; the picker sees the bare part with no context; the published text is unchanged.
- `test_e116_flag_off_part0_is_searched_bare_as_before`: flag off → the recorded bare candidates (old behaviour).
- R2b tests: `test_t1_part_1_without_a_topic_word_is_searched_with_the_dropped_preamble_topic` (search, pgvector),
  `test_t1_part_1_with_its_own_topic_word_is_never_carried` (search, pgvector),
  `test_t1_flag_off_part_1_is_never_carried_even_when_the_splitter_dropped_its_preamble` (search, pgvector); t2 unchanged.
- `test_topic_carry_part0_is_on_across_defaults_section_8_terraform_and_env_example`.
- `test_e116_candidate_selection_keeps_fq003_once_retrieval_sees_the_topic` (unchanged): k, aggregation and the
  family margin keep FQ-003 once retrieval sees the topic.
- **Limit:** a deterministic mock cannot reproduce the live splitter's span choice; the tests use recorded split
  offsets and recorded Azure scores as fixtures.

**Follow-up for Rai (not part of this fix): Option B.** A splitter prompt rule that keeps a lead-in topic phrase
("On X, …") with the part it introduces. That would fix the cause upstream (the shown part would read "on medical
cost, was the 88.9 in line with plan"), but it is a prompt change on model output, so it needs Rai's review and its own
Azure eval. Option C (raise `CANDIDATE_TOP_K` to ~10) stays rejected: FQ-003 would enter at 0.48 against 0.93.

**Housekeeping:** the diagnostic scripts in `/home/LogFiles/retrieval-e116/` on the app were deleted (2026-11-26).