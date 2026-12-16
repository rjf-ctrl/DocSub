from sqlalchemy import select

from app.db import SessionLocal
from app.models.device import Device
from app.services import devices
from app.services.errors import NotFound


def main() -> None:
    with SessionLocal() as db:
        rows = list(db.scalars(select(Device).order_by(Device.id)))
        if not rows:
            print("no paired devices")
            return
        for d in rows:
            state = "REVOKED" if d.revoked_at else "active"
            print(f"{d.id}: {d.name}  paired {d.created_at:%Y-%m-%d %H:%M}  {state}")
        choice = input("revoke which id (blank = none): ").strip()
        if choice.isdigit():
            try:
                devices.revoke(db, device_id=int(choice))
                print("revoked")
            except NotFound:
                print("no such device")


if __name__ == "__main__":
    main()
