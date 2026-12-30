"""Settings and resumes saved by the web app."""

import sqlite3
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from roleradar.config import SCORING, load_preferences, load_scoring
from roleradar.models import JobState, Preferences, Resume, ScoringConfig
from roleradar.profile import with_resume
from roleradar.resume import load_resume
from roleradar.storage import Store


class AppSettings(BaseModel):
    preferences: Preferences
    scoring: ScoringConfig
    jobs_per_search: int = Field(default=100, ge=1, le=300)
    search_every: Literal["hour", "day", "week", "never"] = "hour"
    # Your email is opened only for these two, unless you ask.
    alerts_every: Literal["hour", "day", "week", "never"] = "hour"  # Job alert emails, and no other email.
    updates_every: Literal["week", "never"] = "week"  # News about your applications.
    ask_for_email: bool = True  # False after you answer "Not now" or disconnect.
    # The agent applies by itself where a form needs no account and nothing else from you. None until you have chosen:
    # it sends nothing, and the welcome page asks you.
    apply_alone: bool | None = None
    ask_claude: bool = False  # Questions on forms that no rule answers. Claude then reads your resume.
    apply_min_score: float = Field(default=60, ge=0, le=100)
    applications_per_day: int = Field(default=50, ge=1, le=200)
    pay_lookups: int = Field(default=40, ge=0, le=100)  # Web searches for salaries, per job search.

    @model_validator(mode="before")
    @classmethod
    def _from_older_versions(cls, saved: Any) -> Any:
        """One setting was for both kinds of email. If you turned it off, both stay off. Sources were chosen by hand."""
        if not isinstance(saved, dict):
            return saved
        if "alerts_every" not in saved and saved.get("updates_every") == "never":
            saved = saved | {"alerts_every": "never"}
        if "jobs_per_search" in (sources := saved.get("sources") or {}):
            saved = {"jobs_per_search": sources["jobs_per_search"]} | saved
        return saved

    @field_validator("updates_every", mode="before")
    @classmethod
    def _not_daily(cls, value: str) -> str:
        """Older versions could also check email every day."""
        return "week" if value == "day" else value


class SettingsStore(Store):
    """Your resume files are kept too, because application forms ask for the file itself."""

    schema = """
    CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY CHECK (id = 1), value TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS resumes (name TEXT PRIMARY KEY, value TEXT NOT NULL);
    """

    def __init__(self, connection: sqlite3.Connection, folder: Path) -> None:
        super().__init__(connection)
        self._files = folder / "resumes"

    def load(self, config_dir: Path) -> AppSettings:
        """The saved settings. The first time, they come from the TOML files."""
        if rows := self._run("SELECT value FROM settings"):
            return AppSettings.model_validate_json(rows[0][0])
        preferences = config_dir / "preferences.toml"
        settings = AppSettings(
            preferences=load_preferences(preferences) if preferences.exists() else Preferences(),
            scoring=load_scoring(SCORING),
        )
        self.save(settings)
        return settings

    def save(self, settings: AppSettings) -> None:
        self._run("INSERT OR REPLACE INTO settings VALUES (1, ?)", (settings.model_dump_json(),))

    def resumes(self) -> list[Resume]:
        saved = [Resume.model_validate_json(value) for (value,) in self._run("SELECT value FROM resumes ORDER BY name")]
        return [resume if "links" in resume.model_fields_set else self._add_links(resume) for resume in saved]

    def _add_links(self, resume: Resume) -> Resume:
        """For a resume that was saved before its links were read."""
        file = self.resume_file(resume.name)
        resume = resume.model_copy(update={"links": load_resume(file).links if file else []})
        self._run("UPDATE resumes SET value = ? WHERE name = ?", (resume.model_dump_json(), resume.name))
        return resume

    def resume_file(self, name: str) -> Path | None:
        path = self._files / Path(name).name
        return path if path.is_file() else None

    def save_resume(self, resume: Resume, content: bytes) -> None:
        self._files.mkdir(mode=0o700, parents=True, exist_ok=True)
        (self._files / Path(resume.name).name).write_bytes(content)
        self._run("INSERT OR REPLACE INTO resumes VALUES (?, ?)", (resume.name, resume.model_dump_json()))

    def delete_resume(self, name: str) -> bool:
        if file := self.resume_file(name):
            file.unlink()
        return bool(self._run("DELETE FROM resumes WHERE name = ? RETURNING name", (name,)))


def job_inputs(settings: AppSettings, resumes: list[Resume]) -> JobState:
    preferences = with_resume(settings.preferences, resumes)
    return {"resumes": resumes, "preferences": preferences, "scoring": settings.scoring}
