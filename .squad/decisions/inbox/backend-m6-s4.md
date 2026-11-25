# Backend — M6 S4 decisions (live microphone input)

Date: 2026-11-24 · Owner: Backend · Refs #7 · S4-1 approved by Rob (2026-11-24); revised by Lead for PR #97 (B1–B3)

**S4-1. Audio frame format (approved by Rob, 2026-11-24; frozen in §7 and `tests/contracts/live_allowlist.json`
`connections.audio.frame`, PR #97 B3).** `WS /ws/live/{id}/audio` takes binary
messages only, each raw PCM16 little endian, mono, 24 kHz (Learn: the realtime transcription input format), not
empty, even length. No header, no JSON. The browser should send about 100 ms per frame (4,800 bytes), which is
Learn's recommended chunk size. A text, empty or odd-length frame closes the socket 1008 `session_unavailable`.
Size and rate caps: `LIVE_AUDIO_MAX_FRAME_BYTES` (65536) and `LIVE_AUDIO_MAX_FRAMES_PER_S` (50), passed to the
guard, which keeps the lower of these and the shared `WS_*` values. Over the caps: 1009 `too_big` / 1013 `rate_limited`.

**S4-2. One audio socket per session.** IR/Admin only (other roles, bad Origin, unknown/ended/script sessions: 1008), microphone sessions only, not a
viewer (no viewer cap, not in `viewers.updated`). A second socket from any user is refused 1008. Only the same
user reconnecting right after a guard close gets 1013 (`ws_guard.hold_off(busy=…)`). Audio before `start` and
after the end is dropped. The audio socket closes 1000 `session_ended` when the session ends.

**S4-3. Commits are the app's (no server VAD).** gpt-realtime-whisper needs `turn_detection: null`, so
`SilenceCommitter` commits when there has been speech and then at least `LIVE_MIC_COMMIT_SILENCE_MS` (700) of
silence, or after `LIVE_MIC_FORCE_COMMIT_MS` (3000) of audio without a commit. Silence-only audio is
`input_audio_buffer.clear`ed, never committed (an empty commit is an upstream error). Durations come from the
sample count, not arrival times. Speech is a frame at RMS ≥ 500 (int16, about −36 dBFS). This value is tuned
for a close microphone and is an S6 tuning item.

**S4-4. Input state (`session.state.data.input`).** A microphone session starts `unavailable` (PR #97 B2; a script
session is always `ok`); `ok` after a successful upstream open, `reconnecting` when a
drop is seen, `unavailable` after a failed reconnect cycle and whenever the audio socket closes. The state is set
on the input executor, so it stays in order with transcripts.

**S4-5. Reconnect.** Any upstream close, clean or not, reconnects; a clean close includes the 60-minute session
expiry. The upstream is reopened in cycles. Each cycle is the shared `aretry_call` (timeout, 2 retries with
jitter, span), with backoff between cycles in [d, 2d): d starts at 1 s and doubles up to 30 s. The backoff resets
only after a healthy upstream: one that answered a commit sent on that same upstream (an
`input_audio_buffer.committed` that pops one of its pending commits, or a `…completed` for an item it committed;
unsolicited transcription events and `session.created`/`session.updated` do not count) or stayed open
`RECONNECT_HEALTHY_S` (10 s). Even after a healthy upstream, every reconnect waits a jittered floor in
[`RECONNECT_FLOOR_S`, 2 × `RECONNECT_FLOOR_S`) = [0.25 s, 0.5 s), so a reset can never give a zero-wait loop; only
the very first connect has no wait. An upstream that accepts and closes at once, with or without unsolicited
events first, waits longer each time instead of reconnecting in a tight loop (PR #97 B1, Security reviews
6050856688 and 6051280050). It never gives up
while the audio socket is open. Audio is dropped while the upstream is down, and the buffer of a dropped session
is lost. The first connect is the same loop, so the socket opens even when transcription is down (input
`unavailable`). Planned renewal before 60 minutes stays #79.

**S4-6. Diarization (D6).** `Diarizer` interface; `NullDiarizer` (`unknown`, IR's speaker buttons decide) is used
everywhere except mock mode with `SPEECH_DIARIZATION_ENABLED`, where `ScriptDiarizer` returns the mock line's
speaker. No Azure diarization in S4.

**S4-7. Mock transcription.** `MOCK_AZURE=true` uses the same committer, and each commit transcribes as the next
SIM-A line (one partial, then the final). It is deterministic for any audio with pauses.

**S4-8. `asr_final_ms`** = the time of the `…transcription.completed` event minus the arrival of the last speech
frame before the commit. It is a `latency.sample` with null `question_id` / `part` / `display_id`. Segment IDs are
`S-1`, `S-2`, … for the whole session, including across audio reconnects. `t_start` / `t_end` are speech
arrival times as session offsets.

**Token scope (approved by Rob, 2026-11-24).** Transcription reuses `VOICE_TOKEN_SCOPE` (Cognitive Services),
although Learn's samples request `https://ai.azure.com/.default`. The M6 deploy smoke test must check that a
transcription session opens with this scope on the live resource (no Azure calls in S4).

**Open:** (b) Whether gpt-realtime-whisper emits `…transcription.delta` on Azure: partials appear only
if it does, and finals work either way. (c) The RMS threshold, under S6.
