"""Úvodní dotazník: struktura otázek, náhled plánu, použití, přeskočení a vrácení."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from domovnik.api import deps
from domovnik.api.deps import RequestCtx
from domovnik.services import onboarding as onboarding_service

router = APIRouter(prefix="/onboarding", tags=["onboarding"])

Scope = Literal["household", "user"]


class AnswersIn(BaseModel):
    scope: Scope
    answers: dict[str, list[str]] = Field(default_factory=dict)


class ApplyIn(AnswersIn):
    skip: list[str] = Field(default_factory=list, max_length=500)


class SkipIn(BaseModel):
    scope: Scope


def _is_admin(rc: RequestCtx) -> bool:
    # scope „admin“, ne role: token admina s užšími právy domácí část měnit nesmí
    return rc.principal.has("admin")


@router.get("")
def get_onboarding(rc: RequestCtx = Depends(deps.read)) -> dict[str, Any]:
    """Otázky dotazníku a stav (co už je vyplněno, co se má ještě nabídnout)."""
    return {
        "version": onboarding_service.QUESTIONNAIRE_VERSION,
        "questions": onboarding_service.questionnaire(),
        "status": onboarding_service.status(rc.db, user_id=rc.user_id),
    }


@router.post("/preview")
def preview_onboarding(body: AnswersIn, rc: RequestCtx = Depends(deps.read)) -> dict[str, Any]:
    """Co by se podle odpovědí nastavilo. Nic nemění."""
    return onboarding_service.preview(
        rc.db, user_id=rc.user_id, is_admin=_is_admin(rc), scope=body.scope, answers=body.answers
    )


@router.post("/apply")
def apply_onboarding(body: ApplyIn, rc: RequestCtx = Depends(deps.read)) -> dict[str, Any]:
    """Použije plán (kromě položek ve `skip`). Kostra domu vznikne jako balíček změn."""
    result = onboarding_service.apply(
        rc.db,
        rc.ctx,
        user_id=rc.user_id,
        is_admin=_is_admin(rc),
        scope=body.scope,
        answers=body.answers,
        skip=set(body.skip),
    )
    rc.commit()
    return result


@router.post("/skip", status_code=204)
def skip_onboarding(body: SkipIn, rc: RequestCtx = Depends(deps.read)) -> None:
    onboarding_service.skip_questionnaire(
        rc.db, rc.ctx, user_id=rc.user_id, is_admin=_is_admin(rc), scope=body.scope
    )
    rc.commit()


@router.post("/{response_id}/revert", status_code=204)
def revert_onboarding(response_id: uuid.UUID, rc: RequestCtx = Depends(deps.read)) -> None:
    """Vrátí nastavení a znalosti z daného použití dotazníku (strukturu vrací balíček změn)."""
    onboarding_service.revert(
        rc.db, rc.ctx, response_id, user_id=rc.user_id, is_admin=_is_admin(rc)
    )
    rc.commit()
