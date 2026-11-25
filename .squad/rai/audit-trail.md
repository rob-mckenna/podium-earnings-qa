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

## 2026-11-24: PR #76 (M6 S7: #66 topic-carry, #65 low_retrieval_support): 🟡 Yellow
- Scope: advisory review requested by Rob McKenna; read only; commit baea355. Comment: https://github.com/rob-mckenna/podium-earnings-qa/pull/76#issuecomment-7125004739
- Evidence: the diff in app/retrieval/core.py, topic.py, practice/api.py and config.py; 4 test files pass in mock; a scratch probe of topic-switch questions in mock showed abstains or correct rules (Azure untested).
- Conditions:
  - Azure eval with topic-switch negatives must show zero new confident-wrong answers.
  - The pgvector floor (0.60) must be validated against the Azure eval.
- Recommendations:
  - Give the picker the carried topic as a labelled hint instead of a rewritten question.
  - Live must apply the IR/Admin role filter to the flag.
  - The S5 wording must be neutral.
- No sensitive logging; no Executive exposure today.

## 2026-11-24: PR #95 (M6 S5 live IR console + Executive view): 🟡 Yellow
- Scope: advisory, requested by Rob McKenna; read only; ec09aaf. Review: https://github.com/rob-mckenna/podium-earnings-qa/pull/95#pullrequestreview-6050206374
- Evidence: Executive isolation is verified in three layers: the server-side stream role gate, the exec fan-out allow-list, and the live-exec.js 3-key projection plus `variant=redacted`, pinned by tests. #76 conditions met in the UI: the low-retrieval flag is IR/Admin only, with neutral wording.
- Recommendations: F1 swapped-confidence attribution; F2 AI-selection disclosure on "Podium proposal"; F3 abstain hint and "not proposed" label; F4 stale-answer reconnect banner; F5 previous-answer line (Rob to approve) and live region; F6 visible "Reminders from IR"; F7 separate network and role errors; F8 decorative glyph.
- Rob's decision (2026-11-24): F1–F4, F6–F8 applied in the #95 revision; F5 live region only, previous-answer line declined.

## 2026-11-24: PR #95 re-check (M6 S5 IR console + Executive view): 🟢 Green
- Scope: focused re-check of F1–F8, requested by Rob McKenna; read only; 4ebc0e0 (delta from ec09aaf); tests/test_live_static.py passes with MOCK_AZURE=true. Comment: https://github.com/rob-mckenna/podium-earnings-qa/pull/95#issuecomment-7151241493
- Evidence: F1 badge names the picked block after a guard swap; F2 "Podium proposal" says the AI picked it and the text is approved word for word, rule hits show "IR rule · R-xx"; F3 abstain hint and "not proposed" label; F4 stale-answer banner and dimming; F5 live region only (Rob declined the previous-answer line); F6 visible "Reminders from IR"; F7 separate network and role errors; F8 glyph hidden from screen readers.
- Guardrails hold: approved text only, shown verbatim; nothing generated; Executive gets bullets, redacted pages and IR-shown cards only; no internal-only text; synthetic data only.
- Optional nits: N1 hardcoded "70%" in the abstain hint; N2 a 401 from /api/me shows the missing-role message. VoiceOver check of F5 is in Rob's manual checklist.
