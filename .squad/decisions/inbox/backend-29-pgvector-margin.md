### 2026-11-22: pgvector keyword query: a matched synonym outweighs generic words; figures stay whole (#29)
**By:** Backend

The family margin stays at **0.02**. Rob approved the keyword-query fix in `build_tsquery` (pgvector only).

**Root cause (lab 4.4, "Where did DCP end the year?", target FQ-003-P2).** The keyword leg ranked FQ-003-P2 3rd of 33,
because the generic words "end", "year" and "did" matched 29 docs. The vector leg ranked it 37th (cosine 0.26). Fused
RRF put it 8th, behind FQ-022 (1st). Separately, the tsquery split figures: `88.9` became `88 | 9`, which never
matched figure-bearing blocks (`to_tsvector('english', '88.9%')` indexes the token `88.9`, a `float` token).

**Decision.** In `build_tsquery` (pgvector only): when a synonym group matches, the tsquery is that group's terms
(multi-word synonyms as phrases, `a <-> b`) plus figures, and generic words are dropped. Figures are kept whole
(`88.9`). With no synonym match the query is unchanged. The search retriever, margins, the 0.70 confidence threshold
and the `RETRIEVER` default are unchanged.

**Rejected margins (Azure, pgvector, 104 single-answer, before the fix):**
| Margin | Correct | Confident wrong |
|---|---|---|
| 0.02 (kept) | 94 | 0 |
| 0.01 (rejected) | 97 | 1 (E-116 piece 1 -> FQ-005-P2) |
| 0 (rejected) | 102 | 1 (E-095 -> FQ-022) |

**Azure result at `81241f6` (2 runs, margin 0.02):**
| Retriever | Single-answer /104 | Confident wrong | Lab /9 | IR /12 | Multi-part /9 |
|---|---|---|---|---|---|
| pgvector | 99 (95.2%) | 0 | 9 | 12 | 8 |
| search | 103 | 1 (E-047, unchanged) | 9 | 12 | not measured in the table |

Still abstaining (not wrong): E-015, E-025, E-027, E-028, E-079 and E-116 piece 1. E-116 piece 1 is likely a near-tie
with its own if-pressed children under the family margin. The figure fix did not resolve it.

**Known limit.** In the 31 eval items with a shared synonym, topic words no longer reach the keyword leg. Vector,
picker and guards separate the families there. Follow-ups are in the issue being filed.

**Source (PostgreSQL 19 docs, verified):**
- `to_tsquery` discards stop words and normalises tokens; operators are `&`, `|`, `!`, `<->`:
  https://www.postgresql.org/docs/current/textsearch-controls.html (12.3.2 Parsing Queries)
- `phraseto_tsquery` and `<->` (phrase search): same page (12.3.2)
- Token types, including `float` for `88.9`: https://www.postgresql.org/docs/current/textsearch-parsers.html (12.5 Parsers)
