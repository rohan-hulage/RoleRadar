"""Runs RoleRadar without a window: starting, stopping, and starting when you log in. For Mac and Windows."""

import json
import plistlib
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

NAME = "RoleRadar"
LOGIN_FILE = Path("Library/LaunchAgents/app.roleradar.plist")  # In your home folder, on a Mac.
LOGIN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"  # In your own part of the Windows registry.
START_SECONDS = 90  # The first start is slow, above all if an antivirus program reads every file.
STOP_SECONDS = 15 * 60  # A search that is under way is finished first.
MAX_LOG_BYTES = 1_000_000


class BackgroundError(Exception):
    """RoleRadar could not be started or stopped. The message says what to do."""


# ---------- One copy at a time ----------


@contextmanager
def only_copy(folder: Path, port: int) -> Iterator[bool]:
    """False if RoleRadar already runs with this data folder. Two copies could apply to the same job.

    The lock is a database transaction that stays open. Unlike a file with a process number, it works the same on every
    system, and it ends by itself if the app crashes.
    """
    lock = _lock(folder)
    if lock is None:
        yield False
        return
    with closing(lock):
        _port_file(folder).write_text(str(port), encoding="utf-8")
        yield True


def is_running(folder: Path) -> bool:
    """Also true while it finishes its work after being told to stop."""
    lock = _lock(folder)
    if lock:
        lock.close()
    return lock is None


def address(folder: Path) -> str:
    """Where the running copy is."""
    return f"http://localhost:{last_port(folder)}"


def last_port(folder: Path) -> int | None:
    file = _port_file(folder)
    return int(file.read_text(encoding="utf-8")) if file.exists() else None


def port_is_taken(port: int) -> bool:
    with closing(socket.socket()) as probe:
        probe.settimeout(2)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def free_port(wanted: int) -> int:
    """The wanted one, or the next that no program uses."""
    return next((port for port in range(wanted, wanted + 20) if not port_is_taken(port)), wanted)


def _lock(folder: Path) -> sqlite3.Connection | None:
    lock = sqlite3.connect(folder / "running.db", isolation_level=None, timeout=0)
    try:
        lock.execute("BEGIN EXCLUSIVE")
    except sqlite3.OperationalError:
        lock.close()
        return None
    return lock


def _port_file(folder: Path) -> Path:
    return folder / "port.txt"


# ---------- Start and stop ----------


def command(port: int) -> list[str]:
    """Runs the server with no window. It writes to a log file instead."""
    python = Path(sys.executable)
    if sys.platform == "win32":
        python = python.with_name("pythonw.exe")  # The same Python, without a console window.
    return [str(python), "-m", "roleradar.cli", "serve", "--port", str(port), "--background"]


def start(folder: Path, port: int) -> str:
    """Start it and wait until it answers. Gives its address."""
    if port_is_taken(port):
        raise BackgroundError(f"Another program already uses port {port}. Try: roleradar start --port {port + 1}")
    if sys.platform == "win32":
        apart = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
    else:
        apart = {"start_new_session": True}  # It goes on when you close the terminal.
    nothing = subprocess.DEVNULL
    process = subprocess.Popen(command(port), cwd=folder, stdin=nothing, stdout=nothing, stderr=nothing, **apart)
    end = time.monotonic() + START_SECONDS
    while time.monotonic() < end and process.poll() is None:
        if port_is_taken(port):
            return address(folder)
        time.sleep(0.3)
    raise BackgroundError(f"{NAME} did not start. The reason is at the end of {log_file(folder)}")


def ask_to_stop(folder: Path) -> list[str]:
    """What it finishes first. Then wait for it with `wait_until_stopped`."""
    request = urllib.request.Request(f"{address(folder)}/api/stop", method="POST")
    try:
        with urllib.request.urlopen(request, timeout=30) as reply:
            return json.load(reply)
    except urllib.error.HTTPError as error:
        raise BackgroundError(json.load(error)["detail"]) from error
    except OSError:  # It no longer answers, because it is stopping already.
        return []


def wait_until_stopped(folder: Path) -> None:
    end = time.monotonic() + STOP_SECONDS
    while is_running(folder):
        if time.monotonic() > end:
            raise BackgroundError(f"{NAME} is still finishing its work. Try again later.")
        time.sleep(0.3)


def log_file(folder: Path) -> Path:
    return folder / "roleradar.log"


def write_to_log(folder: Path) -> None:
    """Without a window there is no place for messages, so they go to a file."""
    path = log_file(folder)
    too_long = path.exists() and path.stat().st_size > MAX_LOG_BYTES
    sys.stdout = sys.stderr = path.open("w" if too_long else "a", buffering=1, encoding="utf-8")


# ---------- Start when you log in ----------


def starts_at_login() -> bool:
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, LOGIN_KEY) as key:
                winreg.QueryValueEx(key, NAME)
        except FileNotFoundError:
            return False
        return True
    return (Path.home() / LOGIN_FILE).exists()


def start_at_login(port: int) -> None:
    """The system reads this the next time you log in. Nothing is started now."""
    if sys.platform == "win32":
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, LOGIN_KEY) as key:
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, subprocess.list2cmdline(command(port)))
    elif sys.platform == "darwin":
        file = Path.home() / LOGIN_FILE
        file.parent.mkdir(parents=True, exist_ok=True)
        job = {"Label": LOGIN_FILE.stem, "ProgramArguments": command(port), "RunAtLoad": True}
        file.write_bytes(plistlib.dumps(job))
    else:
        raise BackgroundError("Starting at login works only on Mac and Windows.")


def do_not_start_at_login() -> None:
    if not starts_at_login():
        return
    if sys.platform == "win32":
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, LOGIN_KEY, access=winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, NAME)
    else:
        (Path.home() / LOGIN_FILE).unlink()
