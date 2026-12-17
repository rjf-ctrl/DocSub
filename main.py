from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from app.deps import NotAuthenticated
from app.routes import auth, desk, sync

app = FastAPI(title="DocSub")
app.state.mode = "desk"
app.mount(
    "/static",
    StaticFiles(directory=Path(__file__).parent / "app" / "static"),
    name="static",
)
app.mount(
    "/icons",
    StaticFiles(directory=Path(__file__).parent / "icons"),
    name="icons",
)
app.include_router(auth.router)
app.include_router(desk.router)
app.include_router(sync.router)


@app.exception_handler(NotAuthenticated)
def not_authenticated(request: Request, _exc: NotAuthenticated):
    # htmx can't follow a 303 into a full page swap; tell it to navigate instead.
    if request.headers.get("HX-Request"):
        return Response(status_code=204, headers={"HX-Redirect": "/login"})
    return RedirectResponse("/login", status_code=303)


@app.get("/")
def index():
    return RedirectResponse("/desk", status_code=303)


@app.get("/health")
def health():
    return {"status": "ok"}
