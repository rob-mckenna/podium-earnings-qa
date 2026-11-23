### 2026-11-23: #34 PR A — M4 hardening (retry cap, mock coaching, audio allow-list)
**By:** Backend
**What:**
- **N1 retry cap.** `AzureKeyPointExtractor.extract` no longer wraps `_chat_json` (which already retries) in a
  schema-validation loop. `_OpenAIBase._chat_op` builds one chat attempt; the extractor parses inside that attempt,
  so invalid JSON raises `ValueError` and consumes the same `call()` budget: at most 3 model calls (1 + 2 jittered
  retries), one `openai.chat.keypoints` span, 30 s per-attempt timeout. 4xx (except 408/429) still fails fast.
- **N4 mock coaching.** `MockCoach` tips name the gap by block topic and cited page only ("You left out a key point
  on {topic}. Review the approved answer on page {n}."), one tip per gap kind (missing / incorrect / partial), no
  key-point text, no figures. To get the topic, `Coach.coach` gained an optional keyword `topic: str | None = None`
  (Protocol, mock and Azure; flash-card grading and the rehearsal `grade_answer` tool pass `block["topic"]`).
  `AzureCoach` accepts it but its prompt is unchanged.
- **L4 audio allow-list.** New `app/audio.py`: `audio/webm`, `audio/mp4`, `audio/ogg`, `audio/mpeg`, `audio/wav`,
  `audio/x-wav`; base type compared case-insensitively (codec parameters ignored). `POST /api/practice/transcribe`
  returns 415 for anything else; `AzureTranscriber` sends `clip.{webm|mp4|ogg|mp3|wav}` with the base type and
  raises `ValueError` (no model call) for other types. Rehearsal takes PCM16 frames over the WebSocket, not uploads,
  so it needs no allow-list. The 415 detail now lists the allowed types (was "audio/* content type").
**Why:** Guardrail 19 (max 2 retries); the Azure coach prompt forbids restating key points or figures, and the mock
must model the same contract; reject unsupported uploads before they reach the model.
**Open:** Learn (azure/foundry/openai/whisper-quickstart) lists mp3, mp4, mpeg, mpga, m4a, wav and webm for Azure
OpenAI transcription — **not ogg**. `audio/ogg` (Firefox MediaRecorder) is allow-listed as approved, but an Azure
transcribe smoke test on webm, mp4 and ogg is needed before merge; drop ogg if the deployment rejects it.
