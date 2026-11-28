"""Vstupní bod FastAPI aplikace."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response, status
from fastapi.responses import JSONResponse

from domovnik import __version__
from domovnik.ai.providers.base import NotConfigured, ProviderError, RateLimited
from domovnik.api import (
    ai,
    auth,
    capture,
    catalog,
    dataio,
    files,
    inventory,
    items,
    knowledge,
    labels,
    onboarding,
    photos,
    system,
    walkthrough,
)
from domovnik.config import get_settings
from domovnik.db import check_database
from domovnik.errors import DomainError


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    get_settings().check_production()
    yield


app = FastAPI(
    lifespan=lifespan,
    title="Domovník API",
    version=__version__,
    description="Domácí inventář s AI asistentem. Autentizace: cookie relace (web) nebo "
    "`Authorization: Bearer dmv_…` (API tokeny).",
)


@app.middleware("http")
async def request_context(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    request.state.request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response


@app.exception_handler(DomainError)
async def domain_error_handler(_: Request, exc: DomainError) -> JSONResponse:
    """RFC 9457 problem+json."""
    return JSONResponse(
        status_code=exc.status,
        media_type="application/problem+json",
        content={
            "type": f"urn:domovnik:error:{exc.code}",
            "title": exc.code,
            "status": exc.status,
            "detail": exc.message,
            **exc.extra,
        },
    )


@app.exception_handler(ProviderError)
async def provider_error_handler(_: Request, exc: ProviderError) -> JSONResponse:
    """Chyby poskytovatele AI: nenastaveno / limit / výpadek."""
    status_code = 429 if isinstance(exc, RateLimited) else 503
    code = "ai_not_configured" if isinstance(exc, NotConfigured) else "ai_unavailable"
    return JSONResponse(
        status_code=status_code,
        media_type="application/problem+json",
        content={
            "type": f"urn:domovnik:error:{code}",
            "title": code,
            "status": status_code,
            "detail": str(exc),
        },
    )


@app.get("/api/v1/health", tags=["system"])
def health() -> dict[str, str]:
    """Liveness: aplikace běží (bez kontroly databáze)."""
    return {"status": "ok", "version": __version__}


@app.get("/api/v1/health/ready", tags=["system"])
def ready(response: Response) -> dict[str, str]:
    """Readiness: aplikace + databáze dostupné."""
    ok = check_database(get_settings().database_url)
    if not ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "ok" if ok else "unavailable", "database": "ok" if ok else "unavailable"}


for module in (
    auth,
    catalog,
    items,
    files,
    system,
    ai,
    photos,
    dataio,
    inventory,
    labels,
    knowledge,
    onboarding,
    walkthrough,
    capture,
):
    app.include_router(module.router, prefix="/api/v1")
