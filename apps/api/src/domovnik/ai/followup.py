"""Doplňující otázky k zatřídění nálezů z fotky.

Po rozpoznání dostane uživatel pár otázek s možnostmi na klepnutí („Kde ta skříň je?“,
„Do jaké kategorie tyhle tři věci?“, „Drobnosti zvlášť, nebo jako jednu položku?“). Otázky
mají dva zdroje:

* **pravidla** – bez AI, vždy dostupná: chybějící místo fotky, pravděpodobné duplicity,
  nejisté nálezy;
* **model** – vrátí je ve STEJNÉM volání jako detekce (pole ``questions``), takže nestojí
  další požadavek z limitu.

Každá možnost je jen sada úprav konceptu ve stejném tvaru, jaký vrací asistent při kontrole
(``refine``). Nic se nezapisuje – věci vzniknou až závěrečným potvrzením kontroly. Text otázek
od modelu jsou DATA zobrazená uživateli; do žádného promptu se nevrací.
"""

from __future__ import annotations

import uuid
from collections import Counter
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy.orm import Session

from domovnik.ai import style
from domovnik.db.models import PhotoAnalysis, PhotoDetection
from domovnik.services import locations
from domovnik.services import settings as settings_service

SEP = " › "
MAX_OPTIONS = 4
LOW_CONFIDENCE = 0.5  # pod touto jistotou se pravidlo zeptá, jestli nález vůbec zapsat
EFFECT_KEYS = ("category_path", "location_path", "name", "choice", "merge_as")

QUESTIONS_SCHEMA: dict[str, Any] = {
    "type": "array",
    "description": "doplňující otázky pro uživatele k zatřídění (nepovinné)",
    "items": {
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "krátká otázka česky"},
            "items": {
                "type": "array",
                "items": {"type": "integer"},
                "description": "pořadová čísla věcí z `detections` (od 1), kterých se týká",
            },
            "options": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "label": {"type": "string", "description": "text tlačítka"},
                        "category_path": {"type": "array", "items": {"type": "string"}},
                        "location_path": {"type": "array", "items": {"type": "string"}},
                        "name": {"type": "string"},
                        "choice": {"type": "string", "enum": ["accept", "reject"]},
                        "merge_as": {
                            "type": "string",
                            "description": "sloučit uvedené věci do jedné položky s tímto názvem",
                        },
                    },
                    "required": ["label"],
                },
            },
        },
        "required": ["text", "items", "options"],
    },
}


def max_questions(db: Session) -> int:
    """Kolik otázek smí padnout; při „odhadni a označ“ se neptáme vůbec."""
    if style.guess_and_flag(db):
        return 0
    return max(0, int(settings_service.get_value(db, "ai.followup_max_questions")))


def system_paragraph(limit: int) -> str:
    """Pevný odstavec do systémového promptu čtení fotek (jen číslo se mění)."""
    return (
        f"- Pokud si nejsi jistý zatříděním, přidej do `questions` nejvýš {limit} krátké otázky "
        "pro uživatele (česky), každou se 2–4 možnostmi. Ptej se jen na to, co změní zápis: do "
        "které kategorie věci patří, zda police, krabice nebo zásuvky na fotce založit jako "
        "umístění a jak je pojmenovat, zda drobnosti zapsat zvlášť, nebo jako jednu položku. "
        "`items` jsou pořadová čísla věcí z `detections` (od 1). Každá možnost říká, co se má "
        "u těchto věcí nastavit: `category_path`, `location_path` (celá cesta od kořene; "
        "známé umístění fotky použij jako začátek), `name`, `choice` (accept / reject) nebo "
        "`merge_as` (sloučit do jedné položky). Možnost bez nastavení znamená „nechat, jak "
        "je“. Neptej se na to, co plyne ze znalostí o domácnosti nebo z umístění fotky; když "
        "je vše jasné, `questions` vynech."
    )


# --- Úprava konceptu (sdílené s asistentem při kontrole) --------------------------------------


def clean_list(value: Any, *, limit: int, max_len: int) -> list[str] | None:
    if not isinstance(value, list):
        return None
    out = [str(x).strip()[:max_len] for x in value if str(x).strip()]
    return out[:limit]


def sanitize_edit(
    db: Session, raw: dict[str, Any], det: dict[str, Any], index: int
) -> dict[str, Any] | None:
    """Z návrhu úpravy nechá jen povolená a očištěná pole; neplatný návrh zahodí.

    ``det`` je detekce ve tvaru z ``vision.analysis_out``, ``index`` její pořadí v kontrole.
    """
    edit: dict[str, Any] = {"detection_id": det["id"], "index": index, "changes": {}}

    choice = raw.get("choice")
    if choice in ("accept", "reject", "pending") or (choice == "merge" and det.get("matched_item")):
        edit["choice"] = choice

    ch: dict[str, Any] = edit["changes"]
    if isinstance(raw.get("name"), str) and raw["name"].strip():
        ch["name"] = raw["name"].strip()[:200]
    if raw.get("quantity") is not None:
        try:
            q = Decimal(str(raw["quantity"]))
        except (InvalidOperation, ValueError):
            q = Decimal(0)
        if q > 0:
            ch["quantity"] = float(q)
    if isinstance(raw.get("unit"), str) and raw["unit"].strip():
        ch["unit"] = raw["unit"].strip()[:20]
    cat = clean_list(raw.get("category_path"), limit=6, max_len=120)
    if cat:
        ch["category_path"] = cat
    tags = clean_list(raw.get("tags"), limit=20, max_len=60)
    if tags is not None and isinstance(raw.get("tags"), list):
        ch["tags"] = tags
    for key, limit in (("brand", 120), ("model", 120), ("notes", 2000)):
        if isinstance(raw.get(key), str):
            ch[key] = raw[key].strip()[:limit]
    loc_path = clean_list(raw.get("location_path"), limit=8, max_len=120)
    if loc_path:
        found = locations.find_path(db, loc_path)
        edit["location"] = {
            "id": str(found.id) if found else None,
            "path": loc_path,
            "label": SEP.join(loc_path),
            "is_new": found is None,
        }
        if found:
            ch["location_id"] = str(found.id)
        else:
            ch["location_path"] = loc_path
    elif raw.get("location_id"):
        try:
            loc_id = uuid.UUID(str(raw["location_id"]))
        except ValueError:
            loc_id = None
        name = locations.location_full_names(db, [loc_id]).get(loc_id) if loc_id else None
        if loc_id and name:  # umístění mezitím nezmizelo
            edit["location"] = {
                "id": str(loc_id),
                "path": name.split(SEP),
                "label": name,
                "is_new": False,
            }
            ch["location_id"] = str(loc_id)
    if not ch and "choice" not in edit:
        return None
    return edit


# --- Otázky od modelu ---------------------------------------------------------------------


def parse_questions(raw: Any, count: int) -> list[dict[str, Any]]:
    """Zvaliduje pole ``questions`` z odpovědi modelu; vadné otázky a možnosti zahodí.

    Vrací ``[{"text", "items": [index od 0 do surového seznamu detekcí], "options": [...]}]``.
    """
    out: list[dict[str, Any]] = []
    if not isinstance(raw, list):
        return out
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        text = " ".join(str(entry.get("text") or "").split())[:240]
        picked = entry.get("items")
        if not text or not isinstance(picked, list):
            continue
        indexes = list(
            dict.fromkeys(
                i - 1
                for i in picked
                if isinstance(i, int) and not isinstance(i, bool) and 1 <= i <= count
            )
        )
        if not indexes:
            continue
        options: list[dict[str, Any]] = []
        for opt in entry.get("options") or []:
            if not isinstance(opt, dict):
                continue
            label = " ".join(str(opt.get("label") or "").split())[:80]
            if not label:
                continue
            effect: dict[str, Any] = {}
            cat = clean_list(opt.get("category_path"), limit=6, max_len=120)
            if cat:
                effect["category_path"] = cat
            loc = clean_list(opt.get("location_path"), limit=8, max_len=120)
            if loc:
                effect["location_path"] = loc
            for key in ("name", "merge_as"):
                if isinstance(opt.get(key), str) and opt[key].strip():
                    effect[key] = opt[key].strip()[:200]
            if opt.get("choice") in ("accept", "reject"):
                effect["choice"] = opt["choice"]
            options.append({"label": label, "effect": effect})
            if len(options) == MAX_OPTIONS:
                break
        if len(options) >= 2 and any(o["effect"] for o in options):
            out.append({"text": text, "items": indexes, "options": options})
    return out


def _edits_for(effect: dict[str, Any], det_ids: list[str]) -> list[dict[str, Any]]:
    """Rozepíše účinek možnosti na úpravy jednotlivých detekcí."""
    if not effect or not det_ids:
        return []
    merge_as = effect.get("merge_as")
    if merge_as:
        rest = {k: v for k, v in effect.items() if k not in ("merge_as", "name", "choice")}
        first = {"detection_id": det_ids[0], "name": merge_as, "choice": "accept", **rest}
        return [first, *({"detection_id": d, "choice": "reject"} for d in det_ids[1:])]
    return [{"detection_id": d, **effect} for d in det_ids]


# --- Otázky z pravidel (bez AI) ---------------------------------------------------------------


def _rule_where(
    analysis: PhotoAnalysis, rows: list[PhotoDetection], names: dict[uuid.UUID, str]
) -> dict[str, Any] | None:
    """Fotka nemá místo a návrhy umístění se neshodnou → zeptej se, kde to je."""
    if analysis.context_location_id is not None or not rows:
        return None
    suggested = [r.suggested_location_id for r in rows]
    counts = Counter(s for s in suggested if s is not None and s in names)
    if not counts or (len(counts) == 1 and None not in suggested):
        return None  # není z čeho vybírat, nebo se všechny návrhy shodují
    det_ids = [str(r.id) for r in rows]
    options = [
        {
            "label": names[loc_id],
            "edits": [{"detection_id": d, "location_id": str(loc_id)} for d in det_ids],
        }
        for loc_id, _ in counts.most_common(MAX_OPTIONS - 1)
    ]
    return {"kind": "where", "detection_ids": det_ids, "options": options}


def _rule_duplicates(rows: list[PhotoDetection]) -> dict[str, Any] | None:
    """Věci, které už v evidenci nejspíš jsou → přičíst kusy, zapsat znovu, nebo přeskočit."""
    det_ids = [str(r.id) for r in rows if r.matched_item_id is not None]
    if not det_ids:
        return None
    return {
        "kind": "duplicates",
        "detection_ids": det_ids,
        "options": [
            {"label_key": key, "edits": [{"detection_id": d, "choice": choice} for d in det_ids]}
            for key, choice in (("merge", "merge"), ("new", "accept"), ("reject", "reject"))
        ],
    }


def _rule_uncertain(rows: list[PhotoDetection]) -> dict[str, Any] | None:
    """Nálezy s nízkou jistotou (a bez duplicity) → zapsat, nebo zahodit."""
    det_ids = [
        str(r.id)
        for r in rows
        if r.matched_item_id is None
        and r.confidence is not None
        and float(r.confidence) < LOW_CONFIDENCE
    ]
    if not det_ids:
        return None
    return {
        "kind": "uncertain",
        "detection_ids": det_ids,
        "options": [
            {"label_key": key, "edits": [{"detection_id": d, "choice": choice} for d in det_ids]}
            for key, choice in (("accept", "accept"), ("reject", "reject"))
        ],
    }


def build(
    db: Session,
    analysis: PhotoAnalysis,
    rows: list[PhotoDetection | None],
    ai_questions: list[dict[str, Any]],
    limit: int,
) -> list[dict[str, Any]]:
    """Sestaví otázky k uložení do ``photo_analyses.result``.

    ``rows`` jsou detekce v pořadí surového výstupu modelu (``None`` = položka, kterou
    validace zahodila) – podle něj se překládají čísla věcí v otázkách od modelu.
    """
    if limit <= 0:
        return []
    kept = [r for r in rows if r is not None]
    loc_ids = list({r.suggested_location_id for r in kept if r.suggested_location_id})
    names = locations.location_full_names(db, loc_ids)

    questions: list[dict[str, Any]] = []
    where = _rule_where(analysis, kept, names)
    if where:
        questions.append(where)
    for q in ai_questions:
        det_ids = [str(row.id) for i in q["items"] if (row := rows[i]) is not None]
        if not det_ids:
            continue
        questions.append(
            {
                "kind": "ai",
                "text": q["text"],
                "detection_ids": det_ids,
                "options": [
                    {"label": o["label"], "edits": _edits_for(o["effect"], det_ids)}
                    for o in q["options"]
                ],
            }
        )
    for rule in (_rule_duplicates(kept), _rule_uncertain(kept)):
        if rule:
            questions.append(rule)

    questions = questions[:limit]
    for qi, q in enumerate(questions, start=1):
        q["id"] = f"q{qi}"
        for oi, o in enumerate(q["options"], start=1):
            o["id"] = f"o{oi}"
    return questions


def questions_out(
    db: Session, stored: Any, detections: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Otázky pro web: možnosti s úpravami konceptu ve tvaru jako od asistenta při kontrole.

    Otázka, jejíž nálezy už jsou všechny rozhodnuté, se nevrací; neplatné úpravy vypadnou.
    """
    if not isinstance(stored, list):
        return []
    by_id = {d["id"]: (i, d) for i, d in enumerate(detections, start=1)}
    out: list[dict[str, Any]] = []
    for q in stored:
        det_ids = [d for d in q.get("detection_ids", []) if d in by_id]
        if not any(by_id[d][1].get("status") == "pending" for d in det_ids):
            continue
        options: list[dict[str, Any]] = []
        for o in q.get("options", []):
            edits = []
            for raw in o.get("edits", []):
                hit = by_id.get(raw.get("detection_id"))
                if hit is None:
                    continue
                edit = sanitize_edit(db, raw, hit[1], hit[0])
                if edit is not None:
                    edits.append(edit)
            if o.get("edits") and not edits:
                continue  # možnost už nejde použít (např. umístění mezitím zmizelo)
            options.append(
                {
                    "id": o["id"],
                    "label": o.get("label"),
                    "label_key": o.get("label_key"),
                    "edits": edits,
                }
            )
        if len(options) < 2 or not any(o["edits"] for o in options):
            continue
        out.append(
            {
                "id": q["id"],
                "kind": q["kind"],
                "text": q.get("text"),
                "detection_ids": det_ids,
                "indexes": [by_id[d][0] for d in det_ids],
                "options": options,
            }
        )
    return out
