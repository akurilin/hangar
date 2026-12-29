"""Run once inside a project's own LaunchAgent, without the dashboard or a shell."""

import os
import sys
import tomllib
from pathlib import Path


def main():
    # A login may happen after a git pull. Never run a changed command silently.
    server = tomllib.loads(Path("hangar.toml").read_text()).get("server")
    if not server:
        sys.exit("Local server removed from hangar.toml. Review this app in Hangar.")
    port = os.environ["PORT"]
    args = [arg.replace("{port}", port) for arg in server["start"]]
    if str(server["port"]) != port or args != sys.argv[1:]:
        sys.exit("Launch settings changed. Review hangar.toml in Hangar first.")
    os.execvp(args[0], args)


if __name__ == "__main__":
    main()
