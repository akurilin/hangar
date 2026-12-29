"""Join local servers and declared production links into one library."""

import html
import os
import shlex
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import RLock

import psutil

from .agents import APP_PREFIX, STOP_WAIT, Agent, jobs, unload
from .catalog import COVER, ICON, PRODUCTION, Project, identifier
from .previews import Previews
from .probe import listeners, probe, url

START_TIMEOUT = 45
JOB_LOAD_GRACE = 2
PROBE_WORKERS = 6
LOG_BYTES = 16000


def approved(project, entry):
    if not project.manifest or not entry:
        return False
    server = project.manifest.server
    return bool(server and server.argv() == entry["approved"] and server.port == entry["port"])


def artwork_url(project, kind):
    file = project.artwork(kind)
    if file:
        return f"/artwork/{project.id}/{kind}?v={file.stat().st_mtime_ns}"
    return ""


def production_card(project):
    # Discovery reads unreviewed projects. Only visit a deployment when the user opens it.
    deployment = project.manifest.production
    cover = artwork_url(project, COVER)
    return {
        "id": f"{project.id}-{PRODUCTION}",
        "environment": PRODUCTION,
        "name": project.name,
        "path": str(project.path),
        "status": "Production",
        "provider": deployment.provider,
        "host": deployment.url.host,
        "cover": cover,
        "icon": "" if cover else artwork_url(project, ICON),
        "url": str(deployment.url),
        "library": True,
        "port": None,
        "managed": False,
        "owned": False,
        "stop_target": "",
        "login": False,
        "protected": False,
        "trusted": False,
        "can_start": False,
        "image": None,
        "preview_error": "",
        "command": "",
        "note": "Open this deployment in your browser. Hangar does not check its availability.",
    }


def listener_target(port, owners):
    # A project can serve several apps. Bind Stop to the one shown on the card.
    return ":".join(map(str, [port, *sorted({owner.pid for owner in owners})]))


def belongs(owner, pid):
    if owner.group == pid:
        return True
    # Some development reloaders create a new process group under the launcher.
    try:
        return any(p.pid == pid for p in psutil.Process(owner.pid).parents())
    except psutil.Error:
        return False


def external_title(title, fallback):
    title = html.unescape(title).split(" • ")[0].split(" · ")[-1].strip()
    return title or fallback


class Library:
    def __init__(self, catalog):
        self.catalog = catalog
        self.lock = RLock()
        self.previews = Previews(catalog.thumbs)
        self.started = {}

    def listener_project(self, owner, registered):
        # Prefer the deepest enrolled folder so a nested app appears only once.
        cwd = owner.cwd
        if owner.pid == os.getpid() or not cwd:
            return None
        for path in (cwd, *cwd.parents):
            if path in registered:
                return path
        if cwd.is_relative_to(self.catalog.root):
            parts = cwd.relative_to(self.catalog.root).parts
            if parts and not parts[0].startswith("."):
                return self.catalog.root / parts[0]
        return None

    def candidates(self, ports):
        registered = {Path(e["path"]) for e in self.catalog.entries.values()}
        mapping = {}
        for port, owners in ports.items():
            # Only offer controls when every listener maps to the same project.
            paths = {self.listener_project(owner, registered) for owner in owners}
            if len(paths) == 1 and None not in paths:
                mapping.setdefault(paths.pop(), []).append(port)
        return mapping

    def cards(self):
        with self.lock:
            # One shallow scan per visible grid update. No filesystem watcher or idle work.
            self.catalog.scan()
            ports = listeners()
            services = jobs()
            candidates = self.candidates(ports)
            projects = self.catalog.projects.copy()
            for path in candidates:
                if identifier(path) not in projects:
                    project = Project.read(path)
                    projects[project.id] = project
            with ThreadPoolExecutor(max_workers=PROBE_WORKERS) as pool:
                local = pool.map(
                    lambda p: self.local_card(p, services, ports, candidates), projects.values()
                )
                cards = [card for card in local if card]
            for project in projects.values():
                if project.manifest and project.manifest.production:
                    cards.append(production_card(project))
            return sorted(cards, key=lambda c: (not c["url"], c["name"].lower()))

    def local_card(self, project, services, ports, candidates):
        key = project.id
        entry = self.catalog.entries.get(key)
        agent = Agent(self.catalog, project)
        job = services.get(agent.label)
        pid = job[0] if job else None
        server = project.manifest.server if project.manifest else None
        trusted = approved(project, entry)
        protected = project.path in self.catalog.external
        port = entry["port"] if entry else server.port if server else None
        status, link, title, note = "Offline", "", "", ""
        target = ""
        if pid:
            owners = ports.get(port, set())
            if owners and all(belongs(o, pid) for o in owners):
                host = next(iter(owners)).host
                if probe(host, port, server.health if server else "/", False)[0]:
                    link = url(host, port)
            try:
                age = time.time() - psutil.Process(pid).create_time()
            except psutil.Error:
                age = 0
            status = "Running" if link else "Starting" if age < START_TIMEOUT else "Not ready"
            if status == "Not ready":
                note = "No healthy response on the assigned port. Check the log."
        else:
            # External servers can choose a different port from the declared one.
            choices = candidates.get(project.path, [])
            for candidate in sorted(choices, key=lambda p: (p != port, p)):
                owners = ports[candidate]
                host = next(iter(owners)).host
                ok, title = probe(host, candidate, "/", True)
                if ok:
                    target = listener_target(candidate, owners)
                    link, port, status = url(host, candidate), candidate, "Running"
                    break
            if not link:
                if port in ports:
                    status = "Port busy"
                    note = f"Port {port} is occupied. Hangar will leave the listener alone."
                elif job and job[1] != "0":
                    status, note = "Failed", f"Process exited with status {job[1]}. Check the log."
                elif key in self.started and time.monotonic() - self.started[key] < JOB_LOAD_GRACE:
                    status = "Starting"
        if not entry and not server and not project.suggestion and not project.error and not link:
            return None
        if project.error:
            note = project.error
        elif entry and not server:
            note = "Missing [server] in hangar.toml" if project.manifest else "Missing hangar.toml"
        elif entry and not trusted:
            note = "Launch settings changed. Ask your agent to review and re-enroll this app."
        if not link and not pid and (project.error or (entry and not trusted)):
            status = "Review"
        if protected:
            note = "A macOS login job may restart this app after you stop it."
        if link:
            self.previews.request(key, link, pid or next(iter(ports[port])).pid)
        image = self.previews.file(key)
        captured = image.stat().st_mtime_ns if image.exists() else None
        return {
            "id": key,
            "environment": "local",
            "has_production": bool(project.manifest and project.manifest.production),
            "name": external_title(title, project.name)
            if target and not project.manifest
            else project.name,
            "path": str(project.path),
            "port": port,
            "status": status,
            "url": link,
            "note": note,
            "managed": bool(entry),
            "library": bool(entry or link),
            "owned": bool(pid),
            "stop_target": target,
            "login": agent.login.exists(),
            "protected": protected,
            "trusted": trusted,
            "can_start": trusted
            and not protected
            and not pid
            and not link
            and port not in ports
            and status != "Starting",
            "image": captured,
            "icon": "" if captured else artwork_url(project, ICON),
            "preview_error": self.previews.errors.get(key, ""),
            "command": shlex.join(entry["approved"]) if entry else "",
        }

    def enroll(self, raw_path, text):
        with self.lock:
            path = Path(raw_path).expanduser().resolve()
            if not raw_path.strip() or not path.is_dir() or path in self.catalog.external:
                raise ValueError("Choose an available project folder.")
            project = Project.read(path)
            if project.error or not project.manifest:
                raise ValueError(project.error or "Create hangar.toml in the project first.")
            project.manifest.local_server()
            if approved(project, self.catalog.entries.get(project.id)):
                return project.id
            current = Agent(self.catalog, project)
            existing = jobs().get(current.label)
            if existing:
                if existing[0]:
                    raise ValueError("Stop the app before changing its launch settings.")
                unload(current.label)
            key = self.catalog.enroll(path, text)
            agent = Agent(self.catalog, self.catalog.projects[key])
            if agent.login.exists():
                agent.set_login(True)
            return key

    def stop_listener(self, key, target):
        # A card can be stale. Only signal processes rediscovered for this project.
        job = jobs().get(APP_PREFIX + key)
        ports = listeners()
        matches = (
            port
            for path, choices in self.candidates(ports).items()
            if identifier(path) == key
            for port in choices
            if listener_target(port, ports[port]) == target
        )
        port = next(matches, None)
        if (job and job[0]) or port is None:
            raise ValueError("The running app changed. Refresh and try again.")

        owners = ports[port]
        if not probe(next(iter(owners)).host, port, "/", True)[0]:
            raise ValueError("Cannot verify the web server. Refresh and try again.")

        # Signal only the listeners, never the terminal or agent that launched them.
        try:
            servers = [psutil.Process(pid) for pid in {o.pid for o in owners}]
            for server in servers:
                server.terminate()
            _, alive = psutil.wait_procs(servers, timeout=STOP_WAIT)
        except psutil.Error as exc:
            raise ValueError(f"Could not stop the app: {exc}") from exc
        if alive:
            raise ValueError("The app is still running after a shutdown request.")
        if port in listeners():
            raise ValueError("The app stopped, but the port is back in use.")

    def action(self, key, action, target=""):
        with self.lock:
            if action == "stop" and target:
                return self.stop_listener(key, target)
            if key not in self.catalog.entries:
                raise ValueError("Enroll this app first.")
            project = Project.read(Path(self.catalog.entries[key]["path"]))
            self.catalog.projects[key] = project
            agent = Agent(self.catalog, project)
            current = jobs().get(agent.label)
            active = current and current[0]
            if action == "stop":
                if not active:
                    raise ValueError("No Hangar job is running for this app.")
                unload(agent.label)
                self.started.pop(key, None)
                if self.catalog.entries[key]["port"] in listeners():
                    raise ValueError("Job stopped, but the port is still occupied.")
                return
            if action == "remove":
                if active:
                    raise ValueError("Stop this app before removing it.")
                agent.forget()
                del self.catalog.entries[key]
                self.catalog.save()
                self.catalog.scan()
                return
            if action == "disable-login":
                agent.set_login(False)
                return
            if (
                not approved(project, self.catalog.entries[key])
                or project.path in self.catalog.external
            ):
                raise ValueError("Review the launch settings before running this project.")
            if action == "enable-login":
                agent.set_login(True)
            elif action == "start":
                if active:
                    return
                ports = listeners()
                if project.manifest.server.port in ports:
                    raise ValueError("Port busy. No process was stopped.")
                if any(
                    probe(next(iter(ports[p])).host, p, "/", True)[0]
                    for p in self.candidates(ports).get(project.path, [])
                ):
                    raise ValueError("This project already has an active listener.")
                agent.start()
                self.started[key] = time.monotonic()
            else:
                raise ValueError("Unknown action")

    def log(self, key):
        if key not in self.catalog.entries:
            raise ValueError("Unknown application")
        path = Agent(self.catalog, self.catalog.projects[key]).log
        if not path.exists():
            return "No launch output yet."
        with path.open("rb") as file:
            file.seek(max(0, path.stat().st_size - LOG_BYTES))
            return file.read().decode(errors="replace") or "No launch output yet."
