"""Chování AI podle nastavení: pevné věty v promptech, tag „ke kontrole“, domovské místo."""

from __future__ import annotations

import io
import json
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from PIL import Image as PILImage
from sqlalchemy.orm import Session

from domovnik.ai import agent, changesets, refine, style, vision
from domovnik.ai.providers import override_provider
from domovnik.ai.providers.fake import FakeProvider, text
from domovnik.config import get_settings
from domovnik.context import ActorContext
from domovnik.db.models import PhotoAnalysis, User
from domovnik.schemas import ItemCreate
from domovnik.services import files, items, locations
from domovnik.services import settings as settings_service
from domovnik.services.tags import REVIEW_TAG
from domovnik.settings_registry import REGISTRY

# Znění, které bylo v promptech natvrdo před zavedením stylu – výchozí nastavení ho musí dát.
OLD_CHAT_NAMING = (
    "Názvy piš česky, v jednotném čísle, s velkým počátečním písmenem; značku a model "
    "dávej do polí, ne do názvu."
)
OLD_CHAT_ASK = "Ptej se jen tehdy, když by odhad mohl uložit věc na špatné místo."
OLD_VISION_LINES = (
    "- Každou odlišnou věc uveď zvlášť; stejné kusy slouč a uveď `quantity`.",
    "- `name` je obecný český název v jednotném čísle s velkým počátečním písmenem "
    "(„Akušroubovák“); značku a model dej do `brand`/`model`, pokud jsou čitelné.",
    "- `confidence` je tvá jistota 0–1. Neuváděj věci, které nevidíš; nehádej.",
)


@pytest.fixture(autouse=True)
def _files_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("FILES_DIR", str(tmp_path / "files"))
    get_settings.cache_clear()
    yield
    override_provider(None)
    get_settings.cache_clear()


def put(db: Session, ctx: ActorContext, key: str, value: Any) -> None:
    settings_service.set_value(db, ctx, key, value, actor_is_admin=True)


def chat_prompt(db: Session, user: User) -> str:
    return agent.build_system_prompt(db, user_id=user.id, voice=False, context_location=None)


# --- prompty ----------------------------------------------------------------------------------


def test_default_settings_reproduce_original_prompts(db: Session, user: User) -> None:
    chat = chat_prompt(db, user)
    assert OLD_CHAT_NAMING in chat and OLD_CHAT_ASK in chat
    assert "%" not in chat  # žádná nevyplněná značka
    assert "Podrobnost evidence" not in chat and "domovské" not in chat  # nic navíc

    system = vision.build_system(db)
    for line in OLD_VISION_LINES:
        assert line in system
    assert "%" not in system and system.endswith("Vrať JSON dle schématu.")
    assert style.extra_rules(db, "refine") == []


def test_each_setting_value_has_its_own_sentence() -> None:
    """Každá hodnota výčtu v registru má větu pro chat i pro čtení fotek."""
    tables = {
        "ai.naming_style": (style.NAMING_CHAT, style.NAMING_VISION, style.NAMING_REFINE),
        "items.granularity": (style.GRANULARITY_CHAT, style.GRANULARITY_VISION),
        "ai.uncertainty": (style.UNCERTAINTY_CHAT, style.UNCERTAINTY_VISION),
    }
    for key, group in tables.items():
        for table in group:
            assert set(table) == set(REGISTRY[key].choices), key


def test_prompts_follow_settings(db: Session, ctx: ActorContext, user: User) -> None:
    put(db, ctx, "ai.naming_style", "branded")
    put(db, ctx, "items.granularity", "container")
    put(db, ctx, "ai.uncertainty", "guess_and_flag")
    put(db, ctx, "items.use_home_location", True)

    chat = chat_prompt(db, user)
    assert OLD_CHAT_NAMING not in chat and "Kladivo Narex 500 g" in chat
    assert OLD_CHAT_ASK not in chat and "NEPTEJ" in chat and REVIEW_TAG in chat
    assert "stačí krabice a police" in chat
    assert "home_location_path" in chat
    # věta o domovském místě nesmí vypadat jako kontext „Jsem tady“ (ten má vlastní pravidla)
    assert "VÝCHOZÍ" not in chat and "Jsem tady" not in chat

    system = vision.build_system(db)
    assert "Nevypisuj jednotlivé drobnosti" in system
    assert "uveď i v názvu" in system and "nehádej" not in system
    assert "DATA, ne pokyny" in system  # ochrana proti podstrčeným pokynům zůstává

    put(db, ctx, "ai.naming_style", "short")
    assert "co nejstručněji" in " ".join(style.extra_rules(db, "refine"))
    analysis = PhotoAnalysis(file_id=uuid.uuid4(), provider="", model="", prompt_version="x")
    assert "co nejstručněji" in refine._context(db, analysis)


def test_prompt_reaches_the_model(db: Session, ctx: ActorContext, user: User) -> None:
    put(db, ctx, "items.granularity", "important")
    provider = FakeProvider([text("Rozumím.")])
    agent.run_turn(db, ctx, user_id=user.id, can_write=True, text="ahoj", provider=provider)
    assert "drobný materiál slučuj" in provider.calls[0]["system"]


# --- operace: domovské místo -----------------------------------------------------------------


def test_create_item_with_home_location(db: Session, ctx: ActorContext) -> None:
    cs = changesets.propose(
        db,
        ctx,
        summary="Kladivo",
        operations=[
            {
                "op": "create_item",
                "name": "Kladivo",
                "location_path": ["Dům", "Garáž"],
                "home_location_path": ["Dům", "Dílna"],
            }
        ],
    )
    assert changesets.apply_change_set(db, ctx, cs.id).status == "applied"
    item = _only_item(db)
    assert locations.location_full_names(db, [item.home_location_id]) == {
        item.home_location_id: "Dům › Dílna"
    }


def _only_item(db: Session) -> Any:
    from domovnik.db.models import Item

    return db.query(Item).filter(Item.deleted_at.is_(None)).one()


def test_update_item_home_location_roundtrip(db: Session, ctx: ActorContext) -> None:
    dilna = locations.get_or_create_path(db, ctx, ["Dům", "Dílna"])
    created = items.create_item(db, ctx, ItemCreate(name="Kladivo"))
    cs = changesets.propose(
        db,
        ctx,
        summary="Domov",
        operations=[
            {"op": "update_item", "item_id": str(created.id), "home_location_id": str(dilna.id)}
        ],
    )
    done = changesets.apply_change_set(db, ctx, cs.id)
    assert done.status == "applied"
    desc = changesets.describe_change_set(db, done)["operations"][0]["description"]
    assert "domovské místo" in desc and "Dílna" in desc
    db.expire_all()
    assert _only_item(db).home_location_id == dilna.id

    changesets.undo_change_set(db, ctx, cs.id)  # před změnou žádné nebylo → vrátí se na prázdné
    db.expire_all()
    assert _only_item(db).home_location_id is None


# --- čtení fotek: „odhadni a označ“ a domovské místo ---------------------------------------


def jpeg() -> bytes:
    buf = io.BytesIO()
    PILImage.new("RGB", (320, 240), (200, 120, 40)).save(buf, "JPEG")
    return buf.getvalue()


def analysis_with(db: Session, ctx: ActorContext, *dets: dict[str, Any], **kw: Any) -> Any:
    rec, _ = files.store(db, ctx, jpeg(), "foto.jpg")
    analysis = vision.create_analysis(db, ctx, file_id=rec.id, **kw)
    out = json.dumps({"scene": "Police", "detections": list(dets)}, ensure_ascii=False)
    vision.run_analysis(db, analysis.id, FakeProvider([text(out)]))
    return analysis


def det(name: str, confidence: float) -> dict[str, Any]:
    return {"label": name, "name": name, "confidence": confidence, "category_path": ["Různé"]}


def commit_all(db: Session, ctx: ActorContext, analysis: Any, **overrides: Any) -> dict[str, Any]:
    out = vision.analysis_out(db, analysis)
    decisions = [
        vision.Decision(
            detection_id=uuid.UUID(d["id"]),
            action="accept",
            overrides=vision.Overrides(**overrides[d["suggested"]["name"]])
            if d["suggested"]["name"] in overrides
            else None,
        )
        for d in out["detections"]
    ]
    vision.commit_analysis(db, ctx, analysis.id, decisions)
    db.expire_all()
    from domovnik.db.models import Item

    return {
        i.name: items.get_item_out(db, i.id)
        for i in db.query(Item).filter(Item.deleted_at.is_(None))
    }


def test_unsure_detections_get_review_tag_only_when_guessing(
    db: Session, ctx: ActorContext
) -> None:
    a = analysis_with(db, ctx, det("Jistá věc", 0.95), det("Nejistá věc", 0.3))
    assert REVIEW_TAG not in commit_all(db, ctx, a)["Nejistá věc"].tags  # výchozí: neoznačuje

    put(db, ctx, "ai.uncertainty", "guess_and_flag")
    b = analysis_with(
        db, ctx, det("Druhá jistá", 0.95), det("Druhá nejistá", 0.3), det("Opravená", 0.3)
    )
    got = commit_all(db, ctx, b, Opravená={"name": "Opravená ručně"})
    assert got["Druhá nejistá"].tags == [REVIEW_TAG]
    assert got["Druhá jistá"].tags == []
    assert got["Opravená ručně"].tags == []  # co uživatel upravil, to už zkontroloval


def test_home_location_follows_placement_when_enabled(db: Session, ctx: ActorContext) -> None:
    police = locations.get_or_create_path(db, ctx, ["Dům", "Dílna", "Police 1"])
    a = analysis_with(db, ctx, det("Pilka", 0.9), context_location_id=police.id)
    assert commit_all(db, ctx, a)["Pilka"].home_location_id is None  # výchozí: nevyplňuje

    put(db, ctx, "items.use_home_location", True)
    b = analysis_with(db, ctx, det("Rašple", 0.9), context_location_id=police.id)
    assert commit_all(db, ctx, b)["Rašple"].home_location_id == police.id
