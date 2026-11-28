import copy
import json
import os
from pathlib import Path

# Must run before `app.main` is imported anywhere: the module builds the default app at import time.
os.environ["MOCK_AZURE"] = "true"
os.environ["AUTH_MODE"] = "mock"
os.environ["MOCK_ROLE"] = "Executive"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


def make_settings(**overrides) -> Settings:
    values = {"mock_azure": True, "auth_mode": "mock", "mock_role": "Executive", **overrides}
    return Settings(_env_file=None, **values)


@pytest.fixture(autouse=True)
def _fresh_shared_openai_clients():
    """The shared OpenAI clients are process-wide; no test may reuse one built with another test's fakes."""
    from app.adapters import azure_common

    azure_common._shared_clients.clear()
    yield
    azure_common._shared_clients.clear()


@pytest.fixture
def settings() -> Settings:
    return make_settings()


@pytest.fixture
def client(settings) -> TestClient:
    return TestClient(create_app(settings))


DATA_DIR = Path(__file__).resolve().parent.parent / "data"
INTERNAL_MARKER = "[Internal]"


def _load(name: str):
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def layout_json() -> dict:
    """Pristine DI-shaped layout. Tests that mutate must use `copy.deepcopy`."""
    return _load("collateral_layout.json")


@pytest.fixture
def layout(layout_json) -> dict:
    return copy.deepcopy(layout_json)


@pytest.fixture(scope="session")
def reference() -> dict:
    """data/focus_questions.json: the reference output of ingestion."""
    return _load("focus_questions.json")


@pytest.fixture(scope="session")
def executives() -> list[dict]:
    return _load("executives.json")


@pytest.fixture(scope="session")
def pdf_bytes() -> bytes:
    return (DATA_DIR / "focus_questions.pdf").read_bytes()


@pytest.fixture(scope="session")
def internal_paragraphs(layout_json) -> list[dict]:
    """Test-side ground truth for internal-only paragraphs: the marker, independent of the code under test."""
    return [
        {
            "index": i,
            "text": p["content"][len(INTERNAL_MARKER) :].strip(),
            "page": p["boundingRegions"][0]["pageNumber"],
            "polygon": p["boundingRegions"][0]["polygon"],
        }
        for i, p in enumerate(layout_json["paragraphs"])
        if p["content"].startswith(INTERNAL_MARKER)
    ]


@pytest.fixture(scope="session")
def ingested():
    """(adapters, report) after one mock-mode ingestion of the synthetic PDF. Treat as read-only."""
    from app.adapters.factory import build_adapters
    from app.ingest.pipeline import ingest_collateral

    settings = make_settings()
    adapters = build_adapters(settings)
    report = ingest_collateral(
        (DATA_DIR / "focus_questions.pdf").read_bytes(), "focus_questions.pdf", adapters, settings
    )
    return adapters, report


@pytest.fixture(scope="session")
def ingested_settings() -> Settings:
    return make_settings()


def client_for(adapters, settings: Settings, role: str) -> TestClient:
    app = create_app(settings)
    app.state.adapters = adapters
    # Browsers always send Origin on a WebSocket handshake; the WebSocket guard requires it (app.ws_guard).
    return TestClient(app, headers={"X-Mock-Role": role, "Origin": "http://testserver"})


@pytest.fixture
def role_client(ingested, ingested_settings):
    adapters, _ = ingested
    return lambda role: client_for(adapters, ingested_settings, role)
