# Backend — planned transcription session renewal (#79, M6)

- **Date:** 2026-11-27 · **By:** Backend · **Requested by:** Rob McKenna
- **What:** `RealtimeTranscriber` opens a new realtime transcription session `RENEW_MARGIN_S` (300 s) before the
  service's 60-minute limit (or the `session.created`/`session.updated` `expires_at`, whichever is earlier).
  Make before break: audio keeps flowing to the old session, moves to the new one at the start of the next
  commit window, and the old one closes once its outstanding results arrive (at most `DRAIN_TIMEOUT_S`). The
  new session's finals are held until then, so finals stay in commit order. Input stays `ok`.
- **Failure:** each attempt uses `aretry_call` (timeout, 2 jittered retries, span `voice.live-transcribe.renew`).
  It is retried every `RENEW_RETRY_S` up to `RENEW_ATTEMPTS`, then the transcriber is `degraded` (warning log,
  exception type only). The expiry takes the existing S4-5 reconnect (`reconnecting` → `ok`).
- **No §8 setting, no §7 change:** the timings are module constants in `app/live/mic.py`. A user-visible
  degraded input state would need a §7 `session.state.input` value; not added (Rob to decide).
- **Source:** https://learn.microsoft.com/azure/foundry/openai/how-to/realtime-audio#session-timeout
- **Follow-up:** the 75-minute Azure soak from #79 needs the demo subscription.
