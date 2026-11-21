"""Azure adapter stubs. Real implementations land in M3 (M5 for voice).

Do NOT import Azure SDKs at module level: mock mode and `/healthz` must work without them being imported.
Import them inside methods/constructors of the real implementations. Each external call must use
`app.resilience.retry_call` / `aretry_call` (timeout, at most 2 jittered retries, OTel span), authenticate
with `DefaultAzureCredential` only, and never log tokens, audio or internal text.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence

from app.config import Settings
from app.models import (
    CoachTip,
    KeyPoint,
    PointVerdict,
    VoiceEvent,
)


def _m3(what: str) -> NotImplementedError:
    return NotImplementedError(f"M3: Azure {what} adapter is not implemented yet")


class AzureGrader:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def grade(self, key_points: Sequence[KeyPoint], answer_text: str) -> list[PointVerdict]:
        raise NotImplementedError("M4: Azure grader adapter is not implemented yet")


class AzureCoach:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def coach(self, block_id: str, verdicts: Sequence[PointVerdict]) -> list[CoachTip]:
        raise NotImplementedError("M4: Azure coach adapter is not implemented yet")


class AzureKeyPointExtractor:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def extract(self, block_id: str, answer_bullets: Sequence[str]) -> list[KeyPoint]:
        raise _m3("key-point extraction")


class AzureVoiceSession:
    async def start(self, persona_id: str) -> None:
        raise NotImplementedError("M5: Azure voice adapter is not implemented yet")

    async def send_audio(self, pcm16_24khz_mono: bytes) -> None:
        raise NotImplementedError("M5: Azure voice adapter is not implemented yet")

    async def send_text(self, text: str) -> None:
        raise NotImplementedError("M5: Azure voice adapter is not implemented yet")

    async def events(self) -> AsyncIterator[VoiceEvent]:
        raise NotImplementedError("M5: Azure voice adapter is not implemented yet")
        yield  # pragma: no cover

    async def close(self) -> None:
        return None


class AzureVoiceProvider:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def open_session(self) -> AzureVoiceSession:
        return AzureVoiceSession()
