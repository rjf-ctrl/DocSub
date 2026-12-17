import getpass

from app.db import SessionLocal
from app.services.accounts import create_reception_user


def main() -> None:
    username = input("username: ").strip()
    password = getpass.getpass("password: ")
    with SessionLocal() as db:
        user = create_reception_user(db, username=username, password=password)
    print(f"created {user.username} (reception)")


if __name__ == "__main__":
    main()
