import hashlib

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.models.device import Device
from app.services import audit
from app.services.errors import NotFound


def hash_token(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def authenticate(db: Session, token: str) -> Device | None:
    """Read-only: safe on a read session."""
    if not token:
        return None
    device = db.scalar(select(Device).where(Device.token_hash == hash_token(token)))
    if device is None or device.revoked_at is not None:
        return None
    return device


def revoke(db: Session, *, device_id: int) -> None:
    device = db.get(Device, device_id)
    if device is None:
        db.rollback()
        raise NotFound(f"device {device_id} not found")
    if device.revoked_at is None:
        device.revoked_at = clock.utc_now()
        audit.record(
            db,
            user_id=None,
            entity="device",
            entity_id=str(device.id),
            action="revoke",
        )
    db.commit()
