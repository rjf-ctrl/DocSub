import pytest
from sqlalchemy import text

from app.db import make_engine


@pytest.fixture  # Fixture can be used by other scripts int test/
def engine(tmp_path):
    url = f"sqlite:///{(tmp_path / 'test.db').as_posix()}"
    eng = make_engine(url)
    yield eng
    eng.dispose()


# Test 1
# Foreign keys enabled for every connection
def test_foreign_keys_enabled(engine):
    with engine.connect() as conn:
        assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1


# Test 2
def test_wal_mode_enabled(engine):
    with engine.connect() as conn:
        assert conn.execute(text("PRAGMA journal_mode")).scalar() == "wal"


# Test 3: Verify foreign keys on simultaneous connections.
# Connection pooling may reuse previously opened connections.
# Keeping both connections open forces separate DBAPI connections.
def test_pragmas_apply_to_every_connection(engine):
    with engine.connect() as conn1, engine.connect() as conn2:
        assert (
            conn1.connection.dbapi_connection is not conn2.connection.dbapi_connection
        )
        for conn in [conn1, conn2]:
            assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1
            conn.rollback()
