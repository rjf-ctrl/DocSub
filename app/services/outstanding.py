from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.models.doctor import Hospital, QueueItem


def list_outstanding(
    db: Session, hospital_id: str | None = None
) -> list[tuple[QueueItem, str]]:
    statement = (
        select(QueueItem, Hospital.name)
        .join(Hospital, Hospital.id == QueueItem.hospital_id)
        .where(QueueItem.status == "waiting", QueueItem.done_at.is_(None))
    )
    if hospital_id:
        statement = statement.where(QueueItem.hospital_id == hospital_id)
    return db.execute(
        statement.order_by(QueueItem.queue_date, Hospital.name, QueueItem.token_no)
    ).all()


def mark_done(db: Session, item_id: str) -> None:
    item = db.get(QueueItem, item_id)
    if item is not None and item.status == "waiting" and item.done_at is None:
        item.done_at = clock.utc_now()
    db.commit()


def list_hospitals(db: Session) -> list[Hospital]:
    return list(db.scalars(select(Hospital).order_by(Hospital.name)))
