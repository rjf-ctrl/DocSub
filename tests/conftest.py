from datetime import UTC, datetime

import pytest
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401  (registers all tables on Base.metadata)
from app import clock
from app.db import Base, make_engine
from app.models.desk_settings import DeskSettings
from app.models.user import User

FIXED_NOW = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)


@pytest.fixture
def engine(tmp_path):
    # File DB, not :memory:, so WAL and multi-thread tests behave like production.
    eng = make_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def session_factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture
def session(session_factory):
    with session_factory() as s:
        yield s


@pytest.fixture
def now(monkeypatch):
    """Mutable fake clock: now["t"] += timedelta(days=1) to roll the day."""
    state = {"t": FIXED_NOW}
    monkeypatch.setattr(clock, "utc_now", lambda: state["t"])
    monkeypatch.setattr(
        clock,
        "local_today",
        lambda: state["t"].astimezone(clock.CLINIC_TZ).date(),
    )
    return state


@pytest.fixture
def user(session, now):
    u = User(
        username="desk1",
        password_hash="x",
        role="reception",
        is_active=True,
        created_at=FIXED_NOW,
    )
    session.add(u)
    if session.get(DeskSettings, 1) is None:
        session.add(
            DeskSettings(
                id=1,
                hospital_id="dev-hospital",
                hospital_name="Dev Hospital",
                created_at=FIXED_NOW,
            )
        )
    session.commit()
    return u
