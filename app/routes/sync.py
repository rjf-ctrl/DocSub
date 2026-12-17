import time

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db import get_read_session, get_session
from app.deps import current_device
from app.models.device import Device
from app.schemas import (
    CompleteIn,
    CompleteOut,
    CompleteResult,
    EntriesOut,
    HospitalOut,
    PairIn,
    PairOut,
    QueueEntryOut,
    WhoAmIOut,
)
from app.services import accounts, pairing, queue
from app.services.errors import InvalidTransition, NotFound

router = APIRouter(prefix="/sync")

# Crude brute-force guard for /sync/pair: 5 wrong codes per minute, server-wide.
# Replace with slowapi later.
_failures: list[float] = []
MAX_FAILURES = 5
WINDOW_SECONDS = 60.0


def _hospital(db: Session) -> HospitalOut:
    settings = accounts.get_desk_settings(db)
    return HospitalOut(id=settings.hospital_id, name=settings.hospital_name)


@router.post("/pair", response_model=PairOut)
def pair(body: PairIn, db: Session = Depends(get_session)):
    now = time.monotonic()
    _failures[:] = [t for t in _failures if now - t < WINDOW_SECONDS]
    if len(_failures) >= MAX_FAILURES:
        raise HTTPException(429, "Too many attempts, wait a minute")
    try:
        token, device = pairing.redeem(db, code=body.code, device_name=body.device_name)
    except pairing.InvalidPairingCode as exc:
        _failures.append(now)
        raise HTTPException(400, "Invalid or expired pairing code") from exc
    try:
        hospital = _hospital(db)
    except NotFound as exc:
        raise HTTPException(503, str(exc)) from exc
    return PairOut(token=token, device_id=device.id, hospital=hospital)


@router.get("/whoami", response_model=WhoAmIOut)
def whoami(
    _device: Device = Depends(current_device),
    db: Session = Depends(get_read_session),
):
    try:
        hospital = _hospital(db)
    except NotFound as exc:
        raise HTTPException(503, str(exc)) from exc
    return WhoAmIOut(hospital=hospital)


@router.get("/entries", response_model=EntriesOut)
def entries(
    since_rev: int = Query(0, ge=0),
    limit: int = Query(500, ge=1, le=1000),
    _device: Device = Depends(current_device),
    db: Session = Depends(get_read_session),
):
    rows = queue.list_since(db, since_rev, limit + 1)  # +1 to learn if there's more
    has_more = len(rows) > limit
    rows = rows[:limit]
    try:
        hospital = _hospital(db)
    except NotFound as exc:
        raise HTTPException(503, str(exc)) from exc
    return EntriesOut(
        hospital=hospital,
        latest_rev=rows[-1].rev if rows else since_rev,
        has_more=has_more,
        entries=[QueueEntryOut.model_validate(r) for r in rows],
    )


@router.post("/complete", response_model=CompleteOut)
def complete(
    body: CompleteIn,
    device: Device = Depends(current_device),
    db: Session = Depends(get_session),
):
    results: list[CompleteResult] = []
    for entry_id in dict.fromkeys(body.ids):  # dedupe, keep order
        try:
            entry = queue.mark_completed(db, entry_id=entry_id, device_id=device.id)
            results.append(
                CompleteResult(id=entry_id, result="completed", rev=entry.rev)
            )
        except NotFound:
            results.append(CompleteResult(id=entry_id, result="not_found"))
        except InvalidTransition:
            results.append(CompleteResult(id=entry_id, result="cancelled"))
    return CompleteOut(results=results)
