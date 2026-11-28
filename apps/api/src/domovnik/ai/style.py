"""Styl práce AI podle nastavení domácnosti: pevné věty vybrané výčtovou hodnotou.

Do promptu se tudy nikdy nedostane volný text – jen věty z tohoto souboru, zvolené podle
``ai.naming_style``, ``items.granularity``, ``ai.uncertainty`` a ``items.use_home_location``.
Výchozí hodnoty nastavení dávají přesně znění, které bylo v promptech dřív natvrdo.

Každý příjemce (chat, čtení fotek, úprava konceptu) má vlastní formulaci: čtení fotek mluví
o polích JSON výstupu, chat o operacích.
"""

from __future__ import annotations

from typing import Literal

from sqlalchemy.orm import Session

from domovnik.services import settings as settings_service

Target = Literal["chat", "vision", "refine"]

# --- Pojmenování věcí (ai.naming_style) -------------------------------------------------------

NAMING_CHAT = {
    "descriptive": "Názvy piš česky, v jednotném čísle, s velkým počátečním písmenem; značku "
    "a model dávej do polí, ne do názvu.",
    "short": "Názvy piš česky, v jednotném čísle, s velkým počátečním písmenem a co "
    "nejstručněji (jedno až dvě slova, např. „Kladivo“); značku, model a upřesnění dávej do "
    "polí nebo poznámky, ne do názvu.",
    "branded": "Názvy piš česky, v jednotném čísle, s velkým počátečním písmenem; známou "
    "značku uveď přímo v názvu (např. „Kladivo Narex 500 g“) a zároveň ji vyplň do pole brand.",
}
NAMING_VISION = {
    "descriptive": "- `name` je obecný český název v jednotném čísle s velkým počátečním "
    "písmenem („Akušroubovák“); značku a model dej do `brand`/`model`, pokud jsou čitelné.",
    "short": "- `name` je co nejstručnější český název v jednotném čísle s velkým počátečním "
    "písmenem (jedno až dvě slova, „Kladivo“); značku a model dej do `brand`/`model`, pokud "
    "jsou čitelné.",
    "branded": "- `name` je český název v jednotném čísle s velkým počátečním písmenem; "
    "čitelnou značku uveď i v názvu („Kladivo Narex“) a zároveň ji dej do `brand`, model "
    "do `model`.",
}
# úprava konceptu dřív pravidlo o názvech neměla → výchozí styl nepřidává nic
NAMING_REFINE = {
    "descriptive": "",
    "short": "Když měníš nebo doplňuješ název, piš ho co nejstručněji (jedno až dvě slova); "
    "značku a model do polí brand a model.",
    "branded": "Když měníš nebo doplňuješ název a znáš značku, uveď ji i v názvu "
    "(např. „Kladivo Narex“) a zároveň v poli brand.",
}

# --- Podrobnost evidence (items.granularity) --------------------------------------------------

GRANULARITY_VISION = {
    "auto": "- Každou odlišnou věc uveď zvlášť; stejné kusy slouč a uveď `quantity`.",
    "everything": "- Každou odlišnou věc uveď zvlášť, i drobné; stejné kusy slouč a uveď "
    "přesný počet v `quantity`.",
    "important": "- Samostatné předměty uveď zvlášť; drobný materiál (šroubky, hřebíky, "
    "kabely, kancelářské drobnosti) sluč do jedné položky s výstižným názvem a odhadem "
    "množství v `quantity`.",
    "container": "- Nevypisuj jednotlivé drobnosti. Každou krabici, box, zásuvku nebo polici "
    "uveď jako JEDNU položku pojmenovanou podle obsahu nebo popisku („Krabice s vánočními "
    "ozdobami“) a obsah stručně shrň do `notes`. Samostatně uveď jen velké nebo cenné věci "
    "stojící mimo krabice.",
}
GRANULARITY_CHAT = {
    "auto": "",
    "everything": "Podrobnost evidence: zapisuj každou věc zvlášť včetně počtu kusů.",
    "important": "Podrobnost evidence: důležité věci zapisuj zvlášť, drobný materiál slučuj "
    "do jedné položky s odhadem množství.",
    "container": "Podrobnost evidence: stačí krabice a police. Drobnosti nezapisuj "
    "jednotlivě – krabici zapiš jako jednu věc a obsah shrň do poznámky, pokud uživatel "
    "výslovně nechce jinak.",
}

# --- Co dělat při nejistotě (ai.uncertainty) --------------------------------------------------

UNCERTAINTY_CHAT = {
    "ask": "Ptej se jen tehdy, když by odhad mohl uložit věc na špatné místo.",
    "guess_and_flag": "Na umístění, kategorii ani název se NEPTEJ: rozumně odhadni a věci, "
    "u které si nejsi jistý, přidej tag „ke kontrole“. Zeptej se jen, když vůbec nevíš, "
    "o jakou věc jde.",
}
UNCERTAINTY_VISION = {
    "ask": "- `confidence` je tvá jistota 0–1. Neuváděj věci, které nevidíš; nehádej.",
    "guess_and_flag": "- `confidence` je tvá jistota 0–1. Neuváděj věci, které nevidíš. "
    "Věc, kterou vidíš, ale nepoznáš jistě, uveď s nejlepším odhadem a nižší `confidence`.",
}

# --- Stálé místo věcí (items.use_home_location) -----------------------------------------------

HOME_CHAT = (
    "Věci v této domácnosti mají své stálé místo: při zakládání věci vyplň i domovské "
    "umístění (home_location_path nebo home_location_id) – obvykle totéž, kam věc ukládáš. "
    "Když uživatel říká, že věc leží jinde, než kam patří, domovské místo neměň."
)


def _choice(table: dict[str, str], value: object, default: str) -> str:
    return table.get(str(value), table[default])


def naming(db: Session, target: Target) -> str:
    value = settings_service.get_value(db, "ai.naming_style")
    table = {"chat": NAMING_CHAT, "vision": NAMING_VISION, "refine": NAMING_REFINE}[target]
    return _choice(table, value, "descriptive")


def granularity(db: Session, target: Target) -> str:
    if target == "refine":
        return ""
    value = settings_service.get_value(db, "items.granularity")
    return _choice(GRANULARITY_VISION if target == "vision" else GRANULARITY_CHAT, value, "auto")


def uncertainty(db: Session, target: Target) -> str:
    if target == "refine":
        return ""
    value = settings_service.get_value(db, "ai.uncertainty")
    return _choice(UNCERTAINTY_VISION if target == "vision" else UNCERTAINTY_CHAT, value, "ask")


def guess_and_flag(db: Session) -> bool:
    return str(settings_service.get_value(db, "ai.uncertainty")) == "guess_and_flag"


def use_home_location(db: Session) -> bool:
    return bool(settings_service.get_value(db, "items.use_home_location"))


def extra_rules(db: Session, target: Target) -> list[str]:
    """Věty, které se přidávají ZA základní prompt (jen ty, které dřív v promptu nebyly)."""
    out: list[str] = []
    if target == "chat":
        out.append(granularity(db, "chat"))
        if use_home_location(db):
            out.append(HOME_CHAT)
    elif target == "refine":
        out.append(naming(db, "refine"))
    return [s for s in out if s]
