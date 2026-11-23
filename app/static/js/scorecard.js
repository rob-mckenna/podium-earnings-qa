// Scorecard rendering for the rehearsal page; mirrors the Practice (M4) scorecard markup and CSS classes.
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

function renderPoint(p) {
  const v = VERDICTS[p.verdict] || { label: p.verdict, icon: "?" };
  const li = el("li", { className: `point v-${p.verdict}` });
  const head = el("h4", { className: "point-h" });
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
    const found = (fig.found || []).join(", ") || "none";
    const text = `${FIGURE_LABELS[fig.result] || fig.result} — expected ${(fig.expected || []).join(", ")}; found ${found}`;
    li.append(el("p", { className: `fig${fig.result === "mismatch" ? " bad" : ""}` }, text));
  }
  if (p.page) {
    const links = el("p", { className: "links" });
    links.append(el("a", { href: `/static/viewer.html?page=${encodeURIComponent(p.page)}` }, `See approved answer on page ${p.page}`));
    li.append(links);
  }
  return li;
}

function citeText(c) {
  return typeof c === "string" ? c : [c.block_id, c.page ? `p.${c.page}` : null].filter(Boolean).join(" ");
}

// Coaching is model-generated: always labelled and styled apart from approved collateral.
function renderCoaching(items, idPrefix, label) {
  if (!items.length) return null;
  const box = el("aside", { className: "coach" });
  box.setAttribute("aria-labelledby", `${idPrefix}-coach`);
  const h = el("h3", { id: `${idPrefix}-coach` });
  h.append(el("span", { className: "tag-ai" }, label));
  h.append(document.createTextNode("Generated suggestions, not approved text"));
  box.append(h);
  const ul = el("ul");
  for (const c of items) {
    const li = el("li", {}, c.tip);
    const cites = c.cites || [];
    if (cites.length) li.append(el("span", { className: "hint" }, ` Cites: ${cites.map(citeText).join(", ")}`));
    ul.append(li);
  }
  box.append(ul);
  return box;
}

export function renderScorecard(box, card, { idPrefix, heading, coachLabel = "AI coaching" }) {
  box.replaceChildren();
  box.setAttribute("aria-labelledby", `${idPrefix}-h`);
  box.append(el("h2", { id: `${idPrefix}-h` }, heading));
  box.append(el("p", { className: "score" }, `Score: ${Math.round(card.score * 100)}%`));
  const list = el("ul", { className: "points" });
  for (const p of card.points) list.append(renderPoint(p));
  box.append(list);
  const coaching = renderCoaching(card.coaching || [], idPrefix, coachLabel);
  if (coaching) box.append(coaching);
}
