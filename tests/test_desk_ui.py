import re
import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import clock
from app.db import get_read_session, get_session
from app.models.queue import QueueEntry
from app.models.user import User
from app.security import hash_password
from main import app

PASSWORD = "pw-12345"


@pytest.fixture
def client(session_factory, now):
    def override():
        with session_factory() as s:
            yield s

    app.dependency_overrides[get_session] = override
    app.dependency_overrides[get_read_session] = override
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def make_user(session, username="reception1", role="reception"):
    session.add(
        User(
            username=username,
            password_hash=hash_password(PASSWORD),
            role=role,
            is_active=True,
            created_at=clock.utc_now(),
        )
    )
    session.commit()


def login(client, username="reception1") -> str:
    r = client.post(
        "/login",
        data={"username": username, "password": PASSWORD},
        follow_redirects=False,
    )
    assert r.status_code == 303
    page = client.get("/desk")
    return re.search(r'"X-CSRF-Token": "([^"]+)"', page.text).group(1)


def count_entries(session):
    return session.scalar(select(func.count()).select_from(QueueEntry))


def test_unauthenticated_redirects(client):
    r = client.get("/desk", follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (303, "/login")


# Unauthenticated HTMX requests are redirected to the login page correctly
def test_unauthenticated_htmx_gets_hx_redirect(client):
    r = client.post("/desk/entries", headers={"HX-Request": "true"}, data={})
    assert r.status_code == 204
    assert r.headers["HX-Redirect"] == "/login"


# Unauthenticated post requests are redirected to the login page correctly
def test_unauthenticated_post_redirects(client):
    r = client.post(
        "/desk/entries",
        data={},
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert r.headers["location"] == "/login"


# Valid User cannot login with wrong password
def test_bad_password(client, session, now):
    make_user(session)
    r = client.post("/login", data={"username": "reception1", "password": "nope"})
    assert r.status_code == 401


# Doctor Login Accepted but cannot access Desk
def test_wrong_role_forbidden(client, session, now):
    make_user(session, "doc1", role="doctor")
    client.post("/login", data={"username": "doc1", "password": PASSWORD})
    assert client.get("/desk").status_code == 403


# CSRF protection prevents state-changing requests without a valid CSRF token
def test_post_without_csrf_rejected(client, session, now):
    make_user(session)
    login(client)
    r = client.post(
        "/desk/entries", data={"request_id": str(uuid.uuid4()), "name": "Asha"}
    )
    assert r.status_code == 403
    assert count_entries(session) == 0


# A receptionist can successfully add a patient to the queue
def test_add_entry_shows_token_and_queue(client, session, now):
    make_user(session)
    csrf = login(client)
    r = client.post(
        "/desk/entries",
        headers={"X-CSRF-Token": csrf},
        data={
            "request_id": str(uuid.uuid4()),
            "name": "Asha",
            "age": "34",
            "sex": "Female",
        },
    )
    assert r.status_code == 200
    assert "Token 1" in r.text and "Asha" in r.text
    assert 'hx-swap-oob="true"' in r.text
    assert count_entries(session) == 1


# Double submit prevented
def test_double_submit_creates_one_entry(client, session, now):
    make_user(session)
    csrf = login(client)
    data = {
        "request_id": str(uuid.uuid4()),
        "name": "Asha",
        "age": "34",
        "sex": "Female",
    }
    for _ in range(2):
        client.post("/desk/entries", headers={"X-CSRF-Token": csrf}, data=data)
    assert count_entries(session) == 1


# Invalid patient input is rejected without creating a queue entry
def test_validation_error_keeps_values(client, session, now):
    make_user(session)
    csrf = login(client)
    r = client.post(
        "/desk/entries",
        headers={"X-CSRF-Token": csrf},
        data={
            "request_id": str(uuid.uuid4()),
            "name": "Asha",
            "age": "abc",
            "sex": "Female",
        },
    )
    assert "Age must be" in r.text and 'value="Asha"' in r.text
    assert count_entries(session) == 0


@pytest.mark.parametrize(
    ("missing_field", "data", "message"),
    [
        ("name", {"age": "34", "sex": "Female"}, "Name is required"),
        ("age", {"name": "Asha", "sex": "Female"}, "Age is required"),
        ("sex", {"name": "Asha", "age": "34"}, "Sex is required"),
    ],
)
def test_required_patient_fields(client, session, now, missing_field, data, message):
    make_user(session)
    csrf = login(client)
    data["request_id"] = str(uuid.uuid4())
    r = client.post(
        "/desk/entries",
        headers={"X-CSRF-Token": csrf},
        data=data,
    )
    assert message in r.text
    assert count_entries(session) == 0


# Cancel a patient who is waiting in the queue
def test_cancel_removes_from_queue(client, session, now):
    make_user(session)
    csrf = login(client)
    client.post(
        "/desk/entries",
        headers={"X-CSRF-Token": csrf},
        data={
            "request_id": str(uuid.uuid4()),
            "name": "Asha",
            "age": "34",
            "sex": "Female",
        },
    )
    entry_id = session.scalar(select(QueueEntry.id))
    session.commit()  # release the write lock BEGIN IMMEDIATE took for the read
    r = client.post(f"/desk/entries/{entry_id}/cancel", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200 and "Nobody waiting" in r.text
    assert session.scalar(select(QueueEntry.status)) == "cancelled"


# An expired login session is no longer accepted
def test_expired_session_redirects(client, session, now):
    make_user(session)
    login(client)
    now["t"] += timedelta(hours=13)
    r = client.get("/desk", follow_redirects=False)
    assert r.status_code == 303


# Upon logout, userSession is deleted
def test_logout_kills_session(client, session, now):
    make_user(session)
    csrf = login(client)
    r = client.post("/logout", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 204
    assert client.get("/desk", follow_redirects=False).status_code == 303
