"""Practice API: Ask and transcribe (SQUAD_BOOTSTRAP.md section 7). Answers are approved text by block ID."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from app.audio import AUDIO_EXTENSIONS, audio_base_type
from app.auth import Principal, require_roles
from app.retrieval.core import RetrievalCore, UnknownRetrieverError
from app.retrieval.rules import RulesNotSeeded, load_rules_from_store

MAX_AUDIO_BYTES = 10 * 1024 * 1024

router = APIRouter(prefix="/api/practice")
_any_role = require_roles("Executive", "IR", "Admin")
_GUARD_SWAP_ROLES = frozenset({"IR", "Admin"})


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=2000)
    context_block_id: str | None = Field(default=None, min_length=1, max_length=64)
    retriever: str | None = Field(default=None, pattern="^(search|pgvector)$")


def _core(request: Request) -> RetrievalCore:
    state = request.app.state
    rules = getattr(state, "ir_rules", None)
    if rules is None:
        try:
            rules = state.ir_rules = load_rules_from_store(
                state.adapters.store, state.settings.data_path, allow_files=state.settings.mock_azure
            )
        except RulesNotSeeded as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
    return RetrievalCore(state.adapters, state.settings, rules=rules)


def _for_role(payload: dict[str, Any], principal: Principal) -> dict[str, Any]:
    """#46/#65: the guard-swap and low-retrieval-support flags are for IR and Admin; everyone else gets the
    defaults (same shape, no data)."""
    if not _GUARD_SWAP_ROLES & set(principal.roles):
        for part in payload["parts"]:
            part["guard_swapped"], part["picked_block_id"] = False, None
            part["low_retrieval_support"] = False
    return payload


@router.post("/ask")
def ask(body: AskRequest, request: Request, principal: Principal = Depends(_any_role)) -> dict[str, Any]:
    if not body.question.strip():
        raise HTTPException(status_code=422, detail="question must not be blank")
    try:
        result = _core(request).ask(body.question, body.context_block_id, body.retriever)
    except UnknownRetrieverError as exc:
        raise HTTPException(status_code=422, detail="unknown retriever") from exc
    return _for_role(result.to_dict(), principal)


@router.post("/transcribe")
async def transcribe(request: Request, _principal=Depends(_any_role)) -> dict[str, str]:
    content_type = audio_base_type(request.headers.get("content-type"))
    if content_type is None:
        raise HTTPException(
            status_code=415, detail=f"send raw audio as one of: {', '.join(AUDIO_EXTENSIONS)}"
        )
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="audio too large")
    audio = b""
    async for chunk in request.stream():
        audio += chunk
        if len(audio) > MAX_AUDIO_BYTES:
            raise HTTPException(status_code=413, detail="audio too large")
    if not audio:
        raise HTTPException(status_code=422, detail="empty audio")
    try:
        text = await run_in_threadpool(request.app.state.adapters.transcriber.transcribe, audio, content_type)
    except Exception as exc:  # noqa: BLE001 - never expose upstream errors or internals
        raise HTTPException(status_code=503, detail="transcription is unavailable") from exc
    return {"text": text}
