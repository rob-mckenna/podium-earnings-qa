// Executive iPad view (SQUAD_BOOTSTRAP.md §3.7, §7 "The iPad view"). It shows only the approved block text, the
// redacted page with the block highlighted, reminder cards IR chose to show, and, on a gate=exec session, the
// blind-confirm banner. The exec stream carries nothing else; this page renders nothing else either.
import { el } from "./ui.js";
import { LiveSocket, liveFetch, questionNumber, sessionFromHash } from "./live-common.js";

const $ = (id) => document.getElementById(id);
const LIVE_ROLES = ["Executive", "IR", "Admin"];

const state = {
  sessionId: null,
  socket: null,
  doc: null,
  display: null, // {display_id, block_id} of the block on screen (latest exec.display)
  block: null, // projection of the approved block: {answer_bullets, pages, regions}
  page: null,
  awaiting: null, // {question_id, part} while a proposal awaits the Executive's confirm
  snapshotDisplay: false,
  cards: new Map(),
  dismissed: new Set(),
  acked: new Set(),
  confirmBackoffMs: 0,
  confirmUntil: 0,
  ended: false,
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

async function loadBlock(displayId, blockId) {
  const current = () => state.display && state.display.display_id === displayId;
  const res = await liveFetch(`/api/blocks/${encodeURIComponent(blockId)}`);
  if (!current()) return; // a newer display or a clear won the race
  if (!res.ok || !res.data) {
    $("answer").replaceChildren(el("p", { className: "waiting" }, "The approved answer could not be loaded. Retrying…"));
    setTimeout(() => {
      if (current()) loadBlock(displayId, blockId);
    }, 2000);
    return;
  }
  state.block = project(res.data);
  const list = el("ul", { className: "bullets" });
  for (const text of state.block.answer_bullets) list.append(el("li", {}, text));
  $("answer").replaceChildren(list);
  renderPage();
  // exec_render_ms: ack once per display after the approved text is on screen.
  requestAnimationFrame(() => {
    if (state.acked.has(displayId) || !state.display || state.display.display_id !== displayId) return;
    if (state.socket.send({ type: "ack", display_id: displayId })) state.acked.add(displayId);
  });
}

// ----------------------------------------------------------------------------- confirm banner (gate=exec, D11)

function renderBanner() {
  const banner = $("proposal");
  if (!state.awaiting) {
    banner.hidden = true;
    return;
  }
  const { question_id: qid, part } = state.awaiting;
  const text = `Question ${questionNumber(qid)} · Part ${part + 1} · Podium proposal ready`;
  if ($("proposal-text").textContent !== text || banner.hidden) $("proposal-msg").textContent = "";
  $("proposal-text").textContent = text;
  $("confirm").disabled = Date.now() < state.confirmUntil;
  banner.hidden = false;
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
  const btn = $("confirm");
  btn.disabled = true;
  $("proposal-msg").textContent = "Confirming…";
  const res = await liveFetch(`/api/live/sessions/${state.sessionId}/select`, {
    method: "POST",
    body: { question_id: target.question_id, part: target.part, block_id: null, action: "confirm" },
  });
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
    const item = el("li", { className: `card severity-${card.severity === "warning" ? "warning" : "info"}` });
    item.append(el("h2", {}, card.title));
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
  if (kind === "open") setConnection("");
  else if (kind === "connecting") setConnection(state.display ? "" : "Connecting…");
  else if (kind === "reconnecting") setConnection("Connection lost. Reconnecting…", true);
  else if (kind === "ended") {
    state.ended = true;
    setConnection("The session has ended.");
  } else if (kind === "unavailable") {
    setConnection("This session is not available. Check the link, or ask IR for a new one.", true);
  }
}

async function init() {
  state.sessionId = sessionFromHash();
  clearAnswer();
  if (!state.sessionId) {
    setConnection("This link has no session. Ask IR for the Executive view link.", true);
    return;
  }
  const me = await liveFetch("/api/me");
  if (!me.ok || !me.data.roles.some((r) => LIVE_ROLES.includes(r))) {
    setConnection("You are not allowed to open the Executive view. Sign in again.", true);
    return;
  }
  const docs = await liveFetch("/api/documents");
  state.doc = docs.ok && docs.data.length ? docs.data[docs.data.length - 1] : null;
  loadDismissed();
  $("confirm").addEventListener("click", confirm);
  state.socket = new LiveSocket(`/ws/live/${state.sessionId}?role=exec`, {
    onFrame,
    onOpen,
    onState: onSocketState,
    onSnapshotEnd,
  });
  state.socket.start();
}

init().catch(() => setConnection("Something went wrong. Reload the page.", true));
