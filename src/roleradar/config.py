"""Loads settings from TOML files and environment variables."""

import os
import sys
import tomllib
from pathlib import Path

from pydantic import ValidationError

from roleradar.models import Preferences, ScoringConfig

SCORING = Path(__file__).with_name("scoring.toml")
_CODE = Path(__file__).parents[2]
SOURCE = _CODE if (_CODE / "pyproject.toml").is_file() else None  # The project's folder. None for an installed copy.


class ConfigError(Exception):
    """A settings file is missing or invalid."""


def _load[T: (Preferences, ScoringConfig)](path: Path, model: type[T]) -> T:
    try:
        return model.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError as error:
        raise ConfigError(f"Settings file not found: {path}") from error
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise ConfigError(f"{path} is not valid TOML: {error}") from error
    except ValidationError as error:
        problems = "; ".join(e["msg"] for e in error.errors())
        raise ConfigError(f"{path} has invalid settings: {problems}") from error


def load_scoring(path: Path) -> ScoringConfig:
    return _load(path, ScoringConfig)


def load_preferences(path: Path) -> Preferences:
    return _load(path, Preferences)


def own_folder() -> Path:
    """Where an installed copy keeps your data. Other people who use this computer cannot open it."""
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "RoleRadar"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/RoleRadar"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "roleradar"


def env_file() -> Path:
    return (SOURCE or own_folder()) / ".env"


def data_dir() -> Path:
    """Always the same folder, wherever the app is started from."""
    usual = SOURCE / "data" if SOURCE else own_folder()
    path = usual.parent / (os.environ.get("ROLERADAR_DATA_DIR") or usual)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path
