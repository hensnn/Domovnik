"""Obchůzka: průvodce plněním databáze místnost po místnosti.

Místnost se rozpadne na *zastávky* – místnost sama a všechna umístění pod ní (nábytek,
police, krabice). U každé zastávky uživatel vyfotí nebo nadiktuje obsah a označí ji jako
hotovou, případně ji přeskočí. Postup je společný pro celou domácnost a pamatuje si ho
tabulka ``walkthrough_marks``; obchůzku jde kdykoli přerušit a pokračovat.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from domovnik.context import ActorContext
from domovnik.db.models import Location, WalkthroughMark
from domovnik.errors import NotFound, ValidationFailed
from domovnik.schemas import LocationOut
from domovnik.services import locations
from domovnik.services.common import emit, flush, get_or_404

State = Literal["done", "skipped"]


def _tree(db: Session) -> tuple[list[LocationOut], dict[uuid.UUID | None, list[LocationOut]]]:
    locs = locations.list_locations(db)  # jen nearchivovaná, v pořadí průchodu stromem
    ids = {loc.id for loc in locs}
    children: dict[uuid.UUID | None, list[LocationOut]] = {}
    for loc in locs:
        children.setdefault(loc.parent_id if loc.parent_id in ids else None, []).append(loc)
    return locs, children


def _subtree(
    root: LocationOut, children: dict[uuid.UUID | None, list[LocationOut]]
) -> list[LocationOut]:
    out = [root]
    for child in children.get(root.id, []):
        out.extend(_subtree(child, children))
    return out


def _rooms(
    locs: list[LocationOut], children: dict[uuid.UUID | None, list[LocationOut]]
) -> list[LocationOut]:
    """Místnosti k projití: umístění druhu ``room`` (jen nejvyšší, ne místnost v místnosti).

    Když žádné místnosti nejsou, berou se umístění přímo pod kořeny, případně kořeny samy.
    """
    by_id = {loc.id: loc for loc in locs}

    def inside_room(loc: LocationOut) -> bool:
        parent = by_id.get(loc.parent_id) if loc.parent_id else None
        while parent is not None:
            if parent.kind == "room":
                return True
            parent = by_id.get(parent.parent_id) if parent.parent_id else None
        return False

    rooms = [loc for loc in locs if loc.kind == "room" and not inside_room(loc)]
    if rooms:
        return rooms
    roots = children.get(None, [])
    second = [child for root in roots for child in children.get(root.id, [])]
    return second or roots


def _marks(db: Session) -> dict[uuid.UUID, WalkthroughMark]:
    return {m.location_id: m for m in db.execute(select(WalkthroughMark)).scalars()}


def _loc_out(loc: LocationOut) -> dict[str, Any]:
    return {"id": str(loc.id), "name": loc.name, "full_name": loc.full_name, "kind": loc.kind}


def _summary(stops: list[LocationOut], marks: dict[uuid.UUID, WalkthroughMark]) -> dict[str, Any]:
    done = sum(1 for s in stops if (m := marks.get(s.id)) and m.state == "done")
    skipped = sum(1 for s in stops if (m := marks.get(s.id)) and m.state == "skipped")
    resolved = done + skipped
    return {
        "stops_total": len(stops),
        "stops_done": done,
        "stops_skipped": skipped,
        "state": "done"
        if stops and resolved == len(stops)
        else "in_progress"
        if resolved
        else "todo",
    }


def overview(db: Session) -> dict[str, Any]:
    """Přehled místností s postupem obchůzky."""
    locs, children = _tree(db)
    marks = _marks(db)
    rooms = []
    for room in _rooms(locs, children):
        stops = _subtree(room, children)
        rooms.append(
            {"location": _loc_out(room), "item_count": room.item_count, **_summary(stops, marks)}
        )
    total = sum(r["stops_total"] for r in rooms)
    resolved = sum(r["stops_done"] + r["stops_skipped"] for r in rooms)
    return {"rooms": rooms, "stops_total": total, "stops_resolved": resolved}


def room(db: Session, location_id: uuid.UUID) -> dict[str, Any]:
    """Zastávky jedné místnosti (ona sama + vše pod ní) se stavem a počty věcí."""
    locs, children = _tree(db)
    root = next((loc for loc in locs if loc.id == location_id), None)
    if root is None:
        raise NotFound("Umístění neexistuje nebo je archivované.")
    marks = _marks(db)
    stops = _subtree(root, children)
    base = root.depth or 0
    return {
        "location": _loc_out(root),
        "item_count": root.item_count,
        **_summary(stops, marks),
        "stops": [
            {
                **_loc_out(s),
                "parent_id": str(s.parent_id) if s.parent_id and s.id != root.id else None,
                "depth": (s.depth or 0) - base,
                "direct_item_count": s.direct_item_count,
                "item_count": s.item_count,
                "state": marks[s.id].state if s.id in marks else "todo",
                "marked_at": marks[s.id].marked_at.isoformat() if s.id in marks else None,
            }
            for s in stops
        ],
    }


def mark(
    db: Session, ctx: ActorContext, location_id: uuid.UUID, state: State | None
) -> dict[str, Any]:
    """Označí zastávku jako hotovou / přeskočenou; ``None`` značku zruší (zase čeká)."""
    loc = get_or_404(db, Location, location_id, what="Umístění")
    if loc.archived_at is not None:
        raise ValidationFailed("Archivované umístění se v obchůzce neprochází.")
    if state is None:
        db.execute(delete(WalkthroughMark).where(WalkthroughMark.location_id == location_id))
    else:
        now = datetime.now(UTC)
        db.execute(
            insert(WalkthroughMark)
            .values(location_id=location_id, state=state, marked_by=ctx.actor_id, marked_at=now)
            .on_conflict_do_update(
                index_elements=[WalkthroughMark.location_id],
                set_={"state": state, "marked_by": ctx.actor_id, "marked_at": now},
            )
        )
    flush(db)
    emit(db, ctx, "walkthrough.marked", "location", location_id, {"state": state or "todo"})
    return {"location_id": str(location_id), "state": state or "todo"}
