"""Scripted transcript input for the live pipeline (`data/live_simulation_script.json`, §3.7).

Each segment becomes cumulative per-word partials at the script's `pace_words_per_second` from `t_start_s`,
then its final at `t_end_s`. Offsets are script seconds; `speed` divides them into wall-clock seconds from
start.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCRIPT_FILE = "live_simulation_script.json"
_WORD = re.compile(r"\S+")


@dataclass(frozen=True)
class ScriptInput:
    kind: str  # "partial" | "final"
    at: float  # wall-clock seconds from the start of the run
    segment_id: str
    speaker_role: str
    speaker_id: str | None
    text: str
    t_start: float
    t_end: float | None = None
    markers: list[str] = field(default_factory=list)


def load_script(data_path: Path, script_id: str) -> dict[str, Any]:
    """The named script session plus the shared `speakers` map. Unknown IDs raise KeyError."""
    doc = json.loads((Path(data_path) / SCRIPT_FILE).read_text(encoding="utf-8"))
    for session in doc["sessions"]:
        if session["id"] == script_id:
            return {**session, "speakers": dict(doc.get("speakers") or {})}
    raise KeyError(script_id)


def script_ids(data_path: Path) -> list[str]:
    doc = json.loads((Path(data_path) / SCRIPT_FILE).read_text(encoding="utf-8"))
    return [s["id"] for s in doc["sessions"]]


def script_inputs(script: dict[str, Any], speed: int = 1) -> list[ScriptInput]:
    pace = float(script.get("pace_words_per_second") or 2.5)
    out: list[tuple[float, int, ScriptInput]] = []
    order = 0
    for segment in script["segments"]:
        segment_id = f"S-{segment['seq']}"
        start, end, text = float(segment["t_start_s"]), float(segment["t_end_s"]), segment["text"]
        common = {
            "segment_id": segment_id,
            "speaker_role": segment["speaker_role"],
            "speaker_id": segment.get("speaker_id"),
            "t_start": segment["t_start_s"],
        }
        words = list(_WORD.finditer(text))
        for i, word in enumerate(words[:-1], start=1):
            t = start + i / pace
            if t >= end:
                break
            order += 1
            out.append(
                (t / speed, order, ScriptInput("partial", t / speed, text=text[: word.end()], **common))
            )
        order += 1
        final = ScriptInput(
            "final",
            end / speed,
            text=text,
            t_end=segment["t_end_s"],
            markers=list(segment.get("markers") or []),
            **common,
        )
        out.append((end / speed, order, final))
    out.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in out]
