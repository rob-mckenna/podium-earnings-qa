import { getJson } from "./api.js";
import { renderScorecard } from "./scorecard.js";

const $ = (id) => document.getElementById(id);

const DEFAULT_LABELS = { analyst: "AI analyst (simulated)", coach: "AI coaching" };
const TARGET_RATE = 24000;
const BACKOFF_START_MS = 1000;
const BACKOFF_MAX_MS = 8000;
const DEFAULT_GRACE_S = 60;
const END_REASONS = {
  max_duration: "The 30-minute rehearsal limit was reached. Start a new rehearsal to continue.",
  completed: "The analyst has no more questions for these sections. Rehearsal complete.",
  ended: "Rehearsal ended.",
  voice_unavailable: "The voice service is not available right now. Try again later.",
};
const ERROR_TEXT = {
  bad_frame: "The server could not read that message.",
  bad_audio: "The server rejected an audio frame.",
  audio_too_large: "An audio frame was too large.",
  voice_unavailable: "The voice service is not available right now.",
  connection_lost: "The voice connection dropped; the server is reconnecting.",
  upstream_error: "The voice service reported an error.",
};

const state = {
  personas: [],
  info: null,
  ws: null,
  closedByServer: false,
  ending: false,
  retries: 0,
  dropAt: 0,
  gotAudio: false,
  pending: {},
  mic: null, // { ctx, stream, node, source }
  muted: false,
  play: null, // { ctx, next, sources }
};

function el(tag, attrs = {}, text) {
  const node = document.createElement(tag);
  Object.assign(node, attrs);
  if (text !== undefined) node.textContent = text;
  return node;
}

function showError(message) {
  $("error").textContent = message;
  $("error").hidden = !message;
}

function setConn(text, bad = false) {
  $("conn").textContent = text;
  $("conn").classList.toggle("bad", bad);
}

// ----------------------------------------------------------------------------- setup

async function loadSetup() {
  const [personas, blocks] = await Promise.all([
    getJson("/api/rehearsal/personas"),
    getJson("/api/blocks?kind=focus_question").catch(() => []),
  ]);
  state.personas = personas.personas;
  for (const p of state.personas) $("persona").append(el("option", { value: p.id }, `${p.name} (${p.firm})`));
  $("provider").options[0].textContent = `Default (${personas.default_provider})`;
  const sections = [...new Set(blocks.map((b) => b.section).filter(Boolean))].sort();
  const box = $("sections-box");
  for (const s of sections) {
    const label = el("label");
    label.append(el("input", { type: "checkbox", name: "section", value: s }), document.createTextNode(` ${s}`));
    box.append(label);
  }
  $("persona").addEventListener("change", syncPersona);
  syncPersona();
  if (!state.personas.length) showError("No analyst personas are available.");
}

function currentPersona() {
  return state.personas.find((p) => p.id === $("persona").value);
}

function syncPersona() {
  const p = currentPersona();
  if (!p) return;
  $("persona-desc").textContent = `${p.style}. ${p.description}`;
  const focus = new Set(p.focus_sections || []);
  for (const cb of document.querySelectorAll('input[name="section"]')) cb.checked = focus.has(cb.value);
}

function createBody() {
  const body = {
    persona_id: $("persona").value,
    sections: [...document.querySelectorAll('input[name="section"]:checked')].map((c) => c.value),
  };
  if ($("provider").value) body.provider = $("provider").value;
  return body;
}

async function createSession(body) {
  let res;
  try {
    res = await fetch("/api/rehearsal/sessions", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new Error("Could not reach the server. Check your connection and try again.");
  }
  if (res.ok) return res.json();
  let detail = "";
  try {
    detail = (await res.json()).detail || "";
  } catch {
    /* non-JSON error body */
  }
  const d = typeof detail === "string" ? detail : "";
  if (res.status === 409) throw new Error(`This voice provider cannot be used: ${d || "not available"}. Choose another provider.`);
  if (res.status === 404) throw new Error("That analyst persona was not found.");
  if (res.status === 422) throw new Error(`Check your choices${d ? ": " + d : "."}`);
  if (res.status === 401 || res.status === 403) throw new Error("You are not allowed to do that. Sign in again.");
  throw new Error(`Request failed (${res.status}). Try again.`);
}

async function start(event) {
  event.preventDefault();
  showError("");
  const body = createBody();
  if (!body.sections.length) {
    showError("Choose at least one section.");
    return;
  }
  $("start").disabled = true;
  $("status").textContent = "Starting rehearsal…";
  try {
    state.info = await createSession(body);
  } catch (err) {
    $("status").textContent = "";
    showError(err.message);
    $("start").disabled = false;
    return;
  }
  resetSession();
  $("setup").hidden = true;
  $("session").hidden = false;
  $("status").textContent = `Rehearsal with ${state.info.persona.name} started (${state.info.provider}).`;
  connect();
  $("answer").focus();
}

function resetSession() {
  state.closedByServer = false;
  state.ending = false;
  state.retries = 0;
  state.dropAt = 0;
  state.gotAudio = false;
  state.pending = {};
  $("transcript").replaceChildren();
  $("scorecards").replaceChildren();
  $("panel").replaceChildren(el("p", { className: "hint" }, "The panel fills in when the analyst asks a question."));
  $("answer").value = "";
  $("again").hidden = true;
  $("end").hidden = false;
  setInputsEnabled(false);
}

function setInputsEnabled(on) {
  $("answer").disabled = !on;
  $("send").disabled = !on;
  $("mic-on").disabled = !on;
}

// ----------------------------------------------------------------------------- websocket

function wsUrl() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${location.host}${state.info.ws_url}`;
}

function connect() {
  setConn(state.retries ? `Reconnecting (attempt ${state.retries})…` : "Connecting…");
  const ws = new WebSocket(wsUrl());
  state.ws = ws;
  let opened = false;
  ws.addEventListener("open", () => {
    opened = true;
    state.retries = 0;
    state.dropAt = 0;
    setConn("Connected");
    setInputsEnabled(true);
  });
  ws.addEventListener("message", (e) => {
    let frame;
    try {
      frame = JSON.parse(e.data);
    } catch {
      return;
    }
    handleFrame(frame);
  });
  ws.addEventListener("close", (e) => {
    if (state.ws !== ws) return;
    state.ws = null;
    stopMic();
    setInputsEnabled(false);
    if (state.closedByServer || state.ending) return;
    if (e.code === 1008) {
      finish("This rehearsal can no longer be resumed (it ended, timed out or belongs to someone else).", true, true);
      return;
    }
    reconnect();
  });
}

// Reconnect to the same ws_url with exponential backoff, only while the server still holds the session (resume_grace_s).
// A rejected handshake shows up as close code 1006, so the grace window is what ends the retries.
function reconnect() {
  const graceMs = ((state.info && state.info.resume_grace_s) || DEFAULT_GRACE_S) * 1000;
  if (!state.dropAt) state.dropAt = Date.now();
  const delay = Math.min(BACKOFF_START_MS * 2 ** state.retries, BACKOFF_MAX_MS);
  if (Date.now() + delay - state.dropAt > graceMs) {
    finish("The connection was lost and the session could not be resumed in time.", true, true);
    return;
  }
  state.retries += 1;
  setConn(`Connection lost. Reconnecting in ${delay / 1000}s (attempt ${state.retries})…`, true);
  setTimeout(() => {
    if (!state.closedByServer && !state.ending && !state.ws) connect();
  }, delay);
}

function send(frame) {
  if (state.ws && state.ws.readyState === WebSocket.OPEN) {
    state.ws.send(JSON.stringify(frame));
    return true;
  }
  return false;
}

function finish(message, bad = false, startNew = false) {
  state.closedByServer = true;
  stopMic();
  stopPlayback();
  if ("speechSynthesis" in window) speechSynthesis.cancel();
  setConn(message, bad);
  $("status").textContent = message;
  setInputsEnabled(false);
  $("end").hidden = true;
  $("again").textContent = startNew ? "Start a new rehearsal" : "New rehearsal";
  $("again").hidden = false;
  $("again").focus();
}

function handleFrame(f) {
  switch (f.type) {
    case "session.started":
      break;
    case "session.resumed":
      restore(f.turns || []);
      break;
    case "transcript":
      addTranscript(f);
      break;
    case "figures.panel":
      renderPanel(f);
      break;
    case "scorecard":
      addScorecard(f);
      break;
    case "audio":
      state.gotAudio = true;
      playChunk(f.data);
      break;
    case "audio.clear":
      stopPlayback();
      break;
    case "status":
      setConn(f.state === "reconnecting" ? "Voice service reconnecting…" : "Connected", f.state === "reconnecting");
      break;
    case "error":
      showError(ERROR_TEXT[f.code] || "Something went wrong.");
      break;
    case "session.closed":
      finish(END_REASONS[f.reason] || "Rehearsal ended.");
      break;
    default:
      break;
  }
}

// ----------------------------------------------------------------------------- transcript

function labels() {
  return { ...DEFAULT_LABELS, ...((state.info && state.info.labels) || {}) };
}

function turnNode(speaker) {
  const l = labels();
  const WHO = {
    analyst: { label: l.analyst, ai: true },
    executive: { label: "You", ai: false },
    coach: { label: l.coach, ai: true },
  };
  const who = WHO[speaker] || { label: speaker, ai: false };
  const li = el("li", { className: `turn ${speaker}` });
  const head = el("p", { className: "who" });
  if (who.ai) head.append(el("span", { className: "tag-ai" }, who.label));
  else head.append(document.createTextNode(who.label));
  li.append(head, el("p", { className: "body" }));
  return li;
}

function addTranscript(f, say = true) {
  const log = $("transcript");
  let node = state.pending[f.speaker];
  if (!node) {
    node = turnNode(f.speaker);
    log.append(node);
    state.pending[f.speaker] = node;
  }
  const body = node.querySelector(".body");
  if (f.final) {
    body.textContent = f.text;
    node.classList.remove("partial");
    delete state.pending[f.speaker];
    if (f.speaker === "analyst" && say) speak(f.text);
  } else {
    body.textContent += f.text;
    node.classList.add("partial");
  }
  log.scrollTop = log.scrollHeight;
}

function speak(text) {
  if (!$("speak").checked || state.gotAudio || !("speechSynthesis" in window)) return;
  speechSynthesis.cancel();
  speechSynthesis.speak(new SpeechSynthesisUtterance(text));
}

// ----------------------------------------------------------------------------- panel and scorecards

function renderPanel(f) {
  const panel = $("panel");
  panel.replaceChildren();
  const meta = [f.block_id, f.topic, f.speaker].filter(Boolean).join(" · ");
  panel.append(el("p", { className: "meta" }, meta));
  const q = f.question || f.trigger;
  if (q) panel.append(el("h3", {}, q));
  const ul = el("ul");
  for (const b of f.bullets || []) ul.append(el("li", {}, b));
  panel.append(ul);
  const figs = f.figures || [];
  if (figs.length) {
    panel.append(el("h3", { id: "figs-h" }, "Figures"));
    const list = el("ul", { className: "figs" });
    list.setAttribute("aria-labelledby", "figs-h");
    for (const fig of figs) list.append(el("li", {}, fig.text));
    panel.append(list);
  }
  if ((f.pages || []).length) {
    const links = el("p", { className: "links" });
    f.pages.forEach((p, i) => {
      if (i) links.append(document.createTextNode(" "));
      links.append(el("a", { href: `/static/viewer.html?page=${encodeURIComponent(p)}` }, `Page ${p}`));
    });
    panel.append(links);
  }
}

let scorecardCount = 0;

// After a resume the server replays the stored turns. The unanswered analyst question is asked again live, so it is not replayed.
function restore(turns) {
  $("transcript").replaceChildren();
  $("scorecards").replaceChildren();
  scorecardCount = 0;
  state.pending = {};
  const last = turns[turns.length - 1];
  const replay = last && last.role === "analyst" ? turns.slice(0, -1) : turns;
  for (const t of replay) {
    if (t.role === "analyst" || t.role === "executive" || t.role === "coach") {
      addTranscript({ speaker: t.role, text: t.text, final: true }, false);
    }
    if (t.scorecard) addScorecard(t.scorecard, false);
  }
  $("status").textContent = "Reconnected. Your rehearsal was restored.";
}

function addScorecard(card, announce = true) {
  scorecardCount += 1;
  const id = `sc-${scorecardCount}`;
  const box = el("section", { className: "scorecard", id });
  box.tabIndex = -1;
  renderScorecard(box, card, {
    idPrefix: id,
    heading: `Scorecard for ${card.block_id}`,
    coachLabel: card.label || labels().coach,
  });
  $("scorecards").prepend(box);
  if (announce) $("status").textContent = `Scorecard ready for ${card.block_id}. Score ${Math.round(card.score * 100)}%.`;
}

// ----------------------------------------------------------------------------- typed answer

function sendAnswer(event) {
  event.preventDefault();
  const text = $("answer").value.trim();
  if (!text) {
    showError("Enter an answer first.");
    $("answer").focus();
    return;
  }
  showError("");
  if (send({ type: "text", text })) $("answer").value = "";
  else showError("Not connected. Wait for the connection to return.");
}

function endSession() {
  state.ending = true;
  if (!send({ type: "end" })) finish("Rehearsal ended.");
  else $("end").disabled = true;
}

// ----------------------------------------------------------------------------- microphone

async function startMic() {
  if (state.mic) return;
  if (!(navigator.mediaDevices && window.AudioContext && window.AudioWorkletNode)) {
    $("mic-state").textContent = "Microphone capture is not supported in this browser. Type your answers instead.";
    return;
  }
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
    });
  } catch {
    $("mic-state").textContent = "Microphone access was blocked. Allow it in the browser, or type your answers.";
    return;
  }
  try {
    const ctx = new AudioContext();
    await ctx.audioWorklet.addModule("/static/js/pcm-capture.js");
    const source = ctx.createMediaStreamSource(stream);
    const node = new AudioWorkletNode(ctx, "pcm-capture", { numberOfInputs: 1, numberOfOutputs: 0, channelCount: 1 });
    node.port.onmessage = (e) => sendPcm(e.data);
    source.connect(node);
    if (ctx.state === "suspended") await ctx.resume();
    state.mic = { ctx, stream, node, source };
  } catch {
    stream.getTracks().forEach((t) => t.stop());
    $("mic-state").textContent = "Could not start microphone capture. Type your answers instead.";
    return;
  }
  $("mic-on").textContent = "Release microphone";
  $("mic-on").setAttribute("aria-pressed", "true");
  $("talk").disabled = false;
  applyTalkMode();
}

function stopMic() {
  const m = state.mic;
  state.mic = null;
  if (m) {
    m.node.port.onmessage = null;
    m.source.disconnect();
    m.stream.getTracks().forEach((t) => t.stop());
    m.ctx.close().catch(() => {});
  }
  $("mic-on").textContent = "Use microphone";
  $("mic-on").setAttribute("aria-pressed", "false");
  $("talk").disabled = true;
  $("talk").setAttribute("aria-pressed", "false");
  if (m) $("mic-state").textContent = "Microphone released.";
}

function setCapture(on) {
  if (!state.mic) return;
  state.mic.node.port.postMessage({ active: on });
}

// Push to talk: capture only while the button is held. Otherwise the button toggles mute.
function applyTalkMode() {
  const ptt = $("ptt").checked;
  const talk = $("talk");
  state.muted = false;
  setCapture(!ptt);
  talk.setAttribute("aria-pressed", "false");
  if (ptt) {
    talk.textContent = "Hold to talk";
    $("mic-state").textContent = "Push to talk: hold the button or the Space key while it has focus.";
  } else {
    talk.textContent = "Mute";
    $("mic-state").textContent = "Microphone is live. Speak your answer.";
  }
}

function holdTalk(on) {
  if (!state.mic || !$("ptt").checked) return;
  setCapture(on);
  $("talk").setAttribute("aria-pressed", String(on));
  $("mic-state").textContent = on ? "Talking…" : "Push to talk: hold the button or the Space key while it has focus.";
}

function toggleMute() {
  if (!state.mic || $("ptt").checked) return;
  state.muted = !state.muted;
  setCapture(!state.muted);
  $("talk").setAttribute("aria-pressed", String(state.muted));
  $("talk").textContent = state.muted ? "Unmute" : "Mute";
  $("mic-state").textContent = state.muted ? "Microphone muted." : "Microphone is live. Speak your answer.";
}

function toBase64(bytes) {
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}

function sendPcm(buffer) {
  send({ type: "audio", data: toBase64(new Uint8Array(buffer)) });
}

// ----------------------------------------------------------------------------- playback

function playChunk(b64) {
  if (!b64) return;
  let bytes;
  try {
    const bin = atob(b64);
    bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  } catch {
    return;
  }
  const n = bytes.length >> 1;
  if (!n) return;
  if (!state.play) {
    const ctx = new AudioContext({ sampleRate: TARGET_RATE });
    state.play = { ctx, next: 0, sources: new Set() };
  }
  const p = state.play;
  if (p.ctx.state === "suspended") p.ctx.resume().catch(() => {});
  const view = new DataView(bytes.buffer);
  const buf = p.ctx.createBuffer(1, n, TARGET_RATE);
  const data = buf.getChannelData(0);
  for (let i = 0; i < n; i++) data[i] = view.getInt16(i * 2, true) / 0x8000;
  const src = p.ctx.createBufferSource();
  src.buffer = buf;
  src.connect(p.ctx.destination);
  const at = Math.max(p.ctx.currentTime + 0.02, p.next);
  src.start(at);
  p.next = at + buf.duration;
  p.sources.add(src);
  src.addEventListener("ended", () => p.sources.delete(src));
}

function stopPlayback() {
  const p = state.play;
  if (!p) return;
  for (const s of p.sources) {
    try {
      s.stop();
    } catch {
      /* already stopped */
    }
  }
  p.sources.clear();
  p.next = 0;
}

// ----------------------------------------------------------------------------- init

function again() {
  state.info = null;
  $("session").hidden = true;
  $("setup").hidden = false;
  $("start").disabled = false;
  $("status").textContent = "";
  showError("");
  $("persona").focus();
}

async function init() {
  await loadSetup();
  $("setup").addEventListener("submit", start);
  $("answer-form").addEventListener("submit", sendAnswer);
  $("answer").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) $("answer-form").requestSubmit();
  });
  $("end").addEventListener("click", endSession);
  $("again").addEventListener("click", again);
  $("mic-on").addEventListener("click", () => (state.mic ? stopMic() : startMic()));
  $("ptt").addEventListener("change", applyTalkMode);
  const talk = $("talk");
  talk.addEventListener("click", toggleMute);
  talk.addEventListener("pointerdown", () => holdTalk(true));
  for (const ev of ["pointerup", "pointerleave", "pointercancel", "blur"]) talk.addEventListener(ev, () => holdTalk(false));
  talk.addEventListener("keydown", (e) => {
    if (e.code === "Space" && !e.repeat) {
      e.preventDefault();
      holdTalk(true);
    }
  });
  talk.addEventListener("keyup", (e) => {
    if (e.code === "Space") holdTalk(false);
  });
  window.addEventListener("pagehide", () => {
    stopMic();
    if (state.ws) state.ws.close();
  });
}

init().catch((err) => showError(err.message || String(err)));
