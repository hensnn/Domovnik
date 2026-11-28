"""Učení ze zvyků: z opakovaných oprav návrhů AI se nabízejí pravidla do knihovny znalostí.

Zdrojem jsou jen AKCE uživatele při kontrole nálezů z fotky (včetně odpovědí na doplňující
otázky) – nikdy text přečtený z fotky. Sledují se dva druhy oprav:

* **kategorie**: AI navrhla kategorii A, uživatel zvolil B,
* **umístění**: věci z kategorie C uživatel ukládá jinam, než AI navrhla – do umístění L.

Když se stejná oprava zopakuje aspoň ``ai.habit_min_repeats``-krát, objeví se jako návrh.
Pravidlo má pevnou šablonu; názvy kategorií a umístění se do ní vkládají očištěné a
v uvozovkách a do knihovny (tedy do promptu) se dostane až po výslovném přijetí adminem.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from domovnik.context import ActorContext
from domovnik.db.models import AiHabit, AiKnowledge
from domovnik.errors import Conflict
from domovnik.schemas import KnowledgeCreate
from domovnik.services import knowledge, locations
from domovnik.services import settings as settings_service
from domovnik.services.common import emit, flush, get_or_404

SEP = " › "
MAX_LABEL = 120


def clean_label(value: str) -> str:
    """Název pro vložení do pravidla: bez řídicích znaků, uvozovek a zalomení, omezená délka."""
    text = re.sub(r"[\x00-\x1f\x7f„“”\"«»]", " ", value)
    return " ".join(text.split())[:MAX_LABEL]


def _key(path: list[str]) -> str:
    return "/".join(p.strip().lower() for p in path if p.strip())


def _bump(
    db: Session,
    *,
    kind: str,
    from_key: str,
    to_key: str,
    from_label: str,
    to_label: str,
    to_id: uuid.UUID | None = None,
) -> None:
    now = datetime.now(UTC)
    db.execute(
        insert(AiHabit)
        .values(
            kind=kind,
            from_key=from_key,
            to_key=to_key,
            from_label=from_label,
            to_label=to_label,
            to_id=to_id,
            count=1,
            last_seen_at=now,
        )
        .on_conflict_do_update(
            index_elements=[AiHabit.kind, AiHabit.from_key, AiHabit.to_key],
            set_={
                "count": AiHabit.count + 1,
                "last_seen_at": now,
                "to_label": to_label,
                "to_id": to_id,
            },
        )
    )


def record_photo_correction(
    db: Session,
    *,
    suggested_category: list[str] | None,
    final_category: list[str] | None,
    suggested_location_id: uuid.UUID | None,
    final_location_id: uuid.UUID | None,
) -> None:
    """Zapíše opravu jednoho přijatého nálezu. Porovnávají se výsledné hodnoty.

    Chyba tady nesmí nikdy zablokovat uložení věcí – proto vlastní savepoint a tiché selhání.
    """
    try:
        with db.begin_nested():
            sug, fin = suggested_category or [], final_category or []
            if sug and fin and _key(sug) != _key(fin):
                _bump(
                    db,
                    kind="category",
                    from_key=_key(sug),
                    to_key=_key(fin),
                    from_label=clean_label(SEP.join(sug)),
                    to_label=clean_label(SEP.join(fin)),
                )
            if fin and final_location_id and final_location_id != suggested_location_id:
                name = locations.location_full_names(db, [final_location_id]).get(final_location_id)
                if name:
                    _bump(
                        db,
                        kind="location",
                        from_key=_key(fin),
                        to_key=str(final_location_id),
                        from_label=clean_label(SEP.join(fin)),
                        to_label=clean_label(name),
                        to_id=final_location_id,
                    )
    except SQLAlchemyError:
        return


def _rule(habit: AiHabit, to_label: str) -> tuple[str, str]:
    """(název, znění) pravidla z pevné šablony."""
    if habit.kind == "category":
        return (
            f"Kategorie: {to_label}"[:200],
            f"Věci, které by patřily do kategorie „{habit.from_label}“, zařazuj do kategorie "
            f"„{to_label}“.",
        )
    return (
        f"Kam patří: {habit.from_label}"[:200],
        f"Věci z kategorie „{habit.from_label}“ ukládej do umístění „{to_label}“.",
    )


def _current_label(db: Session, habit: AiHabit) -> str | None:
    """U umístění aktuální název (mohlo být přejmenováno); ``None`` = už neexistuje."""
    if habit.kind != "location" or habit.to_id is None:
        return habit.to_label
    name = locations.location_full_names(db, [habit.to_id]).get(habit.to_id)
    return clean_label(name) if name else None


def suggestions(db: Session) -> list[dict[str, Any]]:
    """Otevřené návrhy pravidel: oprava se zopakovala dost často a pravidlo ještě není."""
    minimum = int(settings_service.get_value(db, "ai.habit_min_repeats"))
    titles = {t.strip().lower() for t in db.execute(select(AiKnowledge.title)).scalars()}
    rows = db.execute(
        select(AiHabit)
        .where(AiHabit.status == "open", AiHabit.count >= minimum)
        .order_by(AiHabit.count.desc(), AiHabit.last_seen_at.desc())
        .limit(20)
    ).scalars()
    out: list[dict[str, Any]] = []
    for habit in rows:
        label = _current_label(db, habit)
        if label is None:
            continue  # cílové umístění zmizelo – pravidlo by vedlo nikam
        title, content = _rule(habit, label)
        if title.lower() in titles:
            continue
        out.append(
            {
                "id": str(habit.id),
                "kind": habit.kind,
                "count": habit.count,
                "from_label": habit.from_label,
                "to_label": label,
                "title": title,
                "content": content,
                "last_seen_at": habit.last_seen_at.isoformat() if habit.last_seen_at else None,
            }
        )
    return out


def accept(db: Session, ctx: ActorContext, habit_id: uuid.UUID) -> AiKnowledge:
    """Admin návrh přijal: vznikne zapnuté pravidlo v knihovně znalostí."""
    habit = get_or_404(db, AiHabit, habit_id, lock=True, what="Návrh pravidla")
    if habit.status != "open":
        raise Conflict("Tento návrh už byl vyřízen.")
    label = _current_label(db, habit)
    if label is None:
        habit.status = "dismissed"
        flush(db)
        raise Conflict("Cílové umístění už neexistuje, návrh byl zahozen.")
    title, content = _rule(habit, label)
    entry = knowledge.create_entry(
        db, ctx, KnowledgeCreate(title=title, content=content, topic="rules")
    )
    habit.status, habit.knowledge_id = "accepted", entry.id
    flush(db)
    emit(db, ctx, "habit.accepted", "knowledge", entry.id, {"count": habit.count})
    return entry


def dismiss(db: Session, ctx: ActorContext, habit_id: uuid.UUID) -> None:
    """Admin návrh odmítl: už se nenabídne (počítadlo zůstává kvůli historii)."""
    habit = get_or_404(db, AiHabit, habit_id, lock=True, what="Návrh pravidla")
    if habit.status != "open":
        raise Conflict("Tento návrh už byl vyřízen.")
    habit.status = "dismissed"
    flush(db)
    emit(db, ctx, "habit.dismissed", "habit", habit.id)
