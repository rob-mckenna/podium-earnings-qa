### 2026-11-24: M6 S3 live REST and WebSocket transport (Backend)

**By:** Backend (requested by Rob McKenna) · **Refs:** #61 (closed by S3), #60, #7, S0 #75, S2 #85

**What (transport choices inside the frozen S0 contract; no contract shape changed):**
- **Threading (Q5).** Each live session has a `LiveHandle` with two executors: `input` (one worker: the
  scripted runner and, in S4, mic input, so input stays ordered) and `control` (two workers: start, stop,
  select, ack, turn, reminders, attach, heartbeat). No `LiveSession` call runs on the event loop. Subscribers
  only filter and `call_soon_threadsafe` into a per-socket `asyncio.Queue(256)`; a full queue closes the socket
  1013 `rate_limited`, and that user is held off for `RECONNECT_MIN_S` like any guard close.
- **Role filter (#61).** Two layers: `LiveSession` already projects per stream; `Connection.on_frame` drops
  anything not addressed to its stream and, on `exec`, anything outside the four allowed types. An IR or Admin
  principal on `?role=exec` gets the same filtered stream as the iPad.
- **Cap refusals.** `LIVE_MAX_VIEWERS` (with `LIVE_IR_RESERVED_VIEWERS` held back for `role=ir`) and
  `LIVE_MAX_SOCKETS_PER_USER` refuse with 1013 through the new `ws_guard.refuse`, which also records the
  refusal so the same (endpoint, session, user) key is held off for `RECONNECT_MIN_S` (stops reconnect storms).
- **Viewers merging.** The first change after a quiet window is sent at once; later ones are merged at the end of
  `LIVE_VIEWERS_COALESCE_MS`. Sends are serialised and re-read the list at send time, so an older list can never
  overwrite a newer one. A socket's own connect counts as a change (the §7 example, which omits one for C-1, is
  illustrative).
- **Cleanup on cancel.** Socket teardown unregisters the viewer and unsubscribes without awaiting (a
  cancelled handler cannot await). The `Connection` is also marked closed so a late subscription is inert.
- **Acting role** for a principal holding several roles: IR, then Admin, then Executive.
- **Create.** Returns 201. With `source: script`, a missing `script_id` defaults to the first script in
  `data/live_simulation_script.json`. An unknown `script_id`, or a `script_id` sent with `source: microphone`,
  is a 422 validation error.
- **`exec_link`** is `/static/live-exec.html#session={id}`. The fragment keeps the session ID out of the page
  request and its Referer; the WS and REST paths still carry it, which is acceptable because the ID is not a
  credential (Rob, #90). S5 owns the page.
- **`GET /audit`** returns `{"rows": [...], "audit_write_failures": n}`. Rows omit `actor_oid`, which is still
  stored for retention and investigation.
- **Max duration** (`LIVE_MAX_SESSION_S`) is polled once a second in real time. It ends the session with
  reason `max_duration`, and mic sessions in S4 reuse it.
- **§7 Q4 example fix.** The `session.state` showing frame after a gate=`ir` confirm is now in the `ir-stream`
  and `exec-stream` examples. The later seqs and the snapshot seqs are renumbered.

**Open (for Lead / Rob):**
- `/select` has no 429 in the contract. A burst is serialised by the control executor, and each call is cheap
  (no model). Propose a 429 `rate_limited` row if Security wants an explicit cap.
