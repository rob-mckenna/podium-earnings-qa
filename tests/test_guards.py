import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".venv", ".git", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache", "infra"}
# Squad CLI scaffolding (e.g. .squad/templates/package.json) is developer tooling, not part of the app.
TOOLING_DIRS = {".squad", ".copilot", ".github"}


def _walk(base: Path):
    for p in base.rglob("*"):
        parts = set(p.relative_to(base).parts)
        if not (SKIP_DIRS | TOOLING_DIRS) & parts:
            yield p


def _node_modules_dirs(base: Path):
    return [p for p in base.rglob("node_modules") if not {".venv", ".git"} & set(p.relative_to(base).parts)]


def test_no_npm_artifacts_in_repo():
    names = {p.name for p in _walk(ROOT)}
    banned = {"package.json", "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml"}
    assert not names & banned
    assert not _node_modules_dirs(ROOT)
    assert not (ROOT / "app" / "static" / "vendor").exists()


def test_static_has_no_remote_scripts_or_npm_commands():
    remote_script = re.compile(r"<script[^>]+src\s*=\s*[\"']?\s*(https?:)?//", re.IGNORECASE)
    for p in (ROOT / "app" / "static").rglob("*"):
        if p.suffix in {".html", ".js", ".css"}:
            text = p.read_text(encoding="utf-8")
            assert not remote_script.search(text), p
            assert "npm " not in text and "npx " not in text, p


def test_requirements_are_exactly_pinned():
    for name in ("requirements.txt", "requirements-dev.txt"):
        for line in (ROOT / name).read_text().splitlines():
            line = line.strip()
            if line and not line.startswith(("#", "-r")):
                assert re.fullmatch(r"[A-Za-z0-9_.\-]+(\[[a-z,]+\])?==[0-9][\w.]*", line), line
