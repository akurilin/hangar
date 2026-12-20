"""Smoke-test the two ways an app reaches the Hangar library."""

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
from hangar.probe import LOOPBACK
from hangar.web import create_app

# Real LaunchAgents belong only in a disposable macOS session.
pytestmark = pytest.mark.skipif(
    sys.platform != "darwin" or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted",
    reason="Run the End-to-end workflow on GitHub-hosted macOS",
)

APP_NAME = "Field Notes"
APP_HEADING = "Kyoto, April"
SERVER = [sys.executable, "-u", "-m", "http.server", "--bind", LOOPBACK]
# Allow time for the dashboard to poll and macOS to start or stop the server.
WAIT_SECONDS = 15
WAIT_MS = WAIT_SECONDS * 1000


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
        f"start = {json.dumps([*SERVER, '{port}'])}\nport = {port}\n"
    )

    page.goto("/")
    page.get_by_role("button", name="Discover").click()
    expect(page.get_by_role("heading", name=APP_NAME)).to_be_visible()
    subprocess.run(["hangar", "enroll", project, "--port", str(dashboard_port)], check=True)

    page.goto("/")
    preview = page.get_by_role("button", name=f"Start and open {APP_NAME}")
    preview.click()
    expect(page.get_by_role("heading", name=APP_HEADING)).to_be_visible(timeout=WAIT_MS)

    page.goto("/")
    page.get_by_role("button", name="Stop").click()
    expect(preview).to_be_visible(timeout=WAIT_MS)


def test_stop_app_started_in_terminal(dashboard):
    page, project, _ = dashboard
    # Visit Hangar after the terminal server announces its listening port.
    with subprocess.Popen([*SERVER, "0"], cwd=project, stdout=subprocess.PIPE) as process:
        try:
            assert process.stdout.readline(), "The sample server exited before startup"
            page.goto("/")
            expect(page.get_by_role("heading", name=APP_NAME)).to_be_visible(timeout=WAIT_MS)
            page.get_by_role("button", name="Stop").click()
            process.wait(timeout=WAIT_SECONDS)
            expect(page.get_by_text("Your library is empty")).to_be_visible(timeout=WAIT_MS)
        finally:
            process.terminate()
