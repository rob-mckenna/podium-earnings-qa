# Tester: M6 Azure re-run 4 (E-116 option 1, #120 @ 3586e07)

**Date:** 2026-11-27 (02:33–04:30 UTC) · **By:** Tester · **Requested by:** Rob McKenna
**Report:** Tester's local session report, harness and raw results (not committed).

## Results against Rob's criteria

- **(a) 0 confident wrong: PASS.** Static covered both retrievers with 7 repeats each. Live covered search
  (7 runs) and pgvector (2 runs).
- **(b) SIM-A-19: PASS.**
  - Part 0 is FQ-019-P1 in 7/7 search runs and 2/2 pgvector runs, with 0 guard swaps (re-run 3: FQ-019 8/8).
  - Part 1 is FQ-019 in 5/7 search runs (r3 2/8, r2 2/7) and 2/2 pgvector runs.
- **(c) No accuracy drop vs re-run 2:**
  - **pgvector: PASS**, 136.71 vs 133.71 (+3.00).
  - **search: FAIL (marginal)**, 140.86 vs 141.29 (−0.43). This is not split variance:
    - E-118, E-120 and E-122 net 0 vs re-run 2, and none were carried.
    - The residual is 3 parts over 7 runs: E-116 part-0 no-pick 2/7 vs 1/7 (carry, same as re-run 3) and one
      E-046 picker abstain.
    - Neither is on #120's code path.

## Overall verdict

**FAIL on the letter of (c), search.** (a) and (b) pass, and #120 works as intended. **Rob to decide whether to
waive the −0.43 as picker noise.** It is inside re-run 2's own run-to-run range (139–143).

## Split gate

- **The multi-part PROVISIONAL label clears.** Search multi-part combined with re-run 3: n 51, p95 3059 ms,
  max 3207, last-word p95 3761 / max 3910.
- Single-part combined: n 204, p95 1634.

## New watch items

- SIM-B S-10 abstains 2/2 on pgvector (FQ-009-P1 15/15 before).
- SIM-A S-11 part 1 abstains 1/7 on search.

Both are abstains, not wrong answers, and neither is on the carry path.

No repo commits. My scripts on the app were deleted.

_Sanitized copy committed for PR #125 review (Lead item 6): resource names and local paths removed; figures unchanged._
