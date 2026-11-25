# Frontend — M6 S5b decisions (microphone source in the IR console)

Date: 2026-11-25 · Branch `squad/m6-live-mic-ui` → `squad/m6-live` · Refs #7 (Rob approved slice "S5b")

1. **No server, contract or header change.** The console uses S4's `POST /api/live/sessions {source: "microphone"}`
   and `WS /ws/live/{id}/audio` as they are. The CSP already allows the capture worklet: AudioWorklet modules load
   under `script-src`, and `'self'` covers `/static/js/pcm-capture.js`; `connect-src 'self' wss://<host>` covers the
   audio socket and `Permissions-Policy: microphone=(self)` allows capture. Nothing was weakened.
2. **One capture path.** The M5 worklet (`js/pcm-capture.js`: linear resample to 24 kHz mono, PCM16, 2,400-sample
   ≈ 100 ms / 4,800-byte chunks) is reused as is. The main-thread setup (getUserMedia → AudioContext → worklet node)
   moved from `rehearsal.js` into `js/mic-capture.js` `openMic(onChunk)`, now used by Rehearsal and the console;
   Rehearsal's messages and behaviour are unchanged.
3. **`js/live-mic.js` `MicLink`** owns the audio socket: binary `ArrayBuffer` sends only (`binaryType =
   "arraybuffer"`, no text frames), only while the socket is open (no client buffering), each frame non-empty, even
   and ≤ 64 KiB, and at most 25 frames / 256 KiB per second (half the server caps, so a backlog after a stalled tab
   is dropped instead of tripping 1013).
4. **Close codes (§7):** 1000 → session ended, release the microphone; 1008 → stop with a plain message (another
   console has the audio socket, or the session ended); 1013 and drops → reconnect with the shared [d, 2d) backoff;
   1009 → a "this is a bug" message **and** reconnect with the backoff, because §7 says clients treat any 1009 as
   resumable (uvicorn may close 1009 with its own reason). The backoff was extracted from `LiveSocket` into
   `live-common.js` `Backoff` (same numbers) so both sockets share it.
5. **When the microphone opens.** Browsers start audio only from a user action, so **Start** asks for the
   microphone before `POST …/start` (a blocked microphone leaves the session `created`). After a reload, or in a
   second console, **Use microphone** takes it while the session runs. The audio socket opens while
   `session.state.status` is `running`; `stopped`/`ended`, **Stop**, **Turn microphone off**, leaving the session and
   `pagehide` close the socket and stop every track.
6. **UI:** a Source select (`script` / `microphone`, the contract enum) hides Script and Speed for the microphone;
   the session panel gets a Microphone group with a red **Microphone on** badge (text, not colour only), a polite
   live status line (blocked, not connected, live, reconnecting), the `session.state.input` value in words, and a
   toggle button with `aria-pressed`. The Executive view is unchanged.

Copy for Rai review: the `MIC_TEXT` / `INPUT_TEXT` strings in `live-ir.js` and the Source hint.
