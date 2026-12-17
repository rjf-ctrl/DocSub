from datetime import UTC, date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class HospitalOut(BaseModel):
    id: str
    name: str


class WhoAmIOut(BaseModel):
    hospital: HospitalOut


class QueueEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    token_no: int
    queue_date: date
    name: str
    place: str | None
    phone: str | None
    age: int | None
    sex: str | None
    op_no: str | None
    is_first_visit: bool
    status: str
    created_at: datetime
    completed_at: datetime | None
    rev: int

    @field_validator("created_at", "completed_at")
    @classmethod
    def _as_utc(cls, v: datetime | None) -> datetime | None:
        # SQLite returns naive datetimes; they are UTC, so say so in the JSON.
        return v.replace(tzinfo=UTC) if v is not None and v.tzinfo is None else v


class EntriesOut(BaseModel):
    hospital: HospitalOut
    latest_rev: int  # next request: since_rev=latest_rev
    has_more: bool  # true -> ask again right away
    entries: list[QueueEntryOut]


class PairIn(BaseModel):
    code: str = Field(min_length=1, max_length=32)
    device_name: str = Field(default="doctor-laptop", max_length=100)


class PairOut(BaseModel):
    token: str
    device_id: int
    hospital: HospitalOut


class CompleteIn(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=200)


class CompleteResult(BaseModel):
    id: str
    # "cancelled" = reception cancelled it first; the doctor app should drop it.
    result: Literal["completed", "cancelled", "not_found"]
    rev: int | None = None


class CompleteOut(BaseModel):
    results: list[CompleteResult]
