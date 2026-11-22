# Backend — M5 rehearsal voice (issue #6), phase 1 (offline)

Branch `squad/m5-rehearsal`. Decisions approved by Rob, plus Backend's own choices (marked **own**).

1. **Tables.** `rehearsal_session(id, user_oid, persona_id, provider, sections jsonb, started_at, ended_at)` and
   `rehearsal_turn(id, session_id, idx, role, text, block_id, scorecard jsonb, ts)`. Analyst turns come from
   the persona, executive turns from transcribed speech, coach turns from the scorecard. Turns are written when
   the session ends (a crash mid-call loses that transcript; incremental writes are a possible follow-up).
2. **Token scope.** `VOICE_TOKEN_SCOPE`, default `https://cognitiveservices.azure.com/.default`. The docs are
   split: the realtime sample uses `https://ai.azure.com/.default`
   (https://learn.microsoft.com/azure/foundry/openai/how-to/realtime-audio-websockets), the v1 REST reference
   uses cognitiveservices. Phase 3 tests both against the deployed voice deployment, with Rob's approval.
3. **Deployed voice.** gpt-realtime-2.1, 2026-07-07, GlobalStandard, capacity 1. No Terraform change.
4. **Server VAD for transcription sessions** is deferred to M6.
5. **gpt-live** is built and tested offline against a fake server only; not deployed
   (https://learn.microsoft.com/azure/foundry/openai/gpt-live-reference). `/openai/v1/live/sessions`,
   `session.start` with `delegation: {type: client}`, voice `marin`, raw PCM16 24 kHz base64, silence padded
   when the browser sends nothing. Turn end: 600 ms debounce, 3 s cap after a delegation. **own:** 1.2 s with no
   delegation (not from the docs). **own:** the analyst turn ends after 1 s of output silence. Every
   thinking/commentary append carries `delegation_id` (null = general context), is clipped to 1500 chars
   (limit 500 tokens), and never carries figures: they reach the screen only via `figures.panel`.
   `connection_lost` reconnects; other close reasons end the session.
6. **POST /api/rehearsal/sessions** `{persona_id, sections[], provider?}` -> `{session_id, persona, provider, ws_url}`
   (plus `sections`, `max_minutes`, `ai_generated`). Default provider `VOICE_PROVIDER`; unknown or undeployed
   provider -> 409 with the reason, no fallback.
7. **WS `text` control frame** for typed answers (mock mode, tests).
8. **30-minute maximum** for both providers (`REHEARSAL_MAX_SESSION_S`); owner-only by `user_oid`, Admin not allowed.
9. **Rai** reviews persona/coach prompts and AI labels (`app/rehearsal/prompts.py`) before merge.

## Other implementation choices (own)
- "If pressed" children have no stored key points; they are derived ephemerally from the approved bullets via the
  key-point extractor, not persisted. **Open question for Rob:** should ingestion decompose children?
- After a realtime reconnect the persona instructions are re-sent but the conversation context is not re-primed.
- The model sees block IDs, topics and approved bullets only (never internal-only text) and its own transcript
  argument to `grade_answer` is ignored: the captured speech is graded.
- Coach transcript frames are generated from the scorecard for every provider and labelled AI.
- Realtime transcription model comes from `REALTIME_TRANSCRIBE_DEPLOYMENT`.
