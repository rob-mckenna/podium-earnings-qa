import { getJson } from "./api.js";

const PLACEMATS = ["PM-CEO", "PM-CFO", "PM-HB", "PM-PS", "PM-CD"];
const $ = (id) => document.getElementById(id);

const state = {
  doc: null,
  blocks: [],
  page: 1,
  selected: null,
  canSeeInternal: false,
  showInternal: false,
};

function showError(err) {
  $("error").textContent = String(err.message || err);
  $("error").hidden = false;
}

function el(tag, attrs = {}, text) {
  const node = document.createElement(tag);
  Object.assign(node, attrs);
  if (text !== undefined) node.textContent = text;
  return node;
}

// Executives never send a variant: the server decides (always redacted). Only IR/Admin ever pass one.
function pageUrl(n) {
  const base = `/api/documents/${state.doc.id}/pages/${n}.png`;
  if (!state.canSeeInternal) return base;
  return `${base}?variant=${state.showInternal ? "full" : "redacted"}`;
}

function blocksOnPage(n) {
  return state.blocks.filter((b) => (b.regions || []).some((r) => r.page === n));
}

function renderOverlay() {
  const overlay = $("overlay");
  overlay.replaceChildren();
  const info = state.doc.pages.find((p) => p.page === state.page);
  if (!info) return;
  for (const block of blocksOnPage(state.page)) {
    for (const region of block.regions.filter((r) => r.page === state.page)) {
      const xs = region.polygon.filter((_, i) => i % 2 === 0);
      const ys = region.polygon.filter((_, i) => i % 2 === 1);
      const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
      const box = el("div", { className: "hl" + (block.id === state.selected ? " selected" : ""), title: block.id });
      box.style.left = `${(x0 / info.width_in) * 100}%`;
      box.style.top = `${(y0 / info.height_in) * 100}%`;
      box.style.width = `${((x1 - x0) / info.width_in) * 100}%`;
      box.style.height = `${((y1 - y0) / info.height_in) * 100}%`;
      box.addEventListener("click", () => selectBlock(block.id));
      overlay.append(box);
    }
  }
}

function renderPageBlocks() {
  const list = $("page-blocks");
  list.replaceChildren();
  for (const block of blocksOnPage(state.page)) {
    const li = el("li");
    const btn = el("button", { type: "button" }, `${block.id}${block.question ? " – " + block.question : ""}`);
    btn.setAttribute("aria-pressed", String(block.id === state.selected));
    btn.addEventListener("click", () => selectBlock(block.id));
    li.append(btn);
    list.append(li);
  }
  if (!list.children.length) list.append(el("li", {}, "No highlighted blocks."));
}

async function renderDetail() {
  const box = $("block-detail");
  box.replaceChildren();
  if (!state.selected) return;
  const id = state.selected;
  const block = await getJson(`/api/blocks/${encodeURIComponent(id)}`);
  if (id !== state.selected) return;
  box.append(el("h3", {}, `${block.id} (page${block.pages.length > 1 ? "s" : ""} ${block.pages.join(", ")})`));
  if (block.question) box.append(el("p", {}, block.question));
  const bullets = el("ul");
  for (const text of block.answer_bullets || []) bullets.append(el("li", {}, text));
  box.append(bullets);
  for (const link of block.links || []) {
    const btn = el("button", { type: "button" }, `${link.focus_question_id} → p.${link.page}`);
    btn.addEventListener("click", () => goToPage(link.page, link.focus_question_id));
    box.append(btn);
  }
  for (const child of block.if_pressed || []) {
    const btn = el("button", { type: "button" }, `If pressed: ${child.trigger}`);
    btn.addEventListener("click", () => selectBlock(child.block_id, true));
    box.append(btn);
  }
  if (state.canSeeInternal && state.showInternal) {
    for (const note of block.internal_notes || []) {
      const p = el("p", { className: "internal-note" });
      p.append(el("span", {}, "Internal: "), document.createTextNode(note));
      box.append(p);
    }
  }
}

async function selectBlock(id, jump = false) {
  state.selected = id;
  if (jump) {
    const block = state.blocks.find((b) => b.id === id);
    if (block && block.pages.length && !block.pages.includes(state.page)) state.page = block.pages[0];
  }
  renderPage();
  try {
    await renderDetail();
  } catch (err) {
    showError(err);
  }
}

function goToPage(n, blockId = null) {
  const max = state.doc.page_count;
  state.page = Math.min(Math.max(1, n), max);
  state.selected = blockId;
  renderPage();
  renderDetail().catch(showError);
}

function renderPage() {
  const n = state.page;
  $("page-img").src = pageUrl(n);
  $("page-label").textContent = `Page ${n} of ${state.doc.page_count}`;
  $("prev").disabled = n <= 1;
  $("next").disabled = n >= state.doc.page_count;
  const badge = $("variant-label");
  badge.hidden = !(state.canSeeInternal && state.showInternal);
  badge.textContent = "Internal visible";
  for (const btn of document.querySelectorAll("#thumbs button")) {
    btn.classList.toggle("current", Number(btn.dataset.page) === n);
  }
  for (const btn of document.querySelectorAll("#placemats button")) {
    const block = state.blocks.find((b) => b.id === btn.dataset.id);
    btn.classList.toggle("current", !!block && block.pages.includes(n));
  }
  renderOverlay();
  renderPageBlocks();
}

function buildThumbs() {
  const strip = $("thumbs");
  strip.replaceChildren();
  for (const info of state.doc.pages) {
    const btn = el("button", { type: "button" });
    btn.dataset.page = info.page;
    btn.setAttribute("aria-label", `Go to page ${info.page}`);
    const img = el("img", { loading: "lazy", alt: "" });
    img.src = pageUrl(info.page);
    btn.append(img, document.createTextNode(String(info.page)));
    btn.addEventListener("click", () => goToPage(info.page));
    strip.append(btn);
  }
}

function buildPlacemats() {
  const nav = $("placemats");
  for (const id of PLACEMATS) {
    const block = state.blocks.find((b) => b.id === id);
    if (!block) continue;
    const btn = el("button", { type: "button" }, id.replace("PM-", ""));
    btn.dataset.id = id;
    btn.title = block.speaker || id;
    btn.addEventListener("click", () => goToPage(block.pages[0], id));
    nav.append(btn);
  }
}

async function init() {
  const me = await getJson("/api/me");
  state.canSeeInternal = me.roles.some((r) => r === "IR" || r === "Admin");
  const docs = await getJson("/api/documents");
  if (!docs.length) throw new Error("No collateral has been ingested yet.");
  state.doc = docs[docs.length - 1];
  state.blocks = await getJson("/api/blocks");

  $("internal-wrap").hidden = !state.canSeeInternal;
  $("internal-toggle").addEventListener("change", (e) => {
    state.showInternal = e.target.checked;
    buildThumbs();
    renderPage();
    renderDetail().catch(showError);
  });
  $("prev").addEventListener("click", () => goToPage(state.page - 1));
  $("next").addEventListener("click", () => goToPage(state.page + 1));
  buildPlacemats();
  buildThumbs();
  const start = Number(new URLSearchParams(location.search).get("page")) || 1;
  goToPage(start);
}

init().catch(showError);
