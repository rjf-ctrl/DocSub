import getpass
import sys

from sqlalchemy import func, select

from app.db import SessionLocal
from app.doctor_db import DoctorSession
from app.models.user import User
from app.services.accounts import reset_password


def main() -> None:
    username = input("username: ").strip().lower()
    session_factory = DoctorSession if "--doctor" in sys.argv else SessionLocal
    with session_factory() as db:
        user = db.scalar(
            select(User).where(func.lower(User.username) == username).limit(1)
        )
        if user is None:
            raise SystemExit("User not found")
        temporary = getpass.getpass("temporary password: ")
        confirm = getpass.getpass("confirm temporary password: ")
        if temporary != confirm:
            raise SystemExit("Passwords do not match")
        reset_password(
            db,
            target_id=user.id,
            temporary_password=temporary,
            acting_user_id=None,
        )
        print(f"Password reset for {user.username}; account must change password")


if __name__ == "__main__":
    main()
