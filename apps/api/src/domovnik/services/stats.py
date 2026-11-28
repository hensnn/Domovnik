"""Souhrny pro dashboard a audit."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from domovnik.db.models import (
    AuditLog,
    Capture,
    Category,
    Item,
    ItemPlacement,
    ItemTag,
    Location,
    Movement,
    Tag,
)
from domovnik.schemas import ItemOut, MovementOut
from domovnik.services import items as item_service
from domovnik.services import search, walkthrough
from domovnik.services import settings as settings_service
from domovnik.services.search import ItemFilter
from domovnik.services.tags import REVIEW_TAG


def dashboard(db: Session, *, warranty_days: int = 30, expiry_days: int = 14) -> dict[str, Any]:
    today = date.today()
    active = Item.deleted_at.is_(None)
    total_items = db.execute(select(func.count()).select_from(Item).where(active)).scalar_one()
    trash = db.execute(
        select(func.count()).select_from(Item).where(Item.deleted_at.is_not(None))
    ).scalar_one()
    locations = db.execute(
        select(func.count()).select_from(Location).where(Location.archived_at.is_(None))
    ).scalar_one()
    categories = db.execute(select(func.count()).select_from(Category)).scalar_one()
    placed = select(ItemPlacement.item_id).distinct()
    unplaced = db.execute(
        select(func.count()).select_from(Item).where(active, Item.id.not_in(placed))
    ).scalar_one()
    uncategorized = db.execute(
        select(func.count()).select_from(Item).where(active, Item.category_id.is_(None))
    ).scalar_one()

    def page(f: ItemFilter) -> tuple[list[ItemOut], int]:
        res = search.search_items(db, f)
        return res.items, res.total

    low, low_n = page(ItemFilter(low_stock=True, limit=10))
    warranty, warranty_n = page(
        ItemFilter(warranty_before=today + timedelta(days=warranty_days), sort="warranty", limit=10)
    )
    expiring, expiring_n = page(
        ItemFilter(expires_before=today + timedelta(days=expiry_days), sort="expires", limit=10)
    )
    recent = item_service.list_movements(db, limit=10)
    return {
        "counts": {
            "items": total_items,
            "locations": locations,
            "categories": categories,
            "unplaced": unplaced,
            "uncategorized": uncategorized,
            "low_stock": low_n,
            "warranty_soon": warranty_n,
            "expiring_soon": expiring_n,
            "trash": trash,
        },
        "low_stock": low,
        "warranty_soon": warranty,
        "expiring_soon": expiring,
        "recent_movements": [MovementOut.model_validate(m) for m in recent],
    }


# Váhy složek skóre. Místo je základ (bez něj věc nenajdeš), fotka je jen bonus.
HEALTH_WEIGHTS = {"placed": 3, "categorized": 2, "reviewed": 2, "walkthrough": 2, "photo": 1}
# Pořadí úkolů: nejdřív to, co čeká na uživatele, pak co chybí doplnit.
HEALTH_TASKS = ("capture", "review", "unplaced", "uncategorized", "walkthrough", "no_photo")
TASK_LINKS = {
    "capture": "/capture",
    "review": f"/items?tag={REVIEW_TAG}",
    "unplaced": "/items?unplaced=1",
    "uncategorized": "/items?no_category=1",
    "walkthrough": "/walkthrough",
    "no_photo": "/items?has_photo=0",
}


def inventory_health(db: Session, *, user_id: uuid.UUID | None = None) -> dict[str, Any]:
    """Zdraví inventáře: jedno číslo 0–100, z čeho se skládá a nejvýš tři úkoly na teď.

    Skóre je vážený průměr podílů (věci s místem, s kategorií, s fotkou, bez tagu
    „ke kontrole“, postup obchůzky). Bez věcí skóre není (``None``) – není co hodnotit.
    """
    active = Item.deleted_at.is_(None)

    def count(*where: Any) -> int:
        return int(
            db.execute(select(func.count()).select_from(Item).where(active, *where)).scalar_one()
        )

    total = count()
    placed = select(ItemPlacement.item_id).distinct()
    flagged = (
        select(ItemTag.item_id)
        .join(Tag, Tag.id == ItemTag.tag_id)
        .where(func.lower(Tag.name) == REVIEW_TAG)
    )
    unplaced = count(Item.id.not_in(placed))
    uncategorized = count(Item.category_id.is_(None))
    no_photo = count(Item.primary_file_id.is_(None))
    review = count(Item.id.in_(flagged))

    walk_total = walk_done = 0
    if bool(settings_service.get_value(db, "modules.walkthrough")):
        overview = walkthrough.overview(db)
        walk_total, walk_done = overview["stops_total"], overview["stops_resolved"]

    waiting = (
        select(func.count()).select_from(Capture).where(Capture.status.in_(("ready", "failed")))
    )
    if user_id is not None:
        waiting = waiting.where(Capture.created_by == user_id)
    captures = (
        int(db.execute(waiting).scalar_one())
        if bool(settings_service.get_value(db, "modules.capture"))
        else 0
    )

    components: list[dict[str, Any]] = [
        {"key": "placed", "ok": total - unplaced, "total": total},
        {"key": "categorized", "ok": total - uncategorized, "total": total},
        {"key": "reviewed", "ok": total - review, "total": total},
        {"key": "walkthrough", "ok": walk_done, "total": walk_total},
        {"key": "photo", "ok": total - no_photo, "total": total},
    ]
    score: int | None = None
    if total:
        weighted = [
            (c["ok"] / c["total"], HEALTH_WEIGHTS[c["key"]]) for c in components if c["total"]
        ]
        score = round(100 * sum(r * w for r, w in weighted) / sum(w for _, w in weighted))

    amounts = {
        "capture": captures,
        "review": review,
        "unplaced": unplaced,
        "uncategorized": uncategorized,
        "walkthrough": walk_total - walk_done,
        "no_photo": no_photo,
    }
    tasks = [
        {"key": key, "count": amounts[key], "link": TASK_LINKS[key]}
        for key in HEALTH_TASKS
        if amounts[key] > 0
    ][:3]
    return {"score": score, "items": total, "components": components, "tasks": tasks}


def audit_for_entity(
    db: Session,
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    *,
    limit: int = 100,
) -> list[AuditLog]:
    stmt = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(AuditLog.entity_id == entity_id)
    return list(db.execute(stmt).scalars())


def recent_movements(db: Session, limit: int = 50) -> list[Movement]:
    return item_service.list_movements(db, limit=limit)
