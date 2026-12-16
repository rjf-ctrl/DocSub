import secrets
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.models.device import Device
from app.models.pairing import PairingCode
from app.services import audit
from app.services.devices import hash_token
from app.services.errors import ServiceError

CODE_TTL_MINUTES = 5
CODE_TTL = timedelta(minutes=CODE_TTL_MINUTES)


class InvalidPairingCode(ServiceError):
    pass


def _naive(dt):
    # SQLite drops tzinfo on read; both sides come from clock.utc_now().
    return dt.replace(tzinfo=None)


def _digits(code: str) -> str:
    return "".join(ch for ch in code if ch.isdigit())


def create_code(db: Session, *, user_id: int) -> str:
    """Returns the code for display, e.g. '4829-7731'. Only its hash is stored."""
    digits = f"{secrets.randbelow(10**8):08d}"
    now = clock.utc_now()
    row = PairingCode(
        code_hash=hash_token(digits),
        created_by=user_id,
        created_at=now,
        expires_at=now + CODE_TTL,
    )
    db.add(row)
    db.flush()
    audit.record(
        db,
        user_id=user_id,
        entity="pairing_code",
        entity_id=str(row.id),
        action="create",
    )
    db.commit()
    return f"{digits[:4]}-{digits[4:]}"


def redeem(db: Session, *, code: str, device_name: str) -> tuple[str, Device]:
    """Single-use: trade a valid code for a device token (returned once)."""
    row = db.scalar(
        select(PairingCode).where(PairingCode.code_hash == hash_token(_digits(code)))
    )
    now = clock.utc_now()
    if row is None or row.used_at is not None or _naive(row.expires_at) <= _naive(now):
        db.rollback()
        raise InvalidPairingCode("invalid or expired code")

    name = device_name.strip()[:100] or "doctor-laptop"
    token = secrets.token_urlsafe(32)
    device = Device(name=name, token_hash=hash_token(token), created_at=now)
    db.add(device)
    row.used_at = now
    db.flush()
    audit.record(
        db,
        user_id=None,
        device_id=device.id,
        entity="device",
        entity_id=str(device.id),
        action="pair",
        after={"name": name},
    )
    db.commit()
    return token, device
