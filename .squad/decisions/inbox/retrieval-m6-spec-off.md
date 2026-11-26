# Retrieval: LIVE_SPECULATIVE_PART0 off by default (M6, D off)

- **Decision (Rob):** `LIVE_SPECULATIVE_PART0` defaults to `false` in `app/config.py`, `.env.example`,
  `infra/app.tf` (the app setting stays, now `"false"`) and the §8 row; §3.4 says it is off by default. The
  option D code path (`app.retrieval.speculate`, `RetrievalCore._speculate` / `_use_speculative`) and its tests
  stay, so `true` turns it back on. Early start (J) is unchanged.
- **Why (M6 Azure re-run 2, Tester, 2026-11-26, squad/m6-live 9b7ee5c, live suite 7 runs, n = 119 each):**

  | | search p50 | search **p95** | search max | over 2500 ms | pgvector p95 |
  |---|---|---|---|---|---|
  | Previous re-run (7f6189c) | 2360 | **3963** | 5339 | – | 3925 |
  | A: J + D | 1594 | **3054** | 3880 | 11/119 | 2939 |
  | B: J only (D off) | 1638 | **3457** | 5741 | 25/119 | 3406 |
  | Gate | | **≤ 2500** | | | |

  - J + D misses the gate by about 550 ms (J alone by about 960 ms). Every sample at or above A's p95 is a
    model-split question whose guess was discarded (S-19 ×5, S-16 ×1).
  - D on added **one confident wrong answer**: E-116, pgvector, run 7, part 0 → FQ-005-P2 at 0.72 (above the
    0.70 threshold). It came from the normal pick after the guess was discarded, but it appeared only with D on
    (0/7 with D off). Read conservatively, Rai's "0 confident wrong" rule flips D to false.
  - D also caused A's only behaviour miss (S-19 part 0 → FQ-019, acceptable but a strict miss, in the one run
    where the guess was used) and costs about +25% chat calls (+80 pick and +80 embed per 7-run live suite).
  - Single-part questions already pass on J alone: search p95 2045 ms (A) / 2243 ms (B), n = 91.
- **Not in this change:** E-116 investigation (separate task), the gate, §3.7 and §7 (Lead is editing those).
- **Infra:** plan/apply at the next redeploy (Infra), with the usual plan summary first; expected one in-place
  app-setting update (`"true"` → `"false"`). No Azure calls were made for this PR.
