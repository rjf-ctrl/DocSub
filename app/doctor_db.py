"""Doctor-laptop database: engine, sessions and table creation."""

import os

from sqlalchemy.orm import sessionmaker

from app.db import Base, make_engine
from app.models import AuditLog, Device, User, UserSession
from app.models.doctor import DoctorBase

engine = make_engine(os.environ.get("DOCSUB_DOCTOR_DB_URL", "sqlite:///./doctor.db"))
DoctorSession = sessionmaker(bind=engine, expire_on_commit=False)


def create_tables() -> None:
    DoctorBase.metadata.create_all(engine)
    # Login tables, reused from desk mode. audit_log has a FK to devices.
    tables = [m.__table__ for m in (User, UserSession, Device, AuditLog)]
    Base.metadata.create_all(engine, tables=tables)


def get_doctor_session():
    with DoctorSession() as db:
        yield db
