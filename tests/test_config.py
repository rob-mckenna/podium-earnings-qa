import pytest
from pydantic import ValidationError

from app.config import Settings


def test_defaults_match_spec(monkeypatch):
    monkeypatch.delenv("AUTH_MODE")
    monkeypatch.delenv("MOCK_ROLE")
    s = Settings(_env_file=None, mock_azure=True)
    assert s.match_confidence_threshold == 0.70
    assert s.candidate_top_k == 5
    assert s.page_image_dpi == 110
    assert s.retriever == "search"
    assert s.embedding_dimensions == 1536
    assert s.auth_mode == "easyauth"
    assert s.search_index == "podium-collateral"
    assert s.otel_service_name == "podium"


def test_mock_auth_rejected_without_mock_azure():
    with pytest.raises(ValidationError, match="AUTH_MODE=mock"):
        Settings(_env_file=None, auth_mode="mock", mock_azure=False)


def test_mock_auth_rejected_from_environment(monkeypatch):
    monkeypatch.setenv("MOCK_AZURE", "false")
    monkeypatch.setenv("AUTH_MODE", "mock")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_env_overrides(monkeypatch):
    monkeypatch.setenv("MATCH_CONFIDENCE_THRESHOLD", "0.8")
    monkeypatch.setenv("CANDIDATE_TOP_K", "3")
    s = Settings(_env_file=None)
    assert (s.match_confidence_threshold, s.candidate_top_k) == (0.8, 3)


def test_invalid_threshold_rejected():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, mock_azure=True, match_confidence_threshold=1.5)
