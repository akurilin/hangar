"""Smoke-test opening and managing apps from the Hangar library."""

import json
import os
import socket
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest
import uvicorn
from playwright.sync_api import expect, sync_playwright

from hangar.agents import Agent
from hangar.catalog import MANIFEST, Catalog, Project
from hangar.library import START_TIMEOUT
from hangar.probe import LOOPBACK
from hangar.web import create_app

# Real LaunchAgents belong only in a disposable macOS session.
pytestmark = pytest.mark.skipif(
    sys.platform != "darwin" or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted",
    reason="Run the End-to-end workflow on GitHub-hosted macOS",
)

APP_NAME = "Field Notes"
APP_HEADING = "Kyoto, April"
PRODUCTION_URL = "https://notes.example.com/journal"
DEPLOYMENT = f'[production]\nurl = "{PRODUCTION_URL}"\nprovider = "Render"\n'
SERVER = [sys.executable, "-u", "-m", "http.server", "--bind", LOOPBACK]
# Allow time for the dashboard to poll and macOS to stop the server.
WAIT_SECONDS = 15
WAIT_MS = WAIT_SECONDS * 1000
# A cold LaunchAgent can still be starting when the usual UI wait ends.
OPEN_WAIT_MS = (START_TIMEOUT + WAIT_SECONDS) * 1000


@pytest.fixture
def dashboard(tmp_path):
    # Give Chrome and the enrollment CLI a real dashboard with an isolated library.
    project = tmp_path.resolve() / "code" / "notes"
    project.mkdir(parents=True)
    (project / "index.html").write_text(f"<title>{APP_NAME}</title><h1>{APP_HEADING}</h1>")
    catalog = Catalog(project.parent, tmp_path / "Library")
    with socket.socket() as sock, ThreadPoolExecutor() as pool, sync_playwright() as playwright:
        sock.bind((LOOPBACK, 0))
        sock.listen()
        port = sock.getsockname()[1]
        address = f"http://{LOOPBACK}:{port}"
        app = create_app(catalog, address)
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        task = pool.submit(server.run, sockets=[sock])
        try:
            with playwright.chromium.launch(channel="chrome") as browser:
                yield browser.new_page(base_url=address), project, port
        finally:
            # A failed browser step can leave a real LaunchAgent running.
            server.should_exit = True
            Agent(catalog, Project(project)).forget()
            task.result()
            app.state.library.previews.worker.shutdown()


def test_discover_enroll_open_and_stop(dashboard):
    page, project, dashboard_port = dashboard
    with socket.socket() as sock:
        sock.bind((LOOPBACK, 0))
        port = sock.getsockname()[1]
    (project / MANIFEST).write_text(
        f'[app]\nname = "{APP_NAME}"\n[server]\n'
        f"start = {json.dumps([*SERVER, '{port}'])}\nport = {port}\n{DEPLOYMENT}"
    )

    page.goto("/")
    page.get_by_role("button", name="Discover").click()
    expect(page.get_by_role("heading", name=APP_NAME)).to_be_visible()
    subprocess.run(["hangar", "enroll", project, "--port", str(dashboard_port)], check=True)

    page.goto("/")
    preview = page.get_by_role("button", name=f"Start and open {APP_NAME}")
    preview.click()
    expect(page.get_by_role("heading", name=APP_HEADING)).to_be_visible(timeout=OPEN_WAIT_MS)

    page.goto("/")
    page.get_by_role("button", name="Stop").click()
    expect(preview).to_be_visible(timeout=WAIT_MS)
    expect(page.get_by_role("heading", name=APP_NAME)).to_have_count(2)


def test_open_production_after_stopping_terminal_server(dashboard):
    page, project, _ = dashboard
    # Visit Hangar after the terminal server announces its listening port.
    with subprocess.Popen([*SERVER, "0"], cwd=project, stdout=subprocess.PIPE) as process:
        try:
            assert process.stdout.readline(), "The sample server exited before startup"
            page.goto("/")
            expect(page.get_by_role("heading", name=APP_NAME)).to_be_visible(timeout=WAIT_MS)
            # The same project can declare a deployment without a local launch command.
            (project / "logo.svg").write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
                '<circle cx="16" cy="16" r="14"/></svg>'
            )
            (project / MANIFEST).write_text(
                f'[app]\nname = "{APP_NAME}"\nicon = "logo.svg"\n{DEPLOYMENT}'
            )
            production = page.get_by_role("article").filter(has_text="Production · Render")
            expect(production).to_be_visible(timeout=WAIT_MS)
            production.locator("img.app-icon").evaluate("icon => icon.decode()")
            page.get_by_role("button", name="Stop").click()
            process.wait(timeout=WAIT_SECONDS)
            expect(page.get_by_role("article")).to_have_count(1, timeout=WAIT_MS)
        finally:
            process.terminate()

    # Serve the destination inside Chrome so the workflow needs no hosted sample app.
    page.context.route(PRODUCTION_URL, lambda route: route.fulfill(body="Journal"))
    with page.context.expect_page() as popup:
        production.get_by_role("link", name="Open").click()
    expect(popup.value).to_have_url(PRODUCTION_URL)
