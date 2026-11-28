"""Testy úvodního dotazníku: tabulka pravidel, náhled, použití, vrácení a práva."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from domovnik.ai import changesets
from domovnik.context import ActorContext
from domovnik.db.models import User
from domovnik.errors import Conflict, Forbidden, ValidationFailed
from domovnik.main import app
from domovnik.ratelimit import login_limiter
from domovnik.schemas import LocationCreate
from domovnik.services import knowledge, locations, onboarding
from domovnik.services import settings as settings_service
from domovnik.settings_registry import REGISTRY

PASSWORD = "correct horse battery"

FULL: dict[str, list[str]] = {
    "goals": ["find", "declutter"],
    "areas": ["tools", "documents"],
    "detail": ["container"],
    "fields": ["minimal"],
    "housing": ["house"],
    "rooms": ["kitchen", "garage", "custom:Kotelna"],
    "fixed_places": ["no"],
    "labels": ["handwritten"],
    "ai_autonomy": ["small"],
    "ai_uncertain": ["guess"],
    "naming": ["short"],
    "watch": ["nothing"],
}


def settings_of(plan: onboarding.Plan) -> dict[str, Any]:
    return {s.key: s.value for s in plan.settings}


# --- tabulka pravidel (bez databáze) --------------------------------------------------------


def test_no_answers_means_empty_plan() -> None:
    for scope in ("household", "user"):
        plan = onboarding.evaluate({}, scope=scope)  # type: ignore[arg-type]
        assert not plan.settings and not plan.knowledge
        assert not plan.locations and not plan.categories and not plan.next_steps
        assert onboarding.profile_out(plan.scores)["top"] == []


def test_every_planned_setting_is_valid_for_the_registry() -> None:
    """Každá možnost každé otázky musí dát hodnotu, kterou registr přijme."""
    for q in onboarding.QUESTIONS:
        for option in q.options:
            plan = onboarding.evaluate({q.id: [option]}, scope=q.scope)
            for s in plan.settings:
                settings_service.validate_value(REGISTRY[s.key], s.value)


@pytest.mark.parametrize(
    ("answers", "expected"),
    [
        ({"detail": ["container"]}, {"items.granularity": "container"}),
        ({"detail": ["mixed"]}, {"items.granularity": "important"}),
        ({"fields": ["minimal"]}, {"ui.item_fields": "minimal", "items.show_prices": False}),
        (
            {"fields": ["standard"], "goals": ["value"]},
            {"ui.item_fields": "standard", "items.show_prices": True},
        ),
        ({"fields": ["extended"]}, {"ui.item_fields": "full", "items.show_prices": True}),
        ({"fixed_places": ["yes"]}, {"items.use_home_location": True}),
        ({"fixed_places": ["partly"]}, {"items.use_home_location": False}),
        ({"labels": ["qr"]}, {"modules.labels": True}),
        ({"labels": ["none"]}, {"modules.labels": False}),
        ({"ai_autonomy": ["all"]}, {"ai.trust_level": "auto_all"}),
        (
            {"ai_uncertain": ["guess"]},
            {"ai.uncertainty": "guess_and_flag", "ai.followup_max_questions": 0},
        ),
        ({"ai_uncertain": ["ask"]}, {"ai.uncertainty": "ask", "ai.followup_max_questions": 3}),
        ({"naming": ["branded"]}, {"ai.naming_style": "branded"}),
    ],
)
def test_household_rules(answers: dict[str, list[str]], expected: dict[str, Any]) -> None:
    got = settings_of(onboarding.evaluate(answers, scope="household"))
    for key, value in expected.items():
        assert got[key] == value, key


def test_dashboard_widgets_follow_goals_and_watch() -> None:
    plain = settings_of(onboarding.evaluate({"goals": ["find"]}, scope="household"))
    assert "low_stock" not in plain["ui.dashboard_widgets"]
    assert "notifications.low_stock" not in plain  # na „co hlídat“ nikdo neodpověděl
    stock = settings_of(
        onboarding.evaluate({"goals": ["stock"], "watch": ["warranty"]}, scope="household")
    )
    assert {"low_stock", "expiring", "warranty"} <= set(stock["ui.dashboard_widgets"])
    assert stock["notifications.low_stock"] is True


def test_structure_knowledge_and_profile() -> None:
    plan = onboarding.evaluate(onboarding.validate_answers(FULL, "household"), scope="household")
    assert [loc.path for loc in plan.locations] == [
        ("Dům",),
        ("Dům", "Kuchyň"),
        ("Dům", "Garáž"),
        ("Dům", "Kotelna"),
    ]
    assert plan.locations[0].kind == "building" and plan.locations[1].kind == "room"
    assert ("Nářadí", "Ruční nářadí") in [c.path for c in plan.categories]
    assert [k.slug for k in plan.knowledge] == ["rucne-psane-popisky"]
    profile = onboarding.profile_out(plan.scores)
    assert profile["top"] == ["find"] and profile["percent"]["find"] == 100
    # druhý profil se uvede, jen když má aspoň 70 % bodů prvního
    assert onboarding.top_of({"find": 10, "organize": 7, "stock": 6, "assets": 0}) == [
        "find",
        "organize",
    ]
    assert onboarding.top_of({"find": 10, "organize": 6, "stock": 0, "assets": 0}) == ["find"]
    assert plan.next_steps == ["walkthrough", "add_photo"]

    flat = onboarding.evaluate({"housing": ["flat"]}, scope="household")
    assert [loc.path for loc in flat.locations] == [("Byt",)]
    mixed = onboarding.evaluate({"detail": ["mixed"]}, scope="household")
    assert [k.enabled for k in mixed.knowledge] == [False]  # šablona čeká na úpravu adminem


def test_user_rules() -> None:
    plan = onboarding.evaluate(
        {"input": ["voice"], "rhythm": ["both"], "device": ["phone"], "gloves": ["yes"]},
        scope="user",
    )
    assert settings_of(plan) == {
        "ui.primary_input": "voice",
        "ui.default_view": "cards",
        "ui.large_buttons": True,
        "voice.speak_replies": "always",
    }
    assert plan.next_steps == ["walkthrough", "capture"]
    both = onboarding.evaluate({"device": ["both"], "gloves": ["no"]}, scope="user")
    assert settings_of(both) == {"ui.large_buttons": False}


def test_answers_are_validated() -> None:
    v = onboarding.validate_answers
    assert v({"goals": [], "detail": "container"}, "household") == {"detail": ["container"]}
    for bad in (
        {"nic": ["x"]},  # neznámá otázka
        {"input": ["photo"]},  # otázka z jiné části
        {"detail": ["obrovsky"]},  # neznámá možnost
        {"detail": ["container", "mixed"]},  # jedna možnost
        {"goals": ["find", "stock", "value", "moving"]},  # nejvýš tři
        {"areas": ["custom:Něco"]},  # vlastní hodnota jen u místností
        {"rooms": ["custom:" + "x" * 61]},
    ):
        with pytest.raises(ValidationFailed):
            v(bad, "household")


# --- náhled a použití -----------------------------------------------------------------------


def ids(preview: dict[str, Any]) -> set[str]:
    return {i["id"] for i in preview["items"]}


def test_apply_creates_everything_and_second_run_is_noop(db: Session, ctx: ActorContext) -> None:
    uid = ctx.actor_id
    assert uid is not None
    before = onboarding.preview(db, user_id=uid, is_admin=True, scope="household", answers=FULL)
    assert {"set:items.granularity", "kn:rucne-psane-popisky", "loc:Dům/Kotelna"} <= ids(before)
    current = next(i for i in before["items"] if i["id"] == "set:items.granularity")
    assert current["current"] == "auto" and current["value"] == "container"

    res = onboarding.apply(db, ctx, user_id=uid, is_admin=True, scope="household", answers=FULL)
    assert res["change_set"]["status"] == "applied" and res["knowledge_added"] == 1
    assert settings_service.get_value(db, "items.granularity") == "container"
    assert settings_service.get_value(db, "ai.trust_level") == "auto_small"
    assert locations.path_exists(db, ["Dům", "Kotelna"])
    kinds = {loc.name: loc.kind for loc in locations.list_locations(db)}
    assert kinds["Dům"] == "building" and kinds["Garáž"] == "room"
    assert [e.title for e in knowledge.list_entries(db)] == ["Ručně psané popisky"]

    st = onboarding.status(db, user_id=uid)
    assert not st["household_pending"] and st["user_pending"]
    assert st["household"]["profile"]["top"][0] == "find"

    # podruhé už není co měnit: prázdný náhled, žádný balíček změn
    again = onboarding.preview(db, user_id=uid, is_admin=True, scope="household", answers=FULL)
    assert again["items"] == []
    res2 = onboarding.apply(db, ctx, user_id=uid, is_admin=True, scope="household", answers=FULL)
    assert res2["change_set"] is None and res2["settings_changed"] == 0


def test_structure_can_be_undone_and_settings_reverted(db: Session, ctx: ActorContext) -> None:
    uid = ctx.actor_id
    assert uid is not None
    settings_service.set_value(db, ctx, "ai.naming_style", "branded", actor_is_admin=True)
    res = onboarding.apply(db, ctx, user_id=uid, is_admin=True, scope="household", answers=FULL)

    changesets.undo_change_set(db, ctx, uuid.UUID(res["change_set"]["id"]))
    assert locations.list_locations(db) == []  # i budova byla výslovná operace

    onboarding.revert(db, ctx, uuid.UUID(res["response_id"]), user_id=uid, is_admin=True)
    assert settings_service.get_value(db, "ai.naming_style") == "branded"  # dřívější hodnota
    assert settings_service.get_value(db, "items.granularity") == "auto"  # řádek zmizel
    assert settings_service.stored_value(db, "items.granularity") == (False, None)
    assert knowledge.list_entries(db) == []
    assert onboarding.status(db, user_id=uid)["household_pending"]
    with pytest.raises(Conflict):
        onboarding.revert(db, ctx, uuid.UUID(res["response_id"]), user_id=uid, is_admin=True)


def test_existing_building_is_reused(db: Session, ctx: ActorContext) -> None:
    uid = ctx.actor_id
    assert uid is not None
    home = locations.create_location(db, ctx, LocationCreate(name="Náš domek", kind="building"))
    locations.create_location(db, ctx, LocationCreate(name="kuchyň", parent_id=home.id))
    pre = onboarding.preview(
        db,
        user_id=uid,
        is_admin=True,
        scope="household",
        answers={"housing": ["house"], "rooms": ["kitchen", "garage"]},
    )
    # žádný druhý „Dům“; kuchyň už existuje (bez ohledu na velikost písmen)
    assert ids(pre) == {"loc:Náš domek/Garáž"}


def test_skipping_parent_skips_children(db: Session, ctx: ActorContext) -> None:
    uid = ctx.actor_id
    assert uid is not None
    res = onboarding.apply(
        db,
        ctx,
        user_id=uid,
        is_admin=True,
        scope="household",
        answers={"housing": ["house"], "rooms": ["kitchen"], "areas": ["tools"]},
        skip={"loc:Dům", "cat:Nářadí/Ruční nářadí"},
    )
    assert locations.list_locations(db) == []  # nevznikl ani „Dům“ druhu other
    ops = [o["description"] for o in res["change_set"]["operations"]]
    assert len(ops) == 3 and not any("Ruční nářadí" in o for o in ops)


def test_failed_structure_changes_nothing(
    db: Session, ctx: ActorContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = ctx.actor_id
    assert uid is not None
    real = changesets.apply_change_set

    def failing(db_: Session, ctx_: ActorContext, cs_id: Any, **kw: Any) -> Any:
        cs = real(db_, ctx_, cs_id, **kw)
        cs.status = "failed"
        return cs

    monkeypatch.setattr(changesets, "apply_change_set", failing)
    with pytest.raises(Conflict):
        onboarding.apply(db, ctx, user_id=uid, is_admin=True, scope="household", answers=FULL)
    assert settings_service.get_value(db, "items.granularity") == "auto"
    assert knowledge.list_entries(db) == [] and locations.list_locations(db) == []
    assert onboarding.status(db, user_id=uid)["household_pending"]


def test_member_fills_only_personal_part(db: Session, ctx: ActorContext) -> None:
    member = User(username="clen", display_name="Člen", password_hash=None, role="member")
    db.add(member)
    db.flush()
    mctx = ActorContext(actor_id=member.id, source="ui")
    for call in (onboarding.preview, onboarding.apply):
        kw: dict[str, Any] = {"user_id": member.id, "is_admin": False, "scope": "household"}
        with pytest.raises(Forbidden):
            if call is onboarding.preview:
                onboarding.preview(db, answers=FULL, **kw)
            else:
                onboarding.apply(db, mctx, answers=FULL, **kw)

    onboarding.apply(
        db,
        mctx,
        user_id=member.id,
        is_admin=False,
        scope="user",
        answers={"input": ["voice"], "device": ["phone"]},
    )
    # zapsalo se jen jemu, ne všem
    assert settings_service.get_value(db, "ui.primary_input", member.id) == "voice"
    assert settings_service.get_value(db, "ui.primary_input", ctx.actor_id) == "photo"
    st = onboarding.status(db, user_id=member.id)
    assert not st["user_pending"] and st["household_pending"]

    admin_id = ctx.actor_id
    assert admin_id is not None
    onboarding.skip_questionnaire(db, ctx, user_id=admin_id, is_admin=True, scope="household")
    assert not onboarding.status(db, user_id=member.id)["household_pending"]
    with pytest.raises(Forbidden):
        onboarding.skip_questionnaire(
            db, mctx, user_id=member.id, is_admin=False, scope="household"
        )


# --- HTTP -----------------------------------------------------------------------------------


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


def test_onboarding_http_flow(client: TestClient) -> None:
    start = ok(client.get("/api/v1/onboarding"))
    assert len(start["questions"]) == 16 and start["status"]["household_pending"]
    assert {q["scope"] for q in start["questions"]} == {"household", "user"}

    body = {"scope": "household", "answers": {"housing": ["flat"], "rooms": ["kitchen"]}}
    pre = ok(client.post("/api/v1/onboarding/preview", json=body))
    assert {i["id"] for i in pre["items"]} == {"loc:Byt", "loc:Byt/Kuchyň"}
    assert (
        client.post(
            "/api/v1/onboarding/preview", json={"scope": "household", "answers": {"x": ["y"]}}
        ).status_code
        == 422
    )

    res = ok(client.post("/api/v1/onboarding/apply", json=body))
    names = {loc["full_name"] for loc in ok(client.get("/api/v1/locations"))}
    assert names == {"Byt", "Byt › Kuchyň"}
    ok(client.post(f"/api/v1/ai/change-sets/{res['change_set']['id']}/undo"))
    assert ok(client.get("/api/v1/locations")) == []
    ok(client.post(f"/api/v1/onboarding/{res['response_id']}/revert"), 204)
    assert ok(client.get("/api/v1/onboarding"))["status"]["household_pending"]

    ok(
        client.post(
            "/api/v1/users", json={"username": "clen", "password": PASSWORD, "role": "member"}
        ),
        201,
    )
    with TestClient(app) as m:
        me = ok(m.post("/api/v1/auth/login", json={"username": "clen", "password": PASSWORD}))
        mh = {"X-CSRF-Token": me["csrf_token"]}
        assert m.post("/api/v1/onboarding/apply", json=body, headers=mh).status_code == 403
        assert (
            m.post("/api/v1/onboarding/skip", json={"scope": "household"}, headers=mh).status_code
            == 403
        )
        mine = {"scope": "user", "answers": {"gloves": ["yes"]}}
        ok(m.post("/api/v1/onboarding/apply", json=mine, headers=mh))
        large = next(s for s in ok(m.get("/api/v1/settings")) if s["key"] == "ui.large_buttons")
        assert large["value"] is True and "basic" in large["tags"]
        assert not ok(m.get("/api/v1/onboarding"))["status"]["user_pending"]
    admin_view = next(
        s for s in ok(client.get("/api/v1/settings")) if s["key"] == "ui.large_buttons"
    )
    assert admin_view["value"] is False  # osobní volba člena se netýká ostatních
