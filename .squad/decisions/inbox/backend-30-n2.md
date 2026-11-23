### 2026-11-23: #30 N2 — IR rules also run on the full question; N1 dropped (decided by Rob McKenna)
**By:** Backend

- **N2 (approved, shipped in #45).** IR rules also run on the full normalised question. If it hits a rule that no
  split part hits (the splitter dropped the text, or the keyword straddles a split boundary), that rule answers the
  **whole** question as one deterministic part (text = full question; no retrieval or picker call). If a part carries
  the same rule, behaviour is unchanged (per-part redirects, other parts answered). Precedence on the full question
  is the existing rule order (lowest priority number, then ID), so a higher-precedence rule in dropped text beats a
  lower-precedence rule in a part. No rule: splitter parts unchanged.
  Example: "Setting aside the merger rumors, what is your adjusted EPS guidance for fiscal 2027?" with a splitter
  that keeps only the EPS clause -> RULE-01 (M&A and market rumors) answers the whole question with redirect
  FQ-R01; the EPS part is not answered (rules first, never guess). The current span gets the flag
  `podium.ir_rule_full_question = true` (no question text or rule keywords).
- **Swap audit fields (behaviour-neutral, kept).** `match_log.candidates` jsonb entries gain `final` (block after
  the guards, set even when the part then abstains) and, on the picked entry, `picker_confidence`. Per swap: picked
  block (`picked`), final block (`final`), picker confidence, swapped score (`score` of the final entry), final
  confidence (`match_log.confidence`). IDs and numbers only; no schema change. Input for #46.
- **N1 dropped from #45 (Rob).** `min(picker confidence, swapped block's retrieval score)` was evaluated on Azure
  (#45 issuecomment-7095228031): the `search` retriever abstained on 5 previously correct items plus lab 4.8,
  because search's swapped-block scores (~0.50–0.66) sit on a different scale from picker confidence and the 0.70
  threshold. Post-swap confidence stays the picker's (main's behaviour, unchanged). The 2026-11-20 tiebreak note
  "Confidence is the model's and unchanged" stands.
- **N1 follow-up tracked in #46; E-047 (confident wrong on `search`, also on main) in #47.** Candidate: Lead's scale-free formula
  `confidence = picker confidence x min(1, swapped score / picked score)` (penalises a swap only by how much weaker
  the swapped block retrieved than the pick, independent of each retriever's score scale). Needs Rob's approval and
  an Azure eval (search and pgvector, x2) before use.
