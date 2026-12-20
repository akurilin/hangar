"""Exercise real process ownership in a disposable macOS user job."""

import json
import plistlib
import socket
import subprocess
import sys
import time
from http import HTTPStatus

import pytest
from fastapi.testclient import TestClient

from hangar.agents import DOMAIN, Agent, jobs, launchctl
from hangar.catalog import MANIFEST, Catalog, Project
from hangar.library import Library
from hangar.probe import LOOPBACK, listeners
from hangar.web import create_app

ADDRESS = "http://127.0.0.1:7474"


def register(library, path, text):
    (path / MANIFEST).write_text(text)
    return library.enroll(str(path), text)


def free_port():
    with socket.socket() as sock:
        sock.bind((LOOPBACK, 0))
        return sock.getsockname()[1]


def declaration(port):
    return f'''[app]
name = "Test project"
[server]
start = ["{sys.executable}", "wrapper.py", "{{port}}"]
port = {port}
'''


@pytest.fixture
def setup(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "code"
    path = root / "sample"
    path.mkdir(parents=True)
    catalog = Catalog(root, tmp_path / "Library")
    # Avoid opening a browser or writing into the user's LaunchAgents directory.
    monkeypatch.setattr("hangar.previews.Previews.request", lambda *_: None)
    agent = Agent(catalog, Project(path))
    yield catalog, path, agent
    agent.forget()


def wait_for(condition):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.1)
    pytest.fail("Expected state did not arrive")


def test_discovery_review_and_changed_command(setup):
    catalog, path, agent = setup
    (path / "package.json").write_text(json.dumps({"scripts": {"dev": "never run this"}}))
    invalid = path.parent / "broken"
    invalid.mkdir()
    (invalid / MANIFEST).write_text("broken = [")
    library = Library(catalog)
    assert len(library.cards()) == 2
    assert not (path / MANIFEST).exists()
    assert not catalog.entries
    text = declaration(free_port())
    key = register(library, path, text)
    assert not agent.login.exists()
    library.action(key, "enable-login")
    assert not jobs().get(agent.label)
    file = path / MANIFEST
    file.write_text(text.replace("wrapper.py", "changed.py"))
    with pytest.raises(ValueError, match="Review"):
        library.action(key, "start")
    with pytest.raises(ValueError, match="changed"):
        library.enroll(str(path), text)
    # Simulate loading the login job after the manifest changed.
    launchctl("bootstrap", DOMAIN, str(agent.login))
    wait_for(lambda: agent.log.exists() and "Launch settings changed" in agent.log.read_text())
    assert "changed.py" in file.read_text()


def test_app_survives_dashboard_restart_and_login_switch(setup):
    catalog, path, agent = setup
    (path / "wrapper.py").write_text(
        "import sys, subprocess\n"
        "subprocess.run([sys.executable, '-m', 'http.server', sys.argv[1], "
        "'--bind', '127.0.0.1'], check=True)\n"
    )
    port = free_port()
    library = Library(catalog)
    key = register(library, path, declaration(port))
    library.action(key, "start")
    wait_for(lambda: library.cards()[0]["status"] == "Running")
    pid = jobs()[agent.label][0]
    library.action(key, "start")
    library.action(key, "enable-login")
    assert plistlib.loads(agent.login.read_bytes())["RunAtLoad"]
    restarted = Library(Catalog(catalog.root, catalog.library))
    assert restarted.cards()[0]["owned"]
    assert jobs()[agent.label][0] == pid
    restarted.action(key, "stop")
    assert port not in listeners()
    assert agent.login.exists()
    assert Library(Catalog(catalog.root, catalog.library)).cards()[0]["status"] == "Offline"
    # Bootstrap the actual login plist. macOS starts the web app independently.
    launchctl("bootstrap", DOMAIN, str(agent.login))
    wait_for(lambda: restarted.cards()[0]["status"] == "Running")
    restarted.action(key, "disable-login")
    assert not agent.login.exists()
    assert restarted.cards()[0]["owned"]
    restarted.action(key, "stop")
    restarted.action(key, "remove")
    assert (path / MANIFEST).exists()
    assert json.loads(catalog.file.read_text()) == {}


def test_external_listener_and_conflict(setup):
    catalog, path, _agent = setup
    library = Library(catalog)
    port = free_port()
    key = register(library, path, declaration(port))
    for cwd, expected in [(path, "Running"), (path.parent, "Port busy")]:
        with subprocess.Popen(
            [sys.executable, "-m", "http.server", str(port), "--bind", LOOPBACK],
            cwd=cwd,
            stderr=subprocess.DEVNULL,
        ) as server:
            try:
                wait_for(lambda: port in listeners())
                card = library.cards()[0]
                assert card["status"] == expected
                assert not card["owned"] and not card["can_start"]
                with pytest.raises(ValueError, match="Port busy"):
                    library.action(key, "start")
                if cwd == path:
                    library.action(key, "stop", card["stop_target"])
                    assert port not in listeners()
                else:
                    assert not card["stop_target"]
                    with pytest.raises(ValueError, match="No Hangar job"):
                        library.action(key, "stop")
                    assert server.poll() is None
            finally:
                server.terminate()


def test_web_control_boundary(setup):
    catalog, path, agent = setup
    with TestClient(create_app(catalog, ADDRESS), base_url=ADDRESS) as client:
        assert client.get("/", headers={"host": "other.test"}).status_code == HTTPStatus.FORBIDDEN
        assert client.post("/api/enroll").status_code == HTTPStatus.FORBIDDEN
        client.headers["origin"] = ADDRESS
        assert client.get("/").status_code == HTTPStatus.OK
        assert client.post("/api/apps/unknown/start").status_code == HTTPStatus.BAD_REQUEST
        text = declaration(free_port())
        payload = {"path": str(path), "text": text}
        assert client.post("/api/enroll", json=payload).status_code == HTTPStatus.BAD_REQUEST
        assert not (path / MANIFEST).exists()
        (path / MANIFEST).write_text(text)
        result = client.post("/api/enroll", json=payload)
        assert result.is_success
        assert "Test project" in client.get("/api/grid").text
        assert agent.label not in jobs()


def test_nested_app_has_one_card(setup):
    catalog, path, _ = setup
    nested = path / "web"
    nested.mkdir()
    port = free_port()
    library = Library(catalog)
    key = register(library, nested, declaration(port))
    with subprocess.Popen(
        [sys.executable, "-m", "http.server", str(port), "--bind", LOOPBACK],
        cwd=nested,
        stderr=subprocess.DEVNULL,
    ) as server:
        try:
            wait_for(lambda: port in listeners())
            assert [card["id"] for card in library.cards()] == [key]
        finally:
            server.terminate()


def test_unhealthy_process_can_still_stop(setup, monkeypatch):
    catalog, path, _ = setup
    (path / "wrapper.py").write_text("import time\ntime.sleep(60)\n")
    library = Library(catalog)
    key = register(library, path, declaration(free_port()))
    library.action(key, "start")
    monkeypatch.setattr("hangar.library.START_TIMEOUT", 0)
    wait_for(lambda: library.cards()[0]["status"] == "Not ready")
    library.action(key, "stop")
    assert library.cards()[0]["status"] == "Offline"


def test_live_grid_discovers_manifest_changes_without_approval(setup):
    catalog, path, agent = setup
    with TestClient(create_app(catalog, ADDRESS), base_url=ADDRESS) as client:
        page = client.get("/").text
        for obsolete in ("Add app", "Rescan", "Refresh preview", "Test project"):
            assert obsolete not in page
        file = path / MANIFEST
        text = declaration(free_port())
        file.write_text(text)
        assert "Manifest ready" in client.get("/api/grid").text
        assert not catalog.entries
        file.unlink()
        assert "Test project" not in client.get("/api/grid").text
        key = register(client.app.state.library, path, text)
        file.write_text(text.replace("Test project", "Renamed"))
        assert "Renamed" in client.get("/api/grid").text
        file.write_text(text.replace("wrapper.py", "other.py"))
        assert "Launch settings changed" in client.get("/api/grid").text
        assert agent.label not in jobs()
        assert key in catalog.entries
