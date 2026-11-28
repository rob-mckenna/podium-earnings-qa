### 2026-11-28: `progress_done` / `progress_total` added to §6 `eval_run`
**By:** Backend (PR #147, M7 S1)
**What:** Rob McKenna approved progress_done/progress_total in §6 eval_run (2026-11-28). Both are
`int NOT NULL DEFAULT 0`, matching `EVAL_DDL`. They count the items run and planned (item × retriever × repeat), so
the run detail reports progress without counting `eval_result`. `tests/test_eval_contract.py` now pins the §6
`eval_run` column list (names and any documented types) to the DDL.
**Why:** This resolves the open question from Tester's M7 S1 note (columns beyond the §6 list).
