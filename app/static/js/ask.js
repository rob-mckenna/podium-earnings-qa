import { getJson } from "./api.js";

const $ = (id) => document.getElementById(id);

const state = {
  doc: null,
  canSeeInternal: false,
  showInternal: false,
  contextBlockId: null,
  sections: [],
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

// Executives never send a variant: the server decides (always redacted). Only IR/Admin ever pass one.
function pageUrl(n) {
  const base = `/api/documents/${state.doc.id}/pages/${n}.png`;
  if (!state.canSeeInternal) return base;
  return `${base}?variant=${state.showInternal ? "full" : "redacted"}`;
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
  if (res.status === 503) {
    throw new Error("Not ready yet: the collateral has not been seeded. Ask an admin to run the seed, then try again.");
  }
  if (res.status === 401 || res.status === 403) throw new Error("You are not allowed to ask questions. Sign in again.");
  if (res.status === 422) throw new Error(`The question could not be used${typeof detail === "string" && detail ? ": " + detail : "."}`);
  throw new Error(`Request failed (${res.status}). Try again.`);
}

function pct(value) {
  return `${Math.round(value * 100)}%`;
}

function buttonRow(label, items, onPick) {
  const wrap = el("div");
  wrap.append(el("p", { className: "link-label" }, label));
  const list = el("ul", { className: "link-list" });
  for (const item of items) {
    const li = el("li");
    const btn = el("button", { type: "button" }, item.text);
    btn.addEventListener("click", () => onPick(item.id, btn));
    li.append(btn);
    list.append(li);
  }
  wrap.append(list);
  return wrap;
}

function renderPageView(section, block) {
  const view = section.view;
  section.block = block;
  view.replaceChildren();
  const pages = block.pages || [];
  if (!pages.length || !state.doc) return;
  if (!pages.includes(section.page)) section.page = pages[0];
  const info = state.doc.pages.find((p) => p.page === section.page);

  const pager = el("div", { className: "pager" });
  for (const n of pages) {
    const btn = el("button", { type: "button" }, `Page ${n}`);
    btn.setAttribute("aria-pressed", String(n === section.page));
    btn.addEventListener("click", () => {
      section.page = n;
      renderPageView(section, block);
    });
    pager.append(btn);
  }
  if (state.canSeeInternal && state.showInternal) pager.append(el("span", { className: "badge" }, "Internal visible"));
  view.append(pager);

  const frame = el("div", { className: "page-frame" });
  const img = el("img", { alt: `Collateral page ${section.page} with ${block.id ?? block.block_id} highlighted` });
  img.src = pageUrl(section.page);
  const overlay = el("div", { className: "overlay" });
  for (const region of (block.regions || []).filter((r) => r.page === section.page)) {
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

// #46: the confidence shown is the picker's score for its original pick; only the picked ID is ever shown.
// The server sends the flag to IR and Admin only.
function guardSwapBadge(pickedId) {
  const picked = pickedId ? `the picked block ${pickedId}` : "the picked block";
  return el("span", {
    className: "badge guard",
    title: `A retrieval guard replaced ${picked} with this approved answer; confidence is the picker's score for the original pick.`,
  }, pickedId ? `Swapped by guard · picked ${pickedId}` : "Swapped by guard");
}

// All answer text below is the approved text exactly as returned by the API (textContent only).
function renderAnswer(section, block, { confidence = null, score = null, isBest = true } = {}) {
  const box = section.answer;
  box.replaceChildren();
  const blockId = block.id ?? block.block_id;
  const heading = el("h3", { tabIndex: -1 }, `${blockId}${block.topic ? " – " + block.topic : ""}`);
  box.append(heading);
  if (section.part.deterministic) {
    box.append(el("span", { className: "badge" }, `Deterministic · ${section.part.rule_id}`));
  }
  if (confidence !== null) {
    box.append(el("span", { className: "badge" }, `Confidence ${pct(confidence)}`));
    if (section.part.guard_swapped === true) box.append(guardSwapBadge(section.part.picked_block_id));
  } else if (score !== null) box.append(el("span", { className: "badge warn" }, `Alternative · score ${score.toFixed(2)}`));
  else box.append(el("span", { className: "badge warn" }, "Related block"));
  if (block.speaker) box.append(el("p", { className: "meta" }, block.speaker));
  if (block.question) box.append(el("p", { className: "meta" }, block.question));
  const bullets = el("ul");
  for (const text of block.answer_bullets || block.approved_answer || []) bullets.append(el("li", {}, text));
  box.append(bullets);

  if (!isBest) {
    const back = el("button", { type: "button" }, "Back to best match");
    back.addEventListener("click", () => showBlock(section, section.part.match.block_id, { best: true }));
    box.append(back);
  }
  const pressed = block.if_pressed || [];
  if (pressed.length) {
    box.append(
      buttonRow(
        "If pressed",
        pressed.map((c) => ({ id: c.block_id, text: c.trigger })),
        (id) => showBlock(section, id),
      ),
    );
  }
  if (block.placemat_ref) {
    box.append(buttonRow("Placemat", [{ id: block.placemat_ref, text: `See placemat ${block.placemat_ref}` }], (id) => showBlock(section, id)));
  }
  return heading;
}

async function showBlock(section, blockId, { best = false, score = null } = {}) {
  showError("");
  try {
    let block;
    let confidence = null;
    if (best) {
      block = section.part.match;
      confidence = block.confidence;
    } else {
      block = await request(`/api/blocks/${encodeURIComponent(blockId)}`);
    }
    const heading = renderAnswer(section, block, { confidence, score, isBest: best });
    renderPageView(section, block);
    $("status").textContent = `Showing ${block.id ?? block.block_id}`;
    heading.focus();
  } catch (err) {
    showError(err.message);
  }
}

function renderTimings(part) {
  const entries = Object.entries(part.timings || {});
  if (!entries.length) return null;
  const details = el("details", { className: "timings" });
  details.append(el("summary", {}, "Timings"));
  details.append(el("p", {}, entries.map(([k, v]) => `${k}: ${v}`).join(" · ")));
  return details;
}

function renderPart(part, index, total) {
  const wrap = el("article", { className: "part" });
  wrap.setAttribute("aria-labelledby", `part-h-${index}`);
  const title = total > 1 ? `Part ${index + 1}: ${part.text}` : "Answer";
  wrap.append(el("h2", { id: `part-h-${index}` }, title));

  if (part.abstained || !part.match) {
    const msg = el("div", { className: "abstain" });
    msg.append(el("p", {}, "No approved answer."));
    msg.append(el("p", { className: "hint" }, "Nothing was guessed. Route this question to IR."));
    wrap.append(msg);
    const timings = renderTimings(part);
    if (timings) wrap.append(timings);
    return { wrap, section: null };
  }

  const section = { part, page: null, answer: el("div", { className: "answer" }), view: el("div") };
  const body = el("div", { className: "part-body" });
  body.append(section.answer, section.view);
  wrap.append(body);
  renderAnswerAndAlternatives(section, wrap);
  const timings = renderTimings(part);
  if (timings) wrap.append(timings);
  return { wrap, section };
}

function renderAnswerAndAlternatives(section, wrap) {
  renderAnswer(section, section.part.match, { confidence: section.part.match.confidence });
  renderPageView(section, section.part.match);
  const alts = section.part.alternatives || [];
  if (alts.length) {
    wrap.append(
      buttonRow(
        "Alternative candidates",
        alts.map((a) => ({ id: a.block_id, text: `${a.block_id}${a.topic ? " – " + a.topic : ""} (${a.score.toFixed(2)})` })),
        (id) => showBlock(section, id, { score: alts.find((a) => a.block_id === id).score }),
      ),
    );
  }
}

function renderResult(result) {
  const results = $("results");
  results.replaceChildren();
  const heading = el("h2", { tabIndex: -1 }, `Results for: ${result.question}`);
  results.append(heading);
  state.sections = [];
  result.parts.forEach((part, i) => {
    const { wrap, section } = renderPart(part, i, result.parts.length);
    if (section) state.sections.push(section);
    results.append(wrap);
  });
  results.hidden = false;
  const answered = result.parts.filter((p) => !p.abstained && p.match);
  $("status").textContent = answered.length
    ? `${answered.length} of ${result.parts.length} ${result.parts.length === 1 ? "part" : "parts"} answered.`
    : "No approved answer.";
  const first = answered[0];
  state.contextBlockId = first ? first.match.block_id : null;
  updateContext();
  heading.focus();
}

function updateContext() {
  $("context-wrap").hidden = !state.contextBlockId;
  if (state.contextBlockId) $("context-label").textContent = `Follow-up to ${state.contextBlockId}`;
}

async function submit(event) {
  event.preventDefault();
  const question = $("question").value.trim();
  if (!question) {
    showError("Type a question first.");
    $("question").focus();
    return;
  }
  showError("");
  $("submit").disabled = true;
  $("status").textContent = "Looking up the approved answer…";
  const body = { question };
  if (state.contextBlockId && $("context-toggle").checked) body.context_block_id = state.contextBlockId;
  try {
    renderResult(
      await request("/api/practice/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    );
  } catch (err) {
    $("status").textContent = "";
    $("results").hidden = true;
    showError(err.message);
  } finally {
    $("submit").disabled = false;
  }
}

async function init() {
  const me = await getJson("/api/me");
  state.canSeeInternal = me.roles.some((r) => r === "IR" || r === "Admin");
  $("internal-wrap").hidden = !state.canSeeInternal;
  $("internal-toggle").addEventListener("change", (e) => {
    state.showInternal = e.target.checked;
    for (const s of state.sections) renderPageView(s, s.block);
  });
  $("ask-form").addEventListener("submit", submit);
  $("question").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) $("ask-form").requestSubmit();
  });
  const docs = await getJson("/api/documents").catch(() => []);
  state.doc = docs.length ? docs[docs.length - 1] : null;
}

init().catch((err) => showError(err.message || String(err)));
