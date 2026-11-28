# Backend: margin revert rule G implemented (#154)

- Rob's rule G (https://github.com/rob-mckenna/podium-earnings-qa/issues/154#issuecomment-7246140702) is in
  `app/eval/METRICS.md` §8 and `margin_revert_check(settings, adapters, s8_run_detail, item_id)` in
  `app/eval/retrieval.py`. It replaces `margin_caused_wrong` (which needed the item to be wrong again at the
  current margin and defaulted to 1 repeat).
- Evidence = the S8 wrong `pgvector` rows; rerun at 0.02 only, with S8's `repeats` (no default; `rerun_item`'s
  `repeats` is now required too). Any wrong repeat at 0.02 (same or different block) = not caused.
- Output always has `s8_verdict: "fail"`; `action` is `revert_margin` or `root_cause_issue`
  (`needs_root_cause_issue: true`). The default margin is unchanged.
- SQUAD_BOOTSTRAP.md §7 now says explicitly that requests may omit `item_ids` (all pinned items) and run summaries
  return `item_ids: null` then (wording only).
