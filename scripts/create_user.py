import getpass

from app import clock
from app.db import SessionLocal
from app.models.user import User
from app.security import hash_password


def main() -> None:
    username = input("username: ").strip()
    role = input("role [reception]: ").strip() or "reception"
    password = getpass.getpass("password: ")
    with SessionLocal() as db:
        db.add(
            User(
                username=username,
                password_hash=hash_password(password),
                role=role,
                is_active=True,
                created_at=clock.utc_now(),
            )
        )
        db.commit()
    print(f"created {username} ({role})")


if __name__ == "__main__":
    main()
