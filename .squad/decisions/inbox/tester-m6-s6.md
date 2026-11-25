# Tester — M6 S6 decisions (live acceptance suite and latency harness)

Date: 2026-11-24. Branch `squad/m6-live-eval`. Refs #62, #7.

1. **Harness location and CLI.** `app/eval/live.py` + `app/eval/__main__.py`, run as
   `python -m app.eval --suite live --retriever search|pgvector|both --runs N --scripts SIM-A,SIM-B --speed 1
   --clock real|virtual --out PATH` (SQUAD_BOOTSTRAP.md §3.8). It lives in `app/` (not `scripts/`) so the
   packaged zip carries it and it can run inside the App Service container, where the private data plane is
   reachable. Other suites (retrieval, grading, A/B) stay M7. Reports go to `eval-results/` (git-ignored) as
   JSON + Markdown; block, question and stage data only, never transcript text, session or object IDs.
2. **D2 gate metric.** Per question: `question_end_ms` (end-detection silence wait) + `candidates_emit_ms` of
   part 1, from `latency.sample`. Valid only when MOCK_AZURE=false, wall clock, speed 1, `search` retriever ran,
   and n ≥ 100; otherwise `passed` is null and the report lists the reasons. Pass = p95 ≤ 2500 ms.
   One run of SIM-A + SIM-B = 17 questions, so the default 6 runs give 102 samples (~6 min wall time per
   retriever at ×1).
3. **Percentile method.** Nearest rank (smallest value with ≥ p% of samples at or below it); no interpolation.
4. **Matching (revised by Retrieval after Lead B1 on PR #96).** README behaviour rows and the acceptance
   verdict match the exact `expected_id` only (the README names exact IDs). The §3.8 sub-question metric is
   reported twice: `sub_questions_matched_strict` (expected_id only) and `sub_questions_matched` (expected_id
   or an `acceptable_ids` entry, the README's "incl. acceptable parent"). `ABSTAIN` means abstained with no
   match in both.
5. **Mock misses are strict xfails, not fixes.** In mock mode (lexical BM25) three README parts abstain:
   Taylor Brooks part 1 → FQ-003, Avery Chen nested → FQ-001-P2, Jamie Rivera part 2 → FQ-019 (#66).
   The Azure replay is the authority; when one starts matching, its xfail fails and must be removed.
6. **Data fix (Rob's #7 Q2).** SIM-A seq 24 (`Q8`) `follow_up_of` is `Q7`, not `Q6`, in
   `data/live_simulation_script.json` and `scripts/generate_synthetic_data.py`; the S2 special case is gone.
7. **Azure run (not done; needs a deployment and Rob's go-ahead).** In the app container shell
   (`az webapp exec -g <rg> -n <app>`, or the portal's browser SSH; `az webapp ssh` is legacy), from the app
   directory: `python -m app.eval --suite live --retriever both --runs 7 --clock real --speed 1`.
   Use `--runs 7` (119 samples): with 6 runs (102) two missing part-1 samples make the gate NOT VALID.
   The run writes `live_session`/`live_event`/`selection_audit`/`match_log` (`mode='live'`) rows with
   `created_by_oid=eval-live-harness` to the demo database; retention purges them (#59/#53).
   Open question: whether the SSH shell sees the app settings and the managed identity endpoint
   (IDENTITY_ENDPOINT/IDENTITY_HEADER); if not, export them from `/proc/1/environ` first or run from a
   deployment slot / jump host inside the VNet.
