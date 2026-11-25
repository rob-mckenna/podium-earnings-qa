// Shared DOM helpers. Text always goes in through textContent; nothing here parses HTML.

export function el(tag, attrs = {}, text) {
  const node = document.createElement(tag);
  Object.assign(node, attrs);
  if (text !== undefined) node.textContent = text;
  return node;
}

let disclosureCount = 0;

// #71: a label whose explanation shows on tap, click or keyboard (no hover-only `title`), so it works on iPad and
// with a screen reader. A button with aria-expanded controls a hidden paragraph right after it.
export function disclosure(label, explanation, className = "") {
  disclosureCount += 1;
  const id = `disclosure-${disclosureCount}`;
  const wrap = el("span", { className: `disclosure ${className}`.trim() });
  const button = el("button", { type: "button", className: "disclosure-toggle" }, label);
  // Rai #95 F8: the ▸/▾ glyph is decorative; aria-expanded already carries the state.
  const glyph = el("span", { className: "disclosure-glyph" });
  glyph.setAttribute("aria-hidden", "true");
  button.append(glyph);
  button.setAttribute("aria-expanded", "false");
  button.setAttribute("aria-controls", id);
  const text = el("span", { id, className: "disclosure-text", hidden: true }, explanation);
  button.addEventListener("click", () => {
    const open = button.getAttribute("aria-expanded") !== "true";
    button.setAttribute("aria-expanded", String(open));
    text.hidden = !open;
  });
  wrap.append(button, text);
  return wrap;
}

// #46: the confidence shown is the picker's score for its original pick; only the picked ID is ever shown.
// The server sends the flag to IR and Admin only.
export function guardSwapLabel(pickedId) {
  const picked = pickedId || "a different block";
  return disclosure(
    pickedId ? `Swapped by guard · picked ${pickedId}` : "Swapped by guard",
    `Podium's AI picker chose ${picked}. A retrieval guard replaced it with this approved answer. ` +
      `The confidence shown is the picker's score for ${pickedId || "that block"}, not for this answer. ` +
      "Read this answer before confirming.",
    "guard",
  );
}

// Rai #95 F1: after a guard swap the confidence belongs to the picked block, so the badge itself says so.
export function confidenceText(confidence, guardSwapped, pickedId) {
  const text = `Confidence ${Math.round(confidence * 100)}%`;
  if (guardSwapped !== true) return text;
  return pickedId ? `${text} · for ${pickedId}` : `${text} · for the picked block`;
}

// D3 / #76 F3 (Rai's wording): advisory only, never red, never blocks Confirm. The server sends it to IR/Admin only.
export function lowRetrievalLabel() {
  return disclosure(
    "Weak retrieval match · check before confirming",
    "The search score for this approved answer is below the advisory floor. Many correct answers carry this flag, " +
      "and a missing flag does not mean the match is right. It does not change confidence or whether Podium answers.",
    "low-support",
  );
}
