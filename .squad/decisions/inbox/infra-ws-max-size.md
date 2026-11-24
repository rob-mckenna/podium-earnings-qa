# Infra: uvicorn `--ws-max-size 262144` (M6 I1, #37 S3)

- **What:** `infra/app.tf` startup is now `uvicorn app.main:app --host 0.0.0.0 --port 8000 --ws-max-size 262144`
  (256 KiB per WebSocket message; uvicorn's default is 16 MiB). Applied to the demo (saved plan, 0/1/0 in place).
- **Why 256 KiB, not 64 KiB:** rehearsal accepts audio frames up to `MAX_AUDIO_B64_CHARS` = 128 Ki base64 chars
  (`app/rehearsal/api.py`) and answers larger ones with an `audio_too_large` error frame. A 64 KiB transport cap would
  turn 64–128 KiB audio frames (valid today) into a 1009 close. Real browser frames are ~6.5 KB (100 ms PCM16 at
  24 kHz = 4,800 B → 6,400 base64 chars + envelope). 256 KiB keeps every app-level check reachable and cuts the
  pre-check buffer 64×.
- **For S1 (`app/ws_guard.py`):** per-frame caps in the helper must stay ≤ 262,144 bytes or they are unreachable;
  anything above is closed by uvicorn with 1009 before the app sees it. If S1 wants a smaller transport cap
  (for example 64 KiB once live audio frames are known), lower `MAX_AUDIO_B64_CHARS` in the same PR and Infra
  changes `app.tf` to match.
- `scripts/run-local.sh` still uses the 16 MiB default (not changed in I1; owner's call).
