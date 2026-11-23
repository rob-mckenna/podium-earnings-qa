"""Audio upload allow-list shared by the transcribe endpoint and the transcription adapter.

Browsers report MediaRecorder types with codec parameters (`audio/webm;codecs=opus`), so only the base type is
compared, case-insensitively. Each allowed type maps to the file extension sent to the transcription model.
"""

from __future__ import annotations

AUDIO_EXTENSIONS: dict[str, str] = {
    "audio/webm": "webm",
    "audio/mp4": "mp4",
    "audio/ogg": "ogg",
    "audio/mpeg": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
}


def audio_base_type(content_type: str | None) -> str | None:
    """The allow-listed base type of a Content-Type header, or None when it is not allowed."""
    base = (content_type or "").split(";", 1)[0].strip().lower()
    return base if base in AUDIO_EXTENSIONS else None
