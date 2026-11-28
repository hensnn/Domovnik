"""Doplňující otázky k zatřídění: z pravidel, od modelu, převod na úpravy konceptu, chat."""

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

from domovnik.ai import agent, followup, vision
from domovnik.ai.providers import override_provider
from domovnik.ai.providers.fake import DemoProvider, FakeProvider, call, text
from domovnik.config import get_settings
from domovnik.context import ActorContext
from domovnik.db.models import User
from domovnik.schemas import ItemCreate, PlacementIn
from domovnik.services import files, items, locations
from domovnik.services import settings as settings_service


@pytest.fixture(autouse=True)
def _files_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("FILES_DIR", str(tmp_path / "files"))
    get_settings.cache_clear()
    yield
    override_provider(None)
    get_settings.cache_clear()


def jpeg() -> bytes:
    buf = io.BytesIO()
    PILImage.new("RGB", (320, 240), (90, 140, 200)).save(buf, "JPEG")
    return buf.getvalue()


def det(name: str, confidence: float = 0.9, **kw: Any) -> dict[str, Any]:
    return {"label": name, "name": name, "confidence": confidence, "category_path": [], **kw}


def analyze(
    db: Session, ctx: ActorContext, body: dict[str, Any], **kw: Any
) -> tuple[Any, FakeProvider]:
    provider = FakeProvider([text(json.dumps(body, ensure_ascii=False))])
    rec, _ = files.store(db, ctx, jpeg(), "foto.jpg")
    analysis = vision.create_analysis(db, ctx, file_id=rec.id, **kw)
    vision.run_analysis(db, analysis.id, provider)
    return analysis, provider


def by_kind(out: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {q["kind"]: q for q in out["questions"]}


# --- otázky od modelu -------------------------------------------------------------------------


def test_model_questions_become_draft_edits(db: Session, ctx: ActorContext) -> None:
    police = locations.get_or_create_path(db, ctx, ["Dům", "Dílna", "Police 1"])
    body = {
        "detections": [
            det("Kladivo"),
            {"label": "", "name": ""},  # vadná položka: čísla věcí se nesmí posunout
            det("Šroubky"),
            det("Hřebíky"),
        ],
        "questions": [
            {
                "text": "Kam  zařadit   kladivo?",
                "items": [1],
                "options": [
                    {"label": "Nářadí › Ruční", "category_path": ["Nářadí", "Ruční"]},
                    {"label": "Na Polici 1", "location_path": ["Dům", "Dílna", "Police 1"]},
                    {"label": "Nová police", "location_path": ["Dům", "Dílna", "Police 9"]},
                    {"label": "Nechat"},
                    {"label": "Pátá možnost se ořízne", "choice": "reject"},
                ],
            },
            {
                "text": "Drobnosti zapsat zvlášť?",
                "items": [3, 4, 99],
                "options": [
                    {"label": "Jako jednu položku", "merge_as": "Spojovací materiál – směs"},
                    {"label": "Zvlášť", "choice": "accept"},
                ],
            },
            {"text": "Bez účinku", "items": [1], "options": [{"label": "A"}, {"label": "B"}]},
            {"text": "Neplatná čísla", "items": [42], "options": [{"label": "A", "name": "X"}]},
            "nesmysl",
        ],
    }
    analysis, provider = analyze(db, ctx, body, context_location_id=police.id)
    assert provider.calls[0]["json_schema"] is vision.SCHEMA
    assert "`questions` nejvýš 3" in provider.calls[0]["system"]

    out = vision.analysis_out(db, analysis)
    names = {d["id"]: d["suggested"]["name"] for d in out["detections"]}
    qs = out["questions"]
    assert [q["kind"] for q in qs] == ["ai", "ai"]

    q1 = qs[0]
    assert q1["text"] == "Kam zařadit kladivo?" and len(q1["options"]) == 4
    assert [names[d] for d in q1["detection_ids"]] == ["Kladivo"]
    cat, existing, new, keep = q1["options"]
    assert cat["edits"][0]["changes"] == {"category_path": ["Nářadí", "Ruční"]}
    assert existing["edits"][0]["changes"] == {"location_id": str(police.id)}
    assert existing["edits"][0]["location"]["is_new"] is False
    assert new["edits"][0]["changes"] == {"location_path": ["Dům", "Dílna", "Police 9"]}
    assert new["edits"][0]["location"] == {
        "id": None,
        "path": ["Dům", "Dílna", "Police 9"],
        "label": "Dům › Dílna › Police 9",
        "is_new": True,
    }
    assert keep["edits"] == []  # „nechat, jak je“

    q2 = qs[1]
    assert sorted(names[d] for d in q2["detection_ids"]) == ["Hřebíky", "Šroubky"]
    merged = q2["options"][0]["edits"]
    kept = next(e for e in merged if e.get("choice") == "accept")
    dropped = next(e for e in merged if e.get("choice") == "reject")
    assert kept["changes"] == {"name": "Spojovací materiál – směs"}
    assert names[kept["detection_id"]] == "Šroubky" and names[dropped["detection_id"]] == "Hřebíky"
    # index v úpravě odpovídá pořadí detekce v kontrole (od 1)
    order = [d["id"] for d in out["detections"]]
    assert all(order[e["index"] - 1] == e["detection_id"] for e in merged)


def test_limit_and_guess_mode_turn_questions_off(db: Session, ctx: ActorContext) -> None:
    body = {
        "detections": [det("Lampa")],
        "questions": [
            {
                "text": f"Otázka {i}?",
                "items": [1],
                "options": [{"label": "A", "name": f"Lampa {i}"}, {"label": "B"}],
            }
            for i in range(5)
        ],
    }
    a, _ = analyze(db, ctx, body)
    assert len(vision.analysis_out(db, a)["questions"]) == 3  # výchozí limit

    settings_service.set_value(db, ctx, "ai.followup_max_questions", 1, actor_is_admin=True)
    b, _ = analyze(db, ctx, body)
    assert len(vision.analysis_out(db, b)["questions"]) == 1

    for key, value in (("ai.followup_max_questions", 0), ("ai.uncertainty", "guess_and_flag")):
        settings_service.set_value(db, ctx, "ai.followup_max_questions", 3, actor_is_admin=True)
        settings_service.set_value(db, ctx, "ai.uncertainty", "ask", actor_is_admin=True)
        settings_service.set_value(db, ctx, key, value, actor_is_admin=True)
        c, provider = analyze(db, ctx, body)
        assert vision.analysis_out(db, c)["questions"] == []
        sent = provider.calls[0]
        assert sent["json_schema"] is vision.SCHEMA_PLAIN and "questions" not in sent["system"]
        assert "questions" not in sent["json_schema"]["properties"]


# --- otázky z pravidel (bez AI) ----------------------------------------------------------------


def test_rule_questions_where_duplicates_uncertain(db: Session, ctx: ActorContext) -> None:
    garaz = locations.get_or_create_path(db, ctx, ["Dům", "Garáž"])
    sklep = locations.get_or_create_path(db, ctx, ["Dům", "Sklep"])
    items.create_item(
        db, ctx, ItemCreate(name="Akušroubovák", placements=[PlacementIn(location_id=garaz.id)])
    )
    items.create_item(
        db,
        ctx,
        ItemCreate(name="Zavařovací sklenice", placements=[PlacementIn(location_id=sklep.id)]),
    )
    body = {
        "detections": [
            det("Akušroubovák"),  # duplicita → návrh Garáž
            det("Zavařovací sklenice velká"),  # podobná věc → návrh Sklep
            det("Neznámý předmět", 0.3),  # nejistý, bez návrhu místa
        ]
    }
    analysis, _ = analyze(db, ctx, body)
    out = vision.analysis_out(db, analysis)
    q = by_kind(out)
    assert set(q) == {"where", "duplicates", "uncertain"}
    assert out["questions"][0]["kind"] == "where"  # nejdřív kam, pak ostatní

    where = q["where"]
    assert len(where["detection_ids"]) == 3 and where["text"] is None
    assert {o["label"] for o in where["options"]} == {"Dům › Garáž", "Dům › Sklep"}
    pick = next(o for o in where["options"] if o["label"] == "Dům › Sklep")
    assert {e["changes"]["location_id"] for e in pick["edits"]} == {str(sklep.id)}
    assert len(pick["edits"]) == 3

    dup = q["duplicates"]
    assert [o["label_key"] for o in dup["options"]] == ["merge", "new", "reject"]
    assert all(e["choice"] == "merge" for e in dup["options"][0]["edits"])
    unsure = q["uncertain"]
    assert [o["label_key"] for o in unsure["options"]] == ["accept", "reject"]
    assert len(unsure["detection_ids"]) == 1

    # po rozhodnutí o všech nálezech už se otázky nevracejí
    decisions = [
        vision.Decision(detection_id=uuid.UUID(d["id"]), action="reject") for d in out["detections"]
    ]
    vision.commit_analysis(db, ctx, analysis.id, decisions)
    assert vision.analysis_out(db, analysis)["questions"] == []


def test_no_where_question_when_place_is_known_or_agreed(db: Session, ctx: ActorContext) -> None:
    police = locations.get_or_create_path(db, ctx, ["Dům", "Dílna", "Police 2"])
    a, _ = analyze(
        db, ctx, {"detections": [det("Pilka"), det("Rašple")]}, context_location_id=police.id
    )
    assert vision.analysis_out(db, a)["questions"] == []  # místo fotky je dané
    b, _ = analyze(db, ctx, {"detections": [det("Úplně nová věc")]})
    assert vision.analysis_out(db, b)["questions"] == []  # není z čeho vybírat


def test_question_option_disappears_with_its_location(db: Session, ctx: ActorContext) -> None:
    a = locations.get_or_create_path(db, ctx, ["Dům", "Půda"])
    b = locations.get_or_create_path(db, ctx, ["Dům", "Komora"])
    items.create_item(
        db, ctx, ItemCreate(name="Kufr cestovní", placements=[PlacementIn(location_id=a.id)])
    )
    items.create_item(
        db, ctx, ItemCreate(name="Vysavač ruční", placements=[PlacementIn(location_id=b.id)])
    )
    analysis, _ = analyze(
        db, ctx, {"detections": [det("Kufr cestovní velký"), det("Vysavač ruční malý")]}
    )
    assert len(by_kind(vision.analysis_out(db, analysis))["where"]["options"]) == 2
    raw = analysis.result["questions"][0]
    raw["options"][0]["edits"] = [
        {"detection_id": e["detection_id"], "location_id": str(uuid.uuid4())}
        for e in raw["options"][0]["edits"]
    ]
    analysis.result = {**analysis.result, "questions": [raw, *analysis.result["questions"][1:]]}
    db.flush()
    # zbyla jediná použitelná možnost → otázka nedává smysl
    assert "where" not in by_kind(vision.analysis_out(db, analysis))


def test_demo_provider_offers_questions(db: Session, ctx: ActorContext) -> None:
    rec, _ = files.store(db, ctx, jpeg(), "foto.jpg")
    analysis = vision.create_analysis(db, ctx, file_id=rec.id)
    vision.run_analysis(db, analysis.id, DemoProvider())
    kinds = [q["kind"] for q in vision.analysis_out(db, analysis)["questions"]]
    assert kinds.count("ai") == 2


def test_parse_questions_is_strict() -> None:
    assert followup.parse_questions(None, 3) == []
    assert (
        followup.parse_questions([{"text": "?", "items": [1], "options": [{"label": "A"}]}], 3)
        == []
    )
    ok = followup.parse_questions(
        [
            {
                "text": "Kam?",
                "items": [2, 2, True, "x"],
                "options": [{"label": "A", "choice": "reject"}, {"label": "B", "choice": "merge"}],
            }
        ],
        3,
    )
    assert ok == [
        {
            "text": "Kam?",
            "items": [1],
            "options": [
                {"label": "A", "effect": {"choice": "reject"}},
                {"label": "B", "effect": {}},
            ],
        }
    ]


# --- chat: otázka s tlačítky -----------------------------------------------------------------


def test_ask_user_tool_emits_question_event(db: Session, ctx: ActorContext, user: User) -> None:
    events: list[dict[str, Any]] = []
    provider = FakeProvider(
        [
            call(
                "ask_user",
                question="Který šroubovák myslíš?",
                options=["Křížový", "Plochý", "Křížový"],
            ),
            text("Vyber prosím."),
        ]
    )
    res = agent.run_turn(
        db,
        ctx,
        user_id=user.id,
        can_write=True,
        text="přesuň šroubovák",
        provider=provider,
        on_event=events.append,
    )
    assert res.questions == [
        {"question": "Který šroubovák myslíš?", "options": ["Křížový", "Plochý"]}
    ]
    asked = [e for e in events if e["type"] == "question"]
    assert asked == [{"type": "question", **res.questions[0]}]
    assert "ask_user" in {t.name for t in provider.calls[0]["tools"]}
    assert "ask_user" in provider.calls[0]["system"]

    # hlasem se tlačítka neukazují → nástroj se nenabízí; jedna možnost nestačí
    voice = FakeProvider([text("Dobře.")])
    agent.run_turn(
        db, ctx, user_id=user.id, can_write=True, text="ahoj", channel="voice", provider=voice
    )
    assert "ask_user" not in {t.name for t in voice.calls[0]["tools"]}
    bad = FakeProvider([call("ask_user", question="Co?", options=["Jen jedna"]), text("Hm.")])
    res2 = agent.run_turn(db, ctx, user_id=user.id, can_write=True, text="x", provider=bad)
    assert res2.questions == []
