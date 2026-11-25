"""M6 S5: static checks for the live IR console, the Executive iPad view and the #71 tap-to-show labels.

There is no JS harness (no npm, guardrail 11), so these tests pin the contract-relevant properties of the
served assets: CSP-safe markup, text-only rendering, and the Executive allow-list on the iPad page.
"""

import re
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"
JS = STATIC / "js"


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


def test_ir_console_copy_for_rai_review():
    code = _code(JS / "live-ir.js")
    assert '"Podium proposal"' in code
    assert '"No approved answer — IR alerted"' in code


def test_ir_console_sends_only_the_select_actions_the_contract_defines():
    code = _code(JS / "live-ir.js")
    assert set(re.findall(r'select\(q, p, "(\w+)"', code)) == {"confirm", "clear", "offline"}
    assert 'select(o.q, o.p, "override", o.blockId)' in code
    assert "role=ir" in code and "/reminders/" in code and "/show" in code
    assert "/turn" in code and "follow_up = true" in code
    assert "status === 429" in code


def test_home_links_the_console_for_ir_and_admin_only(client):
    html = client.get("/").text
    assert re.search(r'<p id="live-link" hidden><a href="/static/live-ir.html">', html)
    main = _code(JS / "main.js")
    assert 'getElementById("live-link").hidden = !me.roles.some((r) => r === "IR" || r === "Admin")' in main
