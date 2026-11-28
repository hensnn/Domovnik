"""Úvodní dotazník: z odpovědí o tom, jak domácnost vede svůj majetek, sestaví předvolby.

Dotazník není nová logika, ale generátor předvoleb. Odpovědi projdou pevnou tabulkou pravidel
(``evaluate`` – čistá funkce, žádná AI, žádná databáze) a vznikne *plán*:

* hodnoty v registru nastavení,
* záznamy do knihovny znalostí (pevné texty z tohoto souboru, nikdy text od uživatele),
* kostra domu a kategorií – provede se jako balíček změn, takže ji jde vrátit zpět,
* profil (čtyři skóre) – jen pro zobrazení a doporučení.

Přeskočená otázka = žádná položka plánu; bez odpovědí se tedy nezmění nic. Domácí část
(``scope = "household"``) vyplňuje admin a zapisuje globální hodnoty, osobní část
(``scope = "user"``) každý uživatel za sebe.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from domovnik.ai import changesets
from domovnik.context import ActorContext
from domovnik.db.models import AiKnowledge, Location, OnboardingResponse
from domovnik.errors import Conflict, Forbidden, NotFound, ValidationFailed
from domovnik.schemas import KnowledgeCreate
from domovnik.services import categories, knowledge, locations
from domovnik.services import settings as settings_service
from domovnik.services.common import emit, flush, get_or_404
from domovnik.settings_registry import DASHBOARD_WIDGETS, REGISTRY

QUESTIONNAIRE_VERSION = 1
Scope = Literal["household", "user"]
CUSTOM_PREFIX = "custom:"
MAX_CUSTOM = 12


@dataclass(frozen=True)
class Question:
    id: str
    scope: Scope
    kind: Literal["single", "multi"]
    options: tuple[str, ...]
    max_choices: int | None = None
    allow_custom: bool = False  # smí přijít i „custom:<název>“ (vlastní místnost)


QUESTIONS: tuple[Question, ...] = (
    # --- A. Cíl a rozsah
    Question(
        "goals",
        "household",
        "multi",
        ("find", "stock", "value", "declutter", "lending", "moving"),
        max_choices=3,
    ),
    Question(
        "areas",
        "household",
        "multi",
        (
            "tools",
            "electronics",
            "kitchen",
            "supplies",
            "clothes",
            "seasonal",
            "documents",
            "books",
            "kids",
            "garden",
            "vehicles",
            "hobby",
        ),
    ),
    Question("detail", "household", "single", ("container", "important", "everything", "mixed")),
    Question("fields", "household", "single", ("minimal", "standard", "extended", "full")),
    # --- B. Dům a pořádek
    Question("housing", "household", "single", ("flat", "house", "house_plus", "multi")),
    Question(
        "rooms",
        "household",
        "multi",
        (
            "hall",
            "kitchen",
            "living",
            "bedroom",
            "kids",
            "office",
            "bathroom",
            "pantry",
            "cellar",
            "attic",
            "garage",
            "workshop",
            "shed",
        ),
        allow_custom=True,
    ),
    Question("fixed_places", "household", "single", ("yes", "partly", "no")),
    Question("labels", "household", "single", ("qr", "handwritten", "none")),
    # --- C. Práce s AI
    Question("ai_autonomy", "household", "single", ("ask", "small", "all")),
    Question("ai_uncertain", "household", "single", ("ask", "guess")),
    Question("naming", "household", "single", ("short", "descriptive", "branded")),
    Question(
        "watch",
        "household",
        "multi",
        ("low_stock", "expiry", "warranty", "lent", "unused", "nothing"),
    ),
    # --- D. Osobní
    Question("input", "user", "single", ("photo", "voice", "text", "mixed")),
    Question("rhythm", "user", "single", ("once", "ongoing", "both")),
    Question("device", "user", "single", ("phone", "computer", "both")),
    Question("gloves", "user", "single", ("yes", "no")),
)
_BY_ID = {q.id: q for q in QUESTIONS}

PROFILES: tuple[str, ...] = ("find", "stock", "assets", "organize")

# Body profilu: (otázka, odpověď) → {profil: body}
POINTS: dict[tuple[str, str], dict[str, int]] = {
    ("goals", "find"): {"find": 2},
    ("goals", "stock"): {"stock": 2},
    ("goals", "value"): {"assets": 2},
    ("goals", "declutter"): {"organize": 2},
    ("goals", "lending"): {"organize": 1, "assets": 1},
    ("goals", "moving"): {"organize": 1, "find": 1},
    ("areas", "supplies"): {"stock": 1},
    ("areas", "documents"): {"assets": 1},
    ("areas", "electronics"): {"assets": 1},
    ("detail", "container"): {"find": 2},
    ("detail", "important"): {"find": 1, "organize": 1},
    ("detail", "everything"): {"stock": 1, "assets": 1},
    ("fields", "minimal"): {"find": 2},
    ("fields", "extended"): {"assets": 2},
    ("fields", "full"): {"assets": 2, "stock": 1},
    ("fixed_places", "yes"): {"organize": 1},
    ("fixed_places", "no"): {"find": 1, "organize": 2},
    ("labels", "qr"): {"organize": 1},
    ("naming", "short"): {"find": 1},
    ("naming", "branded"): {"assets": 1},
    ("watch", "low_stock"): {"stock": 1},
    ("watch", "expiry"): {"stock": 1},
    ("watch", "warranty"): {"assets": 1},
    ("watch", "lent"): {"organize": 1},
    ("watch", "unused"): {"organize": 1},
    ("watch", "nothing"): {"find": 1},
}

ROOM_NAMES: dict[str, str] = {
    "hall": "Předsíň",
    "kitchen": "Kuchyň",
    "living": "Obývací pokoj",
    "bedroom": "Ložnice",
    "kids": "Dětský pokoj",
    "office": "Pracovna",
    "bathroom": "Koupelna",
    "pantry": "Komora",
    "cellar": "Sklep",
    "attic": "Půda",
    "garage": "Garáž",
    "workshop": "Dílna",
    "shed": "Zahradní domek",
}

# Startovní strom kategorií podle toho, co domácnost eviduje.
AREA_CATEGORIES: dict[str, tuple[str, tuple[str, ...]]] = {
    "tools": ("Nářadí", ("Ruční nářadí", "Elektrické nářadí", "Spojovací materiál")),
    "electronics": (
        "Elektronika",
        ("Kabely a nabíječky", "Počítače a příslušenství", "Audio a video"),
    ),
    "kitchen": ("Kuchyň", ("Nádobí", "Spotřebiče")),
    "supplies": ("Zásoby", ("Potraviny", "Drogerie")),
    "clothes": ("Oblečení a obuv", ()),
    "seasonal": ("Sezónní věci", ("Vánoce", "Sport", "Kempování")),
    "documents": ("Dokumenty a doklady", ()),
    "books": ("Knihy a hry", ()),
    "kids": ("Dětské věci", ()),
    "garden": ("Zahrada", ()),
    "vehicles": ("Auto a kolo", ()),
    "hobby": ("Hobby a sbírky", ()),
}

# Čím začít podle převažujícího profilu (klíče překládá web).
PROFILE_STEPS: dict[str, tuple[str, ...]] = {
    "find": ("walkthrough", "add_photo"),
    "stock": ("walkthrough", "assistant"),
    "assets": ("add_photo", "items"),
    "organize": ("add_photo", "walkthrough"),
}


# --- Plán ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class SettingChange:
    key: str
    value: Any

    @property
    def id(self) -> str:
        return f"set:{self.key}"


@dataclass(frozen=True)
class KnowledgeDraft:
    slug: str
    title: str
    content: str
    topic: Literal["household", "rules", "naming", "other"]
    enabled: bool = True

    @property
    def id(self) -> str:
        return f"kn:{self.slug}"


@dataclass(frozen=True)
class LocationDraft:
    path: tuple[str, ...]
    kind: str

    @property
    def id(self) -> str:
        return "loc:" + "/".join(self.path)


@dataclass(frozen=True)
class CategoryDraft:
    path: tuple[str, ...]

    @property
    def id(self) -> str:
        return "cat:" + "/".join(self.path)


@dataclass
class Plan:
    scope: Scope
    scores: dict[str, int] = field(default_factory=dict)
    settings: list[SettingChange] = field(default_factory=list)
    knowledge: list[KnowledgeDraft] = field(default_factory=list)
    locations: list[LocationDraft] = field(default_factory=list)
    categories: list[CategoryDraft] = field(default_factory=list)
    next_steps: list[str] = field(default_factory=list)


Answers = dict[str, list[str]]


def questionnaire() -> list[dict[str, Any]]:
    """Struktura dotazníku pro web (texty otázek a možností jsou v i18n webu)."""
    return [
        {
            "id": q.id,
            "scope": q.scope,
            "kind": q.kind,
            "options": list(q.options),
            "max_choices": q.max_choices,
            "allow_custom": q.allow_custom,
        }
        for q in QUESTIONS
    ]


def validate_answers(answers: dict[str, Any], scope: Scope) -> Answers:
    """Zkontroluje odpovědi proti definici; prázdné (přeskočené) otázky vynechá."""
    clean: Answers = {}
    for qid, raw in answers.items():
        q = _BY_ID.get(qid)
        if q is None:
            raise ValidationFailed(f"Neznámá otázka „{qid}“.")
        if q.scope != scope:
            raise ValidationFailed(f"Otázka „{qid}“ nepatří do této části dotazníku.")
        values = [raw] if isinstance(raw, str) else raw
        if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            raise ValidationFailed(f"Otázka „{qid}“: očekává se seznam možností.")
        picked: list[str] = []
        for value in values:
            value = value.strip()
            if value.startswith(CUSTOM_PREFIX) and q.allow_custom:
                name = " ".join(value[len(CUSTOM_PREFIX) :].split())
                if not 1 <= len(name) <= 60:
                    raise ValidationFailed(f"Otázka „{qid}“: vlastní název má mít 1–60 znaků.")
                value = CUSTOM_PREFIX + name
            elif value not in q.options:
                raise ValidationFailed(f"Otázka „{qid}“: neznámá možnost „{value}“.")
            if value not in picked:
                picked.append(value)
        if not picked:
            continue
        if q.kind == "single" and len(picked) > 1:
            raise ValidationFailed(f"Otázka „{qid}“: lze vybrat jen jednu možnost.")
        if q.max_choices is not None and len(picked) > q.max_choices:
            raise ValidationFailed(f"Otázka „{qid}“: nejvýš {q.max_choices} možnosti.")
        if sum(1 for v in picked if v.startswith(CUSTOM_PREFIX)) > MAX_CUSTOM:
            raise ValidationFailed(f"Otázka „{qid}“: nejvýš {MAX_CUSTOM} vlastních názvů.")
        clean[qid] = picked
    return clean


def _one(answers: Answers, qid: str) -> str | None:
    values = answers.get(qid)
    return values[0] if values else None


def evaluate(answers: Answers, *, scope: Scope) -> Plan:
    """Tabulka pravidel: odpovědi → plán. Čistá funkce (bez databáze, bez AI)."""
    plan = Plan(scope=scope, scores=dict.fromkeys(PROFILES, 0))
    for qid, values in answers.items():
        for value in values:
            for profile, pts in POINTS.get((qid, value), {}).items():
                plan.scores[profile] += pts
    if scope == "household":
        _evaluate_household(answers, plan)
    else:
        _evaluate_user(answers, plan)
    return plan


def _evaluate_household(a: Answers, plan: Plan) -> None:
    def setting(key: str, value: Any) -> None:
        plan.settings.append(SettingChange(key, value))

    goals, watch = a.get("goals", []), a.get("watch", [])

    detail = _one(a, "detail")
    if detail is not None:
        setting("items.granularity", "important" if detail == "mixed" else detail)
        if detail == "mixed":
            plan.knowledge.append(
                KnowledgeDraft(
                    "podrobnost-podle-mista",
                    "Podrobnost podle místa (uprav a zapni)",
                    "V dílně a u nářadí eviduj každou věc zvlášť. Na půdě a ve sklepě stačí "
                    "zapsat krabici jako celek.",
                    "rules",
                    enabled=False,
                )
            )

    fields = _one(a, "fields")
    if fields is not None:
        setting("ui.item_fields", "full" if fields in ("extended", "full") else fields)
        cares_about_value = "value" in goals or "warranty" in watch
        setting("items.show_prices", fields in ("extended", "full") or cares_about_value)

    fixed = _one(a, "fixed_places")
    if fixed is not None:
        setting("items.use_home_location", fixed == "yes")

    labels = _one(a, "labels")
    if labels is not None:
        setting("modules.labels", labels == "qr")
        if labels == "handwritten":
            plan.knowledge.append(
                KnowledgeDraft(
                    "rucne-psane-popisky",
                    "Ručně psané popisky",
                    "Krabice a police mají ručně psané popisky. Když je popisek na fotce "
                    "čitelný, použij ho jako název umístění.",
                    "naming",
                )
            )

    autonomy = _one(a, "ai_autonomy")
    if autonomy is not None:
        setting(
            "ai.trust_level", {"ask": "ask", "small": "auto_small", "all": "auto_all"}[autonomy]
        )

    uncertain = _one(a, "ai_uncertain")
    if uncertain is not None:
        setting("ai.uncertainty", "ask" if uncertain == "ask" else "guess_and_flag")
        setting("ai.followup_max_questions", 3 if uncertain == "ask" else 0)

    naming = _one(a, "naming")
    if naming is not None:
        setting("ai.naming_style", naming)

    if goals or watch:
        wanted = {"quick", "stats", "health", "capture", "alerts", "recent"}
        if "stock" in goals or "low_stock" in watch:
            wanted.add("low_stock")
        if "stock" in goals or "expiry" in watch:
            wanted.add("expiring")
        if "value" in goals or "warranty" in watch:
            wanted.add("warranty")
        setting("ui.dashboard_widgets", [w for w in DASHBOARD_WIDGETS if w in wanted])
    if watch:
        setting("notifications.low_stock", "low_stock" in watch or "stock" in goals)

    # kostra domu: budova + zvolené místnosti (nábytek a police vzniknou až při obchůzce)
    housing, rooms = _one(a, "housing"), a.get("rooms", [])
    if housing is not None or rooms:
        root = "Byt" if housing == "flat" else "Dům"
        plan.locations.append(LocationDraft((root,), "building"))
        seen = {root.lower()}
        for room in rooms:
            name = (
                room[len(CUSTOM_PREFIX) :] if room.startswith(CUSTOM_PREFIX) else ROOM_NAMES[room]
            )
            if name.lower() in seen:
                continue
            seen.add(name.lower())
            plan.locations.append(LocationDraft((root, name), "room"))

    for area in a.get("areas", []):
        top, children = AREA_CATEGORIES[area]
        plan.categories.append(CategoryDraft((top,)))
        plan.categories.extend(CategoryDraft((top, child)) for child in children)

    top_profiles = top_of(plan.scores)
    steps = list(PROFILE_STEPS[top_profiles[0]]) if top_profiles else []
    if labels == "qr":
        steps.append("labels")
    plan.next_steps = steps


def _evaluate_user(a: Answers, plan: Plan) -> None:
    def setting(key: str, value: Any) -> None:
        plan.settings.append(SettingChange(key, value))

    source = _one(a, "input")
    if source is not None:
        setting("ui.primary_input", source)

    device = _one(a, "device")
    if device == "phone":
        setting("ui.default_view", "cards")
    elif device == "computer":
        setting("ui.default_view", "table")

    gloves = _one(a, "gloves")
    if gloves is not None:
        setting("ui.large_buttons", gloves == "yes")
        if gloves == "yes" and source in ("voice", "mixed"):
            setting("voice.speak_replies", "always")

    rhythm = _one(a, "rhythm")
    if rhythm in ("once", "both"):
        plan.next_steps.append("walkthrough")
    if rhythm in ("ongoing", "both"):
        plan.next_steps.append("capture")


def top_of(scores: dict[str, int]) -> list[str]:
    """Nejsilnější profil a druhý, pokud má aspoň 70 % bodů prvního."""
    ranked = sorted(
        (p for p in PROFILES if scores.get(p, 0) > 0), key=lambda p: (-scores[p], PROFILES.index(p))
    )
    if not ranked:
        return []
    first = scores[ranked[0]]
    return ranked[:1] + [p for p in ranked[1:2] if scores[p] * 10 >= first * 7]


def profile_out(scores: dict[str, int]) -> dict[str, Any]:
    best = max(scores.values(), default=0)
    return {
        "scores": {p: scores.get(p, 0) for p in PROFILES},
        "percent": {p: round(100 * scores.get(p, 0) / best) if best else 0 for p in PROFILES},
        "top": top_of(scores),
    }


# --- Porovnání s databází -------------------------------------------------------------------


def _check_permission(scope: Scope, is_admin: bool) -> None:
    if scope == "household" and not is_admin:
        raise Forbidden("Domácí část dotazníku smí vyplnit jen administrátor.")


def _existing_root(db: Session, planned: str) -> str:
    """Kořen pro místnosti: plánovaný název, nebo jediná už existující budova."""
    roots = list(
        db.execute(
            select(Location).where(Location.parent_id.is_(None), Location.archived_at.is_(None))
        ).scalars()
    )
    for loc in roots:
        if loc.name.strip().lower() == planned.lower():
            return loc.name
    buildings = [loc for loc in roots if loc.kind == "building"]
    return buildings[0].name if len(buildings) == 1 else planned


def _resolve(db: Session, plan: Plan, *, user_id: uuid.UUID) -> Plan:
    """Plán bez položek, které už platí; místnosti zavěsí pod existující budovu."""
    target = None if plan.scope == "household" else user_id
    out = Plan(scope=plan.scope, scores=plan.scores, next_steps=plan.next_steps)

    for change in plan.settings:
        if settings_service.get_value(db, change.key, target) != change.value:
            out.settings.append(change)

    titles = {t.strip().lower() for t in db.execute(select(AiKnowledge.title)).scalars()}
    out.knowledge = [k for k in plan.knowledge if k.title.lower() not in titles]

    if plan.locations:
        planned_root = plan.locations[0].path[0]
        root = _existing_root(db, planned_root)
        seen: set[str] = set()
        for loc in plan.locations:
            path = (root, *loc.path[1:])
            key = "/".join(p.lower() for p in path)
            if key in seen or locations.path_exists(db, list(path)):
                continue
            seen.add(key)
            out.locations.append(LocationDraft(path, loc.kind))

    for cat in plan.categories:
        if not categories.path_exists(db, list(cat.path)):
            out.categories.append(cat)
    return out


def _item_out(db: Session, plan: Plan, *, user_id: uuid.UUID) -> list[dict[str, Any]]:
    target = None if plan.scope == "household" else user_id
    items: list[dict[str, Any]] = []
    for s in plan.settings:
        d = REGISTRY[s.key]
        items.append(
            {
                "id": s.id,
                "kind": "setting",
                "key": s.key,
                "label": d.label,
                "type": d.type,
                "value": s.value,
                "current": settings_service.get_value(db, s.key, target),
            }
        )
    for k in plan.knowledge:
        items.append(
            {
                "id": k.id,
                "kind": "knowledge",
                "title": k.title,
                "content": k.content,
                "topic": k.topic,
                "enabled": k.enabled,
            }
        )
    for loc in plan.locations:
        items.append(
            {"id": loc.id, "kind": "location", "path": list(loc.path), "location_kind": loc.kind}
        )
    for cat in plan.categories:
        items.append({"id": cat.id, "kind": "category", "path": list(cat.path)})
    return items


def preview(
    db: Session, *, user_id: uuid.UUID, is_admin: bool, scope: Scope, answers: dict[str, Any]
) -> dict[str, Any]:
    """Co by se podle odpovědí nastavilo (jen to, co se od současného stavu liší)."""
    _check_permission(scope, is_admin)
    plan = _resolve(db, evaluate(validate_answers(answers, scope), scope=scope), user_id=user_id)
    return {
        "scope": scope,
        "profile": profile_out(plan.scores),
        "next_steps": plan.next_steps,
        "items": _item_out(db, plan, user_id=user_id),
    }


def _close_skip(ids: list[str], skip: set[str]) -> set[str]:
    """Přeskočení umístění / kategorie přeskočí i všechno pod ním."""
    closed = set(skip)
    for sid in skip:
        if sid.startswith(("loc:", "cat:")):
            closed.update(i for i in ids if i.startswith(sid + "/"))
    return closed


def apply(
    db: Session,
    ctx: ActorContext,
    *,
    user_id: uuid.UUID,
    is_admin: bool,
    scope: Scope,
    answers: dict[str, Any],
    skip: set[str] | None = None,
) -> dict[str, Any]:
    """Provede plán. Buď se povede celý, nebo se nezmění nic (``Conflict``)."""
    _check_permission(scope, is_admin)
    clean = validate_answers(answers, scope)
    plan = _resolve(db, evaluate(clean, scope=scope), user_id=user_id)
    all_ids = [i["id"] for i in _item_out(db, plan, user_id=user_id)]
    skipped = _close_skip(all_ids, skip or set())
    target = None if scope == "household" else user_id

    done_settings: list[dict[str, Any]] = []
    knowledge_ids: list[str] = []
    change_set: dict[str, Any] | None = None
    with db.begin_nested():
        for s in plan.settings:
            if s.id in skipped:
                continue
            had_row, previous = settings_service.stored_value(db, s.key, target)
            settings_service.set_value(
                db, ctx, s.key, s.value, user_id=target, actor_is_admin=is_admin
            )
            done_settings.append(
                {"key": s.key, "value": s.value, "previous": previous, "had_row": had_row}
            )
        for k in plan.knowledge:
            if k.id in skipped:
                continue
            row = knowledge.create_entry(
                db,
                ctx,
                KnowledgeCreate(title=k.title, content=k.content, topic=k.topic, enabled=k.enabled),
            )
            knowledge_ids.append(str(row.id))

        ops: list[dict[str, Any]] = []
        for loc in sorted(plan.locations, key=lambda x: len(x.path)):
            if loc.id in skipped:
                continue
            op: dict[str, Any] = {"op": "create_location", "name": loc.path[-1], "kind": loc.kind}
            if len(loc.path) > 1:
                op["parent_path"] = list(loc.path[:-1])
            ops.append(op)
        for cat in sorted(plan.categories, key=lambda x: len(x.path)):
            if cat.id in skipped:
                continue
            op = {"op": "create_category", "name": cat.path[-1]}
            if len(cat.path) > 1:
                op["parent_path"] = list(cat.path[:-1])
            ops.append(op)
        if ops:
            cs = changesets.propose(
                db, ctx, summary="Kostra domu a kategorií z dotazníku", operations=ops
            )
            cs = changesets.apply_change_set(db, ctx, cs.id)
            if cs.status != "applied":
                failed = next(
                    (o.error for o in changesets.operations(db, cs.id) if o.error), "neznámá chyba"
                )
                raise Conflict(f"Kostru domu se nepodařilo založit: {failed}")
            change_set = changesets.describe_change_set(db, cs)

        response = OnboardingResponse(
            scope=scope,
            user_id=target,
            questionnaire_version=QUESTIONNAIRE_VERSION,
            status="applied",
            answers=clean,
            profile=profile_out(plan.scores),
            applied={
                "settings": done_settings,
                "knowledge_ids": knowledge_ids,
                "change_set_id": change_set["id"] if change_set else None,
            },
            created_by=ctx.actor_id,
            created_at=datetime.now(UTC),  # now() je čas začátku transakce – tady chceme pořadí
        )
        db.add(response)
        flush(db)
        emit(db, ctx, "onboarding.applied", "onboarding", response.id, {"scope": scope})

    return {
        "response_id": str(response.id),
        "scope": scope,
        "profile": profile_out(plan.scores),
        "next_steps": plan.next_steps,
        "change_set": change_set,
        "settings_changed": len(done_settings),
        "knowledge_added": len(knowledge_ids),
    }


def skip_questionnaire(
    db: Session, ctx: ActorContext, *, user_id: uuid.UUID, is_admin: bool, scope: Scope
) -> OnboardingResponse:
    """Uživatel dotazník nechce – přestane se nabízet."""
    _check_permission(scope, is_admin)
    row = OnboardingResponse(
        scope=scope,
        user_id=None if scope == "household" else user_id,
        questionnaire_version=QUESTIONNAIRE_VERSION,
        status="skipped",
        created_by=ctx.actor_id,
        created_at=datetime.now(UTC),
    )
    db.add(row)
    flush(db)
    return row


def revert(
    db: Session, ctx: ActorContext, response_id: uuid.UUID, *, user_id: uuid.UUID, is_admin: bool
) -> OnboardingResponse:
    """Vrátí nastavení a znalosti z jednoho použití dotazníku.

    Strukturu (umístění, kategorie) vrací zvlášť balíček změn – má vlastní kontroly, jestli
    v ní mezitím nepřibyly věci.
    """
    row = get_or_404(db, OnboardingResponse, response_id, lock=True, what="Odpověď dotazníku")
    if row.scope == "household":
        _check_permission("household", is_admin)
    elif row.user_id != user_id:
        raise Forbidden("Cizí odpovědi nelze vracet.")
    if row.status != "applied":
        raise Conflict("Vrátit lze jen použitý dotazník.")
    for s in reversed(row.applied.get("settings", [])):
        if s.get("had_row"):
            settings_service.set_value(
                db, ctx, s["key"], s["previous"], user_id=row.user_id, actor_is_admin=is_admin
            )
        else:
            settings_service.reset_value(
                db, ctx, s["key"], user_id=row.user_id, actor_is_admin=is_admin
            )
    for kid in row.applied.get("knowledge_ids", []):
        try:
            knowledge.delete_entry(db, ctx, uuid.UUID(kid))
        except NotFound:
            continue  # mezitím smazáno ručně
    row.status = "reverted"
    flush(db)
    emit(db, ctx, "onboarding.reverted", "onboarding", row.id, {"scope": row.scope})
    return row


def _latest(db: Session, scope: Scope, user_id: uuid.UUID | None) -> OnboardingResponse | None:
    stmt = select(OnboardingResponse).where(OnboardingResponse.scope == scope)
    if scope == "user":
        stmt = stmt.where(OnboardingResponse.user_id == user_id)
    return db.execute(
        stmt.order_by(OnboardingResponse.created_at.desc(), OnboardingResponse.id).limit(1)
    ).scalar_one_or_none()


def _response_out(row: OnboardingResponse | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": str(row.id),
        "status": row.status,
        "answers": row.answers,
        "profile": row.profile,
        "change_set_id": row.applied.get("change_set_id"),
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def status(db: Session, *, user_id: uuid.UUID) -> dict[str, Any]:
    """Stav dotazníku: poslední odpovědi a jestli se má část ještě nabízet."""
    household = _latest(db, "household", None)
    mine = _latest(db, "user", user_id)
    return {
        "household": _response_out(household),
        "user": _response_out(mine),
        "household_pending": household is None or household.status == "reverted",
        "user_pending": mine is None or mine.status == "reverted",
    }
