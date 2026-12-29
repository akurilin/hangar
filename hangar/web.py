"""One local dashboard with HTML fragments for live updates."""

import subprocess
from http import HTTPStatus
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from .library import Library

STATIC = Path(__file__).with_name("static")
TEMPLATES = Jinja2Templates(directory=Path(__file__).with_name("templates"))


class Enrollment(BaseModel):
    path: str
    text: str


class Control(BaseModel):
    target: str = ""


def create_app(catalog, address):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    library = Library(catalog)
    app.state.library = library
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        host = request.headers.get("host")
        origin = f"http://{host}"
        if origin not in (address, address.replace("127.0.0.1", "localhost")) or (
            request.method == "POST" and request.headers.get("origin") != origin
        ):
            return JSONResponse({"detail": "Use the local dashboard."}, HTTPStatus.FORBIDDEN)
        response = await call_next(request)
        response.headers["X-Frame-Options"] = "DENY"
        # An SVG opened directly should still behave like a static image.
        response.headers["Content-Security-Policy"] = (
            "sandbox; default-src 'none'"
            if request.url.path.startswith("/artwork/")
            else "default-src 'self'; frame-ancestors 'none'; base-uri 'none'"
        )
        response.headers["Cache-Control"] = (
            "no-store" if request.url.path.startswith(("/api/", "/images/")) else "no-cache"
        )
        return response

    async def error(request, exc):
        return JSONResponse({"detail": str(exc)}, HTTPStatus.BAD_REQUEST)

    for kind in (ValueError, OSError, subprocess.SubprocessError):
        app.add_exception_handler(kind, error)

    @app.get("/")
    def index(request: Request):
        return TEMPLATES.TemplateResponse(
            request=request, name="index.html", context={"cards": library.cards()}
        )

    @app.get("/api/grid")
    def grid(request: Request):
        return TEMPLATES.TemplateResponse(
            request=request, name="cards.html", context={"cards": library.cards()}
        )

    @app.get("/api/apps")
    def apps():
        return library.cards()

    @app.post("/api/enroll")
    def enroll(body: Enrollment):
        return library.enroll(body.path, body.text)

    @app.post("/api/apps/{key}/{action}")
    def control(key: str, action: str, body: Control | None = None):
        library.action(key, action, body.target if body else "")

    @app.get("/api/apps/{key}/log")
    def logs(key: str):
        return library.log(key)

    @app.get("/images/{key}.png")
    def image(key: str):
        file = library.previews.file(key)
        if not file.is_file():
            raise HTTPException(HTTPStatus.NOT_FOUND)
        return FileResponse(file)

    @app.get("/artwork/{key}/{kind}")
    def artwork(key: str, kind: str):
        with library.lock:
            project = catalog.projects.get(key)
            file = project.artwork(kind) if project else None
        if not file:
            raise HTTPException(HTTPStatus.NOT_FOUND)
        return FileResponse(file)

    return app
