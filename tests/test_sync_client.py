import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.db import get_read_session, get_session, make_engine
from app.models.doctor import DoctorBase, QueueItem
from app.services import outstanding, pairing, queue, sync_client
from main import app


@pytest.fixture
def desk(engine, session_factory):
    reads = sessionmaker(bind=engine.execution_options(deferred=True))

    def dep():
        with session_factory() as s:
            yield s

    def read_dep():
        with reads() as s:
            yield s

    app.dependency_overrides.update({get_session: dep, get_read_session: read_dep})
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def doctor(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'doctor.db'}")
    DoctorBase.metadata.create_all(engine)
    with sessionmaker(bind=engine, expire_on_commit=False)() as s:
        yield s
    engine.dispose()


def test_pull_mark_seen_push(desk, doctor, session, user):
    entry = queue.add_entry(
        session, user_id=user.id, request_id=str(uuid.uuid4()), name="Asha"
    )
    code = pairing.create_code(session, user_id=user.id)
    h = sync_client.pair(doctor, desk, base_url="http://testserver", code=code)
    assert sync_client.sync(doctor, desk, h.id) == 1
    assert len(outstanding.list_outstanding(doctor)) == 1

    outstanding.mark_done(doctor, entry.id)
    assert outstanding.list_outstanding(doctor) == []
    sync_client.sync(doctor, desk, h.id)

    session.refresh(entry)
    assert entry.status == "completed"
    assert doctor.get(QueueItem, entry.id).pushed_at is not None
    assert sync_client.sync(doctor, desk, h.id) == 0
