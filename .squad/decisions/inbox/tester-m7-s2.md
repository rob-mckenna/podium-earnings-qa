# Tester — M7 S2 retrieval suite decisions (#8, plan v2 S2)

Date: 2026-11-28 · Branch: `squad/m7-s2-retrieval-suite` · Requested by: Rob McKenna

1. **Ask semantics, proven.** The suite calls `RetrievalCore.ask(question, context, retriever, mode="eval")` with
   the same rules `/api/practice/ask` uses (`load_rules_from_store`, default synonyms). Only `follow_up` items pass
   `context_id`. Test A6 checks that the suite's `AskResult` equals the Admin `/api/practice/ask` response on the
   mock for 5 items (single, multi-part, rule redirect, OOS, an unlabelled extra part). Timings are excluded. The
   rows scored from both payloads must also be equal.
2. **Candidates and scores come from the core's own match_log records**, via a pass-through store (`_TeeStore`)
   on a shallow copy of the item's adapters. `match_log` is still written with `mode='eval'`. The records'
   question text stays in memory and is never put into a row. There is no change to `app/retrieval/`.
3. **Post-guard order** = the `final` block first, then the rest by retrieval score.
   - `top_block_id`/`top_score` = the first entry in that order, for every retrieved part including abstains.
   - They are null for rule redirects, errors, and parts where retrieval found no candidates (mock: E-015).
   - Candidates are capped at 10.
4. **Scoring**:
   - Labelled part i is scored against published part i.
   - A missing published part is `abstain` with `missing_part: true`.
   - An extra published part is `unlabelled` and appears in no denominator. Mock E-004 publishes one, so `unlabelled_parts` = 1.
   - An error records one row per labelled part.
   - Confident-wrong has no confidence clause.
5. **Targets** (METRICS.md §7):
   - Azure judges confident_wrong, redirect_recall and no_answer_on_abstain on every repeat; top1, abstain_precision and multi_part_coverage (lenient) on the mean.
   - Mock binds only confident_wrong and redirect_recall.
   - The other mock figures are regression floors pinned per retriever in `tests/test_eval_retrieval.py`. They are not targets in the report.
6. **Report hook.** `core.REPORT_SECTIONS`: a list of renderers that `markdown()` appends (a 3-line change in
   `core.py`). The retrieval module registers the A/B side-by-side table, the A/B disagreements list (a flip is
   marked when `correct_k` differs), and the #84 floor sweep table, which is labelled advisory and in-sample (D8).
7. **Registration.** `app/eval/retrieval.py` registers `retrieval` at import. `app/eval/__main__.py` imports it at
   module level, so the CLI tests' monkeypatch still overrides it. S5 (API) must import `app.eval.retrieval` too.
8. **Deferred to S4 (live)**: `issue_123_abstain`, `issue_122_unmatched`, `answered_non_question`. S2 emits
   `confident_wrong`, `e018_confident_wrong` and `multi_part_below_7_of_9` (one flag per repeat below 7/9).

## Open questions (Rob / Coordinator)

- **Mock confident-wrong is 6 per retriever, not 0.** The parts are E-032, E-049, E-059, E-094, E-095 and E-101,
  all retrieval answers from the lexical mock. METRICS §7 says mock = 0 every repeat, so every full mock run has
  verdict `fail` (CLI exit 1). That affects the S7 smoke run. The tests hold these six as a ceiling. Options: keep
  the target and accept fail, or make mock confident-wrong a regression ceiling (a §7 change).
- **The pacer applies in mock.** Reserving 7 chat calls per item at 40/min makes a full `--retriever both`
  mock CLI run take about 7 virtual minutes per repeat. The tests use a fake clock. Consider skipping the pacer
  when `MOCK_AZURE=true` (core/S5 owner).
- **#68 is not visible in mock.** E-018 abstains on both retrievers.
