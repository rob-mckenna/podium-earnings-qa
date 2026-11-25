// Executive iPad view (SQUAD_BOOTSTRAP.md §3.7, §7 "The iPad view"). It shows only the approved block text, the
// redacted page with the block highlighted, reminder cards IR chose to show, and, on a gate=exec session, the
// blind-confirm banner. The exec stream carries nothing else; this page renders nothing else either.
import { el } from "./ui.js";
import { LiveSocket, liveFetch, questionNumber, sessionFromHash, severityClass } from "./live-common.js";

const $ = (id) => document.getElementById(id);
const LIVE_ROLES = ["Executive", "IR", "Admin"];
// Lead #95 item 5: a block that will not load is retried twice with backoff and jitter, then left to IR.
const BLOCK_RETRY_MS = [2000, 4000];

const state = {
  sessionId: null,
  socket: null,
  doc: null,
  display: null, // {display_id, block_id} of the block on screen (latest exec.display)
  block: null, // projection of the approved block: {answer_bullets, pages, regions}
  page: null,
  awaiting: null, // {question_id, part} while a proposal awaits the Executive's confirm
  bannerKey: null, // which proposal the banner is for ("qid|part"), or null while it is hidden
  bannerToken: 0, // bumped whenever the banner changes; a confirm reply only writes onto the banner it was sent for
  joinGen: 0, // bumped on each join, so an older join that is still awaiting gives up
  accessOk: false,
  snapshotDisplay: false,
  cards: new Map(),
  dismissed: new Set(),
  acked: new Set(),
  confirmBackoffMs: 0,
  confirmUntil: 0,
  ended: false,
  stale: false, // the socket dropped; the answer on screen may be out of date until it reopens
};

function dismissedKey() {
  return `podium.live.dismissed.${state.sessionId}`;
}

function loadDismissed() {
  try {
    const ids = JSON.parse(sessionStorage.getItem(dismissedKey()) || "[]");
    if (Array.isArray(ids)) state.dismissed = new Set(ids.filter((x) => typeof x === "string"));
  } catch {
    state.dismissed = new Set();
  }
}

function saveDismissed() {
  try {
    sessionStorage.setItem(dismissedKey(), JSON.stringify([...state.dismissed]));
  } catch {
    /* private mode: dismissals last for this page only */
  }
}

function setConnection(text, bad = false) {
  const banner = $("connection");
  banner.textContent = text;
  banner.hidden = !text;
  banner.classList.toggle("bad", bad);
}

// ----------------------------------------------------------------------------- answer

// Only these three keys of GET /api/blocks/{id} are ever used here.
function project(block) {
  return {
    answer_bullets: Array.isArray(block.answer_bullets) ? block.answer_bullets.filter((t) => typeof t === "string") : [],
    pages: Array.isArray(block.pages) ? block.pages.filter(Number.isInteger) : [],
    regions: Array.isArray(block.regions) ? block.regions : [],
  };
}

function clearAnswer() {
  state.display = null;
  state.block = null;
  state.page = null;
  $("answer").replaceChildren(el("p", { className: "waiting" }, "Waiting for an approved answer."));
  $("page").replaceChildren();
}

// Executives only ever get the redacted image; IR previewing this view asks for it explicitly, so it sees the same.
function pageUrl(n) {
  return `/api/documents/${state.doc.id}/pages/${n}.png?variant=redacted`;
}

function renderPage() {
  const view = $("page");
  view.replaceChildren();
  const block = state.block;
  if (!block || !block.pages.length || !state.doc) return;
  if (!block.pages.includes(state.page)) state.page = block.pages[0];
  if (block.pages.length > 1) {
    const pager = el("div", { className: "pager" });
    for (const n of block.pages) {
      const btn = el("button", { type: "button" }, `Page ${n}`);
      btn.setAttribute("aria-pressed", String(n === state.page));
      btn.addEventListener("click", () => {
        state.page = n;
        renderPage();
      });
      pager.append(btn);
    }
    view.append(pager);
  }
  const info = state.doc.pages.find((p) => p.page === state.page);
  const frame = el("div", { className: "page-frame" });
  const img = el("img", { alt: `Collateral page ${state.page}, approved answer highlighted` });
  img.src = pageUrl(state.page);
  const overlay = el("div", { className: "overlay" });
  for (const region of block.regions.filter((r) => r && r.page === state.page && Array.isArray(r.polygon))) {
    if (!info) break;
    const xs = region.polygon.filter((_, i) => i % 2 === 0);
    const ys = region.polygon.filter((_, i) => i % 2 === 1);
    const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    const box = el("div", { className: "hl" });
    box.style.left = `${(x0 / info.width_in) * 100}%`;
    box.style.top = `${(y0 / info.height_in) * 100}%`;
    box.style.width = `${((x1 - x0) / info.width_in) * 100}%`;
    box.style.height = `${((y1 - y0) / info.height_in) * 100}%`;
    overlay.append(box);
  }
  frame.append(img, overlay);
  view.append(frame);
}

async function showDisplay(data) {
  const displayId = data.display_id;
  if (state.display && state.display.display_id === displayId && state.block) return;
  if (!state.display || state.display.display_id !== displayId) clearCards(); // a new display ends the cards
  state.display = { display_id: displayId, block_id: data.block_id };
  state.block = null;
  await loadBlock(displayId, data.block_id);
}

async function loadBlock(displayId, blockId, attempt = 0) {
  // Lead #95 F2: display ids restart per session, so a fetch is only current for the session it was sent in.
  const sessionId = state.sessionId;
  const current = () => state.sessionId === sessionId && state.display && state.display.display_id === displayId;
  const res = await liveFetch(`/api/blocks/${encodeURIComponent(blockId)}`);
  if (!current()) return; // a newer display or a clear won the race
  if (!res.ok || !res.data) {
    if (attempt >= BLOCK_RETRY_MS.length) {
      $("answer").replaceChildren(el("p", { className: "waiting" }, "The approved answer could not be loaded. Ask IR to show it again."));
      return;
    }
    $("answer").replaceChildren(el("p", { className: "waiting" }, "The approved answer could not be loaded. Retrying…"));
    const wait = BLOCK_RETRY_MS[attempt] * (1 + Math.random() * 0.5);
    setTimeout(() => {
      if (current()) loadBlock(displayId, blockId, attempt + 1);
    }, wait);
    return;
  }
  state.block = project(res.data);
  const list = el("ul", { className: "bullets" });
  for (const text of state.block.answer_bullets) list.append(el("li", {}, text));
  $("answer").replaceChildren(list);
  renderPage();
  // exec_render_ms: ack once per display after the approved text is on screen.
  requestAnimationFrame(() => {
    if (state.acked.has(displayId) || !current()) return;
    if (state.socket.send({ type: "ack", display_id: displayId })) state.acked.add(displayId);
  });
}

// ----------------------------------------------------------------------------- confirm banner (gate=exec, D11)

function renderBanner() {
  const banner = $("proposal");
  const key = state.awaiting ? `${state.awaiting.question_id}|${state.awaiting.part}` : null;
  // Lead #95 F1: a new proposal (or none) is a new banner; any status meant for the previous one is dropped.
  if (key !== state.bannerKey || banner.hidden) {
    state.bannerKey = key;
    state.bannerToken += 1;
    $("proposal-msg").textContent = "";
  }
  if (!state.awaiting) {
    banner.hidden = true;
    return;
  }
  const { question_id: qid, part } = state.awaiting;
  const text = `Question ${questionNumber(qid)} · Part ${part + 1} · Podium proposal ready`;
  $("confirm").disabled = Date.now() < state.confirmUntil;
  // Rai #95 F5: #proposal-text is a polite live region. Show the banner first, then write the text, so VoiceOver
  // announces a new waiting proposal even when the banner was hidden a moment ago.
  if (banner.hidden) {
    const token = state.bannerToken;
    $("proposal-text").textContent = "";
    banner.hidden = false;
    requestAnimationFrame(() => {
      if (token === state.bannerToken) $("proposal-text").textContent = text;
    });
  } else $("proposal-text").textContent = text;
}

const CONFIRM_ERRORS = {
  nothing_to_confirm: "This proposal is no longer waiting.",
  question_closed: "This proposal is no longer waiting.",
  unknown_question: "This proposal is no longer waiting.",
  session_not_active: "The session is not running.",
  forbidden: "Confirm is not available for this session.",
  session_not_found: "This session is no longer available.",
};

async function confirm() {
  if (!state.awaiting) return;
  const target = state.awaiting;
  const token = state.bannerToken;
  const btn = $("confirm");
  btn.disabled = true;
  $("proposal-msg").textContent = "Confirming…";
  const res = await liveFetch(`/api/live/sessions/${state.sessionId}/select`, {
    method: "POST",
    body: { question_id: target.question_id, part: target.part, block_id: null, action: "confirm" },
  });
  // Lead #95 F1: the banner moved on (next proposal, hidden, or another session) while this was in flight.
  if (token !== state.bannerToken) return;
  if (res.ok) {
    state.confirmBackoffMs = 0;
    $("proposal-msg").textContent = "Confirmed. Loading the approved answer…";
    return;
  }
  if (res.status === 429) {
    state.confirmBackoffMs = Math.min((state.confirmBackoffMs || 500) * 2, 8000);
    state.confirmUntil = Date.now() + state.confirmBackoffMs;
    $("proposal-msg").textContent = "Please wait a moment, then try again.";
    setTimeout(() => {
      if (state.awaiting) btn.disabled = false;
    }, state.confirmBackoffMs);
    return;
  }
  $("proposal-msg").textContent =
    CONFIRM_ERRORS[res.detail] || (res.status === 0 ? "Could not reach the server. Try again." : "Could not confirm. Try again.");
  if (state.awaiting) btn.disabled = false;
}

// ----------------------------------------------------------------------------- reminder cards (D5)

function clearCards() {
  state.cards.clear();
  renderCards();
}

function renderCards() {
  const list = $("cards");
  list.replaceChildren();
  for (const card of state.cards.values()) {
    const item = el("li", { className: `card ${severityClass(card.severity)}` });
    item.append(el("h3", {}, card.title));
    item.append(el("p", {}, card.approved_text));
    const dismiss = el("button", { type: "button" }, "Dismiss");
    dismiss.setAttribute("aria-label", `Dismiss reminder ${card.title}`);
    dismiss.addEventListener("click", () => {
      state.dismissed.add(card.reminder_event_id);
      saveDismissed();
      state.cards.delete(card.reminder_event_id);
      renderCards();
    });
    item.append(dismiss);
    list.append(item);
  }
  $("cards-wrap").hidden = state.cards.size === 0;
}

// ----------------------------------------------------------------------------- frames

function onSessionState(data) {
  const display = data.display || {};
  if (data.status === "ended") {
    state.ended = true;
    state.awaiting = null;
    clearAnswer();
    clearCards();
    renderBanner();
    setConnection("The session has ended.");
    return;
  }
  if (display.status === "none" || display.status === "cleared") {
    clearAnswer();
    if (display.status === "cleared") clearCards();
  }
  state.awaiting =
    display.status === "awaiting_confirm" && typeof display.question_id === "string" && Number.isInteger(display.part)
      ? { question_id: display.question_id, part: display.part }
      : null;
  renderBanner();
}

function onFrame(frame) {
  if (frame.session_id !== state.sessionId) return;
  const data = frame.data || {};
  switch (frame.type) {
    case "session.state":
      onSessionState(data);
      break;
    case "exec.display":
      if (Number.isInteger(data.display_id) && typeof data.block_id === "string") {
        state.snapshotDisplay = true;
        showDisplay(data);
      }
      break;
    case "reminder.triggered":
      if (typeof data.reminder_event_id === "string" && !state.dismissed.has(data.reminder_event_id)) {
        state.cards.set(data.reminder_event_id, {
          reminder_event_id: data.reminder_event_id,
          title: String(data.title ?? ""),
          severity: String(data.severity ?? "info"),
          approved_text: String(data.approved_text ?? ""),
        });
        renderCards();
      }
      break;
    default:
      break; // the exec stream sends nothing else; anything unexpected is ignored, never rendered
  }
}

function onOpen() {
  // The snapshot resends the cards still on the iPad and the block on display, if any.
  state.cards.clear();
  state.snapshotDisplay = false;
  renderCards();
}

// A snapshot without exec.display means the iPad holds no block (e.g. it was cleared while we were away).
function onSnapshotEnd() {
  if (!state.snapshotDisplay && state.display) clearAnswer();
}

function onSocketState(kind) {
  if (state.ended && kind !== "open") return;
  // Rai #95 F4: while the socket is down the block on screen may have been cleared; say so and dim it until the
  // socket is open again (a reconnect attempt alone does not make the answer current).
  if (["reconnecting", "open", "ended"].includes(kind)) state.stale = kind === "reconnecting";
  $("answer").classList.toggle("stale", state.stale);
  if (kind === "open") setConnection("");
  else if (kind === "connecting") {
    if (!state.stale) setConnection(state.display ? "" : "Connecting…");
  } else if (kind === "reconnecting") setConnection("Connection lost. The answer below may be out of date. Reconnecting…", true);
  else if (kind === "ended") {
    state.ended = true;
    setConnection("The session has ended.");
  } else if (kind === "unavailable") {
    // Every 1008 refusal has the same generic reason (S1), so this never claims which one it was.
    setConnection("This live session isn't available. It may have ended. Ask IR for a new link.", true);
  }
}

// Lead #95 F2: drop everything the previous session put on this page before joining another one.
function leave() {
  if (state.socket) state.socket.stop();
  state.socket = null;
  state.sessionId = null;
  state.awaiting = null;
  state.ended = false;
  state.stale = false;
  state.snapshotDisplay = false;
  state.confirmBackoffMs = 0;
  state.confirmUntil = 0;
  state.acked.clear();
  state.dismissed = new Set();
  clearAnswer();
  clearCards();
  renderBanner();
  $("answer").classList.remove("stale");
  setConnection("");
}

// Returns "" when this account may open the view, otherwise the message to show.
async function checkAccess() {
  const me = await liveFetch("/api/me");
  // Rai #95 F7: a connection fault is not an access problem, and signing in again does not add a role.
  if (me.status === 0 || me.status >= 500) return "Could not reach Podium. Check the connection, then reload.";
  if (!me.ok || !me.data || !Array.isArray(me.data.roles) || !me.data.roles.some((r) => LIVE_ROLES.includes(r)))
    return "Your account doesn't have access to the Executive view. Ask IR to check your access.";
  const docs = await liveFetch("/api/documents");
  state.doc = docs.ok && docs.data.length ? docs.data[docs.data.length - 1] : null;
  return "";
}

async function join() {
  const gen = ++state.joinGen;
  leave();
  const sessionId = sessionFromHash();
  if (!sessionId) {
    setConnection("This link has no session. Ask IR for the Executive view link.", true);
    return;
  }
  if (!state.accessOk) {
    const problem = await checkAccess();
    if (gen !== state.joinGen) return; // the hash changed again while we waited
    if (problem) {
      setConnection(problem, true);
      return;
    }
    state.accessOk = true;
  }
  state.sessionId = sessionId;
  loadDismissed();
  state.socket = new LiveSocket(`/ws/live/${sessionId}?role=exec`, {
    onFrame,
    onOpen,
    onState: onSocketState,
    onSnapshotEnd,
  });
  state.socket.start();
}

function init() {
  $("confirm").addEventListener("click", confirm);
  window.addEventListener("hashchange", join);
  return join();
}

init().catch(() => setConnection("Something went wrong. Reload the page.", true));
