import secrets
import uuid

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy.orm import Session

from app.db import get_read_session, get_session
from app.deps import AuthContext, require_read_role, require_role
from app.services import accounts, pairing, queue
from app.services.errors import InvalidTransition, NotFound, ServiceError
from app.web import templates

router = APIRouter(prefix="/desk")
reception_only = require_role("reception")
reception_read_only = require_read_role("reception")


def _ctx(ctx: AuthContext, db: Session | None = None, **extra):
    hospital_name = ""
    if db is not None:
        try:
            hospital_name = accounts.get_desk_settings(db).hospital_name
        except ServiceError:
            hospital_name = "Hospital identity missing"
    return {
        "user": ctx.user,
        "csrf_token": ctx.csrf_token,
        "hospital_name": hospital_name,
        **extra,
    }


@router.get("")
def desk_page(
    request: Request,
    ctx: AuthContext = Depends(reception_read_only),
    db: Session = Depends(get_read_session),
):
    return templates.TemplateResponse(
        request,
        "desk.html",
        _ctx(
            ctx,
            db=db,
            entries=queue.list_waiting(db),
            request_id=str(uuid.uuid4()),
            values={},
            desk_url=str(request.base_url).rstrip("/"),
        ),
    )


@router.get("/queue")
def queue_partial(
    request: Request,
    ctx: AuthContext = Depends(reception_read_only),
    db: Session = Depends(get_read_session),
):
    # Polled every 10s: the doctor's sync can complete entries behind our back.
    return templates.TemplateResponse(
        request,
        "_queue.html",
        _ctx(ctx, db=db, entries=queue.list_waiting(db), oob=False),
    )


@router.post("/entries")
def add_entry(
    request: Request,
    request_id: str = Form(...),
    name: str = Form(""),
    place: str = Form(""),
    phone: str = Form(""),
    age: str = Form(""),
    sex: str = Form(""),
    op_no: str = Form(""),
    visit: str = Form("first"),
    ctx: AuthContext = Depends(reception_only),
    db: Session = Depends(get_session),
):
    try:
        uuid.UUID(request_id)
    except ValueError as exc:
        raise HTTPException(400, "bad request_id") from exc

    values = dict(
        name=name, place=place, phone=phone, age=age, sex=sex, op_no=op_no, visit=visit
    )
    name = name.strip()
    age = age.strip()
    sex = sex.strip()
    error = None
    entry = None
    if not name:
        error = "Name is required"
    elif not age:
        error = "Age is required"
    elif not (age.isdigit() and 0 < int(age) < 130):
        error = "Age must be a number between 1 and 129"
    elif sex not in {"Male", "Female", "Other"}:
        error = "Sex is required"
    else:
        entry = queue.add_entry(
            db,
            user_id=ctx.user.id,
            request_id=request_id,
            name=name,
            place=place.strip() or None,
            phone=phone.strip() or None,
            age=int(age) if age else None,
            sex=sex or None,
            op_no=op_no.strip() or None,
            is_first_visit=(visit != "returning"),
        )

    # HTMX doesn't swap 4xx responses, so validation errors come back as 200
    # with the form re-rendered.
    # On error keep the same request_id and values; on success rotate to a fresh id.
    return templates.TemplateResponse(
        request,
        "_entry_response.html",
        _ctx(
            ctx,
            db=db,
            entries=queue.list_waiting(db),
            request_id=request_id if error else str(uuid.uuid4()),
            values=values if error else {},
            error=error,
            added=entry,
        ),
    )


@router.post("/entries/{entry_id}/cancel")
def cancel_entry(
    entry_id: str,
    request: Request,
    ctx: AuthContext = Depends(reception_only),
    db: Session = Depends(get_session),
):
    try:
        queue.cancel(db, entry_id=entry_id, user_id=ctx.user.id)
    except NotFound as exc:
        raise HTTPException(404) from exc
    except InvalidTransition:
        pass  # doctor already completed it; just refresh the list
    return templates.TemplateResponse(
        request,
        "_queue.html",
        _ctx(ctx, db=db, entries=queue.list_waiting(db), oob=False),
    )


@router.post("/pairing-code")
def pairing_code(
    request: Request,
    ctx: AuthContext = Depends(reception_only),
    db: Session = Depends(get_session),
):
    code = pairing.create_code(db, user_id=ctx.user.id)
    return templates.TemplateResponse(
        request,
        "_pair_box.html",
        _ctx(
            ctx,
            db=db,
            code=code,
            minutes=pairing.CODE_TTL_MINUTES,
            desk_url=str(request.base_url).rstrip("/"),
        ),
    )


@router.get("/staff")
def staff_page(
    request: Request,
    ctx: AuthContext = Depends(reception_only),
    db: Session = Depends(get_session),
):
    settings = accounts.get_desk_settings(db)
    users = accounts.list_users(db)
    return templates.TemplateResponse(
        request,
        "staff.html",
        _ctx(
            ctx,
            db=db,
            users=users,
            settings=settings,
            temporary_password=None,
            error=None,
        ),
    )


@router.post("/staff/users")
def staff_add(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    ctx: AuthContext = Depends(reception_only),
    db: Session = Depends(get_session),
):
    try:
        accounts.create_reception_user(
            db,
            username=username,
            password=password,
            acting_user_id=ctx.user.id,
        )
        error = None
    except ServiceError as exc:
        error = str(exc)
    return _staff_response(request, db, ctx, error)


@router.post("/staff/users/{target_id}/deactivate")
def staff_deactivate(
    target_id: int,
    request: Request,
    ctx: AuthContext = Depends(reception_only),
    db: Session = Depends(get_session),
):
    try:
        accounts.deactivate_user(db, target_id=target_id, acting_user_id=ctx.user.id)
        error = None
    except ServiceError as exc:
        error = str(exc)
    return _staff_response(request, db, ctx, error)


@router.post("/staff/users/{target_id}/reactivate")
def staff_reactivate(
    target_id: int,
    request: Request,
    ctx: AuthContext = Depends(reception_only),
    db: Session = Depends(get_session),
):
    try:
        accounts.reactivate_user(db, target_id=target_id, acting_user_id=ctx.user.id)
        error = None
    except ServiceError as exc:
        error = str(exc)
    return _staff_response(request, db, ctx, error)


@router.post("/staff/users/{target_id}/reset")
def staff_reset(
    target_id: int,
    request: Request,
    ctx: AuthContext = Depends(reception_only),
    db: Session = Depends(get_session),
):
    temporary_password = f"Temp-{secrets.token_urlsafe(10)}"
    try:
        accounts.reset_password(
            db,
            target_id=target_id,
            temporary_password=temporary_password,
            acting_user_id=ctx.user.id,
        )
        error = None
    except ServiceError as exc:
        temporary_password = None
        error = str(exc)
    return _staff_response(
        request,
        db,
        ctx,
        error,
        temporary_password=temporary_password,
    )


@router.post("/staff/hospital")
def staff_rename_hospital(
    request: Request,
    hospital_name: str = Form(""),
    ctx: AuthContext = Depends(reception_only),
    db: Session = Depends(get_session),
):
    try:
        accounts.rename_hospital(
            db,
            hospital_name=hospital_name,
            acting_user_id=ctx.user.id,
        )
        error = None
    except ServiceError as exc:
        error = str(exc)
    return _staff_response(request, db, ctx, error)


def _staff_response(
    request: Request,
    db: Session,
    ctx: AuthContext,
    error: str | None,
    temporary_password: str | None = None,
):
    settings = accounts.get_desk_settings(db)
    users = accounts.list_users(db)
    return templates.TemplateResponse(
        request,
        "staff.html",
        _ctx(
            ctx,
            db=db,
            users=users,
            settings=settings,
            temporary_password=temporary_password,
            error=error,
        ),
    )
