"""Rychlý příjem: fronta, zpracování, limity AI, úklid souborů a práva."""

from __future__ import annotations

import io
import json
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image as PILImage
from sqlalchemy.orm import Session

from domovnik.ai import changesets, vision
from domovnik.ai.providers import override_provider, quota
from domovnik.ai.providers.base import ChatResult, RateLimited
from domovnik.ai.providers.fake import FakeProvider, call, text
from domovnik.config import get_settings
from domovnik.context import ActorContext, bind_context
from domovnik.db import get_sessionmaker
from domovnik.db.models import AiConversation, Capture, FileRecord, PhotoAnalysis, User
from domovnik.errors import Conflict, Forbidden, ValidationFailed
from domovnik.main import app
from domovnik.ratelimit import login_limiter
from domovnik.services import capture, files, locations
from domovnik.services import settings as settings_service

PASSWORD = "correct horse battery"


@pytest.fixture(autouse=True)
def _env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("FILES_DIR", str(tmp_path / "files"))
    get_settings.cache_clear()
    yield
    capture.wait_idle(10)  # žádné vlákno nesmí přežít test (TRUNCATE by na něj čekal)
    override_provider(None)
    get_settings.cache_clear()


def jpeg() -> bytes:
    buf = io.BytesIO()
    PILImage.new("RGB", (320, 240), (30, 160, 90)).save(buf, "JPEG")
    return buf.getvalue()


def detections(*names: str) -> ChatResult:
    body = {"detections": [{"label": n, "name": n, "confidence": 0.9} for n in names]}
    return text(json.dumps(body, ensure_ascii=False))


def create_item_call(name: str) -> ChatResult:
    return call(
        "propose_changes",
        summary=f"Přidat {name}",
        operations=[{"op": "create_item", "name": name, "unplaced": True}],
    )


def photo_capture(db: Session, ctx: ActorContext, **kw: Any) -> Capture:
    rec, _ = files.store(db, ctx, jpeg(), "foto.jpg")
    return capture.create_capture(db, ctx, kind="photo", file_id=rec.id, **kw)


# --- vytvoření a zpracování jednoho záznamu ---------------------------------------------------


def test_create_validates_input(db: Session, ctx: ActorContext) -> None:
    with pytest.raises(ValidationFailed):
        capture.create_capture(db, ctx, kind="text", text="   ")
    with pytest.raises(ValidationFailed):
        capture.create_capture(db, ctx, kind="photo")
    with pytest.raises(ValidationFailed):
        capture.create_capture(db, ctx, kind="text", text="x" * 4001)
    row = capture.create_capture(db, ctx, kind="text", text="  tři baterie do šuplíku ")
    assert row.status == "new" and row.note == "tři baterie do šuplíku"
    assert capture.counts(db, user_id=ctx.actor_id)["new"] == 1


def test_photo_becomes_analysis_ready_for_review(db: Session, ctx: ActorContext) -> None:
    police = locations.get_or_create_path(db, ctx, ["Dům", "Garáž", "Police 1"])
    row = photo_capture(db, ctx, text="věci po dědovi", context_location_id=police.id)
    provider = FakeProvider([detections("Kladivo", "Kleště")])
    capture.process_one(db, ctx, row, provider)
    assert row.status == "ready" and row.analysis_id is not None
    assert "věci po dědovi" in provider.calls[0]["messages"][0].content  # poznámka jako nápověda
    out = capture.capture_out(db, row)
    assert out["context_location"]["full_name"] == "Dům › Garáž › Police 1"

    # po kontrole nálezů je záznam vyřízený sám od sebe
    stored = db.get(PhotoAnalysis, row.analysis_id)
    assert stored is not None
    analysis = vision.analysis_out(db, stored)
    decisions = [
        vision.Decision(detection_id=uuid.UUID(d["id"]), action="accept")
        for d in analysis["detections"]
    ]
    vision.commit_analysis(db, ctx, row.analysis_id, decisions)
    assert capture.sync_done(db) == 1
    db.refresh(row)
    assert row.status == "done"


def test_text_becomes_change_set_and_follows_trust_level(db: Session, ctx: ActorContext) -> None:
    row = capture.create_capture(db, ctx, kind="text", text="mám nové kladivo")
    capture.process_one(
        db, ctx, row, FakeProvider([create_item_call("Kladivo"), text("Navrhuji kladivo.")])
    )
    assert row.status == "ready" and row.change_set_id and row.conversation_id
    out = capture.capture_out(db, row)
    assert out["change_set"]["status"] == "proposed" and out["reply"] == "Navrhuji kladivo."
    changesets.apply_change_set(db, ctx, row.change_set_id)
    assert capture.list_captures(db, user_id=ctx.actor_id)[0]["status"] == "done"

    settings_service.set_value(db, ctx, "ai.trust_level", "auto_all", actor_is_admin=True)
    auto = capture.create_capture(db, ctx, kind="text", text="a ještě pilku")
    capture.process_one(db, ctx, auto, FakeProvider([create_item_call("Pilka"), text("Hotovo.")]))
    assert auto.status == "done"  # změna se provedla rovnou, není co kontrolovat

    asked = capture.create_capture(db, ctx, kind="text", text="ten šroubovák")
    capture.process_one(
        db,
        ctx,
        asked,
        FakeProvider(
            [call("ask_user", question="Který?", options=["Křížový", "Plochý"]), text("Který?")]
        ),
    )
    assert asked.status == "ready" and asked.change_set_id is None
    assert capture.capture_out(db, asked)["questions"][0]["options"] == ["Křížový", "Plochý"]


def test_viewer_capture_cannot_write(db: Session, ctx: ActorContext) -> None:
    viewer = User(username="host", display_name="Host", password_hash=None, role="viewer")
    db.add(viewer)
    db.flush()
    vctx = ActorContext(actor_id=viewer.id, source="ai")
    row = capture.create_capture(db, vctx, kind="text", text="přidej kladivo")
    provider = FakeProvider([text("Nemám oprávnění zapisovat.")])
    capture.process_one(db, vctx, row, provider)
    assert "propose_changes" not in {t.name for t in provider.calls[0]["tools"]}


def test_status_changes_and_ownership(db: Session, ctx: ActorContext) -> None:
    uid = ctx.actor_id
    assert uid is not None
    row = capture.create_capture(db, ctx, kind="text", text="něco")
    other = User(username="clen", display_name="Člen", password_hash=None, role="member")
    db.add(other)
    db.flush()
    with pytest.raises(Forbidden):
        capture.set_status(db, ctx, row.id, "discarded", user_id=other.id, is_admin=False)
    with pytest.raises(Conflict):  # znovu zpracovat jde jen po chybě
        capture.set_status(db, ctx, row.id, "new", user_id=uid, is_admin=False)
    row.status, row.error = "failed", "limit"
    db.flush()
    again = capture.set_status(db, ctx, row.id, "new", user_id=uid, is_admin=False)
    assert again.status == "new" and again.error is None
    assert capture.set_status(db, ctx, row.id, "discarded", user_id=other.id, is_admin=True)
    assert capture.list_captures(db, user_id=uid, statuses=capture.OPEN) == []


# --- úklid souborů a mazání navázaných záznamů ------------------------------------------------


def test_gc_keeps_inbox_photos_and_survives_deletes(db: Session, ctx: ActorContext) -> None:
    police = locations.get_or_create_path(db, ctx, ["Dům", "Sklep"])
    row = photo_capture(db, ctx, context_location_id=police.id)
    file_id = row.file_id
    assert file_id is not None
    everything = timedelta(seconds=-60)  # „starší než zítra“ = všechny soubory
    assert files.gc_orphans(db, ctx, older_than=everything) == 0  # čeká ve frontě

    locations.delete_location(db, ctx, police.id)  # umístění zmizí, záznam zůstane
    db.refresh(row)
    assert row.context_location_id is None

    row.status = "done"
    db.flush()
    assert files.gc_orphans(db, ctx, older_than=everything) == 1
    db.expire_all()
    assert db.get(FileRecord, file_id) is None
    assert db.get(Capture, row.id).file_id is None  # type: ignore[union-attr]

    note = capture.create_capture(db, ctx, kind="text", text="poznámka")
    capture.process_one(db, ctx, note, FakeProvider([text("Rozumím.")]))
    db.delete(db.get(AiConversation, note.conversation_id))
    db.flush()
    db.refresh(note)
    assert note.conversation_id is None


# --- dávka: vlastní relace, limity AI ---------------------------------------------------------


class Limited(FakeProvider):
    """Poskytovatel, který nejdřív narazí na limit a pak odpovídá podle skriptu."""

    def __init__(self, scope: str, times: int, script: list[Any]) -> None:
        super().__init__(script)
        self.scope, self.left = scope, times

    def chat(self, *a: Any, **k: Any) -> ChatResult:
        if self.left > 0:
            self.left -= 1
            raise RateLimited("limit", 12.0, scope=self.scope)  # type: ignore[arg-type]
        return super().chat(*a, **k)


@pytest.fixture
def committed(clean_db: None) -> Iterator[uuid.UUID]:
    """Uživatel a relace mimo testovací transakci – dávka si otevírá vlastní spojení."""
    with get_sessionmaker()() as db:
        user = User(username="davka", display_name="Dávka", password_hash=None, role="admin")
        db.add(user)
        db.commit()
        yield user.id


def add_texts(user_id: uuid.UUID, *notes: str) -> list[uuid.UUID]:
    with get_sessionmaker()() as db:
        ctx = ActorContext(actor_id=user_id, source="ui")
        bind_context(db, ctx)
        ids = [capture.create_capture(db, ctx, kind="text", text=n).id for n in notes]
        db.commit()
        return ids


def statuses(ids: list[uuid.UUID]) -> list[str]:
    with get_sessionmaker()() as db:
        return [db.get(Capture, i).status for i in ids]  # type: ignore[union-attr]


def test_batch_waits_out_minute_limit(committed: uuid.UUID) -> None:
    ids = add_texts(committed, "první", "druhá")
    slept: list[float] = []
    provider = Limited("minute", 1, [text("Jedna."), text("Dvě.")])
    res = capture.process_pending(provider=provider, sleep=slept.append)
    assert res == {"processed": 2, "failed": 0, "waits": 1}
    assert slept == [12.0]  # počkal přesně tak dlouho, jak limit řekl
    assert statuses(ids) == ["ready", "ready"]


def test_batch_stops_on_daily_limit_and_keeps_queue(committed: uuid.UUID) -> None:
    ids = add_texts(committed, "první", "druhá")
    slept: list[float] = []
    res = capture.process_pending(provider=Limited("day", 5, []), sleep=slept.append)
    assert res["processed"] == 0 and slept == []
    assert statuses(ids) == ["new", "new"]  # nic se neztratilo ani neoznačilo jako chyba


def test_batch_gives_up_waiting_and_records_failures(committed: uuid.UUID) -> None:
    ids = add_texts(committed, "pořád limit")
    res = capture.process_pending(
        provider=Limited("minute", 99, []), sleep=lambda _s: None, max_waits=2
    )
    assert res["waits"] == 2 and statuses(ids) == ["new"]

    class Broken(FakeProvider):
        def chat(self, *a: Any, **k: Any) -> ChatResult:
            raise RuntimeError("bum")

    res = capture.process_pending(provider=Broken([]), sleep=lambda _s: None)
    assert res == {"processed": 1, "failed": 1, "waits": 0}
    with get_sessionmaker()() as db:
        row = db.get(Capture, ids[0])
        assert row is not None and row.status == "failed" and "RuntimeError" in (row.error or "")


def test_stale_processing_rows_return_to_queue(committed: uuid.UUID) -> None:
    ids = add_texts(committed, "uvízlo", "čerstvě zabráno")
    with get_sessionmaker()() as db:
        old, fresh = db.get(Capture, ids[0]), db.get(Capture, ids[1])
        assert old is not None and fresh is not None
        old.status, old.claimed_at = "processing", datetime.now(UTC) - timedelta(hours=1)
        fresh.status, fresh.claimed_at = "processing", datetime.now(UTC)
        db.commit()
        assert capture.recover_stale(db) == 1
        db.commit()
    assert statuses(ids) == ["new", "processing"]


# --- HTTP -------------------------------------------------------------------------------------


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


def test_capture_http_flow_with_background_processing(client: TestClient) -> None:
    override_provider(FakeProvider([text("Zapsáno do poznámek."), detections("Vrtačka")]))
    quota._minute.clear()
    note = ok(client.post("/api/v1/captures", json={"kind": "text", "text": "koupit žárovky"}), 201)
    assert note["status"] == "new" and note["kind"] == "text"
    assert capture.wait_idle(10)  # výchozí nastavení: zpracovat hned na pozadí

    up = ok(client.post("/api/v1/files", files={"file": ("f.jpg", jpeg(), "image/jpeg")}), 201)
    photo = ok(
        client.post("/api/v1/captures", json={"kind": "photo", "file_id": up["file"]["id"]}), 201
    )
    assert capture.wait_idle(10)

    listing = ok(client.get("/api/v1/captures"))
    by_id = {c["id"]: c for c in listing["items"]}
    assert by_id[note["id"]]["status"] == "ready"
    assert by_id[note["id"]]["reply"] == "Zapsáno do poznámek."
    assert by_id[photo["id"]]["status"] == "ready" and by_id[photo["id"]]["analysis_id"]
    assert listing["counts"]["ready"] == 2 and listing["running"] is False
    ready_only = ok(client.get("/api/v1/captures?status=new"))
    assert ready_only["items"] == []

    done = ok(client.post(f"/api/v1/captures/{note['id']}/status", json={"status": "done"}))
    assert done["status"] == "done"
    assert client.post("/api/v1/captures", json={"kind": "text", "text": ""}).status_code == 422
    assert ok(client.post("/api/v1/captures/process"), 202) == {"started": True}
    assert capture.wait_idle(10)


def test_capture_http_permissions_and_manual_mode(client: TestClient) -> None:
    ok(
        client.put(
            "/api/v1/settings/capture.auto_process", json={"value": False, "scope": "global"}
        ),
        204,
    )
    mine = ok(client.post("/api/v1/captures", json={"kind": "text", "text": "moje"}), 201)
    assert not capture.is_running()  # ruční režim: nic se samo nespouští
    assert ok(client.get("/api/v1/captures"))["counts"]["new"] == 1

    for name, role in (("clen", "member"), ("host", "viewer")):
        ok(
            client.post(
                "/api/v1/users", json={"username": name, "password": PASSWORD, "role": role}
            ),
            201,
        )
    with TestClient(app) as m:
        me = ok(m.post("/api/v1/auth/login", json={"username": "clen", "password": PASSWORD}))
        mh = {"X-CSRF-Token": me["csrf_token"]}
        assert ok(m.get("/api/v1/captures"))["items"] == []  # cizí záznamy nevidí
        assert ok(m.get("/api/v1/captures?everyone=true"))["items"] == []  # jen admin
        denied = m.post(
            f"/api/v1/captures/{mine['id']}/status", json={"status": "discarded"}, headers=mh
        )
        assert denied.status_code == 403
        own = ok(m.post("/api/v1/captures", json={"kind": "text", "text": "jeho"}, headers=mh), 201)
        assert own["status"] == "new"
    with TestClient(app) as v:
        me = ok(v.post("/api/v1/auth/login", json={"username": "host", "password": PASSWORD}))
        vh = {"X-CSRF-Token": me["csrf_token"]}
        assert (
            v.post("/api/v1/captures", json={"kind": "text", "text": "x"}, headers=vh).status_code
            == 403
        )
    assert len(ok(client.get("/api/v1/captures?everyone=true"))["items"]) == 2
