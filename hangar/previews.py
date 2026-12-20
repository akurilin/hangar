"""One cached screenshot per project, captured outside the request path."""

import logging
import os
import signal
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
TIMEOUT = 20
SIZE = "1080,650"


class Previews:
    def __init__(self, directory):
        self.directory = directory
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.seen = {}
        self.pending = {}
        self.errors = {}

    def file(self, key):
        return self.directory / f"{key}.png"

    def request(self, key, url, pid):
        # Reuse the cached image on dashboard restart. Capture once per new server.
        previous = self.seen.get(key)
        if previous == pid or (key in self.pending and not self.pending[key].done()):
            return
        self.seen[key] = pid
        if previous is None and self.file(key).exists():
            return
        self.errors.pop(key, None)
        self.pending[key] = self.worker.submit(self.capture, key, url)

    def capture(self, key, url):
        if not CHROME.exists():
            self.errors[key] = "Google Chrome is unavailable."
            return
        try:
            with TemporaryDirectory(dir=self.directory) as folder:
                image = Path(folder) / "capture.png"
                args = [
                    CHROME,
                    "--headless",
                    # Disposable previews should never prompt for the user's Keychain.
                    "--use-mock-keychain",
                    "--no-first-run",
                    "--disable-extensions",
                    "--disable-background-networking",
                    "--no-default-browser-check",
                    "--hide-scrollbars",
                    f"--window-size={SIZE}",
                    f"--user-data-dir={folder}",
                    f"--screenshot={image}",
                    url,
                ]
                with subprocess.Popen(
                    args,
                    start_new_session=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                ) as proc:
                    try:
                        proc.wait(timeout=TIMEOUT)
                    except subprocess.TimeoutExpired:
                        os.killpg(proc.pid, signal.SIGKILL)
                        raise
                image.replace(self.file(key))
        except (OSError, subprocess.SubprocessError):
            logging.getLogger(__name__).exception("Preview failed for %s", key)
            self.errors[key] = "Preview unavailable. Hangar will retry on the next app launch."
