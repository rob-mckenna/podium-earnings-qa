import { getJson } from "./api.js";

const $ = (id) => document.getElementById(id);

const state = { card: null, canReview: false, recorder: null, stream: null, chunks: [] };

const VERDICTS = {
  covered: { label: "Covered", icon: "✓" },
  partial: { label: "Partial", icon: "◐" },
  missing: { label: "Missing", icon: "○" },
  incorrect: { label: "Incorrect", icon: "✗" },
};
const FIGURE_LABELS = {
  match: "Figure matches the approved value",
  approximate: "Figure is an acceptable approximation",
  mismatch: "Figure does not match the approved value",
  absent: "Figure not stated",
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

async function request(path, options) {
  let res;
  try {
    res = await fetch(path, { credentials: "same-origin", ...options });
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
  if (res.status === 404) throw new Error(typeof detail === "string" && detail ? `Not found: ${detail}.` : "Not found.");
  if (res.status === 401 || res.status === 403) throw new Error("You are not allowed to do that. Sign in again.");
  if (res.status === 413) throw new Error("That recording is too long. Record a shorter answer.");
  if (res.status === 415 || res.status === 422) throw new Error(`The input could not be used${typeof detail === "string" && detail ? ": " + detail : "."}`);
  if (res.status === 503) throw new Error(`Not available right now${typeof detail === "string" && detail ? ": " + detail : "."} Try again later.`);
  throw new Error(`Request failed (${res.status}). Try again.`);
}

function json(method, body) {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

function pageLink(page, label) {
  return el("a", { href: `/static/viewer.html?page=${encodeURIComponent(page)}` }, label || `Page ${page}`);
}

async function loadFilters() {
  const blocks = await getJson("/api/blocks?kind=focus_question").catch(() => []);
  const sections = [...new Set(blocks.map((b) => b.section).filter(Boolean))].sort();
  const execs = new Map();
  for (const b of blocks) if (b.executive_id) execs.set(b.executive_id, b.speaker || b.executive_id);
  for (const s of sections) $("f-section").append(el("option", { value: s }, s));
  for (const [id, name] of [...execs].sort((a, b) => a[1].localeCompare(b[1]))) {
    $("f-exec").append(el("option", { value: id }, name));
  }
}

function resetAnswer() {
  $("answer").value = "";
  $("scorecard").hidden = true;
  $("scorecard").replaceChildren();
  $("rv-list").replaceChildren();
  $("rv-status").textContent = "";
}

function showCard(card) {
  state.card = card;
  resetAnswer();
  $("card-q").textContent = card.question;
  const bits = [card.block_id, card.section, card.topic, card.speaker].filter(Boolean);
  $("card-meta").textContent = bits.join(" · ");
  $("card").hidden = false;
  $("review").hidden = !state.canReview;
  $("status").textContent = `Card ${card.block_id}. Answer, then grade.`;
  $("card-q").focus();
}

async function nextCard(event) {
  if (event) event.preventDefault();
  showError("");
  $("get-card").disabled = true;
  $("status").textContent = "Finding a card…";
  const params = new URLSearchParams({ strategy: $("f-strategy").value });
  if ($("f-section").value) params.set("section", $("f-section").value);
  if ($("f-exec").value) params.set("executive_id", $("f-exec").value);
  try {
    showCard(await request(`/api/flashcards/next?${params}`));
  } catch (err) {
    $("status").textContent = "";
    showError(/Not found/.test(err.message) ? "No flash cards match these filters." : err.message);
  } finally {
    $("get-card").disabled = false;
  }
}

function renderPoint(p) {
  const v = VERDICTS[p.verdict] || { label: p.verdict, icon: "?" };
  const li = el("li", { className: `point v-${p.verdict}` });
  const head = el("h3");
  head.append(el("span", { className: `verdict v-${p.verdict}` }, `${v.icon} ${v.label}`));
  head.append(document.createTextNode(p.text));
  if (p.required) head.append(el("span", { className: "hint" }, " (required)"));
  li.append(head);
  if (p.evidence_quote) {
    li.append(el("p", { className: "hint" }, "What you said:"));
    li.append(el("blockquote", { className: "evidence" }, p.evidence_quote));
  }
  const fig = p.figure_check;
  if (fig && fig.result && fig.result !== "none") {
    const bad = fig.result === "mismatch";
    const found = (fig.found || []).join(", ") || "none";
    const text = `${FIGURE_LABELS[fig.result] || fig.result} — expected ${(fig.expected || []).join(", ")}; found ${found}`;
    li.append(el("p", { className: `fig${bad ? " bad" : ""}` }, text));
  }
  if (p.page) {
    const links = el("p", { className: "links" });
    links.append(pageLink(p.page, `See approved answer on page ${p.page}`));
    li.append(links);
  }
  return li;
}

// Coaching is model-generated: always labelled and styled apart from approved collateral.
function renderCoaching(items) {
  if (!items.length) return null;
  const box = el("aside", { className: "coach" });
  box.setAttribute("aria-labelledby", "coach-h");
  const h = el("h3", { id: "coach-h" });
  h.append(el("span", { className: "tag-ai" }, "AI coaching"));
  h.append(document.createTextNode("Generated suggestions, not approved text"));
  box.append(h);
  const ul = el("ul");
  for (const c of items) {
    const li = el("li");
    li.append(document.createTextNode(c.tip));
    const cites = c.cites || [];
    if (cites.length) {
      li.append(el("span", { className: "hint" }, ` Cites: ${cites.map(citeText).join(", ")}`));
    }
    ul.append(li);
  }
  box.append(ul);
  return box;
}

function citeText(c) {
  return typeof c === "string" ? c : [c.block_id, c.page ? `p.${c.page}` : null].filter(Boolean).join(" ");
}

function renderScorecard(card) {
  const box = $("scorecard");
  box.replaceChildren();
  const h = el("h2", { id: "sc-h" }, "Scorecard");
  box.setAttribute("aria-labelledby", "sc-h");
  box.append(h);
  box.append(el("p", { className: "score" }, `Score: ${Math.round(card.score * 100)}%`));
  const list = el("ul", { className: "points" });
  for (const p of card.points) list.append(renderPoint(p));
  box.append(list);
  const coaching = renderCoaching(card.coaching || []);
  if (coaching) box.append(coaching);
  const row = el("div", { className: "form-row" });
  const next = el("button", { type: "button", className: "primary" }, "Next card");
  next.addEventListener("click", () => nextCard());
  row.append(next);
  box.append(row);
  box.hidden = false;
  $("status").textContent = `Scorecard ready. Score ${Math.round(card.score * 100)}%.`;
  box.focus();
}

async function grade(event) {
  event.preventDefault();
  const text = $("answer").value.trim();
  if (!text) {
    showError("Enter or record an answer first.");
    $("answer").focus();
    return;
  }
  showError("");
  $("grade").disabled = true;
  $("status").textContent = "Grading…";
  const mode = document.querySelector('input[name="mode"]:checked').value;
  try {
    const card = await request(
      `/api/flashcards/${encodeURIComponent(state.card.block_id)}/grade`,
      json("POST", { answer_text: text, input_mode: mode }),
    );
    renderScorecard(card);
  } catch (err) {
    $("status").textContent = "";
    showError(err.message);
  } finally {
    $("grade").disabled = false;
  }
}

function setMode() {
  const voice = document.querySelector('input[name="mode"]:checked').value === "voice";
  $("voice-box").hidden = !voice;
  if (voice && !(navigator.mediaDevices && window.MediaRecorder)) {
    $("rec").disabled = true;
    $("rec-state").textContent = "Recording is not supported in this browser. Type your answer instead.";
  }
}

function stopStream() {
  if (state.stream) state.stream.getTracks().forEach((t) => t.stop());
  state.stream = null;
}

async function toggleRecording() {
  const btn = $("rec");
  if (state.recorder && state.recorder.state === "recording") {
    state.recorder.stop();
    return;
  }
  showError("");
  try {
    state.stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch {
    showError("Microphone access was blocked. Allow it in the browser, or type your answer.");
    return;
  }
  state.chunks = [];
  const rec = new MediaRecorder(state.stream);
  state.recorder = rec;
  rec.addEventListener("dataavailable", (e) => e.data.size && state.chunks.push(e.data));
  rec.addEventListener("stop", async () => {
    stopStream();
    btn.setAttribute("aria-pressed", "false");
    btn.textContent = "Start recording";
    const type = (rec.mimeType || "audio/webm").split(";")[0] || "audio/webm";
    const blob = new Blob(state.chunks, { type: type.startsWith("audio/") ? type : "audio/webm" });
    state.chunks = [];
    $("rec-state").textContent = "Transcribing…";
    try {
      const out = await request("/api/practice/transcribe", {
        method: "POST",
        headers: { "Content-Type": blob.type },
        body: blob,
      });
      $("answer").value = out.text || "";
      $("rec-state").textContent = "Transcript ready. Check and edit it, then grade.";
      $("status").textContent = "Transcript ready for review.";
      $("answer").focus();
    } catch (err) {
      $("rec-state").textContent = "";
      showError(err.message);
    }
  });
  rec.start();
  btn.setAttribute("aria-pressed", "true");
  btn.textContent = "Stop recording";
  $("rec-state").textContent = "Recording…";
}

function reviewedText(kp) {
  return kp.reviewed_by ? `Reviewed by ${kp.reviewed_by} at ${kp.reviewed_at || "unknown time"}` : "Not yet reviewed";
}

function renderKeyPoint(kp, blockId) {
  const li = el("li", { className: "kp" });
  const taId = `kp-text-${kp.id}`;
  li.append(el("label", { htmlFor: taId }, `${kp.id}${kp.source ? " · " + kp.source : ""}`));
  const ta = el("textarea", { id: taId, rows: 2, maxLength: 1000, value: kp.text });
  li.append(ta);
  const row = el("div", { className: "row" });
  const toggle = el("label", { className: "toggle" });
  const cb = el("input", { type: "checkbox", checked: kp.required });
  toggle.append(cb, document.createTextNode(" Required"));
  const save = el("button", { type: "button" }, "Save changes");
  const approve = el("button", { type: "button", className: "primary" }, "Approve as is");
  const reviewed = el("p", { className: "reviewed" }, reviewedText(kp));
  const figs = (kp.figures || []).length ? el("p", { className: "figs" }, `Figures: ${kp.figures.map((f) => (typeof f === "string" ? f : f.text || f.value || JSON.stringify(f))).join(", ")}`) : null;

  async function send(body, btn, what) {
    btn.disabled = true;
    $("rv-status").textContent = `${what}…`;
    try {
      const updated = await request(
        `/api/flashcards/${encodeURIComponent(blockId)}/key-points/${encodeURIComponent(kp.id)}`,
        json("PATCH", body),
      );
      ta.value = updated.text;
      cb.checked = updated.required;
      reviewed.textContent = reviewedText(updated);
      $("rv-status").textContent = `${kp.id} ${what === "Approving" ? "approved" : "saved"}.`;
    } catch (err) {
      $("rv-status").textContent = "";
      showError(err.message);
    } finally {
      btn.disabled = false;
    }
  }
  save.addEventListener("click", () => {
    const text = ta.value.trim();
    if (!text) {
      showError("Key-point text cannot be empty.");
      ta.focus();
      return;
    }
    showError("");
    send({ text, required: cb.checked }, save, "Saving");
  });
  approve.addEventListener("click", () => {
    showError("");
    send({}, approve, "Approving");
  });
  row.append(toggle, save, approve);
  li.append(row);
  if (figs) li.append(figs);
  li.append(reviewed);
  return li;
}

async function loadKeyPoints() {
  if (!state.card) return;
  showError("");
  $("rv-status").textContent = "Loading key points…";
  try {
    const out = await request(`/api/flashcards/${encodeURIComponent(state.card.block_id)}/key-points`);
    $("rv-list").replaceChildren(...out.key_points.map((kp) => renderKeyPoint(kp, out.block_id)));
    $("rv-status").textContent = `${out.key_points.length} key points for ${out.block_id}.`;
  } catch (err) {
    $("rv-status").textContent = "";
    showError(err.message);
  }
}

async function init() {
  const me = await getJson("/api/me");
  state.canReview = me.roles.some((r) => r === "IR" || r === "Admin");
  await loadFilters();
  $("filters").addEventListener("submit", nextCard);
  $("answer-form").addEventListener("submit", grade);
  $("skip").addEventListener("click", () => nextCard());
  $("answer").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) $("answer-form").requestSubmit();
  });
  for (const r of document.querySelectorAll('input[name="mode"]')) r.addEventListener("change", setMode);
  $("rec").addEventListener("click", toggleRecording);
  $("rv-load").addEventListener("click", loadKeyPoints);
}

init().catch((err) => showError(err.message || String(err)));
