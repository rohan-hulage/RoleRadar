"""Every data shape used by RoleRadar, including the LangGraph state."""

import re
from datetime import date, datetime
from enum import StrEnum
from typing import Literal, TypedDict

from pydantic import BaseModel, Field, computed_field, field_validator, model_validator


class WorkMode(StrEnum):
    REMOTE = "remote"
    HYBRID = "hybrid"
    ONSITE = "onsite"


# ---------- Inputs ----------


class RawJob(BaseModel):
    """A job as collected, before any extraction. The text is untrusted data."""

    text: str
    source: str = "pasted"
    url: str | None = None
    # Only set when an API states them separately. Used to shortlist before the LLM is called.
    title: str | None = None
    company: str | None = None
    place: str | None = None
    posted_on: date | None = None
    emailed_on: date | None = None  # When a job alert came, because alerts do not say when a job was posted.
    closes_on: date | None = None
    # True for a job alert, which has no full description.
    partial: bool = False

    @field_validator("text", "source", "url", "title", "company", "place")
    @classmethod
    def _no_control_characters(cls, value: str | None) -> str | None:
        """Job text is printed, and hidden control codes could rewrite the terminal."""
        return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", value) if value else value


class Resume(BaseModel):
    """A resume as numbered lines, so evidence can point at an exact line."""

    name: str
    lines: list[str]
    links: list[str] = []  # Addresses behind words, such as "LinkedIn".


class Preferences(BaseModel):
    titles: list[str] = []
    locations: list[str] = []
    work_modes: list[WorkMode] = []
    min_salary: float | None = Field(default=None, gt=0)
    currency: str = "USD"
    # Filled in by the app, only to choose which jobs to score.
    skills: list[str] = []
    years: float | None = None
    only_places: bool = False  # You chose the places yourself, so jobs tied to other cities are left out.

    @field_validator("titles", "locations")
    @classmethod
    def _drop_blanks(cls, values: list[str]) -> list[str]:
        return [value.strip() for value in values if value.strip()]

    @model_validator(mode="after")
    def _lakhs(self) -> "Preferences":
        """In India a salary of 12 means 12 lakh."""
        if self.min_salary and self.min_salary < 1000 and self.currency.upper() == "INR":
            self.min_salary *= 100_000
        return self


class SourcesConfig(BaseModel):
    """Where to look for jobs. The agent fills this in by itself. See sources/finder.py."""

    arbeitnow: bool = False
    remoteok: bool = False
    himalayas: bool = False
    jobicy: bool = False
    foundit: bool = False  # Jobs in India.
    # Company name -> board name
    greenhouse: dict[str, str] = {}
    lever: dict[str, str] = {}
    ashby: dict[str, str] = {}
    keka: dict[str, str] = {}
    zoho: dict[str, str] = {}
    teamtailor: dict[str, str] = {}


class Weights(BaseModel):
    must_have_skills: float = Field(ge=0)
    experience: float = Field(ge=0)
    nice_to_have_skills: float = Field(ge=0)
    title: float = Field(ge=0)
    location: float = Field(ge=0)
    salary: float = Field(ge=0)

    @model_validator(mode="after")
    def _must_total_100(self) -> "Weights":
        total = sum(self.model_dump().values())
        if abs(total - 100) > 0.01:
            raise ValueError(f"weights must add up to 100, but they add up to {total:g}")
        return self


class Rules(BaseModel):
    unknown_credit: float = Field(default=0.5, ge=0, le=1)
    min_coverage: float = Field(default=0.5, ge=0, le=1)
    strong_match: float = Field(default=75, ge=0, le=100)
    possible_match: float = Field(default=50, ge=0, le=100)


class ScoringConfig(BaseModel):
    weights: Weights
    rules: Rules = Rules()


# ---------- LLM output: extraction. There is deliberately no score field. ----------


class Requirement(BaseModel):
    any_of: list[str] = Field(
        description="Short names. More than one only when the job accepts any of them ('Python or Java')."
    )
    must_have: bool = Field(description="False for nice-to-have, preferred or bonus items.")
    quote: str = Field(description="The exact words from the job that state this requirement.")


class JobDetails(BaseModel):
    """What the job says. Null means the job does not say."""

    title: str | None = None
    company: str | None = None
    location: str | None = None
    work_mode: WorkMode | None = None
    min_years: float | None = Field(default=None, description="Minimum total years of experience.")
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str | None = Field(default=None, description="ISO code such as USD or INR.")
    salary_period: Literal["year", "month", "hour"] | None = None
    requirements: list[Requirement] = []


# ---------- Matching and scoring ----------


class Evidence(BaseModel):
    line_no: int
    quote: str


class RequirementMatch(BaseModel):
    requirement: Requirement
    evidence: list[Evidence]  # Empty means it is a gap.


class YearsFound(BaseModel):
    years: float | None
    evidence: list[Evidence]


class ResumeEvidence(BaseModel):
    resume_name: str
    matches: list[RequirementMatch]
    years: YearsFound


class ScorePart(BaseModel):
    name: str
    status: Literal["scored", "unknown", "not_applicable"]
    points: float
    max_points: float
    note: str


class ScoreCard(BaseModel):
    resume_name: str
    score: float = Field(ge=0, le=100)
    verdict: str
    coverage: float = Field(ge=0, le=1, description="Share of the score based on stated facts.")
    parts: list[ScorePart]


class Recommendation(BaseModel):
    resume_name: str
    reason: str


# ---------- Results ----------

RULES_VERSION = 2  # Raised when skills are recognised in a new way. Jobs stay listed until a search has scored them again.
MATCH_VERSION = 3  # Raised when a match holds new facts, so that every job is read again.


class Match(BaseModel):
    """A collected job that has been scored."""

    job_id: str
    inputs_id: str
    title: str
    company: str
    url: str | None
    source: str
    score: float
    verdict: str
    resume_name: str
    gaps: list[str] = []  # Skills only.
    found_on: date
    place: str | None = None
    matched: list[str] = []  # Requirements your resume shows.
    partial: bool = False  # Scored from a job alert, without the full description.
    work_mode: str | None = None
    experience: str | None = None  # What the job asks for, such as "5–8 years".
    years_needed: float | None = None
    salary: str | None = None  # Only if the posting states it.
    posted_on: date | None = None
    emailed_on: date | None = None  # For a job alert: the day it came. The posting date is not given.
    closes_on: date | None = None
    version: int = MATCH_VERSION


# ---------- Application forms ----------


class Question(BaseModel):
    """One question on a form. The words are untrusted data."""

    text: str
    options: list[str] = []  # What can be chosen. Empty if anything can be typed, or the choices are not known.
    # long: room for several sentences. tick: one box to tick, which often means that you agree to something.
    kind: Literal["text", "long", "choice", "tick"] = "text"
    many: bool = False  # Several choices can be ticked.
    required: bool = True


class FormAnswer(BaseModel):
    """What Claude proposes for one question. It is used only after code has checked it."""

    number: int = Field(description="The number of the question.")
    answer: str | None = Field(default=None, description="Null if the facts do not settle it.")
    quote: str = Field(default="", description="The words of the facts that show it, copied exactly.")
    draft: bool = Field(default=False, description="True if the question asks for the candidate's own words.")


class FormAnswers(BaseModel):
    answers: list[FormAnswer] = []


class WebNote(BaseModel):
    """A public fact that helps with one question, and the words of the web page that state it."""

    number: int  # Of the question.
    text: str
    quote: str
    url: str


# ---------- Activity ----------


class RunEvent(BaseModel):
    at: datetime
    step: str
    detail: str
    job: str | None = None


class Run(BaseModel):
    """One piece of agent work, shown on the activity screen."""

    run_id: str
    kind: str  # search, import, alert jobs, sources, apply or form. For the email agent: alerts, updates or email.
    title: str
    status: Literal["queued", "running", "done", "failed"]
    summary: str = ""
    job_id: str | None = None
    started_at: datetime
    finished_at: datetime | None = None
    events: list[RunEvent] = []
    window: str | None = None  # The page that shows the form, on a computer without a screen.

    @computed_field
    @property
    def agent(self) -> Literal["Job agent", "Email agent"]:
        return "Email agent" if self.kind in ("alerts", "updates", "email") else "Job agent"


# ---------- LangGraph state ----------


class IntakeState(TypedDict, total=False):
    """One run looks at many jobs."""

    collected: list[RawJob]
    new_jobs: list[RawJob]
    skipped: list[str]
    too_old: int  # Posted more than 30 days ago.
    unsuitable: int  # Titles or places that do not fit.
    too_senior: int  # They ask for more experience than you have, or are traineeships.
    left_for_later: int  # Suitable jobs over the limit for one run.
    problems: list[str]  # Sources that failed or were empty.


class JobState(TypedDict, total=False):
    """One run, with its own saved thread, per job."""

    # Inputs
    job_id: str
    job: RawJob
    resumes: list[Resume]
    preferences: Preferences
    scoring: ScoringConfig
    # Filled in by each step
    details: JobDetails
    evidence: list[ResumeEvidence]
    scores: list[ScoreCard]
    recommendation: Recommendation
    warnings: list[str]
