from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.clock import utc_now
from app.db import Base


class DeskSettings(Base):
    __tablename__ = "desk_settings"
    __table_args__ = (CheckConstraint("id = 1", name="ck_desk_settings_single_row"),)

    id: Mapped[int] = mapped_column(default=1, primary_key=True)
    hospital_id: Mapped[str] = mapped_column(String(36), unique=True, nullable=False)
    hospital_name: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
