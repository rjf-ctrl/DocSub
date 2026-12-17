import hashlib
import secrets
from datetime import timedelta

from sqlalchemy.orm import Session

from app import clock
from app.models.session import UserSession
from app.models.user import User
from app.security import DUMMY_HASH, verify_password
from app.services import accounts, audit
from app.services.accounts import find_user_for_login

SESSION_TTL = timedelta(hours=12)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _naive(dt):
    # SQLite drops tzinfo on read. Both sides come from clock.utc_now(),
    # so compare wall-clock.
    return dt.replace(tzinfo=None)


def authenticate(db: Session, username: str, password: str) -> User | None:
    user = find_user_for_login(db, username)
    if user is None or not user.is_active:
        verify_password(DUMMY_HASH, password)  # keep timing flat
        return None
    return user if verify_password(user.password_hash, password) else None


def create_session(db: Session, user: User) -> str:
    """Returns the raw cookie token. Only its hash is stored."""
    token = secrets.token_urlsafe(32)
    now = clock.utc_now()
    db.add(
        UserSession(
            id=_hash(token),
            user_id=user.id,
            csrf_token=secrets.token_urlsafe(32),
            created_at=now,
            expires_at=now + SESSION_TTL,
        )
    )
    audit.record(
        db, user_id=user.id, entity="user", entity_id=str(user.id), action="login"
    )
    db.commit()
    return token


def lookup(db: Session, token: str) -> tuple[User, UserSession] | None:
    row = db.get(UserSession, _hash(token))
    if row is None:
        return None
    if _naive(row.expires_at) <= _naive(clock.utc_now()):
        db.delete(row)
        db.commit()
        return None
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        return None
    return user, row


def lookup_read(db: Session, token: str) -> tuple[User, UserSession] | None:
    """Read-only session lookup for GET requests."""
    row = db.get(UserSession, _hash(token))
    if row is None:
        return None
    if _naive(row.expires_at) <= _naive(clock.utc_now()):
        return None
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        return None
    return user, row


def delete_session(db: Session, token: str, user_id: int) -> None:
    row = db.get(UserSession, _hash(token))
    if row is not None:
        db.delete(row)
    audit.record(
        db, user_id=user_id, entity="user", entity_id=str(user_id), action="logout"
    )
    db.commit()


def create_user(db: Session, *, username: str, password: str, role: str) -> User:
    if role == "reception":
        return accounts.create_reception_user(
            db, username=username, password=password, acting_user_id=None
        )
    if role == "doctor":
        return accounts.create_doctor_user(db, username=username, password=password)
    raise ValueError("Invalid role")
