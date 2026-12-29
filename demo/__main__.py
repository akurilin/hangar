"""Run a fictional Hangar library or capture it for the README."""

import argparse
import shutil
import socket
import subprocess
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from hangar.catalog import App, Manifest, Production, Project
from hangar.library import production_card
from hangar.previews import CHROME, TIMEOUT
from hangar.probe import LOOPBACK
from hangar.web import STATIC, TEMPLATES

HERE = Path(__file__).resolve().parent
SCREENSHOT = HERE.parent / "docs" / "hangar.png"
# Three columns, two complete rows and a little space below the controls.
VIEWPORT = "1160,948"
DEMO_PORT = 7475
DEPLOYED = "Cookbook"

# Serve the production UI without instantiating a Catalog or touching local jobs.
app = FastAPI()
app.mount("/static", StaticFiles(directory=STATIC))
projects = {
    "Almanac": 5173,
    "Beatlab": 3000,
    "Daylight": 4321,
    "Field Notes": 8080,
    "Orbit": 4000,
    "Color Mixer": None,
    "Reading List": None,
    "Trail Maps": None,
}
running = {"Almanac", "Beatlab", "Daylight"}
login = {"Almanac", "Daylight"}


def slug(name):
    return name.lower().replace(" ", "-")


names_by_key = {slug(name): name for name in projects}


def card(name, port):
    key = slug(name)
    live = name in running
    image = f"/images/{key}.png"
    return {
        "id": key,
        "name": name,
        "path": f"~/code/{key}",
        "port": port,
        "library": bool(port),
        "managed": bool(port),
        "trusted": True,
        "status": "Running" if live else "Offline",
        "url": image if live else "",
        "owned": live,
        "login": name in login,
        "can_start": not live,
        "image": 1,
        "command": f"npm run dev -- --port {port}" if port else "",
    }


@app.get("/")
@app.get("/api/grid")
def dashboard(request: Request):
    template = "index.html" if request.url.path == "/" else "cards.html"
    cards = [card(name, port) for name, port in projects.items()]
    # Open the sample image instead of sending demo visitors to an external host.
    deployment = Production(url="https://cookbook.example.com", provider="Render")
    project = Project(
        Path("~/code/cookbook"), Manifest(app=App(name=DEPLOYED), production=deployment)
    )
    sample = f"/images/{slug(DEPLOYED)}.png"
    cards.append(production_card(project) | {"url": sample, "cover": sample})
    cards.sort(key=lambda c: (not c["url"], c["name"]))
    return TEMPLATES.TemplateResponse(request=request, name=template, context={"cards": cards})


@app.get("/images/{key}.png")
def preview(key: str):
    if key != slug(DEPLOYED) and not projects.get(names_by_key.get(key)):
        raise HTTPException(HTTPStatus.NOT_FOUND)
    return FileResponse(HERE / "previews" / f"{key}.webp")


@app.get("/favicon.ico")
def favicon():
    # Chrome asks for this icon when a preview opens in its own tab.
    return FileResponse(STATIC / "mark.png")


@app.get("/api/apps/{key}/log")
def log(key: str):
    return f"Demo preview for {key}. No server processes are running for this sample."


@app.post("/api/apps/{key}/{action}")
def control(key: str, action: str):
    # A restart resets the demo. Opening an app shows its full preview.
    name = names_by_key.get(key)
    if not projects.get(name):
        raise HTTPException(HTTPStatus.NOT_FOUND)
    if action == "remove":
        projects[name] = None
        login.discard(name)
        running.discard(name)
    elif action == "start":
        running.add(name)
    elif action == "stop":
        running.discard(name)
    elif action == "enable-login":
        login.add(name)
    elif action == "disable-login":
        login.discard(name)
    else:
        raise HTTPException(HTTPStatus.NOT_FOUND)


def capture():
    if not CHROME.is_file():
        raise SystemExit(f"Install Google Chrome at {CHROME} to capture the demo.")

    # Let the OS reserve a private port so capture never visits a real dashboard.
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    with socket.socket() as sock, TemporaryDirectory() as folder, ThreadPoolExecutor() as pool:
        sock.bind((LOOPBACK, 0))
        sock.listen()
        url = f"http://{LOOPBACK}:{sock.getsockname()[1]}/"
        task = pool.submit(server.run, sockets=[sock])
        output = Path(folder) / SCREENSHOT.name
        try:
            subprocess.run(
                [
                    CHROME,
                    "--headless",
                    "--use-mock-keychain",
                    "--no-first-run",
                    "--disable-extensions",
                    "--disable-background-networking",
                    "--hide-scrollbars",
                    # Use the same software rasterizer for all six previews.
                    "--disable-gpu",
                    "--force-device-scale-factor=2",
                    f"--window-size={VIEWPORT}",
                    f"--user-data-dir={folder}",
                    f"--screenshot={output}",
                    url,
                ],
                check=True,
                timeout=TIMEOUT,
                stderr=subprocess.PIPE,
            )
            shutil.copyfile(output, SCREENSHOT)
            print(SCREENSHOT)
        finally:
            server.should_exit = True
        task.result()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--serve", action="store_true", help="Explore the demo instead of capturing it"
    )
    if parser.parse_args().serve:
        uvicorn.run(app, host=LOOPBACK, port=DEMO_PORT)
    else:
        capture()
