"""Project declarations and the small amount of state specific to this Mac."""

import hashlib
import json
import plistlib
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    ValidationError,
    field_validator,
    model_validator,
)

MANIFEST = "hangar.toml"
PRODUCTION = "production"
ICON = "icon"
COVER = "cover"
IMAGE_EXTENSIONS = {".svg", ".png", ".jpg", ".jpeg", ".webp"}
MAX_PORT = 65535
HOME = Path.home()
AGENTS = HOME / "Library/LaunchAgents"


class Server(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    start: list[str] = Field(min_length=1)
    port: int = Field(ge=1, le=MAX_PORT)
    health: str = Field(default="/", pattern=r"^/[^\s]*$")

    @field_validator("start")
    @classmethod
    def check_command(cls, args):
        if not args[0].strip() or any("\0" in arg for arg in args):
            raise ValueError("Specify a foreground command and its arguments")
        return args

    def argv(self):
        return [s.replace("{port}", str(self.port)) for s in self.start]


class App(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)
    description: str = ""
    icon: Path | None = None


class Production(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: HttpUrl
    provider: str = ""
    image: Path | None = None

    @field_validator("url")
    @classmethod
    def check_url(cls, url):
        if url.scheme != "https" or url.username or url.password:
            raise ValueError("Use an HTTPS address without embedded credentials")
        return url


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    app: App
    server: Server | None = None
    production: Production | None = None

    @model_validator(mode="after")
    def check_instances(self):
        if not self.server and not self.production:
            raise ValueError("Specify a local [server], a [production] URL, or both")
        return self

    def local_server(self):
        if not self.server:
            raise ValueError(
                "Production links appear automatically. Only [server] needs enrollment."
            )
        return self.server


def parse(text: str) -> Manifest:
    try:
        return Manifest.model_validate(tomllib.loads(text))
    except ValidationError as exc:
        errors = [".".join(map(str, e["loc"])) + " — " + e["msg"] for e in exc.errors()]
        raise ValueError("\n".join(errors)) from exc


def identifier(path: Path):
    return hashlib.sha256(str(path).encode()).hexdigest()[:16]


def managed_elsewhere(folder: Path) -> set[Path]:
    # A KeepAlive job can be between restarts even when its port is free.
    paths = set()
    for file in folder.glob("*.plist"):
        try:
            job = plistlib.loads(file.read_bytes())
            # A companion MCP service can share the web project's directory.
            if job.get("Label", "").endswith(".mcp"):
                continue
            if job.get("KeepAlive") and job.get("WorkingDirectory"):
                paths.add(Path(job["WorkingDirectory"]).resolve())
        except (ValueError, OSError, plistlib.InvalidFileException):
            continue
    return paths


def suggest(path: Path):
    """Recognize common entry points without running a build tool."""
    try:
        package = json.loads((path / "package.json").read_text())
        scripts = package.get("scripts", {})
        for script in ("dev", "start", "serve"):
            if script in scripts and not re.search(r"electron|tauri|react-native", scripts[script]):
                return ["npm", "run", script]
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    makefile = path / "Makefile"
    if makefile.is_file() and re.search(
        r"^dev\s*:", makefile.read_text(errors="replace"), re.MULTILINE
    ):
        return ["make", "dev"]
    for file in ("server.py", "app.py"):
        if (path / file).is_file():
            return ["python3", file]
    return []


@dataclass
class Project:
    path: Path
    manifest: Manifest | None = None
    error: str = ""
    suggestion: list[str] | None = None

    @property
    def id(self):
        return identifier(self.path)

    @property
    def name(self):
        return self.manifest.app.name if self.manifest else self.path.name

    def artwork(self, kind):
        # Serve only declared images inside this checkout, including after resolving symlinks.
        if not self.manifest:
            return None
        if kind == ICON:
            relative = self.manifest.app.icon
        elif kind == COVER and self.manifest.production:
            relative = self.manifest.production.image
        else:
            return None
        if not relative or relative.is_absolute():
            return None
        try:
            file = (self.path / relative).resolve()
            if (
                file.is_relative_to(self.path)
                and file.suffix.lower() in IMAGE_EXTENSIONS
                and file.is_file()
            ):
                return file
        except (OSError, ValueError, RuntimeError):
            pass
        return None

    @classmethod
    def read(cls, path):
        project = cls(path)
        try:
            if not path.is_dir():
                project.error = "Project directory unavailable"
            elif (path / MANIFEST).exists():
                project.manifest = parse((path / MANIFEST).read_text())
            else:
                project.suggestion = suggest(path)
        except (OSError, ValueError) as exc:
            project.error = str(exc)
        return project


class Catalog:
    def __init__(self, root=HOME / "code", library=HOME / "Library"):
        self.root = root.resolve()
        self.library = library
        self.data = library / "Application Support/Hangar"
        self.logs = library / "Logs/Hangar"
        self.thumbs = self.data / "thumbnails"
        for directory in (self.logs, self.thumbs):
            directory.mkdir(parents=True, exist_ok=True)
        self.file = self.data / "state.json"
        self.entries = json.loads(self.file.read_text()) if self.file.exists() else {}
        self.scan()

    def save(self):
        temp = self.file.with_suffix(".tmp")
        temp.write_text(json.dumps(self.entries, indent=2) + "\n")
        temp.replace(self.file)

    def scan(self):
        self.external = managed_elsewhere(self.library / "LaunchAgents")
        self.projects = {}
        paths = {Path(entry["path"]) for entry in self.entries.values()}
        paths.update(
            p
            for p in self.root.glob("*")
            if not p.name.startswith(".") and p.is_dir() and not p.is_symlink()
        )
        for path in sorted(paths):
            project = Project.read(path)
            if (
                project.manifest
                or project.suggestion
                or project.error
                or project.id in self.entries
            ):
                self.projects[project.id] = project

    def enroll(self, path, text):
        path = path.resolve()
        manifest = parse(text)
        server = manifest.local_server()
        file = path / MANIFEST
        if file.read_text() != text:
            raise ValueError("The manifest changed. Review it and run enrollment again.")
        project = Project(path, manifest)
        entry = self.entries.setdefault(project.id, {"path": str(path)})
        entry["approved"] = server.argv()
        entry["port"] = server.port
        self.projects[project.id] = project
        self.save()
        return project.id
