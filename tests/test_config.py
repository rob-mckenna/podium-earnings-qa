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


@pytest.mark.parametrize(
    ("raw", "value"), [("low", "low"), ("MEDIUM", "medium"), (" high ", "high"), ("", "")]
)
def test_pick_reasoning_effort_accepts_low_medium_high_or_empty(monkeypatch, raw, value):
    monkeypatch.setenv("PICK_REASONING_EFFORT", raw)
    assert Settings(_env_file=None, mock_azure=True).pick_reasoning_effort == value


def test_pick_reasoning_effort_unset_sends_nothing(monkeypatch):
    monkeypatch.delenv("PICK_REASONING_EFFORT", raising=False)
    assert Settings(_env_file=None, mock_azure=True).pick_reasoning_effort == ""


@pytest.mark.parametrize("raw", ["none", "minimal", "xhigh", "max", "fast"])
def test_pick_reasoning_effort_rejects_other_values_at_load(monkeypatch, raw):
    """'none' gave confident wrong picks in the M6 A/B; only low, medium, high or empty load."""
    monkeypatch.setenv("PICK_REASONING_EFFORT", raw)
    with pytest.raises(ValidationError, match="PICK_REASONING_EFFORT must be low, medium, high or empty"):
        Settings(_env_file=None, mock_azure=True)


def test_pick_reasoning_effort_matches_across_section_8_terraform_and_env_example():
    import re

    from app.config import REPO_ROOT

    bootstrap = (REPO_ROOT / "SQUAD_BOOTSTRAP.md").read_text(encoding="utf-8")
    app_tf = (REPO_ROOT / "infra" / "app.tf").read_text(encoding="utf-8")
    env = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    # low is suspended (Rob, M6; E-114 confident wrong with low in the 7-run check): every source sends nothing.
    assert re.search(r'^\| `PICK_REASONING_EFFORT` \| `""` \|', bootstrap, flags=re.M)
    assert re.search(r'^\s*PICK_REASONING_EFFORT\s*=\s*""\s*$', app_tf, flags=re.M)
    assert re.search(r"^PICK_REASONING_EFFORT=$", env, flags=re.M)


def test_live_speculative_part0_is_off_by_default(monkeypatch):
    monkeypatch.delenv("LIVE_SPECULATIVE_PART0", raising=False)
    assert Settings(_env_file=None, mock_azure=True).live_speculative_part0 is False


def test_live_speculative_part0_is_off_across_section_8_terraform_and_env_example():
    import re

    from app.config import REPO_ROOT

    bootstrap = (REPO_ROOT / "SQUAD_BOOTSTRAP.md").read_text(encoding="utf-8")
    app_tf = (REPO_ROOT / "infra" / "app.tf").read_text(encoding="utf-8")
    env = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert re.search(r"^\| `LIVE_SPECULATIVE_PART0` \| `false` \|", bootstrap, flags=re.M)
    assert re.search(r'^\s*LIVE_SPECULATIVE_PART0\s*=\s*"false"\s*$', app_tf, flags=re.M)
    assert re.search(r"^LIVE_SPECULATIVE_PART0=false$", env, flags=re.M)


def test_topic_carry_part0_is_on_across_defaults_section_8_terraform_and_env_example(monkeypatch):
    import re

    from app.config import REPO_ROOT

    monkeypatch.delenv("TOPIC_CARRY_PART0", raising=False)
    assert Settings(_env_file=None, mock_azure=True).topic_carry_part0 is True
    bootstrap = (REPO_ROOT / "SQUAD_BOOTSTRAP.md").read_text(encoding="utf-8")
    app_tf = (REPO_ROOT / "infra" / "app.tf").read_text(encoding="utf-8")
    env = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert re.search(r"^\| `TOPIC_CARRY_PART0` \| `true` \|", bootstrap, flags=re.M)
    assert re.search(r'^\s*TOPIC_CARRY_PART0\s*=\s*"true"\s*$', app_tf, flags=re.M)
    assert re.search(r"^TOPIC_CARRY_PART0=true$", env, flags=re.M)


def test_invalid_threshold_rejected():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, mock_azure=True, match_confidence_threshold=1.5)
