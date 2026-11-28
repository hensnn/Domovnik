"""Obchůzka: místnosti, zastávky, postup a práva."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from domovnik.context import ActorContext
from domovnik.errors import NotFound, ValidationFailed
from domovnik.main import app
from domovnik.ratelimit import login_limiter
from domovnik.schemas import ItemCreate, LocationCreate, PlacementIn
from domovnik.services import items, locations, walkthrough

PASSWORD = "correct horse battery"


def loc(db: Session, ctx: ActorContext, name: str, kind: str, parent: Any = None) -> Any:
    return locations.create_location(
        db,
        ctx,
        LocationCreate(name=name, kind=kind, parent_id=parent.id if parent else None),  # type: ignore[arg-type]
    )


def house(db: Session, ctx: ActorContext) -> dict[str, Any]:
    dum = loc(db, ctx, "Dům", "building")
    dilna = loc(db, ctx, "Dílna", "room", dum)
    regal = loc(db, ctx, "Regál", "furniture", dilna)
    p1 = loc(db, ctx, "Police 1", "shelf", regal)
    kumbal = loc(db, ctx, "Kumbál", "room", dilna)  # místnost v místnosti = jen zastávka
    kuchyn = loc(db, ctx, "Kuchyň", "room", dum)
    return {
        "dum": dum,
        "dilna": dilna,
        "regal": regal,
        "p1": p1,
        "kumbal": kumbal,
        "kuchyn": kuchyn,
    }


def test_overview_counts_stops_and_progress(db: Session, ctx: ActorContext) -> None:
    h = house(db, ctx)
    items.create_item(
        db, ctx, ItemCreate(name="Kladivo", placements=[PlacementIn(location_id=h["p1"].id)])
    )
    ov = walkthrough.overview(db)
    by_name = {r["location"]["name"]: r for r in ov["rooms"]}
    assert set(by_name) == {"Dílna", "Kuchyň"}  # vnořená místnost není samostatná
    assert by_name["Dílna"]["stops_total"] == 4 and by_name["Dílna"]["state"] == "todo"
    assert by_name["Dílna"]["item_count"] == 1
    assert by_name["Kuchyň"]["stops_total"] == 1  # místnost sama je zastávka
    assert ov["stops_total"] == 5 and ov["stops_resolved"] == 0

    walkthrough.mark(db, ctx, h["p1"].id, "done")
    walkthrough.mark(db, ctx, h["regal"].id, "skipped")
    dilna = {r["location"]["name"]: r for r in walkthrough.overview(db)["rooms"]}["Dílna"]
    assert (dilna["stops_done"], dilna["stops_skipped"], dilna["state"]) == (1, 1, "in_progress")

    walkthrough.mark(db, ctx, h["kuchyn"].id, "done")
    done = {r["location"]["name"]: r for r in walkthrough.overview(db)["rooms"]}["Kuchyň"]
    assert done["state"] == "done"
    assert walkthrough.overview(db)["stops_resolved"] == 3


def test_room_lists_stops_in_tree_order_with_state(db: Session, ctx: ActorContext) -> None:
    h = house(db, ctx)
    walkthrough.mark(db, ctx, h["p1"].id, "done")
    detail = walkthrough.room(db, h["dilna"].id)
    assert [(s["name"], s["depth"], s["state"]) for s in detail["stops"]] == [
        ("Dílna", 0, "todo"),
        ("Kumbál", 1, "todo"),
        ("Regál", 1, "todo"),
        ("Police 1", 2, "done"),
    ]
    assert detail["stops"][0]["parent_id"] is None
    assert detail["stops"][3]["parent_id"] == str(h["regal"].id)
    assert detail["stops"][3]["marked_at"] is not None

    # změna a zrušení značky
    walkthrough.mark(db, ctx, h["p1"].id, "skipped")
    assert walkthrough.room(db, h["dilna"].id)["stops_skipped"] == 1
    assert walkthrough.mark(db, ctx, h["p1"].id, None)["state"] == "todo"
    assert walkthrough.room(db, h["dilna"].id)["state"] == "todo"


def test_without_rooms_second_level_is_used(db: Session, ctx: ActorContext) -> None:
    assert walkthrough.overview(db) == {"rooms": [], "stops_total": 0, "stops_resolved": 0}
    garaz = loc(db, ctx, "Garáž", "other")
    assert [r["location"]["name"] for r in walkthrough.overview(db)["rooms"]] == ["Garáž"]
    loc(db, ctx, "Regál A", "furniture", garaz)
    loc(db, ctx, "Regál B", "furniture", garaz)
    assert [r["location"]["name"] for r in walkthrough.overview(db)["rooms"]] == [
        "Regál A",
        "Regál B",
    ]


def test_archived_and_missing_locations(db: Session, ctx: ActorContext) -> None:
    h = house(db, ctx)
    locations.archive_location(db, ctx, h["kuchyn"].id)
    with pytest.raises(ValidationFailed):
        walkthrough.mark(db, ctx, h["kuchyn"].id, "done")
    with pytest.raises(NotFound):
        walkthrough.room(db, h["kuchyn"].id)
    assert [r["location"]["name"] for r in walkthrough.overview(db)["rooms"]] == ["Dílna"]

    # smazání umístění vezme značku s sebou
    walkthrough.mark(db, ctx, h["p1"].id, "done")
    locations.delete_location(db, ctx, h["p1"].id)
    assert walkthrough.room(db, h["dilna"].id)["stops_done"] == 0


@pytest.fixture
def client(clean_db: None) -> Iterator[TestClient]:
    login_limiter._events.clear()
    with TestClient(app) as c:
        r = c.post("/api/v1/auth/setup", json={"username": "admin", "password": PASSWORD})
        assert r.status_code == 201, r.text
        c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
        yield c


def ok(r: Any, code: int = 200) -> Any:
    assert r.status_code == code, f"{r.status_code}: {r.text}"
    return r.json() if r.content else None


def test_walkthrough_http_and_permissions(client: TestClient) -> None:
    dum = ok(client.post("/api/v1/locations", json={"name": "Dům", "kind": "building"}), 201)
    room = ok(
        client.post(
            "/api/v1/locations", json={"name": "Garáž", "kind": "room", "parent_id": dum["id"]}
        ),
        201,
    )
    ov = ok(client.get("/api/v1/walkthrough"))
    assert ov["rooms"][0]["location"]["full_name"] == "Dům › Garáž"
    assert ok(client.put(f"/api/v1/walkthrough/{room['id']}", json={"state": "done"})) == {
        "location_id": room["id"],
        "state": "done",
    }
    assert ok(client.get(f"/api/v1/walkthrough/{room['id']}"))["state"] == "done"
    assert client.put(f"/api/v1/walkthrough/{room['id']}", json={"state": "nic"}).status_code == 422
    ok(client.put(f"/api/v1/walkthrough/{room['id']}", json={"state": "todo"}))
    assert ok(client.get("/api/v1/walkthrough"))["stops_resolved"] == 0

    ok(
        client.post(
            "/api/v1/users", json={"username": "host", "password": PASSWORD, "role": "viewer"}
        ),
        201,
    )
    with TestClient(app) as v:
        me = ok(v.post("/api/v1/auth/login", json={"username": "host", "password": PASSWORD}))
        assert ok(v.get("/api/v1/walkthrough"))["stops_total"] == 1  # číst smí
        denied = v.put(
            f"/api/v1/walkthrough/{room['id']}",
            json={"state": "done"},
            headers={"X-CSRF-Token": me["csrf_token"]},
        )
        assert denied.status_code == 403
