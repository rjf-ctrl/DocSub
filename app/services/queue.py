import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import clock
from app.models.queue import QueueEntry
from app.services import audit
from app.services.errors import InvalidTransition, NotFound

WAITING = "waiting"
COMPLETED = "completed"
CANCELLED = "cancelled"


def _snapshot(entry: QueueEntry) -> dict[str, Any]:
    return {c.name: getattr(entry, c.name) for c in entry.__table__.columns}


def _next_rev(session: Session) -> int:
    # rev is a global counter (unique index): the doctor syncs with since_rev.
    # Safe without a race because db.py's BEGIN IMMEDIATE already holds the write lock.
    current = session.scalar(select(func.coalesce(func.max(QueueEntry.rev), 0)))
    return current + 1


def add_entry(
    session: Session,
    *,
    user_id: int | None,
    request_id: str,
    name: str,
    place: str | None = None,
    phone: str | None = None,
    age: int | None = None,
    sex: str | None = None,
    op_no: str | None = None,
    is_first_visit: bool = True,
) -> QueueEntry:
    """Register a patient into today's queue.

    Double-submit protection: request_id is generated when the form is rendered.
    A repeat of the same request_id returns the existing entry, creates nothing.
    """
    name = name.strip()
    if not name:
        raise ValueError("name is required")

    existing = session.scalar(
        select(QueueEntry).where(QueueEntry.request_id == request_id)
    )
    if existing is not None:
        session.commit()  # nothing to write; releases the write lock
        return existing

    now = clock.utc_now()
    today = clock.local_today()
    last_token = session.scalar(
        select(func.coalesce(func.max(QueueEntry.token_no), 0)).where(
            QueueEntry.queue_date == today
        )
    )

    entry = QueueEntry(
        id=str(uuid.uuid4()),
        request_id=request_id,
        token_no=last_token + 1,
        queue_date=today,
        name=name,
        place=place,
        phone=phone,
        age=age,
        sex=sex,
        op_no=op_no,
        is_first_visit=is_first_visit,
        status=WAITING,
        created_by=user_id,
        created_at=now,
        rev=_next_rev(session),
    )
    session.add(entry)
    session.flush()  # surface constraint errors before auditing

    audit.record(
        session,
        user_id=user_id,
        entity="queue_entry",
        entity_id=entry.id,
        action="create",
        after=_snapshot(entry),
    )
    session.commit()
    return entry


def list_waiting(session: Session, on_date=None) -> list[QueueEntry]:
    """Waiting entries for a date (default today), in token order."""
    on_date = on_date or clock.local_today()
    return list(
        session.scalars(
            select(QueueEntry)
            .where(QueueEntry.queue_date == on_date, QueueEntry.status == WAITING)
            .order_by(QueueEntry.token_no)
        )
    )


def list_since(session: Session, since_rev: int, limit: int = 500) -> list[QueueEntry]:
    """Every entry (any status) changed after since_rev, oldest change first.
    Cancelled ones are included so the doctor's copy stays correct."""
    return list(
        session.scalars(
            select(QueueEntry)
            .where(QueueEntry.rev > since_rev)
            .order_by(QueueEntry.rev)
            .limit(limit)
        )
    )


def _transition(
    session: Session,
    *,
    entry_id: str,
    user_id: int | None,
    device_id: int | None,
    target: str,
    action: str,
) -> QueueEntry:
    entry = session.get(QueueEntry, entry_id)
    if entry is None:
        session.rollback()
        raise NotFound(f"queue entry {entry_id} not found")

    # Retries (e.g. a sync POST resent after a timeout) are no-ops.
    if entry.status == target:
        session.commit()
        return entry

    # Only waiting entries can move; completed <-> cancelled is not allowed.
    if entry.status != WAITING:
        session.rollback()
        raise InvalidTransition(f"cannot make a {entry.status} entry {target}")

    before = _snapshot(entry)
    entry.status = target
    if target == COMPLETED:
        entry.completed_at = clock.utc_now()
    entry.rev = _next_rev(session)
    session.flush()

    audit.record(
        session,
        user_id=user_id,
        device_id=device_id,
        entity="queue_entry",
        entity_id=entry.id,
        action=action,
        before=before,
        after=_snapshot(entry),
    )
    session.commit()
    return entry


def mark_completed(
    session: Session,
    *,
    entry_id: str,
    user_id: int | None = None,
    device_id: int | None = None,
) -> QueueEntry:
    return _transition(
        session,
        entry_id=entry_id,
        user_id=user_id,
        device_id=device_id,
        target=COMPLETED,
        action="complete",
    )


def cancel(
    session: Session,
    *,
    entry_id: str,
    user_id: int | None = None,
    device_id: int | None = None,
) -> QueueEntry:
    return _transition(
        session,
        entry_id=entry_id,
        user_id=user_id,
        device_id=device_id,
        target=CANCELLED,
        action="cancel",
    )
