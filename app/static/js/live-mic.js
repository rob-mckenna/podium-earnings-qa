// The live console's microphone (SQUAD_BOOTSTRAP.md §3.7 "Microphone mode", §7 `/ws/live/{id}/audio`): capture
// from mic-capture.js, sent as binary PCM16 frames (24 kHz mono little endian, ~100 ms) on the session's one
// audio socket. Audio is only ever sent on that socket: never stored, buffered for later or logged.
import { Backoff, wsUrl } from "./live-common.js";
import { openMic } from "./mic-capture.js";

export function audioPath(sessionId) {
  return `/ws/live/${sessionId}/audio`;
}

// Client-side caps, below the server's (LIVE_AUDIO_MAX_FRAME_BYTES 65536, LIVE_AUDIO_MAX_FRAMES_PER_S 50,
// WS_MAX_BYTES_PER_S 524288). The worklet sends 10 frames of 4,800 bytes a second; a backlog after a stalled
// tab is dropped rather than burst, so the guard never closes the socket 1009 or 1013 for our own traffic.
const MAX_FRAME_BYTES = 65536;
const MAX_FRAMES_PER_S = 25;
const MAX_BYTES_PER_S = 262144;
const WINDOW_MS = 1000;

const CLOSE_ENDED = 1000;
const CLOSE_POLICY = 1008;
const CLOSE_TOO_BIG = 1009;

// onState(kind, waitMs): "off", "unsupported", "denied", "unavailable", "failed" (no microphone), "ready" (microphone
// held, socket not open), "connecting", "live", "reconnecting" / "too_big" (closed; retrying after waitMs),
// "refused" (1008: stop), "ended" (1000: the session ended), "stopped" (IR stopped the session).
export class MicLink {
  constructor(sessionId, onState) {
    this.path = audioPath(sessionId);
    this.onState = onState;
    this.backoff = new Backoff();
    this.mic = null;
    this.ws = null;
    this.timer = null;
    this.gen = 0;
    this.opening = false;
    this.sent = [];
  }

  get on() {
    return this.mic !== null;
  }

  // Asks for the microphone (call from a click, so the browser allows audio to start). True once it is held.
  async acquire() {
    if (this.mic) return true;
    if (this.opening) return false;
    const gen = this.gen;
    this.opening = true;
    let mic;
    try {
      mic = await openMic((buffer) => this.sendPcm(buffer));
    } catch (e) {
      if (gen === this.gen) this.onState(e.kind || "failed");
      return false;
    } finally {
      this.opening = false;
    }
    if (gen !== this.gen) {
      mic.close(); // closed while the permission prompt was open
      return false;
    }
    this.mic = mic;
    this.onState("ready");
    return true;
  }

  // Opens the audio socket; the console calls it while the session is running.
  connect() {
    if (!this.mic || this.ws || this.timer) return;
    const ws = new WebSocket(wsUrl(this.path));
    ws.binaryType = "arraybuffer";
    this.ws = ws;
    this.sent = [];
    let openedAt = 0;
    this.onState("connecting");
    ws.addEventListener("open", () => {
      if (this.ws !== ws) return;
      openedAt = Date.now();
      this.onState("live");
    });
    // Inbound frames are only the guard's heartbeats; the console follows the session on its own socket.
    ws.addEventListener("close", (e) => {
      if (this.ws !== ws) return;
      this.ws = null;
      if (e.code === CLOSE_ENDED) {
        this.close("ended");
        return;
      }
      if (e.code === CLOSE_POLICY) {
        this.close("refused");
        return;
      }
      // 1013 (rate limit or the same user's resume), 1009 and drops: retry with the §7 backoff, microphone kept.
      const wait = this.backoff.next(openedAt);
      this.onState(e.code === CLOSE_TOO_BIG ? "too_big" : "reconnecting", wait);
      this.timer = setTimeout(() => {
        this.timer = null;
        this.connect();
      }, wait);
    });
  }

  sendPcm(buffer) {
    const ws = this.ws;
    if (!ws || ws.readyState !== WebSocket.OPEN) return;
    const bytes = buffer.byteLength;
    if (!bytes || bytes % 2 || bytes > MAX_FRAME_BYTES) return;
    const now = performance.now();
    while (this.sent.length && now - this.sent[0][0] >= WINDOW_MS) this.sent.shift();
    const used = this.sent.reduce((sum, s) => sum + s[1], 0);
    if (this.sent.length >= MAX_FRAMES_PER_S || used + bytes > MAX_BYTES_PER_S) return;
    this.sent.push([now, bytes]);
    ws.send(buffer);
  }

  // Closes the socket and releases the microphone (every track stopped).
  close(reason = "off") {
    this.gen += 1;
    clearTimeout(this.timer);
    this.timer = null;
    const ws = this.ws;
    this.ws = null;
    if (ws) ws.close(CLOSE_ENDED);
    const mic = this.mic;
    this.mic = null;
    if (mic) mic.close();
    this.sent = [];
    this.onState(reason);
  }
}
