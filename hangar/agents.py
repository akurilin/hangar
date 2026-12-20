"""Each web server is an independent macOS job, even with Hangar offline."""

import os
import plistlib
import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep

from .catalog import AGENTS, HOME, Project

DASHBOARD = "local.hangar.dashboard"
APP_PREFIX = "local.hangar.app."
DOMAIN = f"gui/{os.getuid()}"
AGENT_EXIT_TIMEOUT = 4
STOP_WAIT = 6
LAUNCHCTL_TIMEOUT = 15
POLL_INTERVAL = 0.1
RUNNER = Path(__file__).with_name("launch.py").resolve()
TOOL_PATH = ":".join(
    map(
        str,
        [
            HOME / ".local/bin",
            "/opt/homebrew/bin",
            "/usr/local/bin",
            "/usr/bin",
            "/bin",
            "/usr/sbin",
            "/sbin",
        ],
    )
)


def launchctl(*args):
    result = subprocess.run(
        ["/bin/launchctl", *args],
        capture_output=True,
        text=True,
        timeout=LAUNCHCTL_TIMEOUT,
        check=False,
    )
    if result.returncode:
        raise ValueError(result.stderr.strip() or f"launchctl {args[0]} failed")
    return result.stdout


def jobs():
    """Use the user's job table as the sole source of process ownership."""
    found = {}
    for line in launchctl("list").splitlines():
        pid, status, label = line.split(maxsplit=2)
        if label.startswith(APP_PREFIX) or label == DASHBOARD:
            found[label] = (int(pid) if pid.isdigit() else None, status)
    return found


def plist(label, args, cwd, log, **options):
    return dict(
        Label=label,
        ProgramArguments=list(map(str, args)),
        WorkingDirectory=str(cwd),
        RunAtLoad=True,
        StandardOutPath=str(log),
        StandardErrorPath=str(log),
        EnvironmentVariables={"PATH": TOOL_PATH},
        **options,
    )


def write_plist(path, job):
    path.parent.mkdir(exist_ok=True, parents=True)
    temp = path.with_suffix(".tmp")
    temp.write_bytes(plistlib.dumps(job))
    temp.replace(path)


def unload(label):
    launchctl("bootout", f"{DOMAIN}/{label}")
    deadline = monotonic() + STOP_WAIT
    while label in jobs():
        if monotonic() > deadline:
            raise ValueError("macOS is still stopping the job. Check its logs.")
        sleep(POLL_INTERVAL)


def dashboard(catalog, install, port):
    file = AGENTS / f"{DASHBOARD}.plist"
    if DASHBOARD in jobs():
        unload(DASHBOARD)
    if not install:
        file.unlink(missing_ok=True)
        return
    args = [sys.executable, "-I", "-m", "hangar.cli", "serve", "--port", str(port)]
    job = plist(DASHBOARD, args, HOME, catalog.logs / "hangar.log", KeepAlive=True)
    write_plist(file, job)
    launchctl("bootstrap", DOMAIN, str(file))


class Agent:
    def __init__(self, catalog, project: Project):
        self.project = project
        self.label = APP_PREFIX + project.id
        self.log = catalog.logs / f"{project.id}.log"
        self.login = catalog.library / "LaunchAgents" / f"{self.label}.plist"
        self.manual = catalog.data / "agents" / f"{self.label}.plist"

    def definition(self):
        server = self.project.manifest.server
        args = [sys.executable, "-I", RUNNER, *server.argv()]
        job = plist(self.label, args, self.project.path, self.log, ExitTimeOut=AGENT_EXIT_TIMEOUT)
        job["EnvironmentVariables"]["PORT"] = str(server.port)
        return job

    def set_login(self, enabled):
        # Writing the next login's definition must never start or stop today's app.
        if enabled:
            write_plist(self.login, self.definition())
        else:
            self.login.unlink(missing_ok=True)

    def start(self):
        # A completed one-shot job may still be registered with launchd.
        current = jobs().get(self.label)
        if current:
            if current[0]:
                return
            unload(self.label)
        write_plist(self.manual, self.definition())
        launchctl("bootstrap", DOMAIN, str(self.manual))

    def forget(self):
        if self.label in jobs():
            unload(self.label)
        self.set_login(False)
        self.manual.unlink(missing_ok=True)
