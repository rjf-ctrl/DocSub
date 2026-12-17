"""Doctor-laptop tables. A separate Base keeps them out of the desk database."""

from datetime import date, datetime

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class DoctorBase(DeclarativeBase):
    pass


class Hospital(DoctorBase):
    __tablename__ = "hospitals"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    base_url: Mapped[str] = mapped_column(String(300))
    token: Mapped[str] = mapped_column(String(100))
    last_rev: Mapped[int] = mapped_column(default=0)
    last_synced_at: Mapped[datetime | None]


class DoctorState(DoctorBase):
    __tablename__ = "doctor_state"
    __table_args__ = (
        ForeignKeyConstraint(
            ["selected_hospital_id"],
            ["hospitals.id"],
            name="fk_doctor_state_selected_hospital",
            ondelete="SET NULL",
        ),
        CheckConstraint("id = 1", name="ck_doctor_state_single_row"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    selected_hospital_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class Patient(DoctorBase):
    __tablename__ = "patients"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    place: Mapped[str | None] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(String(32), index=True)
    sex: Mapped[str | None] = mapped_column(String(24))
    birth_year: Mapped[int | None]


class QueueItem(DoctorBase):
    __tablename__ = "queue_items"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)  # desk entry id
    hospital_id: Mapped[str] = mapped_column(ForeignKey("hospitals.id"), index=True)
    patient_id: Mapped[int | None] = mapped_column(ForeignKey("patients.id"))
    token_no: Mapped[int]
    queue_date: Mapped[date]
    name: Mapped[str] = mapped_column(String(200))
    place: Mapped[str | None] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(String(32))
    age: Mapped[int | None]
    sex: Mapped[str | None] = mapped_column(String(24))
    op_no: Mapped[str | None] = mapped_column(String(64))
    is_first_visit: Mapped[bool]
    status: Mapped[str] = mapped_column(String(20))
    rev: Mapped[int]
    done_at: Mapped[datetime | None]  # seen by the doctor (local)
    pushed_at: Mapped[datetime | None]  # desk has answered the push


class Visit(DoctorBase):
    __tablename__ = "visits"
    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), index=True)
    hospital_id: Mapped[str] = mapped_column(ForeignKey("hospitals.id"))
    queue_item_id: Mapped[str | None] = mapped_column(
        ForeignKey("queue_items.id"), unique=True
    )
    visited_at: Mapped[datetime]
    notes: Mapped[str | None] = mapped_column(Text)
