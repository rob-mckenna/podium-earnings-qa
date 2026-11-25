# Retrieval: FAMILY_MARGIN_PGVECTOR 0.02 → 0.005 (M6, PR E)

- **Decision (Rob, approved):** the default `family_margin_pgvector` in `app/config.py` changes from 0.02 to
  0.005. `FAMILY_MARGIN_SEARCH` (0, off), `MIN_RETRIEVAL_SCORE` (0, off), the 0.70 threshold and abstain
  semantics are unchanged. It isn't set in Terraform or docs, so only the code default changes; nothing is applied.
- **Why:** SIM-A S-6 on pgvector was a guard chain. Q1's family gap (FQ-001 0.9357 vs FQ-013-P1 0.9262 = 0.0095)
  was below 0.02, so Q1 abstained; S-6 then had no context and Guard 1 swapped FQ-001-P1 → FQ-001. An offline
  replay of the pulled live `match_log` (pgvector, 140 parts, 7 runs) gives strict 101 → 115 and lenient
  122 → 129 with 0 wrong. A negative-gap pick (another family leads, SIM-B seq 10) still abstains.
- **Risk:** the historical Azure static eval showed one confident wrong at 0.01 and one at 0 (gaps not logged),
  so 0.005 isn't assumed safe. **Gate:** the approved Azure re-run (static + live) after the next PRs merge. If any
  confident wrong appears, revert to 0.02.
- **Tests:** `test_sim_a_q1_and_its_follow_up_s6_on_pgvector` pins Q1/S-6 with the logged scores at the new
  default and documents the old 0.02 chain. The per-retriever test now uses a gap below 0.005.
- Evidence: `m6-eval-diagnosis.md` §6 (session files), `diag-pull/margin.py`.
