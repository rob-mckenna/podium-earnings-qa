# Retrieval: #76 topic carry targets parts 2+ only; picker gets the part plus a labelled context

- **Date:** 2026-11-24
- **PR:** #76 (M6 S7, #66 / #65 part 2). Revision by Retrieval under the reviewer lockout (Backend and Tester locked out).
- **Authority:** Lead decision on the R2 failure (#76 issuecomment-7135613205), after Infra's R2 results
  (issuecomment-7135344220) against Lead's R2 spec (issuecomment-7131706699) and Rai's 🟡 review (issuecomment-7125004739).
- **Deviation recorded before coding.** Lead's pre-agreed fallback order was 1 (drop the preamble from the carry
  source), 2 (extend `GENERIC_TOPIC_WORDS`), 3 (Rai's labelled picker hint). For **C3** (part 1 carried after the live
  splitter dropped the analyst's preamble) we skip fallback 1 and use Infra's option (b) instead:
  - **Part 1 is never rewritten.** The carry applies only to parts 2 and later (by `start` order). The carry *source*
    is unchanged: the nearest earlier stretch from position 0, including a preamble the splitter dropped.
  - Why not fallback 1: the defect is in the carry *target*. Fallback 1 would remove the only carry that gets pgvector to
    FQ-019 on SIM-A Q6 part 2 (R2: OFF 0/3, ON 3/3), and it does nothing for C1 (P12's topic comes from part 1 itself).
- **C1/C6 (topic-switch probes confident-wrong on search): fallback 3, now required.**
  - Retrieval (embed + search) still uses the carried string `"<topic words>: <part>"`.
  - The picker gets the **part text** as the question and the carried words as a separate, labelled `context`
    argument (`Picker.pick(question, candidates, *, context=None)`). `context` is `None` when nothing was carried, and
    then the picker prompt is byte-for-byte the R2 prompt.
  - The guards (`_guarded`, `_topic_tiebreak`) get the **part text**, so the carried topic can't steer the tiebreak.
  - One sentence is added to `PICK_SYSTEM` (Lead's wording); Rai reviews it before R2b.
- **Unchanged:** no per-question rules; `MATCH_CONFIDENCE_THRESHOLD` 0.70; IR rules and rule matching; guard logic and
  margins; displayed part text; `GENERIC_TOPIC_WORDS`; single-part skip; `low_retrieval_support` floors (search 0.50,
  pgvector 0.60; Lead (d)). The carried words are not logged, put in spans or `match_log`; `podium.topic_context`
  stays a boolean.
- **If R2b fails:** stop; Lead takes the evidence to Rob (ship #65 alone, or accept the abstains). No further fallback in #76.
