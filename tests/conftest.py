import os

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


@pytest.fixture
def settings() -> Settings:
    return make_settings()


@pytest.fixture
def client(settings) -> TestClient:
    return TestClient(create_app(settings))
