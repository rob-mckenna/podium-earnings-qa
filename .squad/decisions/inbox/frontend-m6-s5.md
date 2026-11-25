# Frontend — M6 S5 decisions (live IR console and Executive view)

Date: 2026-11-24 · Branch `squad/m6-live-ui` · Refs #7, closes #71

1. **Shared tap-to-show labels (#71).** `app/static/js/ui.js` `disclosure(label, explanation)` is the one pattern
   for any explanatory label: a `<button aria-expanded aria-controls>` toggling a hidden text node, built with
   `el()`/`textContent`. No hover-only `title`. `guardSwapLabel()` and `lowRetrievalLabel()` are used by Ask and the
   live console; new labels reuse `disclosure()`. Styles in `css/disclosure.css` (never an error colour).
2. **Executive view renders an allow-list, not a deny-list.** `live-exec.js` reads only `answer_bullets`, `pages`
   and `regions` of `GET /api/blocks/{id}` under a fixed "Approved answer" heading (no topic, question, speaker or
   confidence), and always requests `?variant=redacted`, so IR previewing the iPad link sees exactly what the
   Executive sees. It sends only `{"type":"ack","display_id":n}` and only a blind `confirm` with `block_id: null`.
   `tests/test_live_static.py` pins this.
3. **Client stream rules live in `js/live-common.js` `LiveSocket`:** backoff in [d, 2d) from 1 s doubling to 30 s,
   reset after 30 s open; 1000 = ended, 1008 = stop; a seq gap (or heartbeat ahead of the last event) closes with
   client code 4000 and reconnects so the snapshot redraws. Snapshot end = first new seq, a heartbeat or 1.5 s.
4. **Console file name is `live-ir.html`** (as the lab already said); joining is by `#session={id}` in the URL
   (D10), the same shape as the S3 `exec_link`. Home links the console for IR/Admin only.
5. **429 `rate_limited`:** the console disables part actions with backoff 1 s doubling to 8 s; the iPad Confirm
   backs off from 1 s to 8 s. No automatic retry of the action.
6. **Microphone source deferred to S4.** The console creates scripted sessions only (SIM-A/SIM-B hardcoded; there
   is no script-list API). S4 adds the mic option and audio capture.
7. **Live re-render keeps focus.** A frame redraws only the affected question card and restores keyboard focus and
   any opened explanation by `data-key`.

Copy for Rai review: "Podium proposal", "No approved answer — IR alerted", the guard-swap label/explanation,
"Weak retrieval match · check before confirming" (Rai's #76 F3 wording), iPad banner text and error messages.
