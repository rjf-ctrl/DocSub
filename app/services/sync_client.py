"""Doctor side of sync: push completions, then pull changes.

No transaction is held open during a network call (BEGIN IMMEDIATE would
block the UI), and every step is safe to repeat after a failure."""

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.models.doctor import Hospital, QueueItem
from app.schemas import CompleteOut, EntriesOut, PairOut, WhoAmIOut
from app.services.errors import NotFound, ServiceError

FIELDS = (
    "token_no queue_date name place phone age sex op_no is_first_visit status rev"
).split()


class SyncError(ServiceError):
    pass


def whoami(client: httpx.Client, base_url: str, token: str) -> WhoAmIOut:
    return _call(
        client,
        "GET",
        f"{base_url.rstrip('/')}/sync/whoami",
        WhoAmIOut,
        headers={"Authorization": f"Bearer {token}"},
    )


def _call(client: httpx.Client, method: str, url: str, schema, **kw):
    try:
        resp = client.request(method, url, **kw)
        resp.raise_for_status()
        return schema.model_validate(resp.json())
    except httpx.HTTPStatusError as exc:
        raise SyncError(f"Desk server answered {exc.response.status_code}") from exc
    except (httpx.HTTPError, ValueError) as exc:
        raise SyncError("Could not reach the desk server or read its reply") from exc


def pair(db: Session, client: httpx.Client, *, base_url: str, code: str) -> Hospital:
    base_url = base_url.strip().rstrip("/")
    if not base_url.startswith(("http://", "https://")):
        raise SyncError("Address must start with http:// or https://")
    body = {"code": code, "device_name": "doctor-laptop"}
    db.commit()  # login check opened a transaction; release the write lock
    out = _call(client, "POST", f"{base_url}/sync/pair", PairOut, json=body)
    hospital = db.get(Hospital, out.hospital.id) or Hospital(
        id=out.hospital.id, last_rev=0
    )
    hospital.name, hospital.base_url = out.hospital.name, base_url
    hospital.token = out.token
    db.add(hospital)
    db.commit()
    return hospital


def _push(db: Session, client: httpx.Client, h: Hospital, auth: dict) -> None:
    ids = list(
        db.scalars(
            select(QueueItem.id).where(
                QueueItem.hospital_id == h.id,
                QueueItem.done_at.is_not(None),
                QueueItem.pushed_at.is_(None),
            )
        )
    )
    db.commit()
    for start in range(0, len(ids), 200):  # server limit per request
        out = _call(
            client,
            "POST",
            f"{h.base_url}/sync/complete",
            CompleteOut,
            json={"ids": ids[start : start + 200]},
            headers=auth,
        )
        for r in out.results:
            item = db.get(QueueItem, r.id)
            if item is not None:
                item.status = r.result
                item.pushed_at = clock.utc_now()
        db.commit()


def _pull(db: Session, client: httpx.Client, h: Hospital, auth: dict) -> int:
    total = 0
    while True:
        since = h.last_rev
        db.commit()
        out = _call(
            client,
            "GET",
            f"{h.base_url}/sync/entries",
            EntriesOut,
            params={"since_rev": since},
            headers=auth,
        )
        if out.hospital.id != h.id:
            raise SyncError("That address now belongs to a different hospital")
        for e in out.entries:
            item = db.get(QueueItem, e.id) or QueueItem(id=e.id, hospital_id=h.id)
            for field in FIELDS:  # never touches done_at / patient_id
                setattr(item, field, getattr(e, field))
            db.add(item)
        # Rows and cursor commit together, so nothing is skipped.
        h.last_rev = out.latest_rev
        h.last_synced_at = clock.utc_now()
        db.commit()
        total += len(out.entries)
        if not out.has_more or out.latest_rev <= since:
            return total


def sync(db: Session, client: httpx.Client, hospital_id: str) -> int:
    h = db.get(Hospital, hospital_id)
    if h is None:
        raise NotFound("Unknown hospital")
    auth = {"Authorization": f"Bearer {h.token}"}
    identity = whoami(client, h.base_url, h.token)
    if identity.hospital.id != h.id:
        raise SyncError("Desk hospital identity changed")
    if identity.hospital.name != h.name:
        h.name = identity.hospital.name
        db.commit()
    _push(db, client, h, auth)
    return _pull(db, client, h, auth)
