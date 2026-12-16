import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.db import get_read_session, get_session
from app.models.audit import AuditLog
from app.routes import sync as sync_routes
from app.services import devices, pairing, queue
from main import app


@pytest.fixture(autouse=True)
def reset_pair_limiter():
    sync_routes._failures.clear()


@pytest.fixture
def client(engine, session_factory, now):
    # Mirror production: the read-only dependency gets a "deferred" session
    # (no write lock), the write dependency gets a normal one.
    read_factory = sessionmaker(
        bind=engine.execution_options(deferred=True), expire_on_commit=False
    )

    def write_override():
        with session_factory() as s:
            yield s

    def read_override():
        with read_factory() as s:
            yield s

    app.dependency_overrides[get_session] = write_override
    app.dependency_overrides[get_read_session] = read_override
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def add(session, user, name="Asha"):
    return queue.add_entry(
        session, user_id=user.id, request_id=str(uuid.uuid4()), name=name
    )


def pair(client, session, user):
    code = pairing.create_code(session, user_id=user.id)
    r = client.post("/sync/pair", json={"code": code, "device_name": "laptop"})
    assert r.status_code == 200, r.text
    return r.json()


def auth(token):
    return {"Authorization": f"Bearer {token}"}


# pairing


def test_pair_returns_token_and_hospital(client, session, user):
    body = pair(client, session, user)
    assert body["token"] and body["device_id"] and body["hospital"]["name"]


def test_code_is_single_use(client, session, user):
    code = pairing.create_code(session, user_id=user.id)
    ok = client.post("/sync/pair", json={"code": code})
    again = client.post("/sync/pair", json={"code": code})
    assert (ok.status_code, again.status_code) == (200, 400)


def test_code_accepts_digits_without_dash(client, session, user):
    code = pairing.create_code(session, user_id=user.id)
    r = client.post("/sync/pair", json={"code": code.replace("-", "")})
    assert r.status_code == 200


def test_expired_code(client, session, user, now):
    code = pairing.create_code(session, user_id=user.id)
    now["t"] += timedelta(minutes=6)
    assert client.post("/sync/pair", json={"code": code}).status_code == 400


def test_wrong_codes_get_rate_limited(client):
    codes = [
        client.post("/sync/pair", json={"code": "00000000"}).status_code
        for _ in range(6)
    ]
    assert codes == [400] * 5 + [429]


# token auth


def test_sync_requires_valid_token(client, session, user):
    assert client.get("/sync/entries").status_code == 401
    assert client.get("/sync/entries", headers=auth("nope")).status_code == 401
    assert client.post("/sync/complete", json={"ids": ["x"]}).status_code == 401


def test_revoked_token_rejected(client, session, user):
    body = pair(client, session, user)
    assert client.get("/sync/entries", headers=auth(body["token"])).status_code == 200
    devices.revoke(session, device_id=body["device_id"])
    assert client.get("/sync/entries", headers=auth(body["token"])).status_code == 401


# GET /sync/entries


def test_entries_since_rev(client, session, user):
    token = pair(client, session, user)["token"]
    a, b, c = (add(session, user, n) for n in "ABC")

    r = client.get("/sync/entries?since_rev=0", headers=auth(token)).json()
    assert [e["name"] for e in r["entries"]] == ["A", "B", "C"]
    assert r["latest_rev"] == c.rev and r["has_more"] is False

    r = client.get(f"/sync/entries?since_rev={a.rev}", headers=auth(token)).json()
    assert [e["name"] for e in r["entries"]] == ["B", "C"]

    r = client.get(f"/sync/entries?since_rev={c.rev}", headers=auth(token)).json()
    assert r["entries"] == [] and r["latest_rev"] == c.rev


def test_entries_include_changes_to_old_entries(client, session, user):
    token = pair(client, session, user)["token"]
    a = add(session, user, "A")
    cursor = client.get("/sync/entries", headers=auth(token)).json()["latest_rev"]
    queue.cancel(session, entry_id=a.id, user_id=user.id)

    r = client.get(f"/sync/entries?since_rev={cursor}", headers=auth(token)).json()
    assert [(e["name"], e["status"]) for e in r["entries"]] == [("A", "cancelled")]


def test_entries_limit_and_has_more(client, session, user):
    token = pair(client, session, user)["token"]
    for n in "ABC":
        add(session, user, n)
    r = client.get("/sync/entries?limit=2", headers=auth(token)).json()
    assert len(r["entries"]) == 2 and r["has_more"] is True
    r = client.get(
        f"/sync/entries?since_rev={r['latest_rev']}", headers=auth(token)
    ).json()
    assert [e["name"] for e in r["entries"]] == ["C"] and r["has_more"] is False


# POST /sync/complete


def test_complete_is_idempotent_and_audited(client, session, user):
    body = pair(client, session, user)
    token, device_id = body["token"], body["device_id"]
    e = add(session, user)

    first = client.post(
        "/sync/complete", json={"ids": [e.id]}, headers=auth(token)
    ).json()
    again = client.post(
        "/sync/complete", json={"ids": [e.id]}, headers=auth(token)
    ).json()
    assert first["results"][0]["result"] == "completed"
    assert again["results"] == first["results"]  # same rev: the retry changed nothing

    rows = session.scalars(select(AuditLog).where(AuditLog.action == "complete")).all()
    session.commit()  # release the read lock
    assert len(rows) == 1 and rows[0].device_id == device_id and rows[0].user_id is None


def test_complete_reports_unknown_and_cancelled(client, session, user):
    token = pair(client, session, user)["token"]
    e = add(session, user)
    queue.cancel(session, entry_id=e.id, user_id=user.id)

    r = client.post(
        "/sync/complete", json={"ids": [e.id, "nope"]}, headers=auth(token)
    ).json()
    assert [x["result"] for x in r["results"]] == ["cancelled", "not_found"]
