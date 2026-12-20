"""Install only the dashboard globally. Each project has its own job."""

import argparse
import json
import socket
import webbrowser
from http import HTTPStatus
from http.client import HTTPConnection, HTTPException
from pathlib import Path

from .agents import DASHBOARD, dashboard, jobs
from .catalog import MANIFEST, MAX_PORT, Catalog, parse
from .probe import LOOPBACK

DEFAULT_PORT = 7474


def enroll(directory, port):
    # Send the reviewed file to the running dashboard, the sole writer of state.json.
    path = Path(directory).expanduser().resolve()
    text = (path / MANIFEST).read_text()
    manifest = parse(text)
    connection = HTTPConnection(LOOPBACK, port, timeout=15)
    try:
        connection.request(
            "POST",
            "/api/enroll",
            json.dumps({"path": str(path), "text": text}),
            {"Origin": f"http://{LOOPBACK}:{port}", "Content-Type": "application/json"},
        )
        response = connection.getresponse()
        result = json.load(response)
        if response.status != HTTPStatus.OK:
            raise ValueError(result.get("detail", response.reason))
        print(f"Enrolled {manifest.app.name} on port {manifest.server.port}.")
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser(description="Hangar · local web app library")
    parser.add_argument("command", choices=["serve", "install", "uninstall", "open", "enroll"])
    parser.add_argument("directory", nargs="?", help="Trusted project directory for enroll")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    command, port = args.command, args.port
    if not 1 <= port <= MAX_PORT:
        parser.error("Choose a valid TCP port.")
    address = f"http://{LOOPBACK}:{port}"
    if command == "enroll":
        if not args.directory:
            parser.error("Supply the project directory containing hangar.toml.")
        try:
            enroll(args.directory, port)
        except (ValueError, OSError, HTTPException) as exc:
            parser.error(str(exc))
        return
    if args.directory:
        parser.error("Only enroll accepts a project directory.")
    if command == "serve":
        import uvicorn

        from .web import create_app

        uvicorn.run(create_app(Catalog(), address), host=LOOPBACK, port=port, access_log=False)
    elif command == "open":
        webbrowser.open(address)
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
