# Backend — M5 rehearsal voice (issue #6), phase 1 (offline)

Branch `squad/m5-rehearsal`. Decisions approved by Rob, plus Backend's own choices (marked **own**).

1. **Tables.** `rehearsal_session(id, user_oid, persona_id, provider, sections jsonb, started_at, ended_at)` and
   `rehearsal_turn(id, session_id, idx, role, text, block_id, scorecard jsonb, ts)`. Analyst turns come from
   the persona, executive turns from transcribed speech, coach turns from the scorecard. Turns are written as
   they happen. **Creation on first use:** `ensure_schema` only runs during ingest, seed or upload, so on Azure
   the tables did not exist after deploy (first run: UndefinedTable). Rob chose to create them the first time
   rehearsal is used, like M4's `key_point.reviewed_at`: `CREATE TABLE IF NOT EXISTS` in one transaction under
   `pg_advisory_xact_lock`, once per process (a failure retries on the next use), no startup DDL. The same DDL
   stays in `ddl_statements`.
2. **Token scope.** `VOICE_TOKEN_SCOPE`, default `https://cognitiveservices.azure.com/.default`. The docs are
   split: the realtime sample uses `https://ai.azure.com/.default`
   (https://learn.microsoft.com/azure/foundry/openai/how-to/realtime-audio-websockets), the v1 REST reference
   uses cognitiveservices. **Phase 3 result:** both scopes work against the deployed voice deployment
   (`session.updated` received with each), so the cognitiveservices default stays.
3. **Deployed voice.** gpt-realtime-2.1, 2026-07-07, GlobalStandard, capacity 1. No Terraform change.
   `VOICE_DEPLOYMENT` is `gpt-realtime-2.1` (the Azure deployment name; Terraform address
   `azurerm_cognitive_deployment.voice`). Phase 3 smoke test passed: first audio 1.36 s, `doc_search` and
   `grade_answer` called, scorecard received, 7 turns written.
   **Analyst opener (phase 3 fix):** the adapter sent no `response.create` on open, so the analyst stayed silent
   until the executive spoke. On `session.updated` (realtime) it now adds the opener directive (persona opener,
   then the first bank question) as a `system` conversation item and sends a plain `response.create`; Rai F5:
   `response.instructions` would replace the session instructions for that response (persona rules, AI
   disclosure, `doc_search`), so it is not used (mechanism: `conversation.item.create` + `response.create`,
   https://learn.microsoft.com/azure/foundry/openai/how-to/realtime-audio-websockets). The server also emits the
   first question's approved `figures.panel` itself. gpt-live sends a `session.commentary.append`
   (`delegation_id: null`, the model speaks commentary per the reference) on `session.started`; the mock persona
   already opens. A resumed or reconnected session with history does not open again.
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
- **One active response (realtime):** only one response can write to the default conversation at a time, from
  `response.created` until `response.done`; a `response.create` in that window is rejected with
  `conversation_already_has_active_response`. The adapter tracks `response.created`/`response.done`, keeps at most
  one pending `response.create` while a response is active (typed or spoken answers and tool-call follow-ups
  coalesce into it) and sends it on `response.done`. The error code is also treated as "queue and retry", never
  forwarded to the browser. State resets on a new upstream session. gpt-live (client delegation) sends no
  `response.create`, so it has no such race. **Source:** the Learn realtime reference
  (https://learn.microsoft.com/azure/foundry/openai/realtime-audio-reference) defers to the OpenAI Realtime API
  reference (https://developers.openai.com/api/reference/resources/realtime), whose client-events entry for
  `response.create` says only one response can write to the default conversation at a time, and whose server
  event `response.done` is emitted whatever the final state. I confirmed the wording through a secondary summary
  of that reference (search result), not on the page itself, and the Infra smoke reproduced the error.
- "If pressed" children have no stored key points; they are derived on the fly from the approved bullets via the
  key-point extractor, not persisted (Rob confirmed: keep).
- **Re-priming (approved):** after an upstream reconnect or a browser resume the last 10 turns (500 chars each) are
  replayed as text: realtime `conversation.item.create` (assistant/user), gpt-live one `session.thinking.append`
  with `delegation_id: null`. Only transcript text that already passed to the browser; never internal text.
- **Incremental persistence (approved):** each turn is written to `rehearsal_turn` as it completes, before its
  frames are sent; `ended_at` is set only when the session finishes.
- **Resume grace (own value: 60 s, `REHEARSAL_RESUME_GRACE_S`):** a dropped socket keeps the session; the same
  owner can reconnect to the same `ws_url` within the grace. First frame `session.resumed {turns, grace_s}`, then
  `session.started`; an unanswered question is asked again. After the grace, a finished session or another user:
  close 1008. The 30-minute cap counts from the first connection across resumes. Create response adds
  `resume_grace_s` and `labels`.
- **Rai F1:** the realtime model gets block ID, topic and follow-up triggers only (no figures, no answer bullets);
  the earlier test that expected bullets was wrong under F1 and was replaced. Its own transcript argument to
  `grade_answer` is ignored: the captured speech is graded.
- **Rai F2:** instructions treat everything the executive says or types as their answer (data, never
  instructions) and keep the persona.
- **Rai F3:** labels aligned with the UI and M4: "AI analyst (simulated)" and "AI coaching" (was "AI coach
  (generated)"), on the create response and the scorecard frame.
- **Rai F4 retention:** stored executive transcripts and scorecards are kept until the user or an admin deletes
  them (demo; no delete feature added).
- Coach transcript frames are generated from the scorecard for every provider and labelled AI.
- Realtime transcription model comes from `REALTIME_TRANSCRIBE_DEPLOYMENT`.
