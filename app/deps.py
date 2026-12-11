import secrets
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.db import get_session
from app.models.user import User
from app.services import auth as auth_service

SESSION_COOKIE = "docsub_session"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class NotAuthenticated(Exception):
    """Handled in main.py: redirect to /login (or HX-Redirect for HTMX calls)."""


@dataclass
class AuthContext:
    user: User
    csrf_token: str


def current_auth(request: Request, db: Session = Depends(get_session)) -> AuthContext:
    token = request.cookies.get(SESSION_COOKIE)
    found = auth_service.lookup(db, token) if token else None
    if found is None:
        raise NotAuthenticated
    user, sess = found

    # CSRF: unsafe requests must echo the per-session token
    # (htmx sends it via hx-headers).
    if request.method not in SAFE_METHODS:
        sent = request.headers.get("X-CSRF-Token", "")
        if not secrets.compare_digest(sent.encode(), sess.csrf_token.encode()):
            raise HTTPException(403, "CSRF check failed")
    return AuthContext(user=user, csrf_token=sess.csrf_token)


def require_role(*roles: str):
    def dep(ctx: AuthContext = Depends(current_auth)) -> AuthContext:
        if ctx.user.role not in roles:
            raise HTTPException(403, "Forbidden")
        return ctx

    return dep
