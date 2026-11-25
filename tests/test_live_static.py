"""M6 S5: static checks for the live IR console, the Executive iPad view and the #71 tap-to-show labels.

There is no JS harness (no npm, guardrail 11), so these tests pin the contract-relevant properties of the
served assets: CSP-safe markup, text-only rendering, and the Executive allow-list on the iPad page.
"""

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "app" / "static"
JS = STATIC / "js"
DATA = ROOT / "data"
CONTRACTS = ROOT / "tests" / "contracts"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _code(path: Path) -> str:
    """JS source without comments, so wording in comments cannot satisfy or break a check."""
    src = re.sub(r"/\*.*?\*/", "", _read(path), flags=re.S)
    return re.sub(r"(?m)^\s*//.*$|(?<=[;{}),])\s*//.*$", "", src)


@pytest.mark.parametrize(
    ("page", "assets"),
    [
        ("live-ir.html", ["/static/js/live-ir.js", "/static/css/live-ir.css", "/static/css/disclosure.css"]),
        ("live-exec.html", ["/static/js/live-exec.js", "/static/css/live-exec.css"]),
        ("ask.html", ["/static/js/ask.js", "/static/css/disclosure.css"]),
    ],
)
def test_live_pages_and_their_assets_are_served(client, page, assets):
    html = client.get(f"/static/{page}").text
    for asset in assets:
        assert f'"{asset}"' in html, (page, asset)
        assert client.get(asset).status_code == 200, asset
    for module in ("ui.js", "live-common.js"):
        assert client.get(f"/static/js/{module}").status_code == 200


@pytest.mark.parametrize("page", ["live-ir.html", "live-exec.html", "ask.html", "index.html"])
def test_pages_have_no_inline_script_style_or_handlers(page):
    # CSP is script-src/style-src 'self' without unsafe-inline: inline code would be blocked silently.
    html = _read(STATIC / page)
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html), "inline <script>"
    assert "<style" not in html and not re.search(r"\sstyle=", html)
    assert not re.search(r"\son[a-z]+=", html), "inline event handler"


@pytest.mark.parametrize("css", ["live-ir.css", "live-exec.css"])
def test_live_css_keeps_hidden_elements_hidden(css):
    assert "[hidden] { display: none !important; }" in _read(STATIC / "css" / css)


@pytest.mark.parametrize("name", ["ui.js", "live-common.js", "live-ir.js", "live-exec.js", "ask.js"])
def test_live_scripts_render_text_only(name):
    code = _code(JS / name)
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
        assert sink not in code, (name, sink)


def test_executive_view_never_touches_ir_only_fields():
    code = _code(JS / "live-exec.js")
    for key in (
        "guard_swapped",
        "picked_block_id",
        "confidence",
        "alternatives",
        "low_retrieval_support",
        "internal_notes",
        "transcript",
        "rule_id",
        "deterministic",
        "approved_answer",
        "keyword",
        "related_ids",
        "candidates",
        "tracker",
        "viewers",
    ):
        assert key not in code, key
    # Of the approved block, only the bullets and their location are read (no topic, question or speaker).
    assert not re.search(r"\.(topic|question|speaker|section|internal\w*)\b", code)
    assert "guardSwapLabel" not in code and "lowRetrievalLabel" not in code


def test_executive_view_only_loads_redacted_pages_and_only_acks():
    code = _code(JS / "live-exec.js")
    assert re.findall(r"variant=\w+", code) == ["variant=redacted"]
    assert "role=exec" in code and "role=ir" not in code
    sends = re.findall(r"\.send\((\{[^}]*\})", code)
    assert sends == ['{ type: "ack", display_id: displayId }']
    # Blind confirm (D11): the Executive never names a block.
    assert 'block_id: null, action: "confirm"' in code
    for action in ('"override"', '"clear"', '"offline"'):
        assert action not in code


def test_ir_console_uses_the_shared_tap_to_show_labels():
    for name in ("live-ir.js", "ask.js"):
        code = _code(JS / name)
        assert re.search(r'import \{[^}]*\bguardSwapLabel\b[^}]*\} from "\./ui\.js"', code), name
        assert re.search(r'import \{[^}]*\blowRetrievalLabel\b[^}]*\} from "\./ui\.js"', code), name
        assert "guardSwapBadge" not in code and "title:" not in code and ".title =" not in code, name


def test_disclosure_is_a_button_with_aria_expanded_not_a_hover_title():
    code = _code(JS / "ui.js")
    body = code.split("export function disclosure", 1)[1].split("\nexport ", 1)[0]
    assert 'el("button"' in body and '"aria-expanded"' in body and '"aria-controls"' in body
    assert "hidden: true" in body and "title" not in body
    assert "Swapped by guard" in code
    assert "Weak retrieval match · check before confirming" in code


def _block(src: str, start: int) -> str:
    """The balanced {...} block that opens at or after `start`."""
    i = src.index("{", start)
    depth = 0
    for j in range(i, len(src)):
        depth += {"{": 1, "}": -1}.get(src[j], 0)
        if depth == 0:
            return src[i : j + 1]
    raise AssertionError("unbalanced braces")


def _function(code: str, name: str) -> str:
    m = re.search(rf"(?:async )?function {name}\(", code)
    assert m, name
    # Skip the parameter list (it may hold `{ ... } = {}` defaults) before taking the body.
    depth, i = 0, m.end() - 1
    while True:
        depth += {"(": 1, ")": -1}.get(code[i], 0)
        if depth == 0:
            break
        i += 1
    return _block(code, i)


def test_ir_console_sends_only_the_select_actions_the_contract_defines():
    common = json.loads((CONTRACTS / "common.json").read_text(encoding="utf-8"))
    contract_actions = set(common["$defs"]["action"]["enum"])
    code = _code(JS / "live-ir.js")
    used = set(re.findall(r'select\((?:q, p|o\.q, o\.p), "(\w+)"', code))
    assert used == contract_actions, used ^ contract_actions
    assert "role=ir" in code and "role=exec" not in code


# ----------------------------------------------------------------------------- Lead #95 B1


def test_transcript_follows_only_its_own_box_and_never_moves_the_page():
    code = _code(JS / "live-ir.js")
    # scrollIntoView scrolls every scrollable ancestor, the viewport included (B1).
    for call in ("scrollIntoView", "scrollTo(", "scrollBy(", "window.scroll"):
        assert call not in code, call
    body = _function(code, "onTranscript")
    box = re.search(r'const (\w+) = \$\("transcript"\);', body)
    assert box, "onTranscript must work on the transcript box"
    b = box.group(1)
    # Only the transcript box is scrolled, and only when it was at its end before this update.
    assert re.findall(r"(\w+)\.scrollTop =", code) == [b]
    at_end = re.search(rf"const (\w+) = {b}\.scrollHeight - {b}\.scrollTop - {b}\.clientHeight <", body)
    assert at_end, "the at-end test must be measured on the box"
    assert body.index(at_end.group(0)) < body.index(f"{b}.append("), "measure before the new line is added"
    assert re.search(rf"if \({at_end.group(1)}\) {b}\.scrollTop = {b}\.scrollHeight;", body)
    css = _read(STATIC / "css" / "live-ir.css")
    rule = re.search(r"\.transcript \{([^}]*)\}", css).group(1)
    assert "overflow-y: auto" in rule and "max-height" in rule, "the box itself must be the scroller"


# ----------------------------------------------------------------------------- Lead #95 non-blocking items


def test_override_errors_show_inside_the_open_dialog():
    code = _code(JS / "live-ir.js")
    call = re.search(r'select\(o\.q, o\.p, "override", o\.blockId, (\w+)\)', code)
    assert call, "confirmOverride must pass a reporter that writes inside the dialog"
    targets = set(re.findall(r'\$\("([\w-]+)"\)', _function(code, call.group(1))))
    dialog = re.search(
        r'<dialog id="override".*?</dialog>', _read(STATIC / "live-ir.html"), flags=re.S
    ).group(0)
    assert targets and all(f'id="{t}"' in dialog for t in targets), targets
    # Every failure path of an action (error, 429, still rate limited) goes to the caller's reporter.
    for fn in ("act", "backOff"):
        assert "actionMsg(" not in _function(code, fn), fn


def test_each_part_s_buttons_are_described_by_their_own_part_heading():
    body = _function(_code(JS / "live-ir.js"), "renderPart")
    heading_id = re.search(r"const (\w+) = `q-\$\{q\.question_id\}-p\$\{n\}-h`;", body)
    assert heading_id, "each part heading needs its own id"
    v = heading_id.group(1)
    assert re.search(rf'el\("h4", \{{ id: {v} \}}', body)
    described = re.search(r'setAttribute\("aria-describedby", `([^`]*)`\)', body).group(1)
    assert f"${{{v}}}" in described, described


def test_a_cleared_ipad_closes_its_question_like_the_server_does():
    common = json.loads((CONTRACTS / "common.json").read_text(encoding="utf-8"))
    statuses = set(common["$defs"]["display"]["properties"]["status"]["enum"])
    code = _code(JS / "live-ir.js")
    empty = set(re.findall(r'"(\w+)"', re.search(r"const IPAD_EMPTY = \[([^\]]*)\]", code).group(1)))
    # Display statuses that leave no block on the iPad: all but showing and awaiting_confirm (Q1).
    assert empty == statuses - {"showing", "awaiting_confirm"}, empty
    case = code.split('case "session.state":', 1)[1].split("break;", 1)[0]
    assert re.search(
        r"IPAD_EMPTY\.includes\(\(data\.display \|\| \{\}\)\.status\)\) state\.lastExecDisplay = null", case
    )


def test_every_reminder_severity_in_the_data_is_styled():
    severities = {r["severity"] for r in json.loads((DATA / "reminders.json").read_text(encoding="utf-8"))}
    common = _code(JS / "live-common.js")
    warning = set(
        re.findall(r'"(\w+)"', re.search(r"const WARNING_SEVERITIES = \[([^\]]*)\]", common).group(1))
    )
    assert severities - {"info"} <= warning, severities - {"info"} - warning
    for name in ("live-ir.js", "live-exec.js"):
        code = _code(JS / name)
        assert "severityClass(" in code and "severity-${" not in code, name
    for css in ("live-ir.css", "live-exec.css"):
        assert ".severity-warning" in _read(STATIC / "css" / css), css


def test_the_ipad_retries_a_block_a_bounded_number_of_times():
    code = _code(JS / "live-exec.js")
    retries = re.search(r"const BLOCK_RETRY_MS = \[([^\]]*)\]", code).group(1).split(",")
    assert 1 <= len(retries) <= 2, "guardrail 19: at most 2 retries"
    body = _function(code, "loadBlock")
    guard = body.index("if (attempt >= BLOCK_RETRY_MS.length)")
    assert _block(body, guard).rstrip("}").rstrip().endswith("return;"), "stop after the last retry"
    assert "loadBlock(displayId, blockId, attempt + 1)" in body and "Math.random()" in body


def test_the_executive_link_matches_the_server_s_exec_link(client):
    from app.live.api import _urls

    sid = "s" * 22
    common = _code(JS / "live-common.js")
    prefix = re.search(r'export const EXEC_LINK_PREFIX = "([^"]+)";', common).group(1)
    assert prefix + sid == _urls(sid)["exec_link"]
    assert client.get(prefix.split("#", 1)[0]).status_code == 200
    # Single client source: no other script spells the Executive page path.
    for path in JS.glob("*.js"):
        if path.name != "live-common.js":
            assert "live-exec.html" not in _code(path), path.name


def test_reminders_sit_under_the_transcript_at_ipad_widths():
    css = _read(STATIC / "css" / "live-ir.css")
    media = _block(css, css.index("@media (max-width: 1100px)"))
    rows = [
        r.split()
        for r in re.findall(r'"([^"]+)"', re.search(r"grid-template-areas:([^;]+);", media).group(1))
    ]
    col = {
        name: {i for row in rows for i, n in enumerate(row) if n == name} for name in ("transcript", "side")
    }
    assert col["side"] == col["transcript"] == {0}, rows
    for cls, area in (
        (".transcript-panel", "transcript"),
        (".questions-panel", "questions"),
        (".side", "side"),
    ):
        assert re.search(rf"{re.escape(cls)} \{{ grid-area: {area}; \}}", media), cls


def test_script_options_match_the_server_s_scripts():
    from app.live.script import script_ids

    html = _read(STATIC / "live-ir.html")
    select = re.search(r'<select id="script"[^>]*>(.*?)</select>', html, flags=re.S).group(1)
    assert re.findall(r'<option value="([^"]+)"', select) == script_ids(DATA)


def test_home_link_is_hidden_until_the_roles_say_ir_or_admin(client):
    html = client.get("/").text
    assert re.search(r'<p id="live-link" hidden><a href="/static/live-ir.html">', html), "hidden by default"
    main = _code(JS / "main.js")
    uses = re.findall(r'getElementById\("live-link"\)\.(\w+) = ([^;]+);', main)
    assert [u[0] for u in uses] == ["hidden"], "only `hidden` is ever set, once"
    expr = uses[0][1]
    assert "me.roles" in expr and '"IR"' in expr and '"Admin"' in expr and "Executive" not in expr
    assert main.count('"live-link"') == 1


# ----------------------------------------------------------------------------- Rai #95 F1-F8


def test_confidence_after_a_guard_swap_names_the_picked_block():
    ui = _code(JS / "ui.js")
    body = _function(ui, "confidenceText")
    assert "guardSwapped !== true" in body and "· for ${pickedId}" in body
    for name in ("ask.js", "live-ir.js"):
        code = _code(JS / name)
        assert "`Confidence " not in code, f"{name} must use the shared confidenceText"
        assert re.search(r"confidenceText\([^)]*(guard_swapped|swapped)[^)]*picked_block_id\)", code), name
    swap = _function(ui, "guardSwapLabel")
    assert "AI picker chose" in swap and "not for this answer" in swap


def test_the_proposal_label_discloses_how_the_block_was_picked():
    body = _function(_code(JS / "live-ir.js"), "renderProposal")
    assert re.search(r'disclosure\(\s*"Podium proposal",', body), "Podium proposal is a tap-to-show label"
    assert "An AI model picked this from the approved answers." in body
    assert "No AI model was used." in body and "word for word" in body
    assert "IR rule · ${r.rule_id}" in body and "Deterministic" not in body


def test_abstain_explains_itself_and_does_not_present_near_misses_as_matches():
    code = _code(JS / "live-ir.js")
    proposal = _function(code, "renderProposal")
    abstain = proposal.split("if (r.abstained || !r.match)", 1)[1].split("return box;", 1)[0]
    assert '"No approved answer — IR alerted"' in abstain and "ABSTAIN_HINT" in abstain
    alts = _function(code, "renderAlternatives")
    assert re.search(
        r'abstained \? "Closest approved answers \(not proposed\):" : "Other approved answers:"', alts
    )


def test_ipad_banner_and_reminders_are_announced_and_labelled():
    html = _read(STATIC / "live-exec.html")
    assert re.search(r'<p id="proposal-text"[^>]*role="status"[^>]*aria-live="polite"', html), (
        "F5 live region"
    )
    wrap = re.search(r'<section id="cards-wrap"[^>]*>(.*?)</section>', html, flags=re.S)
    assert 'aria-labelledby="cards-h"' in wrap.group(0)
    assert re.search(r'<h2 id="cards-h">Reminders from IR</h2>', wrap.group(1)), "F6 visible heading"
    code = _code(JS / "live-exec.js")
    assert 'el("h3", {}, card.title)' in _function(code, "renderCards"), "card titles sit under the h2"


def test_ipad_access_errors_tell_a_network_fault_from_a_missing_role():
    body = _function(_code(JS / "live-exec.js"), "checkAccess")
    net = body.index("me.status === 0 || me.status >= 500")
    role = body.index("LIVE_ROLES.includes")
    assert net < role, "check reachability before blaming the account"
    assert "Could not reach Podium. Check the connection, then reload." in body
    assert "Your account doesn't have access to the Executive view. Ask IR to check your access." in body
    assert "Sign in again" not in body


def test_a_late_confirm_reply_never_writes_onto_a_newer_banner():
    # Lead #95 F1: the next proposal's session.state can arrive before the confirm POST resolves. A reply
    # for the old banner must be dropped, or the Executive reads "Confirmed" under an unconfirmed proposal.
    code = _code(JS / "live-exec.js")
    banner = _function(code, "renderBanner")
    assert re.search(r"state\.bannerToken(\s*\+=\s*1|\+\+)", banner), (
        "a new or hidden banner gets a new token"
    )
    body = _function(code, "confirm")
    sent = body.index("await liveFetch(")
    assert re.search(r"const (\w+) = state\.bannerToken;", body[:sent]), "the token is taken before sending"
    token = re.search(r"const (\w+) = state\.bannerToken;", body[:sent]).group(1)
    after = body[sent:]
    guard = re.search(rf"if \({token} !== state\.bannerToken\) return;", after)
    assert guard, "the reply is checked against the banner it was sent for"
    writes = [m.start() for m in re.finditer(r'\$\("proposal-msg"\)\.textContent\s*=', after)]
    assert writes and all(w > guard.start() for w in writes), "every status write after the reply is guarded"
    assert "Confirmed. Loading the approved answer…" in after


def test_the_ipad_switches_sessions_on_hashchange_without_old_frames():
    # Lead #95 F2: a new #session= link in an open tab drops the old socket and state, then joins the new one.
    code = _code(JS / "live-exec.js")
    assert re.search(r'window\.addEventListener\("hashchange", join\)', code)
    join = _function(code, "join")
    leave = _function(code, "leave")
    assert join.index("leave()") < join.index("new LiveSocket("), "the old session is torn down first"
    assert "sessionFromHash()" in join
    assert re.search(r"state\.socket\.stop\(\)", leave), "the previous connection is closed"
    for reset in (
        "state.awaiting = null",
        "clearAnswer()",
        "clearCards()",
        "state.acked.clear()",
        "renderBanner()",
    ):
        assert reset in leave, reset
    # An in-flight block fetch from the old session cannot paint, even if the new one reuses its display_id.
    assert "state.sessionId === sessionId" in _function(code, "loadBlock")


def test_disclosure_glyph_is_hidden_from_screen_readers():
    body = _function(_code(JS / "ui.js"), "disclosure")
    assert re.search(r'(\w+)\.setAttribute\("aria-hidden", "true"\);\s*button\.append\(\1\)', body)
    css = _read(STATIC / "css" / "disclosure.css")
    assert not re.search(r"button\.disclosure-toggle(\[[^\]]*\])?::after", css), (
        "no glyph in the button's own text"
    )
    assert ".disclosure-glyph::after" in css


# The lab quotes these strings (guardrail 20); each must still be what the pages show.
LAB_STRINGS = {
    "live-ir.js": [
        "No approved answer — IR alerted",
        "Closest approved answers (not proposed)",
        "Use Override… to choose one, or answer without",
    ],
    "live-exec.js": [
        "Connection lost. The answer below may be out of date. Reconnecting…",
        "This live session isn't available. It may have ended. Ask IR for a new link.",
        "Podium proposal ready",
    ],
    "live-exec.html": ["Reminders from IR"],
    "ui.js": ["Weak retrieval match · check before confirming", "Swapped by guard · picked"],
}


@pytest.mark.parametrize(("source", "text"), [(s, t) for s, ts in LAB_STRINGS.items() for t in ts])
def test_lab_quotes_the_strings_the_pages_show(source, text):
    lab = " ".join(_read(ROOT / "HANDS_ON_LAB.md").split())
    assert text in lab, f"HANDS_ON_LAB.md no longer quotes {text!r}"
    path = STATIC / source if source.endswith(".html") else JS / source
    assert text in _read(path), f"{source} no longer shows {text!r}"
