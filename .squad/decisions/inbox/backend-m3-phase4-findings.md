# Backend — M3 Phase 4 findings (real-Azure eval)

**Date:** 2026-11-21 · PR #28

## Ingest root cause
Real DI output differs from the hand-made mock layout: heading role is sectionHeading/title/none; the middle dot
is read as "." ; bullets are "." or "·"; `Section:`/`Speaker:`/`Q:` can share one paragraph; placemat titles use
"-" and carry the subtitle (which may itself be a sectionHeading); several placemat links share one paragraph.
The chunker keyed on role and exact glyphs, so 9 FQs, FQ-R05 and all placemats were dropped. Fixed test-first
against a trimmed real layout (tests/fixtures/di_layout_real.json): 26 FQ / 6 redirects / 30 if-pressed / 5 placemats.
Remaining OCR slip, not auto-corrected (approved text): "AI" read as "Al" in FQ-018 (topic + 2 bullets). IR must
review approved text after each ingest, or the PDF font/scan quality should be improved.

## Wrong-match analysis (see PR comment for numbers)
Roughly half the failures were caused by the missing blocks; the rest are picker behaviour (parent vs if-pressed
child at 0.96-0.99 confidence, synonym items abstained, one out-of-scope answered at 0.86). Guard proposals are
NOT applied; they need Rob's approval (threshold and abstain semantics unchanged).

## Telemetry
`azure-monitor-opentelemetry` was pinned but `configure_azure_monitor` was never called, and the Python distro does
not read APPLICATIONINSIGHTS_AUTHENTICATION_STRING, so even a configured exporter would have used no Entra token.
Added app/telemetry.py (credential=DefaultAzureCredential, no-op in mock mode, never logs the connection string).