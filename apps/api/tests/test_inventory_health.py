"""Zdraví inventáře: skóre, složky a úkoly."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from domovnik.context import ActorContext
from domovnik.main import app
from domovnik.ratelimit import login_limiter
from domovnik.schemas import ItemCreate, LocationCreate, PlacementIn
from domovnik.services import capture, categories, items, locations, stats, walkthrough
from domovnik.services import settings as settings_service
from domovnik.services.tags import REVIEW_TAG

PASSWORD = "correct horse battery"


def test_empty_inventory_has_no_score(db: Session, ctx: ActorContext) -> None:
    health = stats.inventory_health(db, user_id=ctx.actor_id)
    assert health["score"] is None and health["items"] == 0 and health["tasks"] == []


def test_score_components_and_tasks(db: Session, ctx: ActorContext) -> None:
    dum = locations.create_location(db, ctx, LocationCreate(name="Dům", kind="building"))
    garaz = locations.create_location(
        db, ctx, LocationCreate(name="Garáž", kind="room", parent_id=dum.id)
    )
    naradi = categories.get_or_create_path(db, ctx, ["Nářadí"])
    here = [PlacementIn(location_id=garaz.id)]
    items.create_item(db, ctx, ItemCreate(name="Kladivo", category_id=naradi.id, placements=here))
    items.create_item(db, ctx, ItemCreate(name="Pilka", placements=here, tags=[REVIEW_TAG.upper()]))
    items.create_item(db, ctx, ItemCreate(name="Cosi"))
    items.create_item(db, ctx, ItemCreate(name="Něco", category_id=naradi.id))

    health = stats.inventory_health(db, user_id=ctx.actor_id)
    comp = {c["key"]: (c["ok"], c["total"]) for c in health["components"]}
    assert comp == {
        "placed": (2, 4),
        "categorized": (2, 4),
        "reviewed": (3, 4),  # tag se pozná bez ohledu na velikost písmen
        "walkthrough": (0, 1),
        "photo": (0, 4),
    }
    # vážený průměr: (0.5·3 + 0.5·2 + 0.75·2 + 0·2 + 0·1) / 10 = 0.4
    assert health["score"] == 40
    assert [(t["key"], t["count"]) for t in health["tasks"]] == [
        ("review", 1),
        ("unplaced", 2),
        ("uncategorized", 2),
    ]
    assert health["tasks"][0]["link"] == "/items?tag=ke kontrole"

    # hotová obchůzka a čekající příjem se projeví
    walkthrough.mark(db, ctx, garaz.id, "done")
    row = capture.create_capture(db, ctx, kind="text", text="poznámka")
    row.status = "ready"
    db.flush()
    after = stats.inventory_health(db, user_id=ctx.actor_id)
    assert after["score"] == 60
    assert after["tasks"][0] == {"key": "capture", "count": 1, "link": "/capture"}

    # vypnuté moduly do skóre ani do úkolů nemluví
    for key in ("modules.walkthrough", "modules.capture"):
        settings_service.set_value(db, ctx, key, False, actor_is_admin=True)
    off = stats.inventory_health(db, user_id=ctx.actor_id)
    assert {c["key"]: c["total"] for c in off["components"]}["walkthrough"] == 0
    assert "capture" not in {t["key"] for t in off["tasks"]}
    assert off["score"] == 50  # (1.5 + 1 + 1.5 + 0) / 8


@pytest.fixture
def client(clean_db: None) -> Iterator[TestClient]:
    login_limiter._events.clear()
    with TestClient(app) as c:
        r = c.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD})
        assert r.status_code == 201, r.text
        c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
        yield c


def test_health_http(client: TestClient) -> None:
    r: Any = client.get("/api/v1/stats/health")
    assert r.status_code == 200
    assert r.json() == {
        "score": None,
        "items": 0,
        "components": [
            {"key": k, "ok": 0, "total": 0}
            for k in ("placed", "categorized", "reviewed", "walkthrough", "photo")
        ],
        "tasks": [],
    }
    client.post("/api/v1/items", json={"name": "Kladivo"})
    assert client.get("/api/v1/stats/health").json()["tasks"][0]["key"] == "unplaced"
