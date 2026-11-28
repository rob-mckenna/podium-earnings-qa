### 2026-11-26: M6 Azure re-run 2 (J + D, 9b7ee5c): gate FAIL; set LIVE_SPECULATIVE_PART0=false; fallback supported
**By:** Tester (requested by Rob McKenna)
**What:** On Azure (06:10–10:24 UTC, after Postgres was restarted), I ran the live suite 7× with D on (A) and 7× with
D off (B; process env only), then the static set 7× plus Rai's items in live mode with D on and off (C). Serial,
at most 40 chat calls/min, **0 429s, 0 PICK_CALL_FAILED**.

**Gate (search, question end + part-0 emit, target p95 ≤ 2500 ms):**
- A (J + D): p95 **3054** ms.
- B (J only): p95 **3457** ms.
- Last re-run: 3963 ms. Both arms FAIL.
- Every sample at or above A's p95 is a model-split question with a discarded guess (S-19, S-16). D's guess
  matched the split 28/56 times.
- Single-part questions pass on J alone: p95 2045 (A) / 2243 (B), n=91.

**Correctness:**
- 0 confident wrong answers in A, B and static C.
- **1 confident wrong in C's live-mode arm with D on:** E-116, pgvector, run 7, part 0 → FQ-005-P2 at 0.72. The
  guess was discarded, so the answer came from the main pick, but it appeared only with D on.
- D also caused the one behaviour failure (S-19 p0 FQ-019 when the guess was used; acceptable, but a strict miss).
- Static strict: search 141.3, pgvector 133.7 (last 139.4 / 133.7). Live strict: search 129/128, pgvector 112/112
  (last 132 / 108).
- Follow-up abstains: static 0/196.
- Rai's items: E-122 part 0 RULE-01 with 0 guesses 14/14. E-118/E-120 collapses abstain or answer an expected
  part. S-22 extra part is FQ-004 only.

**question.detected delay** from the last final: p95 1728 / 1544 ms. It waits for the split on multi-part
questions. That is above 500 ms, so add `question.closed`.

**Why:** Per Rai's rule, read conservatively, D goes false. D doesn't reach the gate, and it adds 25% chat calls.
The data supports the fallback: J + whole-question pick + single-part gate. Whole-question pick is estimated at
about 2009–2243 ms p95. That correctness is not measured yet, and the single-part gate needs n ≥ 100 (8 runs).
Retrieval should also look at the pgvector E-116 → FQ-005-P2 risk.

**Report:** Tester's local session report (not committed). No app-setting, Terraform, capacity or code changes.

_Sanitized copy committed for PR #125 review (Lead item 6): resource names and local paths removed; figures unchanged._
