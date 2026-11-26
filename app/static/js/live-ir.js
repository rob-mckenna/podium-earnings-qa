// IR / Admin live console (SQUAD_BOOTSTRAP.md §3.7, §7 "Live contract"). Approved text only: the console shows
// Podium's proposal for each question part and the text of the block a human picks; nothing is generated here.
import { confidenceText, disclosure, el, guardSwapLabel, lowRetrievalLabel } from "./ui.js";
import { LiveSocket, execLink, liveFetch, questionNumber, sessionFromHash, severityClass } from "./live-common.js";
import { MicLink } from "./live-mic.js";

const $ = (id) => document.getElementById(id);
const CONTROL_ROLES = ["IR", "Admin"];
const BACKOFF_START_MS = 1000;
const BACKOFF_MAX_MS = 8000;
const LATENCY_STAGES = [
  "asr_final_ms", "question_end_ms", "rules_ms", "split_ms", "embed_ms", "search_ms", "pick_ms", "pg_ms",
  "total_ms", "candidates_emit_ms", "ir_action_ms", "exec_render_ms",
];

const ERRORS = {
  forbidden: "You are not allowed to do that in this session.",
  session_not_found: "This session no longer exists.",
  session_not_active: "The session is not running.",
  question_closed: "This question is closed.",
  unknown_question: "Podium does not know this question or part.",
  proposal_changed: "The proposal changed. Check the new proposal, then confirm again.",
  nothing_to_confirm: "There is no proposal to confirm. Use Override to pick an approved answer.",
  unknown_block: "That block is not an approved answer.",
  unknown_reminder: "That reminder is no longer available.",
  rate_limited: "Too many actions. Wait a moment, then try again.",
};

const state = {
  sessionId: null,
  socket: null,
  mic: null, // MicLink of a microphone session
  micState: "off",
  micWait: 0,
  session: null, // latest session.state data
  lastExecDisplay: null, // latest exec.display data (the block on the iPad)
  questions: new Map(), // question_id -> {question_id, text, follow_up_of, status, parts: Map part -> {...}}
  reminders: new Map(),
  viewers: [],
  latency: new Map(),
  segments: new Map(),
  backoffMs: 0,
  blockedUntil: 0,
  blocks: null,
  override: null,
  connected: false, // the ir socket is open; "Searching…" is only shown while it is
  announced: null, // question_id named in #search-status
};

function errorText(res) {
  if (res.status === 0) return "Could not reach the server. Try again.";
  return ERRORS[res.detail] || `Request failed (${res.status}).`;
}

function showError(text) {
  $("error").textContent = text;
  $("error").hidden = !text;
}

function actionMsg(text) {
  $("action-msg").textContent = text;
}

// ----------------------------------------------------------------------------- 429 backoff

function rateLimited() {
  return Date.now() < state.blockedUntil;
}

function backOff(report) {
  state.backoffMs = Math.min(state.backoffMs ? state.backoffMs * 2 : BACKOFF_START_MS, BACKOFF_MAX_MS);
  state.blockedUntil = Date.now() + state.backoffMs;
  report(ERRORS.rate_limited);
  renderQuestions();
  setTimeout(() => {
    if (!rateLimited()) {
      report("");
      renderQuestions();
    }
  }, state.backoffMs + 20);
}

// `report` shows the outcome where IR is looking: the questions panel, or the open Override dialog.
async function act(path, body, report = actionMsg) {
  if (rateLimited()) {
    report(ERRORS.rate_limited);
    return null;
  }
  const res = await liveFetch(path, { method: "POST", body });
  if (res.status === 429) {
    backOff(report);
    return null;
  }
  state.backoffMs = 0;
  if (!res.ok) {
    report(errorText(res));
    return null;
  }
  return res;
}

// ----------------------------------------------------------------------------- session controls

function setStatus() {
  const s = state.session;
  if (!s) {
    $("status").textContent = "Connecting…";
    $("start").disabled = true;
    $("stop").disabled = true;
    return;
  }
  const parts = [
    `Status: ${s.status}`,
    s.source === "script" ? `Script ${s.script_id} · ×${s.speed}` : "Microphone",
    s.gate === "exec" ? "Executive confirms on the iPad" : "IR confirms",
  ];
  if (s.input !== "ok") parts.push(`Input ${s.input}`);
  const d = s.display || {};
  if (d.status === "showing") parts.push(`iPad shows ${d.block_id} (question ${questionNumber(d.question_id)}, part ${d.part + 1})`);
  else if (d.status === "awaiting_confirm")
    parts.push(`Waiting for the Executive: question ${questionNumber(d.question_id)}, part ${d.part + 1}`);
  else if (d.status === "cleared") parts.push("iPad cleared");
  else if (d.status === "offline") parts.push("Answer taken offline");
  $("status").textContent = parts.join(" · ");
  $("start").disabled = s.status !== "created";
  $("stop").disabled = s.status === "ended";
}

async function createSession(e) {
  e.preventDefault();
  showError("");
  const source = $("source").value;
  const body = { source, gate: $("gate").value };
  if (source === "script") {
    body.script_id = $("script").value;
    body.speed = Number($("speed").value);
  }
  const res = await liveFetch("/api/live/sessions", { method: "POST", body });
  if (!res.ok) {
    showError(res.status === 422 ? "That source or script is not available." : errorText(res));
    return;
  }
  location.hash = `session=${res.data.session_id}`; // hashchange joins it
}

function onSourceChange() {
  const mic = $("source").value === "microphone";
  for (const node of document.querySelectorAll("#create-form .script-only")) node.hidden = mic;
  $("source-hint").textContent = mic
    ? "Microphone transcribes this computer's microphone once you press Start. Audio is not recorded; the transcript text is saved with the session. Join an existing session by opening its console link."
    : "Script replays a simulated call. Join an existing session by opening its console link.";
}

async function startSession() {
  $("start").disabled = true;
  // The microphone is asked for on this click: browsers start audio only from a user action.
  if (isMicSession() && !(await state.mic.acquire())) {
    setStatus();
    return;
  }
  const res = await liveFetch(`/api/live/sessions/${state.sessionId}/start`, { method: "POST" });
  if (!res.ok) {
    showError(errorText(res));
    if (state.mic) state.mic.close();
    setStatus();
  }
}

async function stopSession() {
  if (!window.confirm("Stop this session? The Executive view will clear.")) return;
  if (state.mic) state.mic.close("stopped");
  const res = await liveFetch(`/api/live/sessions/${state.sessionId}/stop`, { method: "POST" });
  if (!res.ok) showError(errorText(res));
}

// ----------------------------------------------------------------------------- microphone (S5b)

const MIC_TEXT = {
  off: "Microphone off.",
  unsupported: "This browser cannot capture the microphone. Use a current Edge, Chrome or Safari.",
  denied: "Microphone access was blocked. Allow the microphone for this site in the browser settings, then press {action}.",
  unavailable: "No microphone could be opened. Check that one is connected and not in use, then press {action}.",
  failed: "Could not start the microphone. Reload the page and try again.",
  ready: "Microphone ready. Not connected: audio is sent once the session is running.",
  connecting: "Not connected yet. Connecting the microphone…",
  live: "Live: your microphone is being sent for transcription.",
  reconnecting: "Not connected. Reconnecting the microphone in {s} s…",
  too_big: "Podium refused an audio frame as too large. This is a bug, please report it. Reconnecting in {s} s…",
  refused: "The microphone could not connect. Another console may already be sending audio for this session, or the session has ended. Microphone released.",
  ended: "The session ended. Microphone released.",
  stopped: "Session stopped. Microphone released.",
};

const INPUT_TEXT = {
  unavailable: "Transcription input: unavailable (waiting for the microphone and transcription).",
  reconnecting: "Transcription input: reconnecting. Audio is dropped until it is back.",
  ok: "Transcription input: ok.",
};

function isMicSession() {
  return Boolean(state.mic && state.session && state.session.source === "microphone");
}

function onMicState(kind, waitMs = 0) {
  state.micState = kind;
  state.micWait = waitMs;
  renderMic();
}

function renderMic() {
  const s = state.session;
  const show = Boolean(s && s.source === "microphone");
  $("mic").hidden = !show;
  if (!show) return;
  const on = Boolean(state.mic && state.mic.on);
  $("mic-on").hidden = !on;
  const text = MIC_TEXT[state.micState] || MIC_TEXT.off;
  // Before the session runs the toggle is disabled and Start asks for the microphone again (Lead #101 B1).
  const action = s.status === "running" ? "Use microphone" : "Start";
  $("mic-state").textContent = text.replace("{s}", String(Math.ceil(state.micWait / 1000))).replace("{action}", action);
  $("mic-input").textContent = INPUT_TEXT[s.input] || `Transcription input: ${s.input}.`;
  const toggle = $("mic-toggle");
  toggle.textContent = on ? "Turn microphone off" : "Use microphone";
  toggle.setAttribute("aria-pressed", String(on));
  // Off is always allowed; on only while the session runs (Start asks for it before that).
  toggle.disabled = !on && s.status !== "running";
}

async function toggleMic() {
  if (!state.mic) return;
  if (state.mic.on) {
    state.mic.close();
    return;
  }
  if (await state.mic.acquire()) syncMic();
}

// Follows session.state: send while running, release the microphone once the session stops or ends.
function syncMic() {
  const s = state.session;
  if (!state.mic || !s || s.source !== "microphone") return;
  if (s.status === "running") state.mic.connect();
  else if ((s.status === "stopped" || s.status === "ended") && state.mic.on) state.mic.close(s.status === "ended" ? "ended" : "stopped");
  renderMic();
}

async function setTurn(role, followUp = false) {
  const body = { speaker_role: role };
  if (followUp) body.follow_up = true;
  const res = await liveFetch(`/api/live/sessions/${state.sessionId}/turn`, { method: "POST", body });
  if (!res.ok) actionMsg(errorText(res));
}

async function copyLink() {
  try {
    await navigator.clipboard.writeText($("exec-link").value);
    $("copy-msg").textContent = "Link copied.";
  } catch {
    $("exec-link").select();
    $("copy-msg").textContent = "Select the link and copy it.";
  }
}

// ----------------------------------------------------------------------------- transcript

// Lead #95 B1: follow the live transcript only inside its own box, and only if IR has not scrolled up in it.
// Never scrollIntoView: that also moves the page while IR reaches for a reminder or an older question.
const TRANSCRIPT_STICKY_PX = 40;

function onTranscript(data, final) {
  const box = $("transcript");
  const atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < TRANSCRIPT_STICKY_PX;
  let item = state.segments.get(data.segment_id);
  if (!item) {
    item = el("li", { className: "segment" });
    state.segments.set(data.segment_id, item);
    box.append(item);
  }
  item.classList.toggle("partial", !final);
  const who = el("span", { className: "who" }, data.speaker_role);
  const text = el("span", {}, ` ${data.text}`);
  item.replaceChildren(who, text);
  if (final && Array.isArray(data.markers) && data.markers.length)
    item.append(el("span", { className: "marker" }, ` [${data.markers.join(", ")}]`));
  if (atEnd) box.scrollTop = box.scrollHeight;
}

// ----------------------------------------------------------------------------- questions

function question(qid) {
  let q = state.questions.get(qid);
  if (!q) {
    q = { question_id: qid, text: "", follow_up_of: null, status: "open", parts: new Map() };
    state.questions.set(qid, q);
  }
  return q;
}

function part(q, n) {
  let p = q.parts.get(n);
  if (!p) {
    p = { part: n, text: "", status: "pending", proposed_block_id: null, selected_block_id: null, result: null };
    q.parts.set(n, p);
  }
  return p;
}

// §7 selectable rule, as the server applies it (409 question_closed otherwise).
function selectable(q) {
  const d = (state.session && state.session.display) || {};
  return (
    q.status === "open" ||
    d.question_id === q.question_id ||
    (state.lastExecDisplay && state.lastExecDisplay.question_id === q.question_id)
  );
}

// Displays after which the iPad holds no block (Lead #95 item 3); `offline` is IR's view of a quiet clear.
const IPAD_EMPTY = ["none", "cleared", "offline"];

const ABSTAIN_HINT =
  "Podium found no approved answer above the 70% threshold and did not guess. " +
  "Use Override… to choose one, or answer without the iPad.";

// M6 C0 "Searching…": a part is being looked up from its question.detected (sent after the split, before
// retrieval) until its candidates.updated, abstains included (a failed lookup is published as an abstain).
// Derived, not stored: a disconnect or an ended session clears it, and after a reconnect the snapshot's tracker
// (part still pending, no candidates) brings it back. A part IR already acted on is not searching.
const SEARCHING_SESSION = ["running", "stopped"];
// Announce once per question, and only if the lookup is still running by then, so a fast proposal (and the
// #status "Waiting for the Executive" line it brings) is never queued behind a "searching" message.
const SEARCH_ANNOUNCE_DELAY_MS = 800;

function liveSearch() {
  const s = state.session;
  return state.connected && Boolean(s) && SEARCHING_SESSION.includes(s.status);
}

function searching(p) {
  return liveSearch() && p.status === "pending" && !p.result;
}

// §7 question.closed (IR only, timing only) starts "Searching…" at the question close, before the split:
// the question has no parts until its question.detected. Built from question_id alone (Security, #113).
function questionSearching(q) {
  if (!q.parts.size) return q.closed === true && liveSearch();
  return [...q.parts.values()].some(searching);
}

// A closed question with no parts yet is shown only while it is being searched (an ended session drops it).
function visible(q) {
  return q.parts.size > 0 || questionSearching(q);
}

function searchingLine() {
  const line = el("p", { className: "searching" });
  const spinner = el("span", { className: "spinner" });
  spinner.setAttribute("aria-hidden", "true");
  line.append(spinner, el("span", {}, "Searching approved answers…"));
  return line;
}

function announceSearching(qid) {
  const sessionId = state.sessionId;
  setTimeout(() => {
    const q = state.questions.get(qid);
    if (state.sessionId !== sessionId || !q || !questionSearching(q) || state.announced === qid) return;
    state.announced = qid;
    $("search-status").textContent = `Question ${questionNumber(qid)}: searching approved answers.`;
  }, SEARCH_ANNOUNCE_DELAY_MS);
}

// Emptying a live region is silent: the stale "searching" line goes without a second announcement.
function settleSearchStatus() {
  const q = state.announced && state.questions.get(state.announced);
  if (q && questionSearching(q)) return;
  state.announced = null;
  $("search-status").textContent = "";
}

function keyed(disclosureNode, key) {
  disclosureNode.querySelector("button").dataset.key = key;
  return disclosureNode;
}

function renderProposal(p, key) {
  const box = el("div", { className: "proposal" });
  const r = p.result;
  if (!r) {
    // Guardrail 2: while searching, only this line; no answer text, candidates or ranking.
    if (searching(p)) box.append(searchingLine());
    else box.append(el("p", { className: "hint" }, "No Podium proposal yet."));
    return box;
  }
  if (r.abstained || !r.match) {
    box.append(el("p", { className: "abstain" }, "No approved answer — IR alerted"));
    // Rai #95 F3: this card is the alert; say what happened and what IR can do.
    box.append(el("p", { className: "hint abstain-hint" }, ABSTAIN_HINT));
    return box;
  }
  const m = r.match;
  // Rai #95 F2: say who picked the block (an AI model or an IR rule) and that the text is approved, word for word.
  const confirmer = state.session && state.session.gate === "exec" ? "the Executive confirms" : "IR confirms";
  const picker = r.deterministic ? "An IR rule picked this approved answer. No AI model was used." : "An AI model picked this from the approved answers.";
  box.append(
    keyed(
      disclosure(
        "Podium proposal",
        `${picker} The text is the approved collateral, word for word. Nothing appears on the iPad until ${confirmer}.`,
        "proposal-label",
      ),
      `${key}:proposal`,
    ),
  );
  box.append(el("p", { className: "meta" }, m.topic ? `${m.block_id} · ${m.topic}` : m.block_id));
  const badges = el("div", { className: "badges" });
  if (r.deterministic)
    badges.append(keyed(disclosure(`IR rule · ${r.rule_id}`, "An IR rule matched. No AI model was used.", "rule"), `${key}:rule`));
  else badges.append(el("span", { className: "badge" }, confidenceText(m.confidence, r.guard_swapped, r.picked_block_id)));
  if (r.guard_swapped === true) badges.append(keyed(guardSwapLabel(r.picked_block_id), `${key}:guard`));
  if (r.low_retrieval_support === true) badges.append(keyed(lowRetrievalLabel(), `${key}:low`));
  box.append(badges);
  const list = el("ul", { className: "bullets" });
  for (const text of m.approved_answer || []) list.append(el("li", {}, text));
  box.append(list);
  return box;
}

function renderAlternatives(q, p, enabled) {
  const alts = (p.result && Array.isArray(p.result.alternatives) && p.result.alternatives) || [];
  if (!alts.length) return null;
  const wrap = el("div", { className: "alternatives" });
  // Rai #95 F3: under an abstain these are below the threshold, so they are not presented as matches.
  const abstained = p.result.abstained || !p.result.match;
  wrap.append(el("p", { className: "hint" }, abstained ? "Closest approved answers (not proposed):" : "Other approved answers:"));
  const list = el("ul", { className: "link-list" });
  for (const alt of alts) {
    const btn = el("button", { type: "button", disabled: !enabled }, alt.topic ? `${alt.block_id} · ${alt.topic}` : alt.block_id);
    btn.dataset.key = `${q.question_id}:${p.part}:alt:${alt.block_id}`;
    btn.addEventListener("click", () => openOverride(q, p, alt.block_id));
    const item = el("li");
    item.append(btn);
    list.append(item);
  }
  wrap.append(list);
  return wrap;
}

function renderPart(q, p, enabled) {
  const busy = searching(p);
  const section = el("section", { className: `part status-${p.status}${busy ? " is-searching" : ""}` });
  const n = p.part + 1;
  const headingId = `q-${q.question_id}-p${n}-h`;
  const label = busy ? "searching" : p.status;
  section.append(el("h4", { id: headingId }, `Part ${n} · ${label}${p.selected_block_id ? ` · shown ${p.selected_block_id}` : ""}`));
  if (p.text) section.append(el("p", { className: "part-text" }, p.text));
  const key = `${q.question_id}:${p.part}`;
  section.append(renderProposal(p, key));
  const alts = renderAlternatives(q, p, enabled);
  if (alts) section.append(alts);

  const proposed = p.result && !p.result.abstained && p.result.match ? p.result.match.block_id : null;
  const actions = el("div", { className: "form-row actions" });
  const confirmBtn = el("button", { type: "button", className: "primary", disabled: !enabled || !proposed }, "Confirm");
  confirmBtn.addEventListener("click", () => select(q, p, "confirm", proposed));
  const overrideBtn = el("button", { type: "button", disabled: !enabled }, "Override…");
  overrideBtn.addEventListener("click", () => openOverride(q, p, null));
  const clearBtn = el("button", { type: "button", disabled: !enabled }, "Clear");
  clearBtn.addEventListener("click", () => select(q, p, "clear", null));
  const offlineBtn = el("button", { type: "button", className: "danger", disabled: !enabled }, "Take offline");
  offlineBtn.addEventListener("click", () => select(q, p, "offline", null));
  const buttons = { confirm: confirmBtn, override: overrideBtn, clear: clearBtn, offline: offlineBtn };
  // Lead #95 item 2: each part's buttons name their own part (and its question), so screen readers tell them apart.
  for (const [name, b] of Object.entries(buttons)) {
    b.dataset.key = `${key}:${name}`;
    b.setAttribute("aria-describedby", `q-${q.question_id}-h ${headingId}`);
  }
  actions.append(confirmBtn, overrideBtn, clearBtn, offlineBtn);
  section.append(actions);
  return section;
}

function renderQuestion(q) {
  const enabled = selectable(q) && !rateLimited() && state.session && ["running", "stopped"].includes(state.session.status);
  const card = el("article", { className: `question status-${q.status}` });
  card.dataset.question = q.question_id;
  const n = questionNumber(q.question_id);
  if (!q.parts.size) {
    // Closed, not yet detected: the question number and the searching line only.
    card.append(el("h3", { id: `q-${q.question_id}-h` }, `Question ${n} · searching`));
    card.append(searchingLine());
    return card;
  }
  const follow = q.follow_up_of ? ` · follow-up to question ${questionNumber(q.follow_up_of)}` : "";
  card.append(el("h3", { id: `q-${q.question_id}-h` }, `Question ${n}${follow} · ${q.status}`));
  if (q.text) card.append(el("p", { className: "question-text" }, q.text));
  for (const p of [...q.parts.values()].sort((a, b) => a.part - b.part)) card.append(renderPart(q, p, enabled));
  return card;
}

// Live frames redraw a card; keep keyboard focus and opened explanations where they were.
function swapCard(old, card) {
  const focusKey = old.contains(document.activeElement) ? document.activeElement.dataset.key : null;
  const open = new Set(
    [...old.querySelectorAll('button.disclosure-toggle[aria-expanded="true"]')].map((b) => b.dataset.key).filter(Boolean),
  );
  old.replaceWith(card);
  for (const b of card.querySelectorAll("button.disclosure-toggle"))
    if (open.has(b.dataset.key)) b.click();
  if (focusKey) {
    const target = [...card.querySelectorAll("[data-key]")].find((n) => n.dataset.key === focusKey);
    if (target && !target.disabled) target.focus();
  }
}

function renderCard(qid) {
  const q = state.questions.get(qid);
  const list = $("questions");
  const old = [...list.querySelectorAll("article.question")].find((n) => n.dataset.question === qid);
  if (!q) return;
  if (old && visible(q)) swapCard(old, renderQuestion(q));
  else renderQuestions();
}

function renderQuestions() {
  const list = $("questions");
  // Newest first: the question being asked now is at the top.
  const order = [...state.questions.keys()].reverse().filter((qid) => visible(state.questions.get(qid)));
  if (!order.length) {
    list.replaceChildren(el("p", { className: "hint" }, "No questions yet."));
    return;
  }
  const shown = new Set(order);
  const existing = new Map([...list.querySelectorAll("article.question")].map((n) => [n.dataset.question, n]));
  for (const node of [...list.children]) if (!existing.has(node.dataset.question) || !shown.has(node.dataset.question)) node.remove();
  order.forEach((qid, i) => {
    const card = renderQuestion(state.questions.get(qid));
    const old = existing.get(qid);
    if (old) swapCard(old, card);
    if (list.children[i] !== card) list.insertBefore(card, list.children[i] || null);
  });
}

function renderTracker() {
  const list = $("tracker");
  list.replaceChildren();
  for (const q of state.questions.values()) {
    if (!q.parts.size) continue; // closed, not yet detected: not in the tracker (§7)
    const parts = [...q.parts.values()].map((p) => p.status).join(", ");
    list.append(el("li", { className: `status-${q.status}` }, `Question ${questionNumber(q.question_id)} · ${q.status} · ${parts}`));
  }
  if (!list.children.length) list.append(el("li", { className: "hint" }, "Nothing asked yet."));
}

// §7 question.closed: reads question_id and nothing else.
function onQuestionClosed(data) {
  question(data.question_id).closed = true;
  renderQuestions();
  announceSearching(data.question_id);
}

function onQuestionDetected(data) {
  const q = question(data.question_id);
  q.text = data.text;
  q.follow_up_of = data.follow_up_of;
  for (const p of data.parts) part(q, p.part).text = p.text;
  renderQuestions();
  renderTracker();
  announceSearching(data.question_id);
}

function onTracker(data) {
  for (const t of data.questions) {
    const q = question(t.question_id);
    q.text = t.text || q.text;
    q.follow_up_of = t.follow_up_of;
    q.status = t.status;
    for (const tp of t.parts) {
      const p = part(q, tp.part);
      p.status = tp.status;
      p.proposed_block_id = tp.proposed_block_id;
      p.selected_block_id = tp.selected_block_id;
    }
  }
  renderQuestions();
  renderTracker();
  settleSearchStatus();
}

function onCandidates(data) {
  part(question(data.question_id), data.part).result = data.result;
  renderCard(data.question_id);
  settleSearchStatus();
}

async function select(q, p, action, blockId, report = actionMsg) {
  actionMsg("");
  report("");
  const res = await act(
    `/api/live/sessions/${state.sessionId}/select`,
    { question_id: q.question_id, part: p.part, block_id: blockId, action },
    report,
  );
  if (!res) return false;
  const verb = { confirm: "Shown", override: "Shown", clear: "Cleared", offline: "Taken offline" }[action];
  actionMsg(`${verb}: question ${questionNumber(q.question_id)}, part ${p.part + 1}.`);
  return true;
}

// ----------------------------------------------------------------------------- override dialog

async function loadBlocks() {
  if (state.blocks) return state.blocks;
  const res = await liveFetch("/api/blocks");
  if (!res.ok || !Array.isArray(res.data)) return [];
  state.blocks = res.data.filter((b) => b.kind !== "placemat");
  return state.blocks;
}

function renderOverrideResults() {
  const query = $("override-search").value.trim().toLowerCase();
  const list = $("override-results");
  list.replaceChildren();
  const matches = (state.blocks || []).filter((b) =>
    !query || [b.id, b.topic, b.question, b.section].some((v) => typeof v === "string" && v.toLowerCase().includes(query)),
  );
  for (const b of matches.slice(0, 30)) {
    const btn = el("button", { type: "button" }, b.topic ? `${b.id} · ${b.topic}` : b.id);
    btn.setAttribute("aria-pressed", String(state.override && state.override.blockId === b.id));
    btn.addEventListener("click", () => previewOverride(b.id));
    const item = el("li");
    item.append(btn);
    list.append(item);
  }
  if (!matches.length) list.append(el("li", { className: "hint" }, "No approved answers match."));
}

function previewOverride(blockId) {
  state.override.blockId = blockId;
  const block = (state.blocks || []).find((b) => b.id === blockId);
  const preview = $("override-preview");
  preview.replaceChildren();
  if (block) {
    preview.append(el("p", { className: "meta" }, block.topic ? `${block.id} · ${block.topic}` : block.id));
    const list = el("ul", { className: "bullets" });
    for (const text of block.answer_bullets || []) list.append(el("li", {}, text));
    preview.append(list);
  }
  $("override-show").disabled = !block;
  renderOverrideResults();
}

function overrideMsg(text) {
  $("override-msg").textContent = text;
  $("override-msg").hidden = !text;
}

async function openOverride(q, p, blockId) {
  state.override = { q, p, blockId: null };
  $("override-target").textContent = `Question ${questionNumber(q.question_id)}, part ${p.part + 1}`;
  $("override-search").value = "";
  $("override-preview").replaceChildren();
  $("override-show").disabled = true;
  overrideMsg("");
  $("override").showModal();
  await loadBlocks();
  if (blockId) previewOverride(blockId);
  else renderOverrideResults();
  $("override-search").focus();
}

// Lead #95 item 1: the dialog is modal, so its errors (422 unknown_block, 409 question_closed, 429) show inside it.
async function confirmOverride() {
  const o = state.override;
  if (!o || !o.blockId) return;
  $("override-show").disabled = true;
  if (await select(o.q, o.p, "override", o.blockId, overrideMsg)) $("override").close();
  else $("override-show").disabled = false;
}

// ----------------------------------------------------------------------------- reminders, viewers, latency, audit

function renderReminders() {
  const list = $("reminders");
  list.replaceChildren();
  for (const r of state.reminders.values()) {
    const item = el("li", { className: `reminder ${severityClass(r.severity)}` });
    item.append(el("p", { className: "title" }, r.title));
    item.append(el("p", {}, r.approved_text));
    const trigger = r.question_id ? `Keyword "${r.keyword}" in question ${questionNumber(r.question_id)}` : `Keyword "${r.keyword}"`;
    item.append(el("p", { className: "hint" }, trigger));
    const btn = el("button", { type: "button", disabled: r.shown_to_exec }, r.shown_to_exec ? "Shown to executive" : "Show to executive");
    btn.addEventListener("click", () => showReminder(r));
    item.append(btn);
    list.append(item);
  }
  if (!state.reminders.size) list.append(el("li", { className: "hint" }, "No reminders yet."));
}

async function showReminder(r) {
  const res = await act(`/api/live/sessions/${state.sessionId}/reminders/${encodeURIComponent(r.reminder_event_id)}/show`);
  if (res) {
    r.shown_to_exec = true;
    renderReminders();
  }
}

function renderViewers() {
  const list = $("viewers");
  list.replaceChildren();
  for (const v of state.viewers) {
    const since = new Date(v.connected_at);
    const at = Number.isNaN(since.getTime()) ? "" : ` · since ${since.toLocaleTimeString()}`;
    const view = v.stream === "exec" ? "Executive view" : "Console";
    list.append(el("li", {}, `${v.name} (${v.role}) · ${view}${at}`));
  }
  if (!state.viewers.length) list.append(el("li", { className: "hint" }, "Nobody connected."));
}

function renderLatency() {
  const body = $("latency");
  body.replaceChildren();
  for (const stage of LATENCY_STAGES) {
    const s = state.latency.get(stage);
    if (!s) continue;
    const row = el("tr");
    const where = s.question_id ? `${questionNumber(s.question_id)}${s.part !== null ? `.${s.part + 1}` : ""}` : "";
    row.append(el("td", {}, stage), el("td", {}, String(Math.round(s.value_ms))), el("td", {}, where));
    body.append(row);
  }
}

async function loadAudit() {
  const res = await liveFetch(`/api/live/sessions/${state.sessionId}/audit`);
  const box = $("audit");
  if (!res.ok) {
    box.replaceChildren(el("p", {}, errorText(res)));
    return;
  }
  const failures = res.data.audit_write_failures || 0;
  $("audit-warn").textContent = failures ? `${failures} audit row(s) could not be written. Check the server logs.` : "";
  $("audit-warn").hidden = !failures;
  const table = el("table", { className: "audit" });
  const head = el("tr");
  for (const h of ["Time", "Question", "Action", "Shown", "By"]) head.append(el("th", { scope: "col" }, h));
  const thead = el("thead");
  thead.append(head);
  table.append(thead);
  const body = el("tbody");
  for (const r of res.data.rows || []) {
    const row = el("tr");
    const when = new Date(r.ts);
    row.append(
      el("td", {}, Number.isNaN(when.getTime()) ? String(r.ts) : when.toLocaleTimeString()),
      el("td", {}, `${questionNumber(r.question_id)}.${r.part + 1}`),
      el("td", {}, r.action),
      el("td", {}, r.selected_block_id || "—"),
      el("td", {}, `${r.actor_name} (${r.actor_role})`),
    );
    body.append(row);
  }
  table.append(body);
  box.replaceChildren(res.data.rows && res.data.rows.length ? table : el("p", { className: "hint" }, "No selections yet."));
}

// ----------------------------------------------------------------------------- frames

function onFrame(frame) {
  if (frame.session_id !== state.sessionId) return;
  const data = frame.data || {};
  switch (frame.type) {
    case "session.state":
      state.session = data;
      if (data.status === "ended" || IPAD_EMPTY.includes((data.display || {}).status)) state.lastExecDisplay = null;
      setStatus();
      renderQuestions();
      settleSearchStatus();
      syncMic();
      break;
    case "transcript.partial":
      onTranscript(data, false);
      break;
    case "transcript.final":
      onTranscript(data, true);
      break;
    case "turn.updated":
      $("turn").textContent = `Speaking: ${data.speaker_role}${data.follow_up ? " (follow-up)" : ""}`;
      break;
    case "question.closed":
      onQuestionClosed(data);
      break;
    case "question.detected":
      onQuestionDetected(data);
      break;
    case "candidates.updated":
      onCandidates(data);
      break;
    case "tracker.updated":
      onTracker(data);
      break;
    case "exec.display":
      state.lastExecDisplay = data;
      renderQuestions();
      break;
    case "reminder.triggered":
      state.reminders.set(data.reminder_event_id, { ...data });
      renderReminders();
      break;
    case "reminder.shown": {
      const r = state.reminders.get(data.reminder_event_id);
      if (r) {
        r.shown_to_exec = true;
        renderReminders();
      }
      break;
    }
    case "viewers.updated":
      state.viewers = data.viewers;
      renderViewers();
      break;
    case "latency.sample":
      state.latency.set(data.stage, data);
      renderLatency();
      break;
    default:
      break; // selection.made is reflected by tracker.updated and the audit table
  }
}

function onOpen() {
  // The snapshot resends reminders, viewers, the tracker and the iPad display.
  state.reminders.clear();
  state.lastExecDisplay = null;
  renderReminders();
}

function setConnected(connected) {
  state.connected = connected;
  renderQuestions();
  settleSearchStatus();
}

function onSocketState(kind) {
  // Connected again only once the snapshot is in (onSnapshotEnd): until then local parts may be stale.
  if (kind !== "open" && state.connected) setConnected(false);
  if (kind === "reconnecting") showError("Connection lost. Reconnecting…");
  else if (kind === "open") showError("");
  else if (kind === "ended") {
    showError("");
    if (state.session) state.session.status = "ended";
    setStatus();
    renderQuestions();
    syncMic();
  } else if (kind === "unavailable") showError("This session is not available, or you may not open its console.");
}

// ----------------------------------------------------------------------------- join

function join() {
  if (state.socket) state.socket.stop();
  state.socket = null;
  if (state.mic) state.mic.close();
  state.mic = null;
  state.micState = "off";
  state.sessionId = sessionFromHash();
  state.session = null;
  state.lastExecDisplay = null;
  state.questions.clear();
  state.reminders.clear();
  state.segments.clear();
  state.latency.clear();
  state.viewers = [];
  state.connected = false;
  state.announced = null;
  $("search-status").textContent = "";
  showError("");
  actionMsg("");
  $("transcript").replaceChildren();
  $("audit").replaceChildren();
  $("audit-warn").hidden = true;
  const inSession = Boolean(state.sessionId);
  $("create").hidden = inSession;
  $("session").hidden = !inSession;
  $("workspace").hidden = !inSession;
  if (!inSession) return;
  const link = execLink(state.sessionId);
  $("exec-link").value = link;
  $("open-exec").href = link;
  $("copy-msg").textContent = "";
  setStatus();
  renderQuestions();
  renderTracker();
  renderReminders();
  renderViewers();
  renderLatency();
  renderMic();
  const micLink = new MicLink(state.sessionId, (kind, waitMs) => {
    if (state.mic === micLink) onMicState(kind, waitMs);
  });
  state.mic = micLink;
  state.socket = new LiveSocket(`/ws/live/${state.sessionId}?role=ir`, {
    onFrame,
    onOpen,
    onState: onSocketState,
    onSnapshotEnd: () => setConnected(true),
  });
  state.socket.start();
}

async function init() {
  const me = await liveFetch("/api/me");
  if (!me.ok || !me.data.roles.some((r) => CONTROL_ROLES.includes(r))) {
    $("gate-msg").textContent = "The live console is for IR and Admin. Executives open the link IR shares with them.";
    $("gate-msg").hidden = false;
    return;
  }
  $("create-form").addEventListener("submit", createSession);
  $("source").addEventListener("change", onSourceChange);
  onSourceChange();
  $("mic-toggle").addEventListener("click", toggleMic);
  // Leaving the page releases the microphone at once.
  window.addEventListener("pagehide", () => {
    if (state.mic) state.mic.close();
  });
  $("start").addEventListener("click", startSession);
  $("stop").addEventListener("click", stopSession);
  $("new-session").addEventListener("click", () => {
    location.hash = "";
  });
  $("copy-link").addEventListener("click", copyLink);
  for (const btn of document.querySelectorAll(".speaker button[data-role]"))
    btn.addEventListener("click", () => setTurn(btn.dataset.role));
  $("follow-up").addEventListener("click", () => setTurn("analyst", true));
  $("load-audit").addEventListener("click", loadAudit);
  $("override-search").addEventListener("input", renderOverrideResults);
  $("override-show").addEventListener("click", confirmOverride);
  $("override-cancel").addEventListener("click", () => $("override").close());
  window.addEventListener("hashchange", join);
  join();
}

init().catch(() => showError("Something went wrong. Reload the page."));
