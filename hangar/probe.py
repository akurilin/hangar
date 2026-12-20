"""Observe local TCP owners before using HTTP to check readiness."""

import os
import re
import subprocess
from dataclasses import dataclass
from http import HTTPStatus
from http.client import HTTPConnection, HTTPException
from pathlib import Path

import psutil

LOOPBACK = "127.0.0.1"
HTTP_TIMEOUT = 1.5
TITLE_LIMIT = 16384


@dataclass(frozen=True)
class Listener:
    pid: int
    group: int | None
    cwd: Path | None
    host: str = LOOPBACK


def listeners():
    # One lsof snapshot covers every project, including reloaders sharing a socket.
    result = subprocess.run(
        ["lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-Fpn"],
        capture_output=True,
        text=True,
        timeout=5,
        check=True,
    )
    ports = {}
    for line in result.stdout.splitlines():
        if line.startswith("p"):
            pid = int(line[1:])
            try:
                group = os.getpgid(pid)
                cwd = Path(psutil.Process(pid).cwd()).resolve()
            except (psutil.Error, OSError):
                group, cwd = None, None
        if line.startswith("n"):
            host, _, port = line[1:].rpartition(":")
            if host in ("*", LOOPBACK, "[::1]") and port.isdigit():
                address = "::1" if host == "[::1]" else LOOPBACK
                owner = Listener(pid, group, cwd, address)
                ports.setdefault(int(port), set()).add(owner)
    return ports


def url(host, port):
    return f"http://{'[::1]' if host == '::1' else host}:{port}/"


def probe(host, port, path, external):
    # Don't follow redirects or read entire responses from development servers.
    connection = HTTPConnection(host, port, timeout=HTTP_TIMEOUT)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        if not HTTPStatus.OK <= response.status < HTTPStatus.BAD_REQUEST:
            return False, ""
        if external and "text/html" not in response.getheader("Content-Type", "").lower():
            return False, ""
        if external:
            html = response.read(TITLE_LIMIT).decode(errors="replace")
            title = re.search(r"<title[^>]*>([^<]+)", html, re.IGNORECASE)
            if title:
                return True, title.group(1).strip()[:80]
        return True, ""
    except (OSError, HTTPException, UnicodeError):
        return False, ""
    finally:
        connection.close()
