import httpx
from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy.orm import Session

from app.db import get_session
from app.deps import AuthContext, require_role
from app.routes import auth as auth_routes
from app.services import outstanding, sync_client
from app.services.errors import ServiceError
from app.web import templates

router = APIRouter()
doctor_only = require_role("doctor")


def get_client():
    with httpx.Client(timeout=10) as client:
        yield client


router.get("/login")(auth_routes.login_page)
router.post("/logout")(auth_routes.logout)


@router.post("/login")
def login(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_session),
):
    resp = auth_routes.login(request, username, password, db)
    if resp.status_code == 303:
        resp.headers["location"] = "/"
    return resp


def view(
    request: Request,
    db: Session,
    ctx: AuthContext,
    message: str = "",
    partial: bool = True,
):
    context = {
        "csrf_token": ctx.csrf_token,
        "message": message,
        "rows": outstanding.list_outstanding(db),
    }
    name = "_outstanding.html" if partial else "doctor.html"
    return templates.TemplateResponse(request, name, context)


@router.get("/")
def home(
    request: Request,
    ctx: AuthContext = Depends(doctor_only),
    db: Session = Depends(get_session),
):
    return view(request, db, ctx, partial=False)


@router.post("/pair")
def pair(
    request: Request,
    base_url: str = Form(...),
    code: str = Form(...),
    ctx: AuthContext = Depends(doctor_only),
    db: Session = Depends(get_session),
    client: httpx.Client = Depends(get_client),
):
    try:
        hospital = sync_client.pair(db, client, base_url=base_url, code=code)
        changes = sync_client.sync(db, client, hospital.id)
        message = f"Paired with {hospital.name}; synced {changes} changes"
    except ServiceError as exc:
        db.rollback()
        message = str(exc)
    return view(request, db, ctx, message)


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
    return view(request, db, ctx, message)


@router.post("/sync")
def sync_all(
    request: Request,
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
    return view(request, db, ctx, message)


@router.post("/done/{item_id}")
def done(
    request: Request,
    item_id: str,
    ctx: AuthContext = Depends(doctor_only),
    db: Session = Depends(get_session),
):
    outstanding.mark_done(db, item_id)
    return view(request, db, ctx)
