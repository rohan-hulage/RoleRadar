"""Loads settings from TOML files and environment variables."""

import os
import tomllib
from pathlib import Path

from pydantic import ValidationError

from roleradar.models import Preferences, ScoringConfig, SourcesConfig


class ConfigError(Exception):
    """A settings file is missing or invalid."""


def _load[T: (Preferences, ScoringConfig, SourcesConfig)](path: Path, model: type[T]) -> T:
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


def load_sources(path: Path) -> SourcesConfig:
    return _load(path, SourcesConfig)


def data_dir() -> Path:
    path = Path(os.environ.get("ROLERADAR_DATA_DIR", "data"))
    path.mkdir(parents=True, exist_ok=True)
    return path
