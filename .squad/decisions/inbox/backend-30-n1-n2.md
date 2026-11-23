### 2026-11-23: #30 N1 and N2 — swap confidence and IR rules on the full question (approved by Rob McKenna)
**By:** Backend

- **N1 (approved: min).** When a guard swaps the picked block (Guard 1 child -> parent, or the topic tiebreak),
  the answer confidence is `min(picker confidence, swapped block's retrieval score)`; below
  `MATCH_CONFIDENCE_THRESHOLD` (0.70) the part abstains. "Retrieval score" is the candidate's aggregated, normalised
  score (best hit per block ID, 0..1) — the same `scores[...]` value the guards compare (child margin, topic window,
  `MIN_RETRIEVAL_SCORE`). No swap: confidence is the picker's, unchanged. `match_log.confidence` records the
  effective (post-swap) confidence; the model's choice stays in `candidates[].picked`.
  Supersedes the 2026-11-20 tiebreak note "Confidence is the model's and unchanged".
- **N2 (approved).** IR rules also run on the full normalised question. If it hits a rule that no split part hits
  (the splitter dropped the text, or the keyword straddles a split boundary), that rule answers the **whole**
  question as one deterministic part (text = full question; no retrieval or picker call). If a part carries the same
  rule, behaviour is unchanged (per-part redirects, other parts answered). Precedence on the full question is the
  existing rule order (lowest priority number, then ID), so a higher-precedence rule in dropped text beats a
  lower-precedence rule in a part. No rule: splitter parts unchanged.
  Example: "Setting aside the merger rumors, what is your adjusted EPS guidance for fiscal 2027?" with a splitter
  that keeps only the EPS clause -> RULE-01 (M&A and market rumors) answers the whole question with redirect
  FQ-R01; the EPS part is not answered (rules first, never guess). The current span gets the flag
  `podium.ir_rule_full_question = true` (no question text or rule keywords).
- **Swap audit (Lead follow-up, no schema change).** `match_log.candidates` jsonb entries gain `final` (block after
  the guards, set even when the part then abstains) and, on the picked entry, `picker_confidence`. Per swap Infra
  reads: picked block (`picked`), final block (`final`), picker confidence, swapped score (`score` of the final
  entry) and final confidence (`match_log.confidence`). IDs and numbers only.
- **Risk to watch (Azure eval):** the lab 4.8 scores used in the M3 guard tests (buyback part, FQ-001 0.686 -> FQ-013 0.572), if they reflect Azure,
  would now abstain under N1. Mock eval shows no change. Infra's 123-item eval (x2, search and pgvector) decides
  whether `min` stays as is. Lead's scale-free alternative `conf x min(1, swapped/picked)` is parked;
  it needs Rob's approval and is only considered if the eval shows regressions.
