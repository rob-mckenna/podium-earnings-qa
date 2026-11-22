"""Voice provider factory: the mock persona in mock mode, otherwise the configured upstream adapter."""

from __future__ import annotations

from app.adapters.mock_store_speech import MockVoiceSession as EchoVoiceSession
from app.config import Settings
from app.models import VoiceConfig
from app.rehearsal.voice_gptlive import GptLiveVoiceSession
from app.rehearsal.voice_mock import MockVoiceSession
from app.rehearsal.voice_realtime import RealtimeVoiceSession


class RehearsalVoiceProvider:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def open_session(self, config: VoiceConfig | None = None):
        if config is None:  # legacy config-less call (M0 adapter tests): an echo session
            return EchoVoiceSession()
        if self._settings.mock_azure:
            return MockVoiceSession(config, config.tools)
        if config.provider == "gpt-live":
            return GptLiveVoiceSession(self._settings, config)
        return RealtimeVoiceSession(self._settings, config)
