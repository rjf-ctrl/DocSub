import os
from collections.abc import Iterator

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

# Temporary: this moves into config.py later.
DATABASE_URL = os.environ.get("DOCSUB_DB_URL", "sqlite:///./dev.db")


class Base(DeclarativeBase):
    """Every model inherits from this. Alembic reads Base.metadata."""


def make_engine(url: str) -> Engine:
    """Create a SQLAlchemy engine with SQLite pragmas set for every connection."""
    # check_same_thread=False: FastAPI runs sync endpoints in a thread pool.
    # (allows FastApi thread other than the one that created the connection to use the)
    engine = create_engine(url, connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def set_pragmas(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        # SQLite ignores foreign keys unless you turn them on per connection.
        cursor.execute("PRAGMA foreign_keys=ON")
        # Readers don't block the writer.
        cursor.execute("PRAGMA journal_mode=WAL")
        # Wait up to 5s on a locked DB instead of failing instantly.
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()

    @event.listens_for(engine, "begin")
    def on_begin(connection):
        """Take the write lock up front, so read-then-write logic
        (like "next token = max + 1") can't interleave with another request."""
        # Read-only sessions (get_read_session) opt out, so the doctor's sync
        # polling never makes reception wait. They must never write.
        if connection.get_execution_options().get("deferred"):
            return
        connection.exec_driver_sql("BEGIN IMMEDIATE")

    return engine


engine = make_engine(DATABASE_URL)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
ReadSessionLocal = sessionmaker(
    bind=engine.execution_options(deferred=True), expire_on_commit=False
)


def get_session() -> Iterator[Session]:
    """One session per request. Services commit; anything uncommitted is
    rolled back when the session closes."""
    with SessionLocal() as session:
        yield session


def get_read_session() -> Iterator[Session]:
    """Read-only session: no write lock. Use only for GET endpoints."""
    with ReadSessionLocal() as session:
        yield session
