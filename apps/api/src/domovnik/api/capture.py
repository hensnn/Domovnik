"""Rychlý příjem: uložit fotku / text hned, zpracovat AI později, vyřídit při kontrole."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from domovnik.api import deps
from domovnik.api.deps import RequestCtx
from domovnik.errors import Forbidden
from domovnik.services import capture as capture_service
from domovnik.services import settings as settings_service

router = APIRouter(prefix="/captures", tags=["capture"])


class CaptureIn(BaseModel):
    kind: Literal["photo", "text"]
    file_id: uuid.UUID | None = None  # fotka se nejdřív nahraje přes POST /files
    text: str | None = Field(default=None, max_length=capture_service.MAX_TEXT)
    context_location_id: uuid.UUID | None = None


def _writer(rc: RequestCtx) -> RequestCtx:
    # zpracování volá AI a zakládá věci → potřeba obojí
    if not rc.principal.has("ai:chat"):
        raise Forbidden("Chybí oprávnění „ai:chat“.")
    return rc


@router.post("", status_code=201)
def create_capture(body: CaptureIn, rc: RequestCtx = Depends(deps.write)) -> dict[str, Any]:
    """Uloží záznam do fronty a (dle nastavení) spustí zpracování na pozadí."""
    _writer(rc)
    row = capture_service.create_capture(
        rc.db,
        rc.ctx,
        kind=body.kind,
        file_id=body.file_id,
        text=body.text,
        context_location_id=body.context_location_id,
    )
    auto = bool(settings_service.get_value(rc.db, "capture.auto_process"))
    out = capture_service.capture_out(rc.db, row)
    rc.commit()
    if auto:
        capture_service.start_background()
    return out


@router.get("")
def list_captures(
    status: list[str] | None = Query(default=None),
    everyone: bool = False,
    limit: int = Query(default=100, ge=1, le=200),
    rc: RequestCtx = Depends(deps.ai_chat),
) -> dict[str, Any]:
    """Fronta přihlášeného uživatele (admin s `everyone=true` vidí všechny) a počty podle stavu."""
    scope = None if (everyone and rc.is_admin) else rc.user_id
    items = capture_service.list_captures(
        rc.db, user_id=scope, statuses=tuple(status) if status else None, limit=limit
    )
    out = {
        "items": items,
        "counts": capture_service.counts(rc.db, user_id=scope),
        "running": capture_service.is_running(),
    }
    rc.commit()  # list může přepnout vyřízené záznamy na „hotovo“
    return out


@router.post("/process", status_code=202)
def process(rc: RequestCtx = Depends(deps.write)) -> dict[str, bool]:
    """Spustí zpracování fronty na pozadí (když už běží, nic se nestane)."""
    _writer(rc)
    return {"started": capture_service.start_background()}


class StatusIn(BaseModel):
    status: Literal["done", "discarded", "new"]


@router.post("/{capture_id}/status")
def set_status(
    capture_id: uuid.UUID, body: StatusIn, rc: RequestCtx = Depends(deps.write)
) -> dict[str, Any]:
    """Vyřídit (`done`), zahodit (`discarded`) nebo zkusit znovu po chybě (`new`)."""
    row = capture_service.set_status(
        rc.db, rc.ctx, capture_id, body.status, user_id=rc.user_id, is_admin=rc.is_admin
    )
    out = capture_service.capture_out(rc.db, row)
    rc.commit()
    return out
