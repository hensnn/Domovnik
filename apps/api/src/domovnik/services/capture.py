"""Rychlý příjem: zachyť teď, roztřiď později.

Jedno klepnutí uloží fotku nebo nadiktovaný text bez čekání na AI. Záznamy pak AI zpracuje
postupně v dávce – z fotky vznikne analýza ke kontrole nálezů, z textu návrh změn. Dávka
respektuje limity free tieru: minutový limit přečká, při denním skončí a zbytek nechá ve
frontě na příště.

Worker na pozadí v projektu zatím není, proto dávka běží ve vlákně API (stejně jako analýza
fotek). Proti souběhu ji chrání zámek a atomické zabrání záznamu v databázi; záznamy, které
zůstaly viset po restartu, se při dalším běhu vrátí do fronty.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from domovnik.ai import agent, changesets, vision
from domovnik.ai.providers.base import Provider, ProviderError, RateLimited
from domovnik.context import ActorContext, bind_context
from domovnik.db import get_sessionmaker
from domovnik.db.models import AiChangeSet, Capture, PhotoAnalysis, PhotoDetection, User
from domovnik.errors import Conflict, DomainError, Forbidden, ValidationFailed
from domovnik.services import files, locations
from domovnik.services.auth import ROLE_SCOPES
from domovnik.services.common import emit, flush, get_or_404

logger = logging.getLogger(__name__)

Kind = Literal["photo", "text"]
OPEN = ("new", "processing", "ready", "failed")  # ještě na uživatele / AI čeká
MAX_TEXT = 4000
STALE_AFTER = timedelta(minutes=10)
# balíček změn v těchto stavech už uživatel vyřídil
DECIDED_CHANGE_SETS = ("applied", "partially_applied", "rejected", "undone", "expired")


def create_capture(
    db: Session,
    ctx: ActorContext,
    *,
    kind: Kind,
    file_id: uuid.UUID | None = None,
    text: str | None = None,
    context_location_id: uuid.UUID | None = None,
) -> Capture:
    """Uloží záznam do fronty. Nic dalšího nedělá – zpracování je samostatný krok."""
    note = (text or "").strip()
    if len(note) > MAX_TEXT:
        raise ValidationFailed(f"Text je příliš dlouhý (max. {MAX_TEXT} znaků).")
    if kind == "photo":
        if file_id is None:
            raise ValidationFailed("U fotky chybí soubor.")
        if files.get_file(db, file_id).kind != "photo":
            raise ValidationFailed("Do příjmu lze vložit jen fotografii.")
    elif not note:
        raise ValidationFailed("Text záznamu je prázdný.")
    if context_location_id is not None:
        locations.get_location_out(db, context_location_id)  # 404, když neexistuje
    row = Capture(
        kind=kind,
        file_id=file_id if kind == "photo" else None,
        note=note or None,
        context_location_id=context_location_id,
        created_by=ctx.actor_id,
        created_at=datetime.now(UTC),
    )
    db.add(row)
    flush(db)
    emit(db, ctx, "capture.created", "capture", row.id, {"kind": kind})
    return row


def sync_done(db: Session) -> int:
    """Záznamy „ke kontrole“, které už uživatel vyřídil jinde, přepne na hotové.

    Fotka je vyřízená, když v její analýze nezbyl nerozhodnutý nález; text, když je jeho
    balíček změn potvrzený nebo zamítnutý.
    """
    pending = select(PhotoDetection.id).where(
        PhotoDetection.analysis_id == Capture.analysis_id, PhotoDetection.status == "pending"
    )
    photos = db.execute(
        update(Capture)
        .where(
            Capture.status == "ready",
            Capture.kind == "photo",
            Capture.analysis_id.is_not(None),
            ~pending.exists(),
        )
        .values(status="done")
    )
    decided = select(AiChangeSet.id).where(
        AiChangeSet.id == Capture.change_set_id, AiChangeSet.status.in_(DECIDED_CHANGE_SETS)
    )
    texts = db.execute(
        update(Capture)
        .where(Capture.status == "ready", Capture.kind == "text", decided.exists())
        .values(status="done")
    )
    return int(photos.rowcount or 0) + int(texts.rowcount or 0)  # type: ignore[attr-defined]


def capture_out(db: Session, row: Capture) -> dict[str, Any]:
    names = (
        locations.location_full_names(db, [row.context_location_id])
        if row.context_location_id
        else {}
    )
    cs = db.get(AiChangeSet, row.change_set_id) if row.change_set_id else None
    return {
        "id": str(row.id),
        "kind": row.kind,
        "status": row.status,
        "text": row.note,
        "file_id": str(row.file_id) if row.file_id else None,
        "context_location": (
            {"id": str(row.context_location_id), "full_name": names.get(row.context_location_id)}
            if row.context_location_id
            else None
        ),
        "analysis_id": str(row.analysis_id) if row.analysis_id else None,
        "change_set": changesets.describe_change_set(db, cs) if cs else None,
        "conversation_id": str(row.conversation_id) if row.conversation_id else None,
        "reply": (row.result or {}).get("reply"),
        "questions": (row.result or {}).get("questions") or [],
        "error": row.error,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "processed_at": row.processed_at.isoformat() if row.processed_at else None,
    }


def list_captures(
    db: Session,
    *,
    user_id: uuid.UUID | None = None,
    statuses: tuple[str, ...] | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Fronta od nejnovějšího; ``user_id=None`` = záznamy všech (admin)."""
    sync_done(db)
    stmt = select(Capture).order_by(Capture.created_at.desc(), Capture.id).limit(limit)
    if user_id is not None:
        stmt = stmt.where(Capture.created_by == user_id)
    if statuses:
        stmt = stmt.where(Capture.status.in_(statuses))
    return [capture_out(db, row) for row in db.execute(stmt).scalars()]


def counts(db: Session, *, user_id: uuid.UUID | None = None) -> dict[str, int]:
    stmt = select(Capture.status, func.count()).group_by(Capture.status)
    if user_id is not None:
        stmt = stmt.where(Capture.created_by == user_id)
    found = {status: int(n) for status, n in db.execute(stmt).all()}
    return {s: found.get(s, 0) for s in ("new", "processing", "ready", "failed")}


def _owned(db: Session, capture_id: uuid.UUID, *, user_id: uuid.UUID, is_admin: bool) -> Capture:
    row = get_or_404(db, Capture, capture_id, lock=True, what="Záznam příjmu")
    if row.created_by != user_id and not is_admin:
        raise Forbidden("Cizí záznam příjmu nelze měnit.")
    return row


def set_status(
    db: Session,
    ctx: ActorContext,
    capture_id: uuid.UUID,
    status: Literal["done", "discarded", "new"],
    *,
    user_id: uuid.UUID,
    is_admin: bool,
) -> Capture:
    """Vyřídit (``done``), zahodit (``discarded``) nebo zkusit znovu (``new``, jen po chybě)."""
    row = _owned(db, capture_id, user_id=user_id, is_admin=is_admin)
    if row.status == "processing":
        raise Conflict("Záznam se právě zpracovává.")
    if status == "new":
        if row.status != "failed":
            raise Conflict("Znovu zpracovat lze jen záznam, který skončil chybou.")
        row.error, row.claimed_at = None, None
    row.status = status
    flush(db)
    emit(db, ctx, f"capture.{status}", "capture", row.id)
    return row


# --- Zpracování -------------------------------------------------------------------------------


def _can_write(db: Session, user_id: uuid.UUID | None) -> bool:
    user = db.get(User, user_id) if user_id else None
    return bool(user and user.is_active and "items:write" in ROLE_SCOPES.get(user.role, ()))


def process_one(
    db: Session, ctx: ActorContext, row: Capture, provider: Provider | None = None
) -> Capture:
    """Zpracuje jeden záznam pod jeho vlastníkem. Vyčerpaný limit AI vyhazuje ven."""
    if row.kind == "photo":
        if row.file_id is None:
            row.status, row.error = "failed", "Fotka už neexistuje."
            return row
        analysis = db.get(PhotoAnalysis, row.analysis_id) if row.analysis_id else None
        if analysis is None:
            analysis = vision.create_analysis(
                db,
                ctx,
                file_id=row.file_id,
                context_location_id=row.context_location_id,
                hint=row.note,
            )
            row.analysis_id = analysis.id
        vision.run_analysis(db, analysis.id, provider, raise_rate_limited=True)
        if analysis.status == "failed":
            row.status, row.error = "failed", analysis.error
        else:
            row.status, row.error = "ready", None
        return row

    if ctx.actor_id is None:
        row.status, row.error = "failed", "Autor záznamu už neexistuje."
        return row
    names = (
        locations.location_full_names(db, [row.context_location_id])
        if row.context_location_id
        else {}
    )
    result = agent.run_turn(
        db,
        ctx,
        user_id=ctx.actor_id,
        can_write=_can_write(db, ctx.actor_id),
        text=row.note or "",
        conversation_id=row.conversation_id,
        channel="text",
        context_location=names.get(row.context_location_id) if row.context_location_id else None,
        context_location_id=row.context_location_id,
        provider=provider,
    )
    # poslední balíček, který opravdu vznikl (nepovedený pokus před ním se nepočítá)
    change_set = next(
        (cs for cs in reversed(result.change_sets) if cs["status"] in ("proposed", "applied")),
        None,
    )
    if result.rate_limited is not None and change_set is None:
        raise result.rate_limited
    row.conversation_id = result.conversation_id
    row.change_set_id = uuid.UUID(change_set["id"]) if change_set else None
    row.result = {"reply": result.reply, "questions": result.questions}
    if result.error and change_set is None:
        row.status, row.error = "failed", result.error
    elif change_set is not None and change_set["status"] == "applied":
        row.status, row.error = "done", None  # důvěra v AI změnu rovnou provedla
    else:
        row.status, row.error = "ready", None
    return row


def recover_stale(db: Session, *, older_than: timedelta = STALE_AFTER) -> int:
    """Záznamy, které zůstaly „ve zpracování“ po pádu nebo restartu, vrátí do fronty."""
    cutoff = datetime.now(UTC) - older_than
    done = db.execute(
        update(Capture)
        .where(Capture.status == "processing", Capture.claimed_at < cutoff)
        .values(status="new", claimed_at=None)
    )
    return int(done.rowcount or 0)  # type: ignore[attr-defined]


def claim_next(db: Session) -> Capture | None:
    """Atomicky zabere nejstarší čekající záznam (souběžné dávky si ho nevezmou dvakrát)."""
    row = db.execute(
        select(Capture)
        .where(Capture.status == "new")
        .order_by(Capture.created_at, Capture.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    ).scalar_one_or_none()
    if row is not None:
        row.status, row.claimed_at = "processing", datetime.now(UTC)
        db.flush()
    return row


def _finish(factory: sessionmaker[Session], capture_id: uuid.UUID, **values: Any) -> None:
    """Zapíše stav záznamu ve vlastní krátké transakci (po rollbacku té pracovní)."""
    with factory() as db:
        db.execute(update(Capture).where(Capture.id == capture_id).values(**values))
        db.commit()


def process_pending(
    *,
    session_factory: sessionmaker[Session] | None = None,
    provider: Provider | None = None,
    sleep: Callable[[float], None] = time.sleep,
    max_waits: int = 5,
) -> dict[str, int]:
    """Postupně zpracuje frontu. Každý záznam má vlastní relaci a transakci.

    Minutový limit AI: záznam se vrátí do fronty, dávka počká a zkusí to znovu (nejvýš
    ``max_waits``-krát). Denní limit: dávka končí, zbytek zůstane ve frontě.
    """
    factory = session_factory or get_sessionmaker()
    with factory() as db:
        recover_stale(db)
        db.commit()
    processed = failed = waits = 0
    while True:
        with factory() as db:
            claimed = claim_next(db)
            if claimed is None:
                break
            capture_id, owner = claimed.id, claimed.created_by
            db.commit()
        with factory() as db:
            ctx = ActorContext(actor_id=owner, source="ai")
            bind_context(db, ctx)  # platí do konce transakce – proto relace na záznam
            row = db.get(Capture, capture_id)
            if row is None:
                continue
            try:
                process_one(db, ctx, row, provider)
                row.processed_at = datetime.now(UTC)
                emit(db, ctx, "capture.processed", "capture", row.id, {"status": row.status})
                db.commit()
                processed += 1
                failed += row.status == "failed"
            except RateLimited as exc:
                db.rollback()
                _finish(factory, capture_id, status="new", claimed_at=None)
                if exc.scope == "day" or waits >= max_waits:
                    break
                waits += 1
                sleep(min(exc.retry_after or 30.0, 60.0))
            except (ProviderError, DomainError) as exc:
                db.rollback()
                message = getattr(exc, "message", None) or str(exc)
                _finish(
                    factory,
                    capture_id,
                    status="failed",
                    error=message[:500],
                    processed_at=datetime.now(UTC),
                )
                processed += 1
                failed += 1
            except Exception as exc:  # noqa: BLE001 – jedna vadná položka nesmí zastavit frontu
                db.rollback()
                logger.exception("Zpracování záznamu příjmu %s selhalo", capture_id)
                _finish(
                    factory,
                    capture_id,
                    status="failed",
                    error=f"Neočekávaná chyba: {exc.__class__.__name__}",
                    processed_at=datetime.now(UTC),
                )
                processed += 1
                failed += 1
    return {"processed": processed, "failed": failed, "waits": waits}


# --- Běh na pozadí ----------------------------------------------------------------------------

_running = threading.Lock()


def _has_new() -> bool:
    with get_sessionmaker()() as db:
        return (
            db.execute(select(Capture.id).where(Capture.status == "new").limit(1)).first()
            is not None
        )


def start_background() -> bool:
    """Spustí dávku ve vlákně, pokud už neběží. Vrací, zda se spustila."""
    if not _running.acquire(blocking=False):
        return False

    def run() -> None:
        try:
            process_pending()
        except Exception:  # noqa: BLE001 – vlákno nesmí spadnout bez stopy
            logger.exception("Dávka rychlého příjmu selhala")
        finally:
            _running.release()
        # záznam uložený ve chvíli, kdy dávka dobíhala, by jinak zůstal ležet
        try:
            if _has_new():
                start_background()
        except Exception:  # noqa: BLE001
            logger.exception("Kontrola fronty rychlého příjmu selhala")

    threading.Thread(target=run, daemon=True, name="capture-batch").start()
    return True


def is_running() -> bool:
    return _running.locked()


def wait_idle(timeout: float = 10.0) -> bool:
    """Počká, až dávka na pozadí doběhne (testy, vypínání)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _running.locked():
            return True
        time.sleep(0.02)
    return not _running.locked()
