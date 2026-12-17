import secrets
from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from app.db import get_read_session, get_session
from app.models.device import Device
from app.models.user import User
from app.services import auth as auth_service
from app.services import devices as device_service

SESSION_COOKIE = "docsub_session"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class NotAuthenticated(Exception):
    """Handled in main.py: redirect to /login (or HX-Redirect for HTMX calls)."""


def session_cookie_name(request: Request) -> str:
    return getattr(request.app.state, "session_cookie_name", SESSION_COOKIE)


@dataclass
class AuthContext:
    user: User
    csrf_token: str
    session_id: str


def current_auth(request: Request, db: Session = Depends(get_session)) -> AuthContext:
    token = request.cookies.get(session_cookie_name(request))
    found = auth_service.lookup(db, token) if token else None
    if found is None:
        raise NotAuthenticated
    user, sess = found

    # CSRF: unsafe requests echo the per-session token (HTMX sends it via hx-headers).
    if request.method not in SAFE_METHODS:
        sent = request.headers.get("X-CSRF-Token", "")
        if not secrets.compare_digest(sent.encode(), sess.csrf_token.encode()):
            raise HTTPException(403, "CSRF check failed")
    return AuthContext(
        user=user,
        csrf_token=sess.csrf_token,
        session_id=sess.id,
    )


def current_read_auth(
    request: Request, db: Session = Depends(get_read_session)
) -> AuthContext:
    """Authenticate GET requests without taking a write lock."""
    token = request.cookies.get(session_cookie_name(request))
    found = auth_service.lookup_read(db, token) if token else None
    if found is None:
        raise NotAuthenticated
    user, sess = found
    return AuthContext(
        user=user,
        csrf_token=sess.csrf_token,
        session_id=sess.id,
    )


def require_role(*roles: str):
    def dep(ctx: AuthContext = Depends(current_auth)) -> AuthContext:
        if ctx.user.role not in roles:
            raise HTTPException(403, "Forbidden")
        if ctx.user.must_change_password:
            raise HTTPException(403, "Password change required")
        return ctx

    return dep


def require_read_role(*roles: str):
    def dep(ctx: AuthContext = Depends(current_read_auth)) -> AuthContext:
        if ctx.user.role not in roles:
            raise HTTPException(403, "Forbidden")
        if ctx.user.must_change_password:
            raise HTTPException(403, "Password change required")
        return ctx

    return dep


def current_device(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_read_session),
) -> Device:
    """Authenticate sync callers by bearer token instead of cookie plus CSRF."""
    scheme, _, token = (authorization or "").partition(" ")
    device = (
        device_service.authenticate(db, token.strip())
        if scheme.lower() == "bearer"
        else None
    )
    if device is None:
        raise HTTPException(
            401,
            "Invalid or missing device token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return device
