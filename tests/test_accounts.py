import pytest
from fastapi.testclient import TestClient

from app.db import get_session
from app.models.desk_settings import DeskSettings
from app.services.accounts import (
    change_password,
    create_doctor_user,
    create_reception_user,
    reset_password,
    setup_first,
)
from app.services.errors import Conflict, Forbidden, ValidationError
from main import app


def test_desk_setup_creates_hospital_and_reception_user(session):
    user = setup_first(
        session,
        mode="desk",
        hospital_name="Central Hospital",
        username=" Reception.One ",
        password="correct horse",
    )
    settings = session.get(DeskSettings, 1)
    assert user.username == "reception.one"
    assert user.role == "reception"
    assert settings is not None
    assert settings.hospital_name == "Central Hospital"


def test_setup_is_rejected_when_users_exist(session, user):
    with pytest.raises(Conflict):
        setup_first(
            session,
            mode="desk",
            hospital_name="Another Hospital",
            username="second",
            password="correct horse",
        )


def test_username_and_password_validation(session):
    with pytest.raises(ValidationError):
        create_reception_user(session, username="AB", password="correct horse")
    with pytest.raises(ValidationError):
        create_reception_user(session, username="valid-user", password="VALID-USER")


def test_service_role_rules(session):
    with pytest.raises(Forbidden):
        create_reception_user(
            session, mode="doctor", username="desk-user", password="correct horse"
        )
    create_doctor_user(
        session, mode="doctor", username="doctor", password="correct horse"
    )
    with pytest.raises(Conflict):
        create_doctor_user(
            session, mode="doctor", username="other-doctor", password="correct horse"
        )


def test_password_reset_and_change(session, user):
    target = create_reception_user(
        session,
        username="nurse",
        password="old password",
        acting_user_id=user.id,
    )
    reset_password(
        session,
        target_id=target.id,
        temporary_password="temporary pass",
        acting_user_id=user.id,
    )
    session.refresh(target)
    assert target.must_change_password is True

    changed = change_password(
        session,
        user_id=target.id,
        current_password="temporary pass",
        new_password="new secure pass",
    )
    assert changed.must_change_password is False


def test_setup_route_is_loopback_only_and_csrf_protected(session_factory, now):
    def override():
        with session_factory() as db:
            yield db

    app.dependency_overrides[get_session] = override
    app.state.mode = "desk"
    try:
        with TestClient(
            app,
            base_url="http://localhost",
            client=("127.0.0.1", 50000),
        ) as client:
            page = client.get("/setup")
            assert page.status_code == 200
            csrf = page.cookies["docsub_setup_csrf"]
            response = client.post(
                "/setup",
                data={
                    "csrf_token": csrf,
                    "hospital_name": "Central",
                    "username": "reception",
                    "password": "correct horse",
                },
                follow_redirects=False,
            )
            assert response.status_code == 303, response.text
            assert client.get("/setup", follow_redirects=False).status_code == 404
    finally:
        app.dependency_overrides.clear()
