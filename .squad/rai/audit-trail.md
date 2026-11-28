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

## 2026-11-25: PR #101 (M6 S5b microphone source in the IR console): 🟡 Yellow
- Scope: advisory, requested by Rob McKenna; read only; 541963b. Review: https://github.com/rob-mckenna/podium-earnings-qa/pull/101#pullrequestreview-6052982339
- Findings: F1 (fix before merge) denied-at-Start message points at disabled "Use microphone" button; F2 hint should say audio sent to transcription and not recorded, transcript text saved with session; F3 others captured get no notice — add hint/lab step. Nits: N1 rehearsal "unavailable" reads as "blocked" (pre-existing); N2 badge only in Session panel.
- No credentials, injection or terminology findings; synthetic data only.

## 2026-11-25: PR #101 focused re-review (S5b microphone source): 🟢 Green
- Requested by: rob-mckenna. Scope: prior findings F1–F3 plus revision delta at 14a6b82 (Tester; Frontend locked out). Read-only (gh pr diff/view, git show).
- F1 (fix-before-merge) RESOLVED: denied/unavailable copy uses {action}: "Start" unless status=running, then "Use microphone". Matches enabled controls (Start only in created; toggle only in running). Lab Module 7 aligned; static test added.
- F2 RESOLVED: console hints and lab say audio is sent for transcription, not recorded; transcript text saved with the session. Verified: mic.py forwards and drops audio (not stored or logged); session.py stores transcript.partial/final in live_event.
- F3 RESOLVED: participant-notice hint plus lab step before Start.
- Regressions: none (fixed textContent strings only; no new data paths, server, §7 or CSP changes).
- Open optional nits: N1 Rehearsal "unavailable" copy, N2 header mic badge.
- No secrets, PII or harmful content in this entry.

## 2026-11-25: PR #108 (M6 PR F, PICK_REASONING_EFFORT=low, pick call only): 🟡 Yellow
- Pick-quality review requested by Rob McKenna · Verdict: 🟡 Yellow (advisory).
- Evidence: M6 A/B (1 run, 136 labelled parts) checked against data/eval_set.jsonl and live_simulation_script.json labels; RetrievalCore._guarded; PR diff (reasoning_effort sent only by AzurePicker.pick).
- Findings: 0 confident-wrong for low vs unset; E-035 lost = abstain (safe), but a follow-up coverage risk; E-116 p1 and S-19 p2 gained correct (S-19 borderline at 0.72); E-004/E-059 child→parent, same final answer; E-017 → acceptable parent.
- Condition: the 7-run Azure check must show (a) confident_wrong=0 in all runs, (b) mean strict ≥ unset−1, (c) per-item stability for the 5 changed picks + E-017, (d) no follow-up abstain rise; revert to empty if (a) fails. No credentials or internal text found.
- Comment: https://github.com/rob-mckenna/podium-earnings-qa/pull/108#issuecomment-7176289924

## 2026-11-25: PR #112 (M6 option D, speculative part-0 pick): 🟡 Yellow (advisory)
- Requested by: Rob McKenna (review condition). Scope: app/retrieval/speculate.py, core.py (_speculate/_use_speculative/_SpeculativePart0), tests/test_retrieval_spec_pick.py, decisions/inbox/retrieval-m6-spec-pick.md, data/eval_set.jsonl, data/live_simulation_script.json.
- Findings: (1) 🟢 A guess with different words cannot be published: split parts must be exact substrings (valid_spans), canonical words must be equal, the published text is part.text, discarded rows stay in a private sink, and IR-rule parts never use a guess (E-122 RULE-01 verified). (2a) 🟡 A leading so/also/then is stripped without a comma, so "So far this year…" reaches the picker as "far this year…"; require a comma and add a test. (2b) 🟡 Case, "?" and ordinal differences shift Azure embedding scores; the mock 0/123 diff is not evidence for Azure; run D on vs off on Azure. (3) 🟢 All six lead-in cases are safe (same picker input as today, or discard and rerun). (4) 🟡 AzurePicker turns errors into an abstain, so the failed-guess fallback never fires on Azure; a throttled guess publishes an abstain (safe, but a missed answer); check TPM. (5) 🟡 "Never logged" is overstated: discarded runs emit child OTel spans and a debug rationale line; fix the wording and filter spans.
- Azure rerun gate: 0 confident wrong; per-part diff D on vs off; check S-22, S-11, S-16, S-19, E-004, E-115–E-121, E-123, E-122 (rule stays deterministic), E-118/E-120 (collapse); record podium.speculative, podium.speculative_guess, the picker-call-failed count and 429s. Any added confident wrong → LIVE_SPECULATIVE_PART0=false.
- Evidence: PR comment issuecomment-7181862088. No code edited.
