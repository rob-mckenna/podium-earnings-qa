// Live client plumbing shared by the IR console and the Executive view (SQUAD_BOOTSTRAP.md §7 "Live contract").

const SESSION_ID = /^[A-Za-z0-9_-]{22,128}$/;
const BACKOFF_START_MS = 1000;
const BACKOFF_MAX_MS = 30000;
const STABLE_MS = 30000;
const CLOSE_GAP = 4000; // client-side close after a seq gap: reconnect and re-read the snapshot
const SNAPSHOT_WAIT_MS = 1500;

export function sessionFromHash() {
  const id = new URLSearchParams(location.hash.slice(1)).get("session");
  return id && SESSION_ID.test(id) ? id : null;
}

// One REST call. Returns {ok, status, detail, data}; never throws for HTTP errors.
export async function liveFetch(path, { method = "GET", body } = {}) {
  const options = { method, credentials: "same-origin", headers: {} };
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(path, options);
  } catch {
    return { ok: false, status: 0, detail: "network", data: null };
  }
  let data = null;
  try {
    data = await res.json();
  } catch {
    /* empty or non-JSON body */
  }
  const detail = data && typeof data.detail === "string" ? data.detail : "";
  return { ok: res.ok, status: res.status, detail, data };
}

// §7 client reconnect backoff: each wait is random in [d, 2d), d from 1 s doubling to 30 s, and d resets once a
// socket stayed open 30 s, so the first retry never comes before the server's 1 s RECONNECT_MIN_S.
export class Backoff {
  constructor() {
    this.delay = BACKOFF_START_MS;
  }

  // `openedAt`: when the socket that just closed opened (0 if it never did). Returns the wait in ms.
  next(openedAt) {
    if (openedAt && Date.now() - openedAt >= STABLE_MS) this.delay = BACKOFF_START_MS;
    const wait = this.delay + Math.random() * this.delay;
    this.delay = Math.min(this.delay * 2, BACKOFF_MAX_MS);
    return wait;
  }
}

export function wsUrl(path) {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${location.host}${path}`;
}

// A live socket with the §7 client rules: reconnect after a drop, 1009 or 1013 with the Backoff above; 1008
// stops; 1000 means the session ended.
// A seq gap (or a heartbeat ahead of the last event) closes and reconnects so the snapshot redraws the page.
export class LiveSocket {
  constructor(path, { onFrame, onOpen, onState, onSnapshotEnd = () => {} }) {
    this.path = path;
    this.onFrame = onFrame;
    this.onOpen = onOpen;
    this.onState = onState;
    this.onSnapshotEnd = onSnapshotEnd;
    this.backoff = new Backoff();
    this.ws = null;
    this.timer = null;
    this.stopped = false;
  }

  start() {
    this.stopped = false;
    this.connect();
  }

  stop() {
    this.stopped = true;
    clearTimeout(this.timer);
    if (this.ws) this.ws.close(1000);
    this.ws = null;
  }

  send(frame) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(frame));
      return true;
    }
    return false;
  }

  connect() {
    const ws = new WebSocket(wsUrl(this.path));
    this.ws = ws;
    let openedAt = 0;
    let lastSeq = null;
    let snapshotTimer = null;
    // The connect snapshot is a burst of frames repeating one seq; it ends at the first later frame or heartbeat.
    const endSnapshot = () => {
      if (snapshotTimer === null) return;
      clearTimeout(snapshotTimer);
      snapshotTimer = null;
      this.onSnapshotEnd();
    };
    this.onState("connecting");
    ws.addEventListener("open", () => {
      openedAt = Date.now();
      this.onState("open");
      this.onOpen();
      snapshotTimer = setTimeout(endSnapshot, SNAPSHOT_WAIT_MS);
    });
    ws.addEventListener("message", (e) => {
      if (this.ws !== ws) return;
      let frame;
      try {
        frame = JSON.parse(e.data);
      } catch {
        return;
      }
      if (!frame || typeof frame.type !== "string" || typeof frame.seq !== "number") return;
      if (lastSeq !== null && (frame.seq !== lastSeq || frame.type === "heartbeat")) endSnapshot();
      // The snapshot and heartbeats repeat the current seq; every broadcast is exactly +1.
      if (lastSeq === null || frame.seq === lastSeq) lastSeq = frame.seq;
      else if (frame.type !== "heartbeat" && frame.seq === lastSeq + 1) lastSeq = frame.seq;
      else {
        ws.close(CLOSE_GAP, "gap");
        return;
      }
      if (frame.type !== "heartbeat") this.onFrame(frame);
    });
    ws.addEventListener("close", (e) => {
      clearTimeout(snapshotTimer);
      snapshotTimer = null;
      if (this.ws !== ws) return;
      this.ws = null;
      if (this.stopped) return;
      if (e.code === 1000) {
        this.onState("ended");
        return;
      }
      if (e.code === 1008) {
        this.onState("unavailable");
        return;
      }
      const wait = this.backoff.next(openedAt);
      this.onState("reconnecting", wait);
      this.timer = setTimeout(() => {
        if (!this.stopped) this.connect();
      }, wait);
    });
  }
}

export function questionNumber(questionId) {
  const m = /^Q-(\d+)$/.exec(questionId || "");
  return m ? m[1] : questionId;
}

// The one client copy of S3's `exec_link` (app/live/api.py `_urls`); tests/test_live_static.py keeps them equal.
export const EXEC_LINK_PREFIX = "/static/live-exec.html#session=";

export function execLink(sessionId) {
  return new URL(`${EXEC_LINK_PREFIX}${sessionId}`, location.origin).href;
}

// data/reminders.json uses `info` and `caution`; anything above `info` gets the warning style (Lead #95 item 4).
const WARNING_SEVERITIES = ["caution", "warning"];

export function severityClass(severity) {
  return WARNING_SEVERITIES.includes(severity) ? "severity-warning" : "severity-info";
}
