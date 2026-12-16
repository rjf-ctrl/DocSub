import os

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy.orm import Session

from app.db import get_session
from app.deps import AuthContext, current_auth, session_cookie_name
from app.services import auth as auth_service
from app.web import templates

router = APIRouter()

# Temporary: moves into config.py later. Secure cookies are dropped on plain http://
# (except localhost), so keep off until the desk UI is served over https.
COOKIE_SECURE = os.environ.get("DOCSUB_COOKIE_SECURE", "0") == "1"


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
    user = auth_service.authenticate(db, username.strip(), password)
    if user is None:
        return templates.TemplateResponse(
            request,
            "login.html",
            {"error": "Invalid username or password"},
            status_code=401,
        )
    token = auth_service.create_session(db, user)
    resp = RedirectResponse("/desk", status_code=303)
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
