# M7 evaluation metrics (frozen in S0)

Source of truth for how every M7 eval figure is computed and judged. It implements `SQUAD_BOOTSTRAP.md` §3.8 and
`data/README.md` "Demo targets", with Rob's decisions D1–D9 on #8 (M7 plan v2, approved 2026-11-28). The API and
row shapes are in `SQUAD_BOOTSTRAP.md` §7 "Eval contract" and `tests/contracts/eval.*.json`. The item lists and
denominators are pinned in [`baseline.json`](baseline.json) and checked against `data/` by
`tests/test_eval_contract.py`. Changing a formula, a denominator or a target here is a metric-contract change:
ask Rob first.

## 1. Baseline (D9)

- **M7 starts a new baseline, `m7-v1`, on the committed data only:** `data/eval_set.jsonl` (123 items, 133 parts),
  `data/practice_answers.jsonl` (60 answers, 196 labelled key points) and `data/live_simulation_script.json`
  (2 scripts, 17 questions, 20 sub-questions). `baseline.json` pins the SHA-256 of each file's canonical JSON and
  every item list below.
- A run is labelled `baseline: "m7-v1"` only when it used the full item set (`item_ids` null) and the data hashes
  match the pin. Any other run is `baseline: null` and is not compared with the baseline.
- **M6 history, not compared:** the M6 "static strict" means (rerun 4: `search` 140.86, `pgvector` 136.71; rerun 2
  range 139–143) are kept in `.squad/decisions.md` as history. They are above 133 because they also scored the
  uncommitted Lab /9 and IR /12 probes from Tester's scripts. They are not compared with any M7 number.
- If Tester supplies the probe item list and the recorded rerun-4 rows, they become a separate eval fixture (new IDs,
  outside `data/`) plus a golden test that reproduces one rerun-4 repeat. That is a bonus, not a gate.

## 2. Common rules

- **Eval runs with ask semantics.** The retrieval suite calls `RetrievalCore.ask(..., mode="eval")`. `mode` changes
  behaviour only for `"live"` (`LIVE_BUDGET`, speculative part 0), so `eval` behaves exactly like
  `/api/practice/ask`: no live budget, the default retriever path, `match_log.mode = 'eval'` (never purged, §6).
  Follow-up items pass `context_id` as `context_block_id`; every other item passes none.
- **Part level.** Every retrieval and live figure is scored per part. A single-answer item is one part (part 0).
  A multi-part item's labelled part *i* is scored against published part *i* (the same index rule as
  `app/eval/live.py`). A labelled part with no published part counts as not answered (`outcome: "abstain"`,
  `missing_part: true`). A published part with no label is stored with `expected_id: null`, `outcome: "unlabelled"`,
  is in no denominator, and is counted in `unlabelled_parts`.
- **Allowed blocks.** *Strict* = `{expected_id}`. *Lenient* = `{expected_id} ∪ acceptable_ids`. Both are reported
  side by side wherever a figure has a label. **Targets are judged on lenient** (`data/README.md` top-1 counts the
  acceptable parent); strict is always shown next to it.
- **Answered** = the part did not abstain and has a `match`. `ABSTAIN` parts are correct only when abstained with
  no match.
- **Outcome per part:** `correct` (answered, block ∈ lenient set, or abstained on an `ABSTAIN` part), `abstain`
  (an in-scope part not answered), `wrong` (answered and block ∉ lenient set, including any answer on an `ABSTAIN`
  part), `unlabelled`, `error` (exception; `error_class` only).
- **Undefined is "n/a".** A ratio with a zero denominator has `value: null` and verdict `n/a`, never 0% or 100%.
- **Percentiles:** nearest rank (the smallest value with ≥ p% of samples at or below it), no interpolation, as
  in `app/eval/live.py`.

## 3. Retrieval suite (`data/eval_set.jsonl`)

| Metric (`name`) | Numerator | Denominator (pinned) |
|---|---|---|
| **`confident_wrong`** (reported first) | parts with `outcome: "wrong"` | all 133 parts |
| `top1` (strict, lenient) | answered parts whose block is allowed | /104: the single-answer in-scope items (52 paraphrase + 12 synonym + 28 follow-up + 12 redirect); multi-part items count only toward coverage |
| `top3` (strict, lenient) | parts where an allowed block is among the first 3 of the answered block followed by the remaining candidates in post-guard order (a rule redirect is rank 1) | the same /104 |
| `synonym_recall` (strict, lenient) | allowed answers | the 12 `synonym` items (also inside top-1) |
| `follow_up_accuracy` (strict, lenient) | allowed answers, asked with `context_id` | the 28 `follow_up` items (also inside top-1) |
| `redirect_recall` | parts answered **by an IR rule** (`deterministic: true`) with the expected `FQ-R*` block; a correct block reached by retrieval does not count | the 13 redirect parts: 12 `redirect` items + E-122 part 0 (RULE-01) |
| `abstain_precision` | abstained parts whose label is `ABSTAIN` | every abstained labelled part of the 133 (n/a when none abstained) |
| `no_answer_on_abstain` | abstained parts with no match | the 10 `ABSTAIN` parts (the 10 `out_of_scope` items) |
| `multi_part_coverage` (strict, lenient) | multi-part items whose every labelled part is allowed | the 9 multi-part items (19 parts) |
| `unlabelled_parts` | published parts with no label | count only |
| `stage_p50_ms` / `stage_p95_ms` per `stage` | `timings` of answered and abstained parts: `rules_ms`, `split_ms`, `embed_ms`, `search_ms`, `pick_ms`, `pg_ms`, `total_ms` | n = parts that ran that stage (a rule redirect runs no `embed_ms`, `search_ms` or `pick_ms`; a part retrieval found no candidate for runs no `pick_ms`; the stored row keeps the core's 0 ms) |

**Confident-wrong (A3) has no confidence clause:** any non-abstained part whose block is not in
`{expected_id} ∪ acceptable_ids`. That includes answers on `ABSTAIN` parts, a wrong rule redirect, a guard-swapped
answer (whatever its stored confidence, e.g. 0.69 after a swap) and answers flagged `low_retrieval_support`.

**Top score for every part (#84, B10).** `actual.top_score` / `top_block_id` hold the post-guard top candidate's
score and block for every retrieved part, abstained and `ABSTAIN` parts included (null only for rule redirects and
errors). The post-guard order puts the final (post-guard) block first, then the other candidates by retrieval score.
When the guards leave no final block (the picker's choice was rejected, or the part abstained before the guards),
nothing is promoted: the top candidate is the highest-scoring candidate and `top_score` is its score.

**#84 floor sweep (advisory, in-sample).** Per retriever, pooled across all repeats of the run (the report header
says so), for floors 0.30 to 0.80 in steps of 0.05: *flagged* =
parts with `top_score < floor`; *positive* = the top candidate is not in the part's lenient set (every `ABSTAIN`
part is positive); precision = true positives ÷ flagged, recall = true positives ÷ positives (n/a when zero).
The sweep is in-sample on `eval_set.jsonl`, so it is advisory only: it cannot justify gating (D8 keeps
`low_retrieval_support` indicator-only in M7) and any floor change is a §8 change for Rob.

**A/B.** With `retriever: both` every repeat runs both retrievers on the same items. The report has a side-by-side
metric table and `ab_diffs`: each part where the two retrievers' k/N or the set of blocks they answered differ.

## 4. Grading suite (`data/practice_answers.jsonl`)

Reuses `app/practice/grading_eval.py` (S3); one row per answer per repeat; verdicts are per key point.

| Metric | Numerator | Denominator (pinned) |
|---|---|---|
| `missing_recall` | key points labelled `missing` judged `missing` | 24 |
| `missing_precision` | key points judged `missing` that are labelled `missing` | key points judged `missing` |
| `incorrect_recall` | key points labelled `incorrect` judged `incorrect` | 18 |
| `incorrect_precision` | key points judged `incorrect` that are labelled `incorrect` | key points judged `incorrect` |
| **`false_incorrect`** (the ≤ 5% target, D5d) | key points labelled `covered`/`partial` judged `incorrect` | 154 (all 60 answers; the `data/README.md` / `grading_eval.py` definition) |
| `false_incorrect_paraphrase` (diagnostic) | key points of the `paraphrase_correct` answers judged `incorrect` | 49 key points in the 15 correct paraphrases (#8 wording) |
| `wrong_figure` | `wrong_figure` key points judged `incorrect` with `figure_result: "mismatch"` | the 15 `wrong_figure` answers |

## 5. Live suite (`data/live_simulation_script.json`)

Per run: `detection_recall` = labelled questions detected ÷ 17; `detection_precision` = labelled questions detected
÷ questions detected (n/a when none); `sub_question_match` (strict, lenient) = matched parts ÷ 20;
`reminder_recall` = labelled reminders triggered on their segment ÷ 9; `confident_wrong` as in §3 over labelled
parts; `answered_non_question` = answers published on a detected question with no label (diagnostic, count).

**Gate (§3.7 split gate, D5b), pooled, not a mean.** Stored as-is from `app.eval.live.gate()` in
`metrics.live_gate`, and summarised as `gate_single_close_p95_ms` / `gate_multi_close_p95_ms` (plus
`last_word_*_p95_ms`, reported). Samples are pooled across every run of the suite: single-part p95 ≤ 2500 ms with
n ≥ 100, multi-part p95 ≤ 3500 ms (PROVISIONAL while n < 30, n = 0 not valid). Single-part n < 100 after the capped
runs is verdict **`invalid`** ("invalid (n < 100)"), never `fail`.

**Escalation flags (stored in `metrics.flags`):** `issue_123_abstain` when SIM-A S-11 part 1 abstains in ≥ 2/7
`search` runs; `issue_122_unmatched` when SIM-B S-10 matches in < 5/7 `pgvector` runs; `e018_confident_wrong` on any
confident-wrong answer to E-018 (#68), a blocker; `confident_wrong` on any confident-wrong part;
`multi_part_below_7_of_9` on any retrieval repeat with multi-part coverage below 7/9 (D5e); `gate_invalid`.

## 6. Repeats and stability

- Each metric row keeps `per_repeat` samples (`value`, `num`, `den`) and their `mean`, `min` and `max` over the
  repeats where it is defined (null when defined in none). Live figures treat each run as a repeat, except the gate
  (pooled).
- `stability` rows give per part (live: per segment part) and retriever the k/N of correct (lenient and strict),
  abstain and wrong across repeats.

## 7. Targets and how they are judged (D5)

| Metric | Azure target | Judged on | Mock |
|---|---|---|---|
| `confident_wrong` | = 0 | **every repeat** | retrieval: the named ceiling below, every repeat; live: = 0 every repeat |
| `no_answer_on_abstain` | = 100% | **every repeat** | reported |
| `redirect_recall` | = 100% | **every repeat** | = 100% every repeat |
| `wrong_figure` | = 100% | **every repeat** | = 100% every repeat |
| `top1` (lenient) | ≥ 90% | mean of 7 repeats (min, max shown) | regression floor (S2) |
| `abstain_precision` | ≥ 95% (expected miss ~0.55–0.67, D5c: reported, not tuned) | mean | regression floor (S2) |
| `multi_part_coverage` (lenient) | ≥ 80% | mean; any repeat < 7/9 flagged for Rob (D5e) | regression floor (S2) |
| `missing_recall` | ≥ 90% | mean of 3 repeats | ≥ 70% (lexical mock floor) |
| `false_incorrect` | ≤ 5% | mean | ≤ 5% every repeat |
| `gate_single_close_p95_ms` | ≤ 2500 ms, n ≥ 100 | pooled (9 `search` runs, ≤ 2 more if n < 100) | not gated (mock) |
| `gate_multi_close_p95_ms` | ≤ 3500 ms, n ≥ 1 | pooled | not gated (mock) |

**Mock retrieval `confident_wrong`: a named ceiling (Rob, #8).** The lexical mock answers exactly these items
wrongly: **E-032, E-049, E-059, E-094, E-095, E-101**. A mock retrieval run passes `confident_wrong` only if, in
every repeat and for each retriever, its confident-wrong items are a subset of this list (so at most 6, stored as
target `<= 6`); a wrong answer on any other item fails the run. The list must not grow without Rob's approval
(`MOCK_CONFIDENT_WRONG_CEILING` in `app/eval/retrieval.py`, pinned by a test), and the mocks are never tuned to the
eval set. The Azure target stays 0.

Everything else is `report`. Pre-registered rules (D5f): no tuning during or between S8 runs; misses go to Rob for a
waiver; **wrong answers are never waived**.

## 8. S8 procedure: the `FAMILY_MARGIN_PGVECTOR` revert rule (Rob, #8 option B; rule G, #154)

`FAMILY_MARGIN_PGVECTOR` stays at its SQUAD_BOOTSTRAP.md §8 default (0.005). Every S8 confident-wrong on a `pgvector`
part is checked with rule G (Rob, 2026-11-28,
[#154](https://github.com/rob-mckenna/podium-earnings-qa/issues/154#issuecomment-7246140702)):

- **Evidence:** the S8 wrong answer itself. The item is **not** rerun at the current margin first.
- **Rerun:** the item is rerun at the previous margin, **0.02**, with everything else unchanged and the **same
  number of repeats** S8 used (taken from the S8 run; there is no default).
- **Caused by the margin** only if no repeat at 0.02 gives a wrong answer on any of the item's parts. A different
  wrong answer at 0.02 still counts as wrong, and so does one wrong repeat among several. If caused, the margin
  is reverted to 0.02.
- **Not caused:** S8 still fails the Azure target of 0 confident-wrong, and the item gets its own root-cause
  issue.

Either way the S8 wrong answer is never waived and never passes silently: the check reports `s8_verdict: "fail"`
with `action` `revert_margin` (and `revert_family_margin_pgvector_to: 0.02`) or `root_cause_issue` (and
`needs_root_cause_issue: true`). The check is a diagnostic rerun of the named item, not a new eval run:
`margin_revert_check(settings, adapters, s8_run_detail, item_id)` (built on `rerun_item(...,
family_margin_pgvector=0.02)`) in `app/eval/retrieval.py`. A revert is a SQUAD_BOOTSTRAP.md §8 settings change
for Rob; nothing changes the default automatically.

## 9. Eval API notes (S5)

- **`item_ids`:** omit it for the full pinned set. A `null` `item_ids` (or `repeats`) is rejected as
  `invalid_request`, per `eval.run.request.json`. Run summaries and details still report the full set as
  `item_ids: null`; a client treats an absent `item_ids` the same way (all items).
- **Unregistered suite:** a start for a suite that is not registered yet answers 422 `invalid_request`.
- **D6:** any live session that is not `ended` and not created by the eval runner blocks a start (`live_active`)
  and pauses a running run, including a session that is only `created`.
- **CLI `--store` runs** do not see live sessions (they live in the app process), so D6 applies to API runs only.
- **`EVAL_RUN_TIMEOUT_S`** keeps counting while a run is paused for a live session.
- **Item worker threads are non-daemon.** On shutdown the run stops before its next item; queued work is
  cancelled (`shutdown(wait=False, cancel_futures=True)`), but an item already running finishes or hits its
  `ITEM_TIMEOUT_S` (a thread cannot be killed), and the run is marked `interrupted` after `SHUTDOWN_GRACE_S`.
- **Start failures:** a database (or other unexpected) error while starting a run answers the app's generic 500
  (`Internal Server Error`, no stack) and logs the exception class only.
