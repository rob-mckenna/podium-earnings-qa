# Lead — M6 S0: Rob's answers to Lead's #75 Q1 and Q2 (comment 7133727748)

- **Q1:** while `awaiting_confirm`, the iPad keeps the previous `exec.display` block and shows only the small
  banner "Question N · Part M · Podium proposal ready" with **Confirm**. A reload during `awaiting_confirm`
  re-sends `session.state` (awaiting) and the kept `exec.display` in the snapshot. No schema change: the banner
  still names no block.
- **Q2:** `clear` / `offline` change the iPad only for the part on display. Encoded detail (Lead): when the part
  on display is cleared while another proposal awaits, the server sends `session.state` `cleared`/`offline`,
  then `awaiting_confirm` again, so the block goes and the banner stays. Clearing the part that
  `awaiting_confirm` names moves the banner to the next queued part (the block stays).
- `live_allowlist.json` `exec_projection` is now `{events, ipad}`: per-event projection rules plus the iPad
  model the tests replay (`ir-gate` / `exec-gate` / `exec-gate-snapshot` in §7).
- Q3, Q4 and the deferred Security items are unchanged (Security re-review).
