"""Screens for the form windows on a computer that has none, such as a small Linux server.

Each form gets a screen of its own, which exists only in memory. You see and use it on a page of RoleRadar. On a Mac,
on Windows, and on Linux with a desktop nothing here is used, because Chrome opens in front of you.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

VIEWER = Path("/usr/share/novnc")  # noVNC, which draws a screen on a web page.
WIDTH, HEIGHT = 1280, 860
START_SECONDS = 20


class ScreenError(Exception):
    """No screen could be made. The message is safe to show."""


def is_needed() -> bool:
    return sys.platform == "linux" and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


class FormScreen:
    """The screen of one form that is open."""

    def __init__(self, display: str, socket: Path) -> None:
        self.display = display  # Tells Chrome where to open.
        self.socket = socket  # Where the picture comes from, and where clicks and typing go.
        self.closed = threading.Event()  # You are done with the form for now.


class Screens:
    def __init__(self) -> None:
        self._open: dict[str, FormScreen] = {}  # By job.
        self._stopping = False

    def find(self, job_id: str) -> FormScreen | None:
        return self._open.get(job_id)

    def close_all(self) -> None:
        """The app is closing. A form that opens from now on is closed at once."""
        self._stopping = True
        for screen in list(self._open.values()):
            screen.closed.set()

    @contextmanager
    def open(self, job_id: str) -> Iterator[FormScreen | None]:
        """None if this computer has a screen."""
        if not is_needed():
            yield None
            return
        if not shutil.which("Xvnc") or not VIEWER.is_dir():
            raise ScreenError("This computer has no screen for the form. Apply on the site yourself.")
        with tempfile.TemporaryDirectory(prefix="screen-") as folder:
            socket = Path(folder) / "screen"
            process, display = _start(socket)
            try:
                screen = self._open[job_id] = FormScreen(display, socket)
                if self._stopping:
                    screen.closed.set()
                yield screen
            finally:
                self._open.pop(job_id, None)
                process.terminate()
                process.wait(10)


def _start(socket: Path) -> tuple[subprocess.Popen, str]:
    """It listens only on a file that this user can open, never on the network."""
    read, write = os.pipe()
    nothing = subprocess.DEVNULL
    command = ["Xvnc", "-displayfd", str(write), "-geometry", f"{WIDTH}x{HEIGHT}", "-depth", "24", "-nolisten", "tcp",
               "-rfbport", "-1", "-rfbunixpath", str(socket), "-rfbunixmode", "0600", "-SecurityTypes", "None"]  # fmt: skip
    process = subprocess.Popen(command, pass_fds=[write], stdin=nothing, stdout=nothing, stderr=nothing)
    os.close(write)
    with os.fdopen(read) as answer:
        number = answer.readline().strip()  # It writes this once it is ready, or closes the pipe if it cannot start.
    ends = time.monotonic() + START_SECONDS
    while number and not socket.exists() and time.monotonic() < ends:
        time.sleep(0.05)
    if not number or not socket.exists():
        process.kill()
        process.wait()
        raise ScreenError("The screen for the form could not be started. Try again.")
    return process, f":{number}"
