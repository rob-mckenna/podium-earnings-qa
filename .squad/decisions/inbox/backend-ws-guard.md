# Backend — shared WebSocket guard (M6 S1)

- **Date:** 2026-11-24 · **Branch:** `squad/m6-ws-hardening` · **Refs:** #37 (S1, S4, S7), #60
- Every app WebSocket goes through `app/ws_guard.py`: `admit` (Origin + Easy Auth/mock principal + role, server
  side) → route's own owner/session check → `accept(release=...)` → `GuardedSocket.receive/send_json/heartbeat`.
- Close codes and reasons (S0 should freeze these): `1008 session_unavailable` for origin, identity, role, owner,
  busy or unknown session (one generic reason; the socket is accepted first so the browser sees the code);
  `1009 too_big`; `1013 rate_limited`. After 1009/1013 nothing more is read from the socket.
- Origin: required. Allowed = request `Host` or `WEBSITE_HOSTNAME`, or an entry in `WS_ALLOWED_ORIGINS`. https only,
  except mock mode and localhost (`run-local.sh`).
- New settings (defaults): `WS_MAX_FRAME_BYTES=1048576`, `WS_MAX_FRAMES_PER_S=50`, `WS_FRAME_BURST=100`,
  `WS_MAX_BYTES_PER_S=524288`, `WS_HEARTBEAT_S=20` (0 = off), `WS_ALLOWED_ORIGINS=""`. §8 table text is left to S0.
- Heartbeat is an application frame `{"type": "heartbeat"}`; live sockets may pass their own envelope factory.
- A guard 1009/1013 on rehearsal counts as a drop: the session stays resumable by its owner within the grace.
