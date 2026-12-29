"""Install only the dashboard globally. Each project has its own job."""

import argparse
import json
import socket
import time
import webbrowser
from http import HTTPStatus
from http.client import HTTPConnection, HTTPException
from pathlib import Path

from .agents import DASHBOARD, dashboard, jobs
from .catalog import MANIFEST, MAX_PORT, PRODUCTION, Catalog, parse
from .probe import LOOPBACK

DEFAULT_PORT = 7474
WAIT_TIMEOUT = 20
WAIT_INTERVAL = 0.25


def api(port, method, path, body=None, timeout=20):
    connection = HTTPConnection(LOOPBACK, port, timeout=timeout)
    headers = {"Origin": f"http://{LOOPBACK}:{port}"}
    payload = None
    if body is not None:
        payload = json.dumps(body)
        headers["Content-Type"] = "application/json"
    try:
        connection.request(method, path, payload, headers)
        response = connection.getresponse()
        raw = response.read().decode(errors="replace")
        data = json.loads(raw) if raw.strip() else None
        if response.status != HTTPStatus.OK:
            detail = data.get("detail") if isinstance(data, dict) else None
            raise ValueError(detail or response.reason)
        return data
    except ConnectionRefusedError as exc:
        raise ValueError(
            f"Cannot reach Hangar dashboard at http://{LOOPBACK}:{port}. "
            "Run 'hangar install' or 'hangar serve' first."
        ) from exc
    finally:
        connection.close()


def enroll(directory, port):
    # Send the reviewed file to the running dashboard, the sole writer of state.json.
    path = Path(directory).expanduser().resolve()
    text = (path / MANIFEST).read_text()
    manifest = parse(text)
    server = manifest.local_server()
    api(port, "POST", "/api/enroll", {"path": str(path), "text": text})
    print(f"Enrolled {manifest.app.name} on port {server.port}.")


def resolve_app(cards, target, production=False):
    if production:
        cards = [c for c in cards if c.get("environment") == PRODUCTION]
    if target is None:
        target = str(Path.cwd().resolve())
    candidate_path = str(Path(target).expanduser().resolve())
    for matcher in (
        lambda c: c["path"] == candidate_path,
        lambda c: c["id"] == target,
        lambda c: c["name"].lower() == target.lower(),
        lambda c: Path(c["path"]).name.lower() == target.lower(),
    ):
        matches = [c for c in cards if matcher(c)]
        # A shared folder is one project. Keep its default target local, even when offline.
        if matches and len({c["path"] for c in matches}) == 1:
            return next((c for c in matches if c.get("environment") != PRODUCTION), matches[0])
        if len(matches) > 1:
            names = ", ".join(f"{c['name']} ({c['path']})" for c in matches)
            raise ValueError(f"Ambiguous target {target!r}: {names}")
    kind = "production deployment" if production else "Hangar app"
    raise ValueError(f"No {kind} matched {target!r}. Run 'hangar list' to see apps.")


def list_apps(port, show_all=False, as_json=False):
    cards = api(port, "GET", "/api/apps")
    if not show_all:
        cards = [c for c in cards if c["library"]]
    if as_json:
        print(json.dumps(cards, indent=2))
        return
    if not cards:
        print("No apps in Hangar library.")
        return
    name_w = max(len("APP"), *(len(c["name"]) for c in cards))
    status_w = max(len("STATUS"), *(len(c["status"]) for c in cards))
    port_w = max(len("PORT"), *(len(str(c["port"] or "-")) for c in cards))
    print(f"{'APP':<{name_w}}  {'STATUS':<{status_w}}  {'PORT':<{port_w}}  URL / PATH")
    for c in cards:
        port_s = str(c["port"] or "-")
        where = c["url"] or c["path"]
        print(f"{c['name']:<{name_w}}  {c['status']:<{status_w}}  {port_s:<{port_w}}  {where}")


def wait_until_running(port, app_id, timeout=WAIT_TIMEOUT):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        cards = api(port, "GET", "/api/apps")
        card = next((c for c in cards if c["id"] == app_id), None)
        if not card:
            break
        last = card
        if card["status"] == "Running" and card["url"]:
            return card
        if card["status"] in ("Failed", "Not ready", "Port busy", "Review"):
            raise ValueError(card["note"] or f"{card['name']} is {card['status']}.")
        time.sleep(WAIT_INTERVAL)
    return last


def stop_app(port, card):
    if card["owned"]:
        api(port, "POST", f"/api/apps/{card['id']}/stop")
        return True
    if card["stop_target"]:
        api(port, "POST", f"/api/apps/{card['id']}/stop", {"target": card["stop_target"]})
        return True
    return False


def start_app(port, card):
    if not card["managed"]:
        raise ValueError(f"{card['name']} is not enrolled. Run 'hangar enroll {card['path']}'.")
    api(port, "POST", f"/api/apps/{card['id']}/start")
    ready = wait_until_running(port, card["id"])
    if ready and ready["url"]:
        print(f"Started {ready['name']} at {ready['url']}")
    else:
        print(f"Starting {card['name']} on port {card['port']}…")


def control_app(command, target, port):
    cards = api(port, "GET", "/api/apps")
    card = resolve_app(cards, target)
    if card.get("environment") == PRODUCTION:
        raise ValueError(
            f"{card['name']} is a production link. Hangar only controls local servers."
        )
    if command == "logs":
        output = api(port, "GET", f"/api/apps/{card['id']}/log")
        print(output, end="" if output.endswith("\n") else "\n")
    elif command == "stop":
        if stop_app(port, card):
            print(f"Stopped {card['name']}.")
        else:
            print(f"{card['name']} is already stopped.")
    elif command == "start":
        if card["status"] == "Running" and card["url"]:
            print(f"{card['name']} is already running at {card['url']}")
            return
        start_app(port, card)
    elif command == "restart":
        if not card["managed"]:
            raise ValueError(f"{card['name']} is not enrolled. Run 'hangar enroll {card['path']}'.")
        stop_app(port, card)
        start_app(port, card)


def main():
    parser = argparse.ArgumentParser(description="Hangar · web app library")
    parser.add_argument(
        "command",
        choices=[
            "list",
            "ls",
            "start",
            "stop",
            "restart",
            "logs",
            "enroll",
            "open",
            "serve",
            "install",
            "uninstall",
        ],
    )
    parser.add_argument(
        "target",
        nargs="?",
        help="App name, folder, path, or ID (defaults to current directory for app commands)",
    )
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--all", action="store_true", help="Include unenrolled Discover projects")
    parser.add_argument("--json", action="store_true", help="Output JSON (for list)")
    parser.add_argument("--production", action="store_true", help="Open the production deployment")
    args = parser.parse_intermixed_args()
    command, port = args.command, args.port
    if args.production and command != "open":
        parser.error("--production is only available with open.")
    if not 1 <= port <= MAX_PORT:
        parser.error("Choose a valid TCP port.")
    address = f"http://{LOOPBACK}:{port}"

    if command in ("list", "ls"):
        if args.target:
            parser.error(f"{command} does not accept a target argument.")
        try:
            list_apps(port, show_all=args.all, as_json=args.json)
        except (ValueError, OSError, HTTPException) as exc:
            parser.error(str(exc))
        return

    if command in ("start", "stop", "restart", "logs"):
        try:
            control_app(command, args.target, port)
        except (ValueError, OSError, HTTPException) as exc:
            parser.error(str(exc))
        return

    if command == "enroll":
        try:
            enroll(args.target or ".", port)
        except (ValueError, OSError, HTTPException) as exc:
            parser.error(str(exc))
        return

    if command == "open":
        if args.target or args.production:
            try:
                card = resolve_app(api(port, "GET", "/api/apps"), args.target, args.production)
                if not card["url"]:
                    raise ValueError(f"{card['name']} is not running. Run 'hangar start' first.")
                webbrowser.open(card["url"])
            except (ValueError, OSError, HTTPException) as exc:
                parser.error(str(exc))
        else:
            webbrowser.open(address)
        return

    if args.target:
        parser.error(f"{command} does not accept a target argument.")
    if command == "serve":
        import uvicorn

        from .web import create_app

        uvicorn.run(create_app(Catalog(), address), host=LOOPBACK, port=port, access_log=False)
    else:
        installing = command == "install"
        if installing and DASHBOARD not in jobs():
            with socket.socket() as sock:
                if sock.connect_ex((LOOPBACK, port)) == 0:
                    parser.error(f"Port {port} is in use. Stop the foreground server first.")
        dashboard(Catalog(), installing, port)
        print(
            f"Dashboard installed at {address}"
            if installing
            else "Dashboard removed. App jobs unchanged."
        )


if __name__ == "__main__":
    main()
