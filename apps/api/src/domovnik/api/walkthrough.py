"""Obchůzka: postup plnění databáze po místnostech."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from domovnik.api import deps
from domovnik.api.deps import RequestCtx
from domovnik.services import walkthrough as walkthrough_service

router = APIRouter(prefix="/walkthrough", tags=["walkthrough"])


class MarkIn(BaseModel):
    state: Literal["done", "skipped", "todo"]


@router.get("")
def get_overview(rc: RequestCtx = Depends(deps.read)) -> dict[str, Any]:
    """Místnosti s postupem (kolik zastávek je hotových / přeskočených)."""
    return walkthrough_service.overview(rc.db)


@router.get("/{location_id}")
def get_room(location_id: uuid.UUID, rc: RequestCtx = Depends(deps.read)) -> dict[str, Any]:
    """Zastávky jedné místnosti: ona sama a všechna umístění pod ní."""
    return walkthrough_service.room(rc.db, location_id)


@router.put("/{location_id}")
def put_mark(
    location_id: uuid.UUID, body: MarkIn, rc: RequestCtx = Depends(deps.write)
) -> dict[str, Any]:
    """Označí zastávku: `done`, `skipped`, nebo `todo` (značku zruší)."""
    result = walkthrough_service.mark(
        rc.db, rc.ctx, location_id, None if body.state == "todo" else body.state
    )
    rc.commit()
    return result
