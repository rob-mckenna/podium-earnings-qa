### 2026-11-25: Guard 1 counts a parent answered by an earlier part as context; S-19 part 2 may abstain (Retrieval)
**By:** Retrieval (approved by Rob McKenna, M6 Azure eval fix plan) · **Branch:** `squad/m6-live-guard-sibling`

- **Guard 1:** a child (if-pressed) pick is no longer swapped to its parent when an **earlier part of the same
  question** was answered with that parent. This is treated like a follow-up asked in the parent's context.
  - Parts are still answered in order. Only earlier, non-abstained parts count, and only the exact parent.
    Another family, a sibling child or a later part doesn't count.
  - Single-part questions are unchanged (E-047 still answers FQ-019).
  - "Answered" means **proposed by Podium (≥ 0.70, not abstained), not IR-confirmed**. If IR later clears or
    overrides the earlier part, the later part keeps the child: it is approved collateral the picker chose at
    ≥ 0.70, and a human still confirms it. Do not reuse `answered` as "confirmed context" (Security N1, Lead N2
    on #103).
  - Thresholds, margins, the picker prompt and `data/` are unchanged.
- **Evidence:** Azure `match_log` for SIM-A S-11 part 2. The picker chose FQ-003-P1 at 0.99 in 14/14 rows, and
  Guard 1 swapped it to FQ-003 (search 0.870 vs 0.652; pgvector 0.992 vs 0.961). Part 1 is FQ-003.
- **S-19 part 2** ("is acuity stabilizing"): the live harness `noise_still_matched` row now holds when the part
  matches FQ-019 **or abstains**. Any other block still fails, and part 1 must still match FQ-019-P1.
  - The strict and lenient sub-question metrics are unchanged.
  - `data/README.md` now reads "FQ-019-P1, then FQ-019 or abstain (never another block)" (Rob approved the
    reword, follow-up PR).
- **Not changed:** SIM-A S-6 on pgvector. The log pull showed it's a guard chain: Q1's family-margin abstain
  leaves no follow-up context, then Guard 1 runs. Options are in `m6-eval-diagnosis.md` §5 and need Rob.
