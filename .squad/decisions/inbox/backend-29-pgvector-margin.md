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

**Azure eval (Infra, eval5, pgvector, 104 single-answer):**
| Margin | Correct | Confident wrong |
|---|---|---|
| 0.02 | 94 | 0 |
| 0.01 | 97 | 1 (E-116 piece 1 -> FQ-005-P2) |
| 0 | 102 | 1 (E-095 -> FQ-022) |

Search 103, IR 12/12, lab 9/9. Multi-part 7/9 on all three. The margin default **stays 0.02** (0.01 reverted). The
simulation above wrongly assumed the picker's pick is safe: a lower margin lets wrong picks through.

**Real cause of 4.4 (Azure diagnosis):** the keyword leg ranked FQ-003-P2 3rd of 33 because generic words (end, year,
did) match 29 docs; vector ranked it 37th (cos 0.26); fused RRF put it 8th, FQ-022 1st (0.91).

**Fix (pgvector keyword query only, `build_tsquery`):**
1. When a synonym group matches, the tsquery is only that group's terms (multi-word as phrases) plus figures. Generic
   words are dropped, so FQ-003-P2 is the only keyword hit (rank 1, plus vector rank 37 = about 0.81 fused) and
   FQ-022 is vector-only (at most 0.5). With no synonym match the query is unchanged.
2. Figures stay whole (`88.9`, not `88 | 9`): `to_tsvector('english', '88.9%')` indexes the token `88.9`, so the old
   split never matched figure-bearing blocks.
Search retriever, margins, thresholds and the `RETRIEVER` default are unchanged.

**Multi-part:** E-116 piece 1 ("on medical cost, was the 88.9 in line with plan") had no FQ-003 candidate; the
`88 | 9` split (fix 2) is the likely cause, so the fix is expected to address it (confirm on Azure). E-120 abstains
because FQ-020 (0.992) and FQ-019 (0.976) are within the margin: a margin effect, not addressed here.
**Source:** PostgreSQL text-search docs (`to_tsquery`, `<->`, stop words). Not verified through mslearn (core
PostgreSQL semantics are not in Learn); re-check on Azure.
