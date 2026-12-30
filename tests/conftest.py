import sqlite3
import stat
import sys
from contextlib import closing
from datetime import date
from pathlib import Path

import pytest

from roleradar.applications import Applications
from roleradar.config import SCORING, load_preferences, load_scoring
from roleradar.matches import Matches
from roleradar.models import Resume
from roleradar.resume import load_resume

ROOT = Path(__file__).parent.parent
TODAY = date(2026, 12, 25)

runs_scripts = pytest.mark.skipif(sys.platform == "win32", reason="The stand-in program is a script, which Windows cannot run.")


def is_private(path: Path) -> bool:
    """Only you can read it. On Windows this comes from your user folder, and the file itself does not say it."""
    return sys.platform == "win32" or stat.S_IMODE(path.stat().st_mode) == 0o600


@pytest.fixture(autouse=True)
def no_claude_code(monkeypatch):
    """No test may use the Claude plan of whoever runs it."""
    for module in ("roleradar.llm", "roleradar.api"):
        monkeypatch.setattr(f"{module}.find_claude_code", lambda: None)


@pytest.fixture
def today() -> date:
    return TODAY


@pytest.fixture
def resumes() -> list[Resume]:
    return [load_resume(ROOT / "samples/resumes" / name) for name in ("maya_backend.docx", "maya_data.pdf")]


@pytest.fixture
def scoring():
    return load_scoring(SCORING)


@pytest.fixture
def preferences():
    return load_preferences(ROOT / "config/preferences.example.toml")


@pytest.fixture
def reviews_db():
    with closing(sqlite3.connect(":memory:", check_same_thread=False)) as connection:
        yield connection


@pytest.fixture
def matches():
    with closing(sqlite3.connect(":memory:", check_same_thread=False)) as connection:
        yield Matches(connection)


@pytest.fixture
def applications():
    with closing(sqlite3.connect(":memory:", check_same_thread=False)) as connection:
        yield Applications(connection)


def sample_job(name: str) -> str:
    return (ROOT / "samples/jobs" / f"{name}.txt").read_text(encoding="utf-8")
