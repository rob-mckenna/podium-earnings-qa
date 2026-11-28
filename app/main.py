"""FastAPI application. Start with `uvicorn app.main:app`."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.adapters.factory import build_adapters
from app.auth import (
    MOCK_ROLE_COOKIE,
    Principal,
    get_principal,
    require_roles,
)
from app.collateral_api import REPO_ROOT
from app.collateral_api import router as collateral_router
from app.config import ROLES, Settings, get_settings
from app.diag import ReadinessCache, network_report
from app.eval.api import EvalService
from app.eval.api import router as eval_router
from app.ingest.pipeline import ingest_collateral
from app.live.api import router as live_router
from app.live.transport import close_all as close_live
from app.practice.api import router as practice_router
from app.practice.flashcards import router as flashcards_router
from app.rehearsal.api import router as rehearsal_router
from app.retention import run_retention
from app.security_headers import security_headers
from app.telemetry import configure_telemetry

STATIC_DIR = Path(__file__).resolve().parent / "static"


class MockRoleRequest(BaseModel):
    role: str


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_telemetry(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Reads app.state.adapters on each run, so a store swapped in after create_app is the one purged.
        task = asyncio.create_task(
            run_retention(lambda: app.state.adapters.store, settings.attempt_retention_days)
        )
        app.state.eval.schedule_recovery()  # M7 S5: runs left unfinished by a previous process
        try:
            yield
        finally:
            await asyncio.to_thread(app.state.eval.shutdown)
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            await close_live(app.state.live)

    app = FastAPI(title="Podium", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.settings = settings
    app.state.adapters = build_adapters(settings)
    app.state.rehearsals = {}
    app.state.live = {}
    app.state.eval_store = None  # built on first use (app/eval/api.py); tests may swap one in
    app.state.eval = EvalService(app)

    @app.middleware("http")
    async def api_no_store(request: Request, call_next):
        """Role-dependent API responses (internal notes, page images, Ask results) must never be cached."""
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "private, no-store")
        return response

    def _security_headers(request: Request) -> dict[str, str]:
        return security_headers(
            request.headers.get("host"), settings.csp_report_only, settings.website_hostname
        )

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        for name, value in _security_headers(request).items():
            response.headers.setdefault(name, value)
        return response

    @app.exception_handler(Exception)
    async def unhandled_error(request: Request, exc: Exception) -> PlainTextResponse:
        """ServerErrorMiddleware runs outside `add_security_headers`, so 500s get the headers here."""
        return PlainTextResponse("Internal Server Error", status_code=500, headers=_security_headers(request))

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    readiness_cache = ReadinessCache()

    @app.get("/readyz")
    def readyz(response: Response, _: Principal = Depends(require_roles("Admin", "IR"))) -> dict:
        report = readiness_cache.get(app.state.adapters, settings)
        if report["status"] != "ready":
            response.status_code = 503
        return report

    @app.get("/api/diag/network")
    def diag_network(_: Principal = Depends(require_roles("Admin"))) -> dict:
        return network_report(settings)

    @app.get("/api/me")
    def me(principal: Principal = Depends(get_principal)) -> dict:
        return {"name": principal.name, "oid": principal.oid, "roles": list(principal.roles)}

    if settings.mock_auth_active:

        @app.get("/api/mock/role")
        def get_mock_role(principal: Principal = Depends(get_principal)) -> dict:
            return {"role": principal.roles[0], "available": list(ROLES)}

        @app.post("/api/mock/role")
        def set_mock_role(body: MockRoleRequest, response: Response) -> dict:
            if body.role not in ROLES:
                raise HTTPException(status_code=422, detail="unknown role")
            response.set_cookie(MOCK_ROLE_COOKIE, body.role, httponly=True, samesite="lax", path="/")
            return {"role": body.role}

    @app.get("/api/admin/ping")
    def admin_ping(_: Principal = Depends(require_roles("Admin"))) -> dict[str, str]:
        """Smoke-test route for server-side role enforcement; real Admin routes arrive with M1/M3."""
        return {"status": "ok"}

    app.include_router(collateral_router)
    app.include_router(practice_router)
    app.include_router(flashcards_router)
    app.include_router(rehearsal_router)
    app.include_router(live_router)
    app.include_router(eval_router)

    if settings.ingest_on_startup and settings.mock_azure:
        path = Path(settings.collateral_pdf)
        path = path if path.is_absolute() else REPO_ROOT / path
        ingest_collateral(path.read_bytes(), path.name, app.state.adapters, settings)

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app


app = create_app()
