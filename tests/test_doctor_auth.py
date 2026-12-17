import re

from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

import doctor_main
import main as desk_main
from app import doctor_db
from app.db import Base, get_read_session, get_session, make_engine
from app.models import User
from app.models.doctor import Hospital
from app.routes import doctor as doctor_routes
from app.security import hash_password


def test_doctor_only(tmp_path, monkeypatch):
    engine = make_engine(f"sqlite:///{tmp_path / 'd.db'}")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(doctor_db, "engine", engine)
    monkeypatch.setattr(doctor_db, "DoctorSession", factory)
    doctor_db.create_tables()
    with factory() as db:
        for name, role in (("doc", "doctor"), ("desk", "reception")):
            db.add(User(username=name, password_hash=hash_password("pw"), role=role))
        db.commit()

    def client(name=None):
        c = TestClient(doctor_main.app, base_url="http://localhost")
        if name:
            c.post("/login", data={"username": name, "password": "pw"})
        return c

    assert client().get("/", follow_redirects=False).status_code == 303
    assert client("desk").get("/").status_code == 403
    doc = client("doc")
    page = doc.get("/")
    assert page.status_code == 200
    assert 'hx-trigger="load, every 15s"' in page.text
    assert doc.post("/done/x").status_code == 403  # no CSRF header
    engine.dispose()


def test_desk_and_doctor_sessions_do_not_overwrite_each_other(tmp_path, monkeypatch):
    doctor_engine = make_engine(f"sqlite:///{tmp_path / 'doctor.db'}")
    doctor_factory = sessionmaker(bind=doctor_engine, expire_on_commit=False)
    monkeypatch.setattr(doctor_db, "engine", doctor_engine)
    monkeypatch.setattr(doctor_db, "DoctorSession", doctor_factory)
    doctor_db.create_tables()

    desk_engine = make_engine(f"sqlite:///{tmp_path / 'desk.db'}")
    Base.metadata.create_all(desk_engine)
    desk_factory = sessionmaker(bind=desk_engine, expire_on_commit=False)

    def desk_session():
        with desk_factory() as db:
            yield db

    monkeypatch.setitem(desk_main.app.dependency_overrides, get_session, desk_session)
    monkeypatch.setitem(
        desk_main.app.dependency_overrides, get_read_session, desk_session
    )

    with doctor_factory() as db:
        db.add(
            User(
                username="doctor",
                password_hash=hash_password("pw"),
                role="doctor",
            )
        )
        db.commit()
    with desk_factory() as db:
        db.add(
            User(
                username="reception",
                password_hash=hash_password("pw"),
                role="reception",
            )
        )
        db.commit()

    with (
        TestClient(doctor_main.app, base_url="http://localhost") as doctor,
        TestClient(desk_main.app, base_url="http://localhost") as desk,
    ):
        doctor.post("/login", data={"username": "doctor", "password": "pw"})
        desk.post("/login", data={"username": "reception", "password": "pw"})

        # Both applications share a hostname in a browser, so merge their cookies.
        doctor.cookies.update(desk.cookies)
        desk.cookies.update(doctor.cookies)

        assert doctor.get("/").status_code == 200
        assert desk.get("/desk").status_code == 200

    doctor_engine.dispose()
    desk_engine.dispose()


def test_successful_pair_redirects_and_selects_hospital(tmp_path, monkeypatch):
    engine = make_engine(f"sqlite:///{tmp_path / 'pair-doctor.db'}")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(doctor_db, "engine", engine)
    monkeypatch.setattr(doctor_db, "DoctorSession", factory)
    doctor_db.create_tables()

    with factory() as db:
        db.add(
            User(
                username="doctor",
                password_hash=hash_password("pw"),
                role="doctor",
            )
        )
        db.commit()

    def fake_pair(db, _client, *, base_url, code):
        hospital = Hospital(
            id="hospital-new",
            name="New Hospital",
            base_url=base_url,
            token="token",
            last_rev=0,
        )
        db.add(hospital)
        db.commit()
        return hospital

    monkeypatch.setattr(doctor_routes.sync_client, "pair", fake_pair)
    monkeypatch.setattr(
        doctor_routes.sync_client,
        "sync",
        lambda _db, _client, _hospital_id: 2,
    )

    with TestClient(doctor_main.app, base_url="http://localhost") as client:
        client.post("/login", data={"username": "doctor", "password": "pw"})
        page = client.get("/")
        csrf = re.search(r'X-CSRF-Token": "([^"]+)"', page.text).group(1)
        response = client.post(
            "/pair",
            headers={"X-CSRF-Token": csrf},
            data={"base_url": "http://127.0.0.1:8000", "code": "123456"},
        )

    assert response.status_code == 204
    assert response.headers["HX-Redirect"] == "/?hospital_id=hospital-new"
    engine.dispose()


def test_doctor_setup_is_mounted(tmp_path, monkeypatch):
    engine = make_engine(f"sqlite:///{tmp_path / 'setup-doctor.db'}")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(doctor_db, "engine", engine)
    monkeypatch.setattr(doctor_db, "DoctorSession", factory)
    doctor_db.create_tables()

    with TestClient(
        doctor_main.app,
        base_url="http://localhost",
        client=("127.0.0.1", 50000),
    ) as client:
        response = client.get("/setup")
        assert response.status_code == 200
        assert "Create the doctor account" in response.text
    engine.dispose()


def test_automatic_sync_updates_all_hospitals(tmp_path, monkeypatch):
    engine = make_engine(f"sqlite:///{tmp_path / 'doctor.db'}")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(doctor_db, "engine", engine)
    monkeypatch.setattr(doctor_db, "DoctorSession", factory)
    doctor_db.create_tables()

    with factory() as db:
        db.add(
            User(
                username="doctor",
                password_hash=hash_password("pw"),
                role="doctor",
            )
        )
        db.add_all(
            [
                Hospital(
                    id="hospital-a",
                    name="Hospital A",
                    base_url="http://hospital-a",
                    token="token-a",
                    last_rev=0,
                ),
                Hospital(
                    id="hospital-b",
                    name="Hospital B",
                    base_url="http://hospital-b",
                    token="token-b",
                    last_rev=0,
                ),
            ]
        )
        db.commit()

    synced = []

    def fake_sync(_db, _client, hospital_id):
        synced.append(hospital_id)
        return 3 if hospital_id == "hospital-a" else 4

    monkeypatch.setattr(doctor_routes.sync_client, "sync", fake_sync)

    with TestClient(doctor_main.app, base_url="http://localhost") as client:
        client.post("/login", data={"username": "doctor", "password": "pw"})
        page = client.get("/")
        csrf = re.search(r'X-CSRF-Token": "([^"]+)"', page.text).group(1)
        response = client.post("/sync", headers={"X-CSRF-Token": csrf})

    assert synced == ["hospital-a", "hospital-b"]
    assert response.status_code == 200
    assert "Synced: 7 changes" in response.text
    engine.dispose()
