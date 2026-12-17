import threading
from concurrent.futures import ThreadPoolExecutor

import httpx
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app import doctor_db
from app.db import get_session
from app.deps import AuthContext, require_role
from app.models.doctor import QueueItem
from app.services import outstanding, sync_client
from app.services.errors import ServiceError
from app.web import templates

router = APIRouter()
doctor_only = require_role("doctor")


def get_client():
    with httpx.Client(timeout=10) as client:
        yield client


def view(
    request: Request,
    db: Session,
    ctx: AuthContext,
    message: str = "",
    partial: bool = True,
    hospital_id: str = "",
):
    hospitals = outstanding.list_hospitals(db)
    if hospital_id and not any(hospital.id == hospital_id for hospital in hospitals):
        hospital_id = ""
    if not hospital_id and hospitals:
        stored = outstanding.get_selected_hospital(db)
        hospital_id = (
            stored
            if stored and any(hospital.id == stored for hospital in hospitals)
            else hospitals[0].id
        )
        if hospital_id:
            outstanding.set_selected_hospital(db, hospital_id)
    context = {
        "csrf_token": ctx.csrf_token,
        "message": message,
        "rows": outstanding.list_outstanding(db, hospital_id),
        "hospitals": hospitals,
        "selected_hospital_id": hospital_id,
    }
    name = "_outstanding.html" if partial else "doctor.html"
    return templates.TemplateResponse(request, name, context)


def _detect_paired_hospitals() -> None:
    def detect() -> None:
        with doctor_db.DoctorSession() as db:
            hospitals = outstanding.list_hospitals(db)
            if not hospitals:
                return
            answers: dict[str, str] = {}

            def check(hospital):
                try:
                    timeout = httpx.Timeout(3.0, connect=2.0)
                    with httpx.Client(timeout=timeout) as client:
                        identity = sync_client.whoami(
                            client, hospital.base_url, hospital.token
                        )
                    if identity.hospital.id == hospital.id:
                        return hospital.id, identity.hospital.name
                except httpx.HTTPError:
                    pass
                except ServiceError:
                    pass
                return None

            with ThreadPoolExecutor(max_workers=max(1, len(hospitals))) as pool:
                for answer in pool.map(check, hospitals):
                    if answer:
                        hospital_id, name = answer
                        answers[hospital_id] = name

            if not answers:
                return
            first = next(
                (hospital.id for hospital in hospitals if hospital.id in answers),
                None,
            )
            if first:
                outstanding.set_selected_hospital(db, first)
                for hospital in hospitals:
                    if hospital.id in answers:
                        hospital.name = answers[hospital.id]
                        db.add(hospital)
                db.commit()

    thread = threading.Thread(target=detect, daemon=True)
    thread.start()


@router.get("/")
def home(
    request: Request,
    ctx: AuthContext = Depends(doctor_only),
    db: Session = Depends(get_session),
):
    hospital_id = request.query_params.get("hospital_id", "")
    if hospital_id:
        outstanding.set_selected_hospital(db, hospital_id)
    else:
        stored = outstanding.get_selected_hospital(db)
        if stored:
            hospital_id = stored
    _detect_paired_hospitals()
    return view(
        request,
        db,
        ctx,
        partial=False,
        hospital_id=hospital_id,
    )


@router.post("/pair")
def pair(
    request: Request,
    base_url: str = Form(...),
    code: str = Form(...),
    hospital_id: str = Form(""),
    ctx: AuthContext = Depends(doctor_only),
    db: Session = Depends(get_session),
    client: httpx.Client = Depends(get_client),
):
    paired_hospital_id = ""
    try:
        hospital = sync_client.pair(db, client, base_url=base_url, code=code)
        changes = sync_client.sync(db, client, hospital.id)
        message = f"Paired with {hospital.name}; synced {changes} changes"
        hospital_id = hospital.id
        paired_hospital_id = hospital.id
        outstanding.set_selected_hospital(db, hospital.id)
    except ServiceError as exc:
        db.rollback()
        message = str(exc)
    if paired_hospital_id:
        return Response(
            status_code=204,
            headers={"HX-Redirect": f"/?hospital_id={paired_hospital_id}"},
        )
    return view(request, db, ctx, message, hospital_id=hospital_id)


@router.post("/sync/{hospital_id}")
def sync(
    request: Request,
    hospital_id: str,
    ctx: AuthContext = Depends(doctor_only),
    db: Session = Depends(get_session),
    client: httpx.Client = Depends(get_client),
):
    try:
        message = f"Synced: {sync_client.sync(db, client, hospital_id)} changes"
    except ServiceError as exc:
        db.rollback()
        message = str(exc)
    return view(request, db, ctx, message, hospital_id=hospital_id)


@router.post("/sync")
def sync_all(
    request: Request,
    hospital_id: str = Form(""),
    ctx: AuthContext = Depends(doctor_only),
    db: Session = Depends(get_session),
    client: httpx.Client = Depends(get_client),
):
    hospitals = outstanding.list_hospitals(db)
    if not hospitals:
        message = "No hospitals paired."
    else:
        changes = 0
        errors = []
        for hospital in hospitals:
            try:
                changes += sync_client.sync(db, client, hospital.id)
            except ServiceError as exc:
                db.rollback()
                errors.append(f"{hospital.name}: {exc}")
        message = f"Synced: {changes} changes"
        if errors:
            message += f". Sync errors: {'; '.join(errors)}"
    return view(request, db, ctx, message, hospital_id=hospital_id)


@router.post("/done/{item_id}")
def done(
    request: Request,
    item_id: str,
    hospital_id: str = Form(""),
    ctx: AuthContext = Depends(doctor_only),
    db: Session = Depends(get_session),
    client: httpx.Client = Depends(get_client),
):
    item = db.get(QueueItem, item_id)
    completed_name = item.name if item is not None else ""
    completed_token = item.token_no if item is not None else ""
    outstanding.mark_done(db, item_id)
    message = ""
    if hospital_id:
        try:
            sync_client.sync(db, client, hospital_id)
            message = f"Completed · Token {completed_token} · {completed_name}"
        except ServiceError:
            db.rollback()
            message = f"Marked seen · Token {completed_token} · sync pending"
    else:
        message = f"Completed · Token {completed_token} · {completed_name}"
    return view(request, db, ctx, message=message, hospital_id=hospital_id)
