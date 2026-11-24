# Infra: uvicorn `--ws-max-size 1048576 --ws-per-message-deflate false` (M6 I1, #37 S3)

- **What:** `infra/app.tf` startup is now
  `uvicorn app.main:app --host 0.0.0.0 --port 8000 --ws-max-size 1048576 --ws-per-message-deflate false`.
  Applied to the demo with a saved plan (in place, web app `app_command_line` only).
- **Why 1 MiB:** uvicorn's default bound is 16 MiB, applied after permessage-deflate inflation and before the app
  sees the message (Security, PR #74 finding 2). 1 MiB equals `WS_MAX_FRAME_BYTES` (S1 guard default), so every
  app cap is reachable and closes with the app's own code: live control 4,096 B and live audio 65,536 B (S0),
  rehearsal audio 128 Ki base64 chars and the rehearsal/guard 1 MiB frame cap. The transport bound only catches
  frames the app would reject anyway. (A first cut used 256 KiB; replaced so the guard's 1 MiB default is not dead.)
- **Rehearsal frame sizes:** the browser sends 100 ms PCM16 at 24 kHz = 4,800 B → 6,400 base64 chars ≈ 6.5 KB per
  JSON frame, far under every cap. Live audio at 64 KiB allows ~1.3 s of raw PCM16 per frame.
- **Why no deflate:** the cap then counts wire bytes; no decompression amplification. Base64 PCM barely compresses,
  so bandwidth cost is small. Clients that offer deflate get no extension (verified locally with uvicorn 0.54.0).
- **Contract note (for S0):** an oversize message refused by uvicorn closes 1009 with the websockets library's own
  reason, not `message_too_big`; the app sees `websocket.disconnect`. If `WS_MAX_FRAME_BYTES` is ever raised above
  1 MiB, `app.tf` must change with it.
- `scripts/run-local.sh` still uses uvicorn defaults (not changed in I1; owner's call).
