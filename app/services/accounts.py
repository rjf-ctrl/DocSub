import re
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import clock
from app.models.desk_settings import DeskSettings
from app.models.session import UserSession
from app.models.user import User
from app.security import DUMMY_HASH, hash_password, verify_password
from app.services import audit
from app.services.errors import Conflict, Forbidden, NotFound, ValidationError

USERNAME_RE = re.compile(r"^[a-z0-9._-]{3,32}$")


def validate_username(username: str) -> str:
    normalized = username.strip().lower()
    if not USERNAME_RE.fullmatch(normalized):
        raise ValidationError(
            "Username must be 3-32 characters using letters, numbers, dots, "
            "underscores or hyphens"
        )
    return normalized


def validate_password(username: str, password: str) -> None:
    if not 10 <= len(password) <= 128:
        raise ValidationError("Password must be 10-128 characters")
    if password.lower() == username.lower():
        raise ValidationError("Password must differ from username")


def _username_exists(db: Session, username: str) -> bool:
    return (
        db.scalar(
            select(func.count(User.id)).where(func.lower(User.username) == username)
        )
        or 0
    ) > 0


def setup_first(
    db: Session,
    *,
    mode: str,
    hospital_name: str = "",
    username: str,
    password: str,
) -> User:
    if mode not in {"desk", "doctor"}:
        raise ValidationError("Invalid setup mode")
    if db.scalar(select(func.count(User.id))) or 0:
        raise Conflict("Setup is already complete")

    username = validate_username(username)
    validate_password(username, password)
    if _username_exists(db, username):
        raise Conflict("Username already exists")

    now = clock.utc_now()
    if mode == "desk":
        hospital_name = hospital_name.strip()
        if not 1 <= len(hospital_name) <= 200:
            raise ValidationError("Hospital name is required")
        settings = DeskSettings(
            id=1,
            hospital_id=str(uuid.uuid4()),
            hospital_name=hospital_name,
            created_at=now,
        )
        db.add(settings)
        role = "reception"
    else:
        role = "doctor"

    user = User(
        username=username,
        password_hash=hash_password(password),
        role=role,
        is_active=True,
        must_change_password=False,
        created_at=now,
    )
    db.add(user)
    db.flush()
    audit.record(
        db,
        user_id=user.id,
        entity="user",
        entity_id=str(user.id),
        action="setup",
        after={"username": username, "role": role},
    )
    db.commit()
    return user


def users_exist(db: Session) -> bool:
    return bool(db.scalar(select(func.count(User.id))) or 0)


def create_reception_user(
    db: Session,
    *,
    mode: str = "desk",
    username: str,
    password: str,
    acting_user_id: int | None = None,
) -> User:
    if mode != "desk":
        raise Forbidden("Reception users can only be created in desk mode")
    username = validate_username(username)
    validate_password(username, password)
    if _username_exists(db, username):
        raise Conflict("Username already exists")
    user = User(
        username=username,
        password_hash=hash_password(password),
        role="reception",
        is_active=True,
        must_change_password=False,
        created_at=clock.utc_now(),
    )
    db.add(user)
    db.flush()
    audit.record(
        db,
        user_id=acting_user_id,
        entity="user",
        entity_id=str(user.id),
        action="user_create",
        after={"username": username, "role": "reception"},
    )
    db.commit()
    return user


def create_doctor_user(
    db: Session, *, mode: str = "doctor", username: str, password: str
) -> User:
    if mode != "doctor":
        raise Forbidden("Doctor users can only be created in doctor mode")
    existing = db.scalar(select(User).where(User.role == "doctor").limit(1))
    if existing is not None:
        raise Conflict("A doctor account already exists")
    username = validate_username(username)
    validate_password(username, password)
    if _username_exists(db, username):
        raise Conflict("Username already exists")
    user = User(
        username=username,
        password_hash=hash_password(password),
        role="doctor",
        is_active=True,
        must_change_password=False,
        created_at=clock.utc_now(),
    )
    db.add(user)
    db.flush()
    audit.record(
        db,
        user_id=None,
        entity="user",
        entity_id=str(user.id),
        action="user_create",
        after={"username": username, "role": "doctor"},
    )
    db.commit()
    return user


def find_user_for_login(db: Session, username: str) -> User | None:
    normalized = username.strip().lower()
    if not normalized:
        verify_password(DUMMY_HASH, "")
        return None
    user = db.scalar(
        select(User).where(func.lower(User.username) == normalized).limit(1)
    )
    if user is None:
        verify_password(DUMMY_HASH, "")
    return user


def deactivate_user(db: Session, *, target_id: int, acting_user_id: int) -> User:
    target = db.get(User, target_id)
    if target is None:
        raise NotFound("User not found")
    if target.id == acting_user_id:
        raise Forbidden("You cannot deactivate your own account")
    if target.role == "reception" and target.is_active:
        active_count = db.scalar(
            select(func.count(User.id)).where(
                User.role == "reception", User.is_active.is_(True)
            )
        )
        if active_count <= 1:
            raise Forbidden("Cannot deactivate the last active receptionist")
    target.is_active = False
    db.query(UserSession).filter(UserSession.user_id == target.id).delete(
        synchronize_session=False
    )
    audit.record(
        db,
        user_id=acting_user_id,
        entity="user",
        entity_id=str(target.id),
        action="user_deactivate",
        before={"is_active": True},
        after={"is_active": False},
    )
    db.commit()
    return target


def reactivate_user(db: Session, *, target_id: int, acting_user_id: int) -> User:
    target = db.get(User, target_id)
    if target is None:
        raise NotFound("User not found")
    target.is_active = True
    audit.record(
        db,
        user_id=acting_user_id,
        entity="user",
        entity_id=str(target.id),
        action="user_reactivate",
        before={"is_active": False},
        after={"is_active": True},
    )
    db.commit()
    return target


def reset_password(
    db: Session,
    *,
    target_id: int,
    temporary_password: str,
    acting_user_id: int | None = None,
) -> User:
    target = db.get(User, target_id)
    if target is None:
        raise NotFound("User not found")
    validate_password(target.username, temporary_password)
    target.password_hash = hash_password(temporary_password)
    target.must_change_password = True
    db.query(UserSession).filter(UserSession.user_id == target.id).delete(
        synchronize_session=False
    )
    audit.record(
        db,
        user_id=acting_user_id,
        entity="user",
        entity_id=str(target.id),
        action="password_reset",
        after={"must_change_password": True},
    )
    db.commit()
    return target


def change_password(
    db: Session,
    *,
    user_id: int,
    current_password: str,
    new_password: str,
    keep_session_id: str | None = None,
) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise NotFound("User not found")
    if not verify_password(user.password_hash, current_password):
        raise ValidationError("Current password is incorrect")
    validate_password(user.username, new_password)
    user.password_hash = hash_password(new_password)
    user.must_change_password = False
    delete_query = db.query(UserSession).filter(UserSession.user_id == user.id)
    if keep_session_id:
        delete_query = delete_query.filter(UserSession.id != keep_session_id)
    delete_query.delete(synchronize_session=False)
    audit.record(
        db,
        user_id=user.id,
        entity="user",
        entity_id=str(user.id),
        action="password_change",
        after={"must_change_password": False},
    )
    db.commit()
    return user


def get_desk_settings(db: Session) -> DeskSettings:
    settings = db.get(DeskSettings, 1)
    if settings is None:
        raise NotFound("Desk hospital identity is not configured")
    return settings


def list_users(db: Session) -> list[User]:
    return list(db.scalars(select(User).order_by(func.lower(User.username))))


def rename_hospital(
    db: Session,
    *,
    hospital_name: str,
    acting_user_id: int,
) -> DeskSettings:
    settings = get_desk_settings(db)
    hospital_name = hospital_name.strip()
    if not 1 <= len(hospital_name) <= 200:
        raise ValidationError("Hospital name is required")
    before = settings.hospital_name
    settings.hospital_name = hospital_name
    audit.record(
        db,
        user_id=acting_user_id,
        entity="desk_settings",
        entity_id="1",
        action="hospital_rename",
        before={"hospital_name": before},
        after={"hospital_name": hospital_name},
    )
    db.commit()
    return settings
