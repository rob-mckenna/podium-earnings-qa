"""Collateral API (SQUAD_BOOTSTRAP.md section 7).

Roles are enforced server side. The page-image variant is chosen from the authenticated principal: an
Executive can only ever receive the `redacted` variant, and internal notes are returned to IR/Admin only.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from app.auth import Principal, require_roles
from app.index_sync import IndexSyncError
from app.ingest.chunker import IngestError
from app.ingest.pipeline import ingest_collateral
from app.seed import ensure_schema, seed

BLOCK_KINDS = ("focus_question", "redirect", "if_pressed", "placemat")
REPO_ROOT = Path(__file__).resolve().parent.parent
_NO_STORE = {"Cache-Control": "private, no-store"}

router = APIRouter()
_any_role = require_roles("Executive", "IR", "Admin")
_ir_admin = require_roles("IR", "Admin")
_admin = require_roles("Admin")


def _can_see_internal(principal: Principal) -> bool:
    return bool({"IR", "Admin"} & set(principal.roles))


def _store(request: Request):
    return request.app.state.adapters.store


def _document_or_404(store, document_id: int) -> dict[str, Any]:
    for doc in store.list_documents():
        if doc["id"] == document_id:
            return doc
    raise HTTPException(status_code=404, detail="document not found")


def _public_document(store, doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": doc["id"],
        "filename": doc["filename"],
        "sha256": doc["sha256"],
        "version": doc["version"],
        "page_count": doc["page_count"],
        "internal_detection": doc["internal_detection"],
        "pages": store.list_pages(doc["id"]),
    }


@router.get("/api/documents")
def list_documents(request: Request, _: Principal = Depends(_any_role)) -> list[dict[str, Any]]:
    store = _store(request)
    return [_public_document(store, d) for d in store.list_documents()]


@router.get("/api/documents/{document_id}/pages/{page_number}.png")
def get_page(
    request: Request,
    document_id: int,
    page_number: int,
    variant: Literal["full", "redacted"] | None = None,
    principal: Principal = Depends(_any_role),
) -> Response:
    internal_ok = _can_see_internal(principal)
    if variant == "full" and not internal_ok:
        raise HTTPException(status_code=403, detail="the full variant is not available for this role")
    chosen = variant or ("full" if internal_ok else "redacted")
    store = _store(request)
    _document_or_404(store, document_id)
    image = store.get_page_image(document_id, page_number, chosen)
    if image is None:
        raise HTTPException(status_code=404, detail="page not found")
    return Response(
        content=image["png"], media_type="image/png", headers={**_NO_STORE, "X-Page-Variant": chosen}
    )


@router.get("/api/documents/{document_id}/pdf")
def get_pdf(request: Request, document_id: int, _: Principal = Depends(_ir_admin)) -> Response:
    store = _store(request)
    _document_or_404(store, document_id)
    pdf = store.get_pdf(document_id)
    if pdf is None:
        raise HTTPException(status_code=404, detail="pdf not found")
    return Response(content=pdf, media_type="application/pdf", headers=_NO_STORE)


@router.get("/api/blocks")
def list_blocks(
    request: Request,
    section: str | None = None,
    executive_id: str | None = None,
    kind: str | None = Query(default=None),
    _: Principal = Depends(_any_role),
) -> list[dict[str, Any]]:
    if kind is not None and kind not in BLOCK_KINDS:
        raise HTTPException(status_code=422, detail=f"kind must be one of {', '.join(BLOCK_KINDS)}")
    return _store(request).list_blocks(section=section, executive_id=executive_id, kind=kind)


@router.get("/api/blocks/{block_id}")
def get_block(request: Request, block_id: str, principal: Principal = Depends(_any_role)) -> dict[str, Any]:
    store = _store(request)
    block = store.get_block(block_id, include_internal=_can_see_internal(principal))
    if block is None:
        raise HTTPException(status_code=404, detail="block not found")
    if block["parent_id"] is None and block["kind"] != "placemat":
        block["if_pressed"] = [
            {"block_id": c["id"], "trigger": c["trigger"]}
            for c in store.list_blocks(kind="if_pressed")
            if c["parent_id"] == block_id
        ]
    return block


@router.post("/api/admin/ingest")
def admin_ingest(request: Request, _: Principal = Depends(_admin)) -> dict[str, Any]:
    settings = request.app.state.settings
    path = Path(settings.collateral_pdf)
    if not path.is_absolute():
        path = REPO_ROOT / path
    if not path.is_file():
        raise HTTPException(status_code=404, detail="collateral PDF not found")
    adapters = request.app.state.adapters
    try:
        ensure_schema(adapters)
        report = ingest_collateral(path.read_bytes(), path.name, adapters, settings)
    except IngestError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except IndexSyncError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return report.to_dict()


@router.post("/api/admin/seed")
def admin_seed(request: Request, _: Principal = Depends(_admin)) -> dict[str, Any]:
    state = request.app.state
    try:
        counts = seed(state.adapters, state.settings)
    except IndexSyncError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    state.ir_rules = None  # reload the freshly seeded rules on the next Ask
    return counts
