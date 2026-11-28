### 2026-11-28: M7 S0 — eval contract and D9 baseline frozen
**By:** Lead
**What:** M7 S0 (#8 plan v2, D1–D3, D5, D9 as approved by Rob) freezes the eval API (§7 "Eval contract",
`tests/contracts/eval.*.json`), the `eval_run`/`eval_result` tables (§6, never purged), the D2 settings (§8:
`EVAL_MAX_CHAT_PER_MIN` 40, `EVAL_RUN_TIMEOUT_S` 14400, `EVAL_DEFAULT_REPEATS` 1) and the metric spec
(`app/eval/METRICS.md`). The new baseline `m7-v1` is pinned in `app/eval/baseline.json` on the committed data:
123 items / 133 parts, top-1 /104, 13 redirect parts, 10 `ABSTAIN` parts, 9 multi-part items (19 parts); grading
196 key points (154 covered/partial, 24 missing, 18 incorrect; 49 in the 15 paraphrase answers), 15 wrong-figure
answers; live 17 questions, 20 sub-questions, 9 reminders. M6's 140.86 / 136.71 stay history only.
**Why:** Every later M7 slice (S1–S8) builds against one shape and one denominator set; `tests/test_eval_contract.py`
fails if the data, the pin, the schemas or the bootstrap drift.
**Open (for Rob / owners, not decided here):** see the S0 PR notes — live `answered_non_question` kept as a
diagnostic outside confident-wrong; custom 422 handler (S5, Security); no M6 rerun-4 golden test without Tester's
probe rows; `config.py` / `.env.example` / Terraform wiring of the EVAL_* settings left to S1 and Infra.
