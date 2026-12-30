"""The commands of an installed copy: start, stop, start at login, update and remove. Nothing here uses the network."""

import plistlib
import socket
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

from roleradar import background, cli, config, upkeep
from roleradar.background import BackgroundError
from roleradar.upkeep import Release
from tests.conftest import ROOT

DOWNLOADS = "https://github.com/rohan-hulage/RoleRadar/releases/download/v0.2.0"


@pytest.fixture
def home(tmp_path, monkeypatch):
    """An installed copy in an empty home folder. No browser opens."""
    for name in ("ROLERADAR_DATA_DIR", "LOCALAPPDATA", "XDG_DATA_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(config, "SOURCE", None)
    monkeypatch.setattr(cli, "SOURCE", None)
    monkeypatch.setattr(cli.webbrowser, "open", lambda address: True)
    return tmp_path


@pytest.fixture
def uv(monkeypatch):
    """Records what would be installed or removed."""
    calls = []
    monkeypatch.setattr(upkeep, "find_uv", lambda: "uv")
    monkeypatch.setattr(upkeep.sys, "platform", "darwin")
    monkeypatch.setattr(upkeep.subprocess, "run", lambda command: calls.append(command) or SimpleNamespace(returncode=0))
    return calls


def answers(monkeypatch, *texts):
    left = list(texts)
    monkeypatch.setattr("builtins.input", lambda question: left.pop(0))
    return left


def free_port():
    with closing(socket.socket()) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


# ---------- Where things are ----------


def test_the_package_has_the_scoring_rules_and_the_pages():
    assert config.SCORING.is_file()
    assert 'artifacts = ["src/roleradar/web"]' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert '"../src/roleradar/web"' in (ROOT / "frontend/vite.config.js").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("system", "folder"),
    [("darwin", "Library/Application Support/RoleRadar"), ("win32", "AppData/Local/RoleRadar"), ("linux", ".local/share/roleradar")],
)
def test_each_person_has_their_own_folder(home, monkeypatch, system, folder):
    monkeypatch.setattr(config.sys, "platform", system)
    assert config.data_dir() == home / folder and (home / folder).is_dir()
    assert config.env_file() == home / folder / ".env"


def test_a_copy_that_runs_from_its_code_keeps_its_data_there(tmp_path, monkeypatch):
    monkeypatch.delenv("ROLERADAR_DATA_DIR", raising=False)
    monkeypatch.setattr(config, "SOURCE", tmp_path)
    monkeypatch.chdir("/")  # It does not matter where it is started.
    assert config.data_dir() == tmp_path / "data"
    monkeypatch.setenv("ROLERADAR_DATA_DIR", "elsewhere")
    assert config.data_dir() == tmp_path / "elsewhere"


# ---------- Start and stop ----------


def test_only_one_copy_uses_the_data(tmp_path):
    with background.only_copy(tmp_path, 8000) as first:
        with background.only_copy(tmp_path, 8001) as second:
            assert (first, second) == (True, False)
        assert background.is_running(tmp_path) and background.address(tmp_path) == "http://localhost:8000"
    assert not background.is_running(tmp_path)


def test_start_and_stop_a_real_copy(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ROLERADAR_DATA_DIR", str(tmp_path))
    opened, port = [], free_port()
    monkeypatch.setattr(cli.webbrowser, "open", opened.append)
    try:
        assert cli.main(["start", "--port", str(port)]) == 0
        assert opened == [f"http://localhost:{port}"] and background.is_running(tmp_path)
        assert cli.main(["serve", "--port", str(free_port())]) == 0  # A second copy could apply to the same job.
        assert "already running" in capsys.readouterr().out
    finally:
        assert cli.main(["stop"]) == 0
    assert "has stopped" in capsys.readouterr().out
    assert not background.is_running(tmp_path) and not background.port_is_taken(port)
    cli.main(["stop"])
    assert "is not running" in capsys.readouterr().out
    assert background.last_port(tmp_path) == port  # The next start uses it again.


def test_another_program_on_the_port_is_explained(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ROLERADAR_DATA_DIR", str(tmp_path))
    with closing(socket.create_server(("127.0.0.1", 0))) as other:
        port = other.getsockname()[1]
        for command in ("start", "serve"):
            assert cli.main([command, "--port", str(port)]) == 1
            assert f"roleradar {command} --port {port + 1}" in capsys.readouterr().err


def test_without_a_port_the_next_free_one_is_used(tmp_path, monkeypatch):
    monkeypatch.setenv("ROLERADAR_DATA_DIR", str(tmp_path))
    chosen = []
    monkeypatch.setattr(cli, "start", lambda _folder, port: chosen.append(port))
    monkeypatch.setattr(background, "port_is_taken", lambda port: port in (8000, 8001))
    cli.main(["start"])
    cli.main(["start", "--port", "8000"])  # Your own choice is not changed. If it is taken, you are told.
    assert chosen == [8002, 8000]


# ---------- Start at login ----------


def test_start_at_login_on_a_mac(home, monkeypatch):
    monkeypatch.setattr(background.sys, "platform", "darwin")
    cli.main(["at-login", "on", "--port", "8005"])
    job = plistlib.loads((home / "Library/LaunchAgents/app.roleradar.plist").read_bytes())
    assert job["RunAtLoad"] and job["ProgramArguments"] == background.command(8005)
    assert job["ProgramArguments"][0] == sys.executable and "8005" in job["ProgramArguments"]
    assert background.starts_at_login()
    cli.main(["at-login", "off"])
    cli.main(["at-login", "off"])  # Asking twice is fine.
    assert not background.starts_at_login()


def test_start_at_login_on_windows(home, monkeypatch):
    registry = FakeRegistry()
    monkeypatch.setitem(sys.modules, "winreg", registry)
    monkeypatch.setattr(background.sys, "platform", "win32")
    monkeypatch.setattr(background.sys, "executable", str(home / "My Tools" / "python.exe"))
    assert not background.starts_at_login()
    cli.main(["at-login", "on"])
    started = registry.values["RoleRadar"]
    assert started.startswith(f'"{home / "My Tools" / "pythonw.exe"}" -m roleradar.cli serve')  # A space needs quotes.
    assert background.starts_at_login()
    cli.main(["at-login", "off"])
    assert registry.values == {}


class FakeRegistry:
    HKEY_CURRENT_USER, REG_SZ, KEY_SET_VALUE = "me", 1, 2

    def __init__(self):
        self.values = {}

    def OpenKey(self, *_, **__):
        return self

    CreateKey = OpenKey

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def QueryValueEx(self, _key, name):
        if name not in self.values:
            raise FileNotFoundError(name)
        return self.values[name], self.REG_SZ

    def SetValueEx(self, _key, name, _reserved, _kind, value):
        self.values[name] = value

    def DeleteValue(self, _key, name):
        del self.values[name]


# ---------- The installers ----------


@pytest.mark.parametrize("name", ["install.sh", "install.ps1"])
def test_the_installers_use_the_same_files_and_python_as_an_update(name):
    script = (ROOT / "installers" / name).read_text(encoding="ascii")  # Older versions of PowerShell read other letters wrongly.
    assert f"{upkeep.PROJECT}/releases/download/v" in script and "libraries.txt" in script
    assert "--force --managed-python --python" in script and "@PYTHON@" in script
    assert f'python-version: "{upkeep.PYTHON}"' in (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8")


# ---------- Update ----------


def release(tag, *names, base=DOWNLOADS):
    return {"tag_name": tag, "assets": [{"name": name, "browser_download_url": f"{base}/{name}"} for name in names]}


def test_only_a_newer_and_complete_release_is_used():
    found = release("v0.10.0", "roleradar-0.10.0-py3-none-any.whl", "libraries.txt", "notes.md")
    newest = upkeep.read_release(found, "0.9.0")
    assert (newest.version, newest.libraries) == ("0.10.0", f"{DOWNLOADS}/libraries.txt")
    assert upkeep.read_release(found, "0.10.0") is None and upkeep.read_release(found, "1.0.0") is None
    for bad in (release("v0.10.0", "notes.md"), release("v0.10.0", "roleradar.whl", base="https://example.com")):
        with pytest.raises(BackgroundError, match="not complete"):
            upkeep.read_release(bad, "0.9.0")


def test_update_copies_your_data_first(home, uv, monkeypatch, capsys):
    monkeypatch.setattr(upkeep, "newest_release", lambda: Release("0.2.0", "new.whl", "libraries.txt"))
    folder = config.data_dir()
    (folder / "app.db").write_text("yours")
    (folder / "cache").mkdir()
    answers(monkeypatch, "no", "y", "y")
    assert cli.main(["update"]) == 0 and uv == [] and "Nothing was changed" in capsys.readouterr().out
    assert cli.main(["update"]) == 0
    python = ["--managed-python", "--python", upkeep.PYTHON]
    assert uv == [["uv", "tool", "install", "--force", *python, "--constraints", "libraries.txt", "new.whl"]]  # It was not running.
    assert (folder / "backup/app.db").read_text() == "yours" and not (folder / "backup/cache").exists()
    (folder / "app.db").write_text("newer")
    cli.main(["update"])
    assert (folder / "backup/app.db").read_text() == "newer" and not (folder / "backup/backup").exists()


def test_a_failed_update_says_so(home, uv, monkeypatch, capsys):
    monkeypatch.setattr(upkeep.subprocess, "run", lambda command: SimpleNamespace(returncode=1))
    wheel = home / "roleradar-0.2.0-py3-none-any.whl"
    assert cli.main(["update", str(wheel)]) == 1 and "no .whl file" in capsys.readouterr().err
    wheel.touch()
    answers(monkeypatch, "y")
    assert cli.main(["update", str(wheel)]) == 1 and "was not installed" in capsys.readouterr().err


def test_nothing_newer(home, uv, monkeypatch, capsys):
    monkeypatch.setattr(upkeep, "newest_release", lambda: None)
    assert cli.main(["update"]) == 0 and "nothing newer" in capsys.readouterr().out and uv == []


def test_windows_replaces_the_program_after_it_has_ended():
    script = upkeep.windows_script(42, ["C:\\Users\\O'Neil\\uv.exe", "tool", "install", "a b.whl"], ["roleradar", "start"])
    assert script.startswith("Wait-Process -Id 42 ")
    assert "& 'C:\\Users\\O''Neil\\uv.exe' 'tool' 'install' 'a b.whl'; & 'roleradar' 'start'; " in script


# ---------- Remove ----------


def test_remove_keeps_your_data_unless_you_type_delete(home, uv, monkeypatch, capsys):
    folder = config.data_dir()
    (folder / "app.db").write_text("yours")
    cli.main(["at-login", "on"])
    for reply in ("", "delete", "yes"):
        answers(monkeypatch, "y", reply)
        assert cli.main(["remove"]) == 0
        assert (folder / "app.db").exists() and "was kept" in capsys.readouterr().out
    assert not background.starts_at_login() and uv[-1] == ["uv", "tool", "uninstall", "roleradar"]
    answers(monkeypatch, "y", "DELETE")
    assert cli.main(["remove"]) == 0 and not folder.exists()


def test_remove_waits_until_windows_lets_go_of_the_files(home, uv, monkeypatch, capsys):
    folder, tries, delete = config.data_dir(), [], cli.shutil.rmtree

    def in_use(path):
        tries.append(path)
        if len(tries) < 3:
            raise PermissionError("in use")
        delete(path)

    monkeypatch.setattr(cli.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(cli.shutil, "rmtree", in_use)
    answers(monkeypatch, "y", "DELETE")
    assert cli.main(["remove"]) == 0 and not folder.exists() and len(tries) == 3

    config.data_dir()
    monkeypatch.setattr(cli.shutil, "rmtree", lambda path: in_use(tries.clear() or path))
    answers(monkeypatch, "y", "DELETE")
    assert cli.main(["remove"]) == 1 and "Delete this folder yourself" in capsys.readouterr().err


def test_remove_does_nothing_without_a_yes(home, uv, monkeypatch, capsys):
    def nobody(_question):
        raise EOFError

    monkeypatch.setattr("builtins.input", nobody)
    assert cli.main(["remove"]) == 0 and uv == [] and "Nothing was changed" in capsys.readouterr().out


def test_a_folder_that_you_chose_is_never_deleted(home, uv, monkeypatch, tmp_path):
    mine = tmp_path / "Documents"
    monkeypatch.setenv("ROLERADAR_DATA_DIR", str(mine))
    left = answers(monkeypatch, "y", "DELETE")
    assert cli.main(["remove"]) == 0 and mine.is_dir() and left == ["DELETE"]  # It was not even asked.


def test_a_copy_that_runs_from_its_code_is_left_alone(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ROLERADAR_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(subprocess, "run", None)  # It would fail if it were used.
    for command in ("update", "remove"):
        assert cli.main([command]) == 1 and "runs from its code" in capsys.readouterr().err
