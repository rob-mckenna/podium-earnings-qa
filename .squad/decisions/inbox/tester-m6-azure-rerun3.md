# Tester: M6 Azure re-run 3 (squad/m6-live 9042d15; D off, TOPIC_CARRY_PART0=true)

2026-11-26 20:27–23:30 UTC on the demo app, approved by Rob. The full write-up is Tester's local session report (not committed).

**§3.7 split gate (search, 8 live runs, timed from the question close):**

| Bucket | n | p95 | max | Last-word p95 / max | Result |
|---|---|---|---|---|---|
| Single-part | 109 | 1620 | 3430 | 2442 / 4135 | PASS |
| Multi-part | 27 | 3059 | 3207 | 3761 / 3910 | PASS, PROVISIONAL (n < 30) |

- Close → `question.detected` p95: 716 ms overall (single 124, multi 1332).
- Labelled part count ≠ published: S-22 (1 → 2) in 4/8 runs, S-19 (2 → 1) in 1/8 runs.

**E-116 eval (static, 7 runs; strict mean vs re-run 2):**
- search 139.00 vs 141.29 (−2.29): **FAIL**.
- pgvector 134.29 vs 133.71 (+0.58): PASS.
- Confident wrong: 0 everywhere (static, elive, and live on both retrievers).

**Watch list:**
- E-116: partial. pgvector 0/7 → 4–5/7; search −1 per 7.
- E-119: unchanged. E-122: RULE-01 on part 0 in 28/28.
- E-115, E-117, E-121, E-123: unchanged.
- E-118 and E-120: moved by splitter variance only (not carried; they moved the other way in elive).
- No single-part question got a part-0 carry.

**New regression for Retrieval / Lead:** SIM-A S-19 part 0 is now FQ-019 (acceptable parent) instead of
FQ-019-P1, in 16/16 live runs on both retrievers. The picker still picks FQ-019-P1, but guard 1 (child over
parent margin) swaps it to the parent. The carry puts "Medicaid" into part 0's query, which brings FQ-019 into
the candidates. The same swap happens when the splitter keeps the preamble.
- The app's `noise_still_matched` check fails 0/8.
- S-19 part-1 strict is unchanged (search 2/7, pgvector 7/8).

Suggestion: run guard 1 on the part's uncarried scores, or treat carried words like a context block. Then retest
S-19 and E-116 together.

Postgres and the DB pool stayed up, so the #115 rebuild wasn't exercised. Raw results stayed on the demo app's log share (not committed); my scripts there are deleted. No commits.

_Sanitized copy committed for PR #125 review (Lead item 6): resource names and local paths removed; figures unchanged._
