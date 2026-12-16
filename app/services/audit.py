import json
from typing import Any

from sqlalchemy.orm import Session

from app import clock
from app.models.audit import AuditLog


def record(
    session: Session,
    *,
    user_id: int | None,
    entity: str,
    entity_id: str,
    action: str,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    device_id: int | None = None,
) -> None:
    """Add an audit row to the caller's session. No commit: it must land in the
    same transaction as the change it describes. Actions by a paired laptop set
    device_id instead of user_id."""
    session.add(
        AuditLog(
            user_id=user_id,
            device_id=device_id,
            entity=entity,
            entity_id=str(entity_id),
            action=action,
            # default=str handles datetime/date columns
            before_json=None if before is None else json.dumps(before, default=str),
            after_json=None if after is None else json.dumps(after, default=str),
            at=clock.utc_now(),
        )
    )
