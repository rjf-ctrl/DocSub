import os
import secrets
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy.orm import Session

from app.db import get_session
from app.deps import AuthContext, current_auth, session_cookie_name
from app.services import accounts
from app.services import auth as auth_service
from app.services.errors import Conflict, ServiceError
from app.services.login_limiter import clear_failures, is_locked, record_failure
from app.web import templates

router = APIRouter()

# Temporary: moves into config.py later. Secure cookies are dropped on plain http://
# (except localhost), so keep off until the desk UI is served over https.
COOKIE_SECURE = os.environ.get("DOCSUB_COOKIE_SECURE", "0") == "1"
SETUP_CSRF_COOKIE = "docsub_setup_csrf"


def _setup_allowed(request: Request) -> bool:
    client_host = request.client.host if request.client else ""
    if client_host not in {"127.0.0.1", "::1"}:
        return False

    host = request.headers.get("host", "").strip()
    host_url = urlsplit(f"//{host}")
    host_name = host_url.hostname
    if host_name not in {"localhost", "127.0.0.1", "::1"}:
        return False
    try:
        host_port = host_url.port
    except ValueError:
        return False
    if host_port is None:
        host_port = 80 if request.url.scheme == "http" else 443

    origin = request.headers.get("origin")
    if origin:
        origin_url = urlsplit(origin)
        if origin_url.scheme != request.url.scheme:
            return False
        if origin_url.hostname not in {"localhost", "127.0.0.1", "::1"}:
            return False
        if origin_url.hostname != host_name:
            return False
        try:
            origin_port = origin_url.port
        except ValueError:
            return False
        if origin_port is None:
            origin_port = 80 if origin_url.scheme == "http" else 443
        if origin_port != host_port:
            return False
    return True


@router.get("/setup")
def setup_page(request: Request, db: Session = Depends(get_session)):
    if accounts.users_exist(db):
        raise HTTPException(404, "Not found")
    if not _setup_allowed(request):
        raise HTTPException(403, "Setup is only available locally")
    token = secrets.token_urlsafe(32)
    response = templates.TemplateResponse(
        request,
        "setup.html",
        {
            "mode": getattr(request.app.state, "mode", "desk"),
            "csrf_token": token,
            "error": None,
        },
    )
    response.set_cookie(
        SETUP_CSRF_COOKIE,
        token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="strict",
    )
    return response


@router.post("/setup")
def setup(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    hospital_name: str = Form(""),
    csrf_token: str = Form(""),
    db: Session = Depends(get_session),
):
    if accounts.users_exist(db):
        raise HTTPException(404, "Not found")
    if not _setup_allowed(request):
        raise HTTPException(403, "Setup is only available locally")

    cookie_token = request.cookies.get(SETUP_CSRF_COOKIE, "")
    if not cookie_token or not secrets.compare_digest(cookie_token, csrf_token):
        raise HTTPException(403, "Invalid setup request")

    mode = getattr(request.app.state, "mode", "desk")
    try:
        accounts.setup_first(
            db,
            mode=mode,
            hospital_name=hospital_name,
            username=username,
            password=password,
        )
    except (Conflict, ServiceError) as exc:
        return templates.TemplateResponse(
            request,
            "setup.html",
            {"mode": mode, "csrf_token": csrf_token, "error": str(exc)},
            status_code=400,
        )

    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(SETUP_CSRF_COOKIE)
    return response


@router.get("/login")
def login_page(request: Request):
    return templates.TemplateResponse(request, "login.html", {"error": None})


@router.post("/login")
def login(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_session),
):
    client_ip = request.client.host if request.client else ""
    if is_locked(username, client_ip):
        return templates.TemplateResponse(
            request,
            "login.html",
            {"error": "Invalid username or password"},
            status_code=429,
        )
    user = auth_service.authenticate(db, username.strip(), password)
    if user is None:
        record_failure(username, client_ip)
        return templates.TemplateResponse(
            request,
            "login.html",
            {"error": "Invalid username or password"},
            status_code=401,
        )
    clear_failures(username, client_ip)
    token = auth_service.create_session(db, user)
    target = (
        "/password/change"
        if user.must_change_password
        else "/desk"
        if getattr(request.app.state, "mode", "desk") == "desk"
        else "/"
    )
    resp = RedirectResponse(target, status_code=303)
    resp.set_cookie(
        session_cookie_name(request),
        token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="strict",
        max_age=int(auth_service.SESSION_TTL.total_seconds()),
    )
    return resp


@router.post("/logout")
def logout(
    request: Request,
    ctx: AuthContext = Depends(current_auth),
    db: Session = Depends(get_session),
):
    cookie_name = session_cookie_name(request)
    auth_service.delete_session(db, request.cookies[cookie_name], ctx.user.id)
    resp = Response(status_code=204, headers={"HX-Redirect": "/login"})
    resp.delete_cookie(cookie_name)
    return resp


@router.get("/password/change")
def change_password_page(
    request: Request,
    ctx: AuthContext = Depends(current_auth),
):
    return templates.TemplateResponse(
        request,
        "change_password.html",
        {"error": None, "csrf_token": ctx.csrf_token, "user": ctx.user},
    )


@router.post("/password/change")
def change_password(
    request: Request,
    current_password: str = Form(""),
    new_password: str = Form(""),
    confirm_password: str = Form(""),
    ctx: AuthContext = Depends(current_auth),
    db: Session = Depends(get_session),
):
    if new_password != confirm_password:
        return templates.TemplateResponse(
            request,
            "change_password.html",
            {
                "error": "New passwords do not match",
                "csrf_token": ctx.csrf_token,
                "user": ctx.user,
            },
            status_code=400,
        )
    try:
        accounts.change_password(
            db,
            user_id=ctx.user.id,
            current_password=current_password,
            new_password=new_password,
            keep_session_id=ctx.session_id,
        )
    except ServiceError as exc:
        return templates.TemplateResponse(
            request,
            "change_password.html",
            {"error": str(exc), "csrf_token": ctx.csrf_token, "user": ctx.user},
            status_code=400,
        )
    target = "/desk" if getattr(request.app.state, "mode", "desk") == "desk" else "/"
    return RedirectResponse(target, status_code=303)
