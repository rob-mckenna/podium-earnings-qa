"""Analyst personas (data/analyst_personas.json): seeded into PostgreSQL; mock mode may read the file."""

from __future__ import annotations

import json
from typing import Any

from app.config import Settings

PUBLIC_FIELDS = ("id", "name", "firm", "style", "description", "focus_sections", "voice_hint")


def load_personas(store: Any, settings: Settings) -> list[dict[str, Any]]:
    rows = store.list_reference("analyst_persona")
    if not rows and settings.mock_azure:
        rows = json.loads((settings.data_path / "analyst_personas.json").read_text(encoding="utf-8"))
    return sorted(rows, key=lambda p: p["id"])


def load_persona(store: Any, settings: Settings, persona_id: str) -> dict[str, Any] | None:
    return next((p for p in load_personas(store, settings) if p["id"] == persona_id), None)


def public_persona(persona: dict[str, Any]) -> dict[str, Any]:
    return {k: persona[k] for k in PUBLIC_FIELDS if k in persona}
