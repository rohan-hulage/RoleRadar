"""Installs RoleRadar the way another person would, and tries every command. GitHub runs this on Windows and Mac.

It deletes RoleRadar's data at the end, so it refuses to run anywhere else.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

PROJECT = Path(__file__).parents[1]
WINDOWS = sys.platform == "win32"
PORT, NEWER = 8123, "99.0.0"
PAGE = f"http://localhost:{PORT}"


def run(*command: str | Path, typed: str = "", fails: bool = False) -> str:
    """Run a command from an empty folder, show it, and give what it printed."""
    print("$", *command, flush=True)
    done = subprocess.run(
        [str(part) for part in command], input=typed, cwd=EMPTY, text=True, encoding="utf-8", errors="replace",
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300,
    )  # fmt: skip
    print(done.stdout, flush=True)
    assert (done.returncode != 0) == fails, f"It ended with code {done.returncode}."
    return done.stdout


def ask(path: str, method: str = "GET", content: bytes | None = None) -> dict:
    with urllib.request.urlopen(urllib.request.Request(PAGE + path, content, method=method), timeout=30) as reply:
        return json.load(reply)


def wait_for(what: str, is_true: Callable[[], bool], seconds: int = 180) -> None:
    print(f"Waiting: {what}", flush=True)
    end = time.monotonic() + seconds
    while not is_true():
        assert time.monotonic() < end, f"This did not happen in {seconds} seconds: {what}"
        time.sleep(1)


def answers() -> bool:
    try:
        return "is_new" in ask("/api/jobs")
    except OSError:
        return False


def build(folder: Path) -> Path:
    run("uv", "build", "--wheel", "-o", folder, PROJECT)
    return next(folder.glob("*.whl"))


def build_newer(folder: Path) -> Path:
    """The same code with a higher version number."""
    file = PROJECT / "pyproject.toml"
    original = file.read_bytes()
    file.write_bytes(re.sub(rb'(?m)^version = ".*"', f'version = "{NEWER}"'.encode(), original, count=1))
    try:
        return build(folder)
    finally:
        file.write_bytes(original)


def login_command() -> list[str] | str:
    """What the system would run when you log in."""
    if WINDOWS:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
            return winreg.QueryValueEx(key, "RoleRadar")[0]
    import plistlib

    return plistlib.loads((Path.home() / "Library/LaunchAgents/app.roleradar.plist").read_bytes())["ProgramArguments"]


def main() -> None:
    old, newer = build(EMPTY / "old"), build_newer(EMPTY / "newer")
    run("uv", "tool", "install", "--python", "3.15", old)
    program = Path(run("uv", "tool", "dir", "--bin").strip()) / ("roleradar.exe" if WINDOWS else "roleradar")
    installed = Path(run("uv", "tool", "dir").strip()) / "roleradar"

    said = run(program, "status")
    assert "Not running" in said
    data = Path(re.search(r"Your data: (.+)", said)[1].strip())
    assert Path.home() in data.parents, "The data belongs in the person's own folder."

    run(program, "start", "--port", str(PORT))
    with urllib.request.urlopen(PAGE, timeout=30) as reply:
        assert b'id="root"' in reply.read(), "The web page is missing."
    assert ask("/api/jobs")["is_new"], "A new person sees the welcome page first."
    ask("/api/resumes/maya.docx", "PUT", (PROJECT / "samples/resumes/maya_backend.docx").read_bytes())
    assert "already running" in run(program, "start")

    run(program, "at-login", "on")
    assert "log in: yes" in run(program, "status")
    assert "has stopped" in run(program, "stop") and not answers()
    subprocess.Popen(login_command(), cwd=EMPTY)
    wait_for("it runs after the command for logging in", answers)

    run(program, "update", newer, typed="y\n")
    # On Windows a second window does this. The program is not used meanwhile, because that would lock its file.
    wait_for("the newer version is installed", lambda: any(installed.rglob(f"roleradar-{NEWER}.dist-info")))
    wait_for("it runs again", answers)
    assert NEWER in run(program, "status")
    assert ask("/api/settings")["resumes"][0]["name"] == "maya.docx", "The resume was lost."
    assert (data / "backup/resumes/maya.docx").is_file(), "There is no copy from before the update."

    broken = EMPTY / "roleradar-100.0.0-py3-none-any.whl"
    broken.write_text("not a package")
    run(program, "update", broken, typed="y\n", fails=not WINDOWS)
    wait_for("the version from before runs again", answers)
    assert NEWER in run(program, "status")

    run(program, "remove", typed="y\nDELETE\n")
    wait_for("the program is gone", lambda: not program.exists() and not installed.exists())
    assert not data.exists() and not answers()
    print("Everything worked.")


if __name__ == "__main__":
    if os.environ.get("GITHUB_ACTIONS") != "true":
        sys.exit("This removes RoleRadar and its data from the computer, so it runs only on GitHub.")
    EMPTY = Path(tempfile.mkdtemp())
    try:
        main()
    finally:
        log = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "Library/Application Support") / "RoleRadar/roleradar.log"
        if log.is_file():
            print("--- log\n" + log.read_text(encoding="utf-8", errors="replace")[-4000:])
        shutil.rmtree(EMPTY, ignore_errors=True)
