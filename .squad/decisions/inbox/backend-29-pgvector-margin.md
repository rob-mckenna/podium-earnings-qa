### 2026-11-22: pgvector family margin 0.02 -> 0.01 (#29)
**By:** Backend

**Diagnosis (offline, from the M3 re-eval match_log; synthetic data, log not committed).** pgvector had 13 wrong
abstains + 1 incomplete multi-part. Causes:
- **Guard 2 margin (4 cases, picker right):** L4.3/E-093 (lead 0.012 over FQ-022), E-037 (0.016), E-059 (0.013).
  Leads are under 0.02 but over 0.01.
- **Negative lead (5 cases, picker right):** E-015, E-025, E-027, E-028, E-079. Another family outscores the pick
  by 0.016-0.078. Only margin 0 answers them (the unvalidated part of option 2).
- **Not margin (picker gets no/odd candidates):** L4.4/E-095 (`DCP`: FQ-003-P2 is absent from the 5 candidates, so the
  picker rightly abstains), E-101, E-116 part 1 (pick None), E-032 (P2 scores 1.0, picker returned None with
  context FQ-003).
- **tsquery (option 3) is not broken.** `build_tsquery("Where did DCP end the year?")` gives
  `where | did | dcp | end | the | year | (days <-> claims <-> payable) | (days <-> in <-> claims <-> payable)`.
  By PostgreSQL `to_tsquery('english', ...)` semantics, stop words are dropped and the stop word "in" inside a phrase
  becomes a distance-2 phrase (`'day' <2> 'claim' <-> 'payabl'`); the P2 text contains the phrase. Likely 4.4 cause:
  embedding/RRF. "DCP" means nothing to the embedding, and a lexical-only hit scores at most 0.5 after RRF
  normalisation, below the 0.85+ candidates present in both lists. Not confirmable offline (no PostgreSQL).

**Simulated options (flips among the 14 misses, assuming the picker's choice is final):**
| Option | wrong abstain -> correct | -> wrong | pgvector correct | Lab 4.1-4.9 |
|---|---|---|---|---|
| 0.01 (chosen) | 4 (L4.3, E-093, E-037, E-059) | 0 | 97/104 = 93.3% | 8/9 (4.4 still abstains) |
| 0 (Guard 1 only) | 9 (adds E-015, E-025, E-027, E-028, E-079) | 0 in the log | 102/104 = 98.1% | 8/9 |
| tsquery change | 0 (tsquery already correct) | 0 | 93/104 | 7/9 |

The log holds only the misses, so it cannot show how many currently-correct abstains or IR cases margin 0 would turn
into confident wrong answers. Margin 0 removes the guard that gave pgvector 0 confident wrong answers; it needs a
full Azure eval before it is considered.

**Choice:** `FAMILY_MARGIN_PGVECTOR` default 0.02 -> 0.01 (still a setting). Smallest change that clears the 90% top-1
target with 0 new wrong answers in the log. Search retriever, thresholds and the `RETRIEVER` default are unchanged.

**Open:** lab 4.4 (and E-095, E-032, E-101) are not margin issues, so "lab 9/9" is not met by this change. Needs an
Azure diagnostic: print text_ranked and vector_ranked for "Where did DCP end the year?". Candidate follow-ups (need
Rob's approval; they touch the retrieval contract): embed the synonym-expanded query for pgvector, or floor
phrase-matching lexical hits in RRF.

**Source:** PostgreSQL text-search docs (`to_tsquery`, `<->`, stop words). Not verified through mslearn (core
PostgreSQL semantics are not in Learn); re-check on Azure.
