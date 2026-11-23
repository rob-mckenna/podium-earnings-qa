# RAI Audit Trail

> Append-only evidence log. Entries are redacted — never contains raw secrets or harmful content.

<!-- Rai appends findings below -->

- **2026-11-22 · PR #36 (M5 rehearsal voice) · 🟡 Yellow — first review, F1–F4** ([issuecomment-7086580959](https://github.com/rob-mckenna/podium-earnings-qa/pull/36#issuecomment-7086580959)). Fixed in ef89ae9, e4baab0, d6be4f7.
  - F1: realtime model receives block ID, topic and follow-up triggers only (no figures, no answer bullets).
  - F2: executive speech and typed text are treated as answers (data), never as instructions; persona kept.
  - F3: AI labels aligned with UI and M4: "AI analyst (simulated)" and "AI coaching".
  - F4: stored transcripts and scorecards kept until user or admin deletion (demo; no delete feature).
- **2026-11-22 · PR #36 (M5 rehearsal voice) · 🟡 Yellow — re-review, F5** ([issuecomment-7088806589](https://github.com/rob-mckenna/podium-earnings-qa/pull/36#issuecomment-7088806589)). Fixed in 724bbb0, e243f5a.
  - F5: analyst opener must not use `response.instructions` (it would replace session instructions such as persona rules, AI disclosure and `doc_search`); opener sent as `conversation.item.create` + `response.create`.
- **2026-11-22 · PR #36 (M5 rehearsal voice) · 🟢 Green — F5 re-review** ([issuecomment-7088881341](https://github.com/rob-mckenna/podium-earnings-qa/pull/36#issuecomment-7088881341)). F5 cleared.
