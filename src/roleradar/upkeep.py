"""Updates and removes an installed copy. The program itself is installed and removed by uv."""

import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path

from roleradar.background import BackgroundError

PYTHON = "3.15"  # The version that the tests run with. The installers use it too.
PROJECT = "https://github.com/rohan-hulage/RoleRadar"
NEWEST = "https://api.github.com/repos/rohan-hulage/RoleRadar/releases/latest"
HEADERS = {"User-Agent": "personal-job-search/1.0", "Accept": "application/vnd.github+json"}
BACKUP = "backup"  # In the data folder, so that it is as private as the rest and is removed with it.
NOT_BACKED_UP = shutil.ignore_patterns(BACKUP, f"{BACKUP}.new", "cache", "running.db*", "*.log")


@dataclass
class Release:
    version: str
    package: str  # The address of its file.
    libraries: str | None = None  # The address of a list with the library versions it was tested with.


def installed_version() -> str:
    return version("roleradar")


def newest_release() -> Release | None:
    """None if you have it already, or if nothing has been released yet."""
    try:
        with urllib.request.urlopen(urllib.request.Request(NEWEST, headers=HEADERS), timeout=30) as reply:
            found = json.load(reply)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise BackgroundError(f"GitHub refused the request (HTTP {error.code}). Try again later.") from error
    except (OSError, ValueError) as error:
        raise BackgroundError("GitHub could not be reached. Check your internet connection.") from error
    return read_release(found, installed_version())


def read_release(found: dict, have: str) -> Release | None:
    newest = found["tag_name"].removeprefix("v")
    if _parts(newest) <= _parts(have):
        return None
    files = {item["name"]: item["browser_download_url"] for item in found["assets"]}
    package = next((url for name, url in files.items() if name.endswith(".whl")), None)
    chosen = [url for url in (package, files.get("libraries.txt")) if url]
    if package is None or not all(url.startswith(f"{PROJECT}/releases/download/") for url in chosen):
        raise BackgroundError(f"Version {newest} is out, but its files are not complete yet. Try again later.")
    return Release(newest, *chosen)


def _parts(number: str) -> tuple[int, ...]:
    """So that 0.10 is newer than 0.9."""
    try:
        return tuple(int(part) for part in number.split("."))
    except ValueError as error:
        raise BackgroundError(f"The version number {number!r} was not understood.") from error


def back_up(folder: Path) -> Path:
    """Copy your data. Only while RoleRadar is stopped. The last copy is replaced once the new one is complete."""
    new, kept = folder / f"{BACKUP}.new", folder / BACKUP
    shutil.rmtree(new, ignore_errors=True)
    try:
        shutil.copytree(folder, new, ignore=NOT_BACKED_UP)
        if kept.exists():
            shutil.rmtree(kept)
        return new.rename(kept)
    except OSError as error:
        raise BackgroundError(f"Your data could not be copied, so nothing was installed: {error}") from error


def find_uv() -> str:
    usual = Path.home() / ".local/bin" / ("uv.exe" if sys.platform == "win32" else "uv")
    if program := shutil.which("uv") or (str(usual) if usual.is_file() else None):
        return program
    raise BackgroundError("uv, which installed RoleRadar, was not found. Get it from https://docs.astral.sh/uv/ and try again.")


def install_command(release: Release) -> list[str]:
    tested = ["--constraints", release.libraries] if release.libraries else []
    return [find_uv(), "tool", "install", "--force", "--managed-python", "--python", PYTHON, *tested, release.package]


def remove_command() -> list[str]:
    return [find_uv(), "tool", "uninstall", "roleradar"]


def run_last(first: list[str], then: list[str] | None = None) -> bool:
    """Replace or remove the program that is running now, and then run another command, also if the first one failed.

    Windows does not let a program replace itself. There, a new window waits until this program has ended, and this
    returns before anything is done.
    """
    if sys.platform == "win32":
        subprocess.Popen(["powershell", "-NoProfile", "-Command", windows_script(os.getpid(), first, then)],
                         creationflags=subprocess.CREATE_NEW_CONSOLE)  # fmt: skip
        return True
    sys.stdout.flush()  # So that uv's messages come after ours.
    worked = subprocess.run(first).returncode == 0
    if then:
        subprocess.run(then)
    return worked


def windows_script(process: int, first: list[str], then: list[str] | None) -> str:
    steps = [f"Wait-Process -Id {process} -ErrorAction SilentlyContinue", "Start-Sleep -Seconds 2", _quoted(first)]
    steps += [_quoted(then)] if then else []
    return "; ".join([*steps, "Read-Host 'Press Enter to close this window'"])


def _quoted(command: list[str]) -> str:
    """In PowerShell nothing has a special meaning between single quotes, except the quote itself."""
    return "& " + " ".join("'" + part.replace("'", "''") + "'" for part in command)
