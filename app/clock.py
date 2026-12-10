from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

CLINIC_TZ = ZoneInfo("Asia/Kolkata")  # moves into config.py later


def utc_now() -> datetime:
    return datetime.now(UTC)


def local_today() -> date:
    return datetime.now(CLINIC_TZ).date()
