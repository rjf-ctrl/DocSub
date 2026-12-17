"""Doctor mode. Local only:  uvicorn doctor_main:app --host 127.0.0.1 --port 8001"""

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app import doctor_db
from app.db import get_session
from app.deps import NotAuthenticated
from app.routes import auth, doctor

app = FastAPI(title="DocSub", docs_url=None, redoc_url=None, openapi_url=None)
app.state.mode = "doctor"
app.state.session_cookie_name = "docsub_doctor_session"
# Blocks DNS-rebinding: only localhost Host headers are served.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
app.mount(
    "/static", StaticFiles(directory=Path(__file__).parent / "app" / "static"), "static"
)
app.mount("/icons", StaticFiles(directory=Path(__file__).parent / "icons"), "icons")

app.include_router(auth.router)
app.include_router(doctor.router)
# Login and routes must use the doctor DB, not the desk DB.
app.dependency_overrides[get_session] = doctor_db.get_doctor_session


@app.on_event("startup")
def create_tables():
    doctor_db.create_tables()


@app.exception_handler(NotAuthenticated)
def not_authenticated(request: Request, _exc: NotAuthenticated):
    if request.headers.get("HX-Request"):
        return Response(status_code=204, headers={"HX-Redirect": "/login"})
    return RedirectResponse("/login", status_code=303)
