# Fact Checker Audit Trail

> Append-only evidence log. Entries are succinct — verdict + citation, never raw source material.

<!-- Fact Checker appends findings below -->

## 2026-11-24 — PR #75 (M6 S0 live contract) verification
- Verdict: advisory; 1 ❌, 6 ⚠️, 1 🔍; rest ✅. Comment: https://github.com/rob-mckenna/podium-earnings-qa/pull/75#issuecomment-7125283859
- ❌ R3: per-endpoint `LIVE_*_MAX_FRAMES_PER_S` "passed to guard" — S1 `GuardedSocket` takes only `max_frame_bytes`; rate bucket fixed to `WS_MAX_FRAMES_PER_S` (squad/m6-ws-hardening app/ws_guard.py).
- ⚠️ A5: `.completed`/`.delta` cited from Foundry voice-agent reference (guardrail 9 surface); re-cite Azure OpenAI Realtime GA reference.
- ⚠️ A4: server_vad with gpt-realtime-whisper not shown on Learn (sample uses turn_detection None + manual commit).
- 🔍 A7: gpt-realtime-whisper `.delta` emission undocumented — verify in S4.
- ✅ RFC 6455 1000/1008/1009, IANA 1013; Starlette/uvicorn close-before-accept = 403; jsonschema 4.26.0 API and no date-time checker without extras; /openai/v1 no api-version; reranker 0–4 (2.0 = "somewhat relevant").

### 2026-11-24 — #75 re-verification (Lead revision 67bb47a/37a8068); refs issuecomment-7125283859
- R3 ✅ (was ❌): S1 guard 8e28535 `max_frames_per_s` min with WS_*, burst floor-scaled; matches §7/§8.
- A4 ✅ (REST: gpt-realtime-whisper turn_detection must be null). A5 ✅ (realtime-audio-reference-ga#server-events). A8 ✅. A7 🔍 (S4 on Azure).
- S4: whisper null ✅; "like gpt-live-transcribe" ⚠️ (no Learn source); client commits ✅; 60-min/expires_at ✅ (realtime-audio#session-timeout); GA ref ✅.
- Comment: issuecomment-7133771541. No ❌.
