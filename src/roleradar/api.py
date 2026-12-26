"""The web API. It runs on this computer only."""

import os
import tempfile
import threading
from collections import Counter
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, closing, contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import AfterValidator, BaseModel, Field

from roleradar.activity import FORMS_AT_ONCE, NO_NEW_ALERTS, RunLog, Runner
from roleradar.applicant import YES_OR_NO, Answers, Known, details_from
from roleradar.applications import Application, Applications, Attempt, State, new_id
from roleradar.apply import PageDidNotOpen, form_address
from roleradar.assistant import Assistant
from roleradar.autopilot import Autopilot
from roleradar.choices import is_one_time, plain
from roleradar.config import ConfigError, data_dir
from roleradar.graph import forget_resume, make_checkpointer
from roleradar.intake import still_suits
from roleradar.llm import LLM, MockLLM, make_form_reader, make_llm, make_pay_finder
from roleradar.llm.claude_code import find_claude_code
from roleradar.mail import Gmail, read_alerts, read_update
from roleradar.matches import Matches
from roleradar.models import (
    JobDetails,
    Match,
    Preferences,
    Question,
    Recommendation,
    Resume,
    ResumeEvidence,
    Run,
    ScoreCard,
)
from roleradar.pay import PayReport, PayReports
from roleradar.places import city_name, place_rank
from roleradar.profile import from_resumes, with_default_sources, with_resume
from roleradar.resume import load_resume
from roleradar.schedule import PERIODS, RETRY_AFTER, Scheduler, is_due
from roleradar.settings import AppSettings, SettingsStore, job_inputs
from roleradar.sources import Collected, adzuna_key
from roleradar.sources.companies import INDIA
from roleradar.sources.http import SourceError
from roleradar.storage import connect
from roleradar.workflow import (
    KNOWN_ERRORS,
    MAX_FAILURES_IN_A_ROW,
    Applicant,
    Report,
    Workflow,
    WorkflowError,
    application_for,
    applied_keys,
    find_jobs,
    look_up_pay,
    read_new_alerts,
    read_updates,
    record_update,
    role_key,
)

MAX_JOB_AGE_DAYS = 45
MAX_UPLOAD_BYTES = 5_000_000
LOCAL_HOSTS = {"localhost", "127.0.0.1"}
FRONTEND = Path(__file__).parents[2] / "frontend" / "dist"


# ---------- Request and response shapes ----------


def _web_link(url: str | None) -> str | None:
    if url and urlsplit(url).scheme not in ("http", "https"):
        raise ValueError("the link must start with http:// or https://")
    return url or None


class FormLeft(BaseModel):
    """A form that stopped the agent, or that you opened and have not sent."""

    open: bool  # In Chrome, right now.
    started: bool  # You opened it, and what you typed is saved.
    questions: list[Question]  # What it still needs from you.


class JobRow(Match):
    """One job on the jobs page."""

    near_you: bool  # In a place you want.
    can_fill: bool  # The agent can open the form and fill in what it knows.
    pay: PayReport | None  # From the web, if the posting does not state it.
    agent: Literal["next", "applying", "yours"]
    why_yours: str | None  # Why the agent does not apply by itself.
    form: FormLeft | None


class JobsView(BaseModel):
    titles: list[str]
    places: list[str]
    has_resume: bool
    missing_files: list[str]  # Resumes added before files were kept. Forms need the file.
    your_years: float | None
    only_places: bool  # You chose the places, so other cities are left out.
    applies_alone: bool
    applied_today: int
    last_search: datetime | None
    next_search: datetime | None  # None if searching by itself is turned off.
    jobs: list[JobRow]  # Newest first.


class JobView(BaseModel):
    match: JobRow
    details: JobDetails
    scores: list[ScoreCard]
    evidence: list[ResumeEvidence]
    recommendation: Recommendation
    warnings: list[str]
    application: Application | None
    your_years: float | None


class NewApplication(BaseModel):
    """A job you applied to somewhere else."""

    title: str = Field(min_length=1, max_length=200)
    company: str = Field(min_length=1, max_length=200)
    url: Annotated[str | None, AfterValidator(_web_link)] = None
    applied_on: date | None = None


class ApplicationChange(BaseModel):
    state: State
    follow_up_on: date | None = None


class ResumeInfo(BaseModel):
    name: str
    lines: int
    has_file: bool  # False for resumes added before the agent could apply.


class SettingsView(BaseModel):
    settings: AppSettings
    resumes: list[ResumeInfo]
    from_resume: Preferences  # Used wherever you leave a preference empty.
    llm: str
    looks_up_pay: bool  # Claude Code is installed, or the Claude API is used.
    adzuna: bool  # Your free key is in .env.


class EmailView(BaseModel):
    state: Literal["not set up", "ready", "connected"]
    address: str | None  # The inbox that is read, or the one the agent asks for.
    ask: bool  # Your permission is needed, and you have not said "Not now".
    problem: str | None
    alerts_every: str  # hour, day, week or never
    last_alerts: datetime | None  # When job alert emails were last read.
    last_checked: datetime | None  # When news about your applications was last read.
    next_check: datetime | None


class AnswersView(BaseModel):
    details: dict[str, str | None]  # What forms often ask for, from your resume or your answers.
    saved: dict[str, str]


class SignIn(BaseModel):
    url: str


class Problems(BaseModel):
    problems: list[str]


def _provider() -> str:
    return os.environ.get("ROLERADAR_LLM", "mock").strip().lower()


# ---------- App ----------


class Services:
    """Everything the endpoints share. Each store has its own database connection."""

    def __init__(self, folder: Path, config_dir: Path) -> None:
        self.folder, self.config_dir = folder, config_dir
        names = ("jobs.db", "applications.db", "app.db", "app.db", "progress.db", "jobs.db")
        self._connections = [connect(folder / name) for name in names]
        self.matches = Matches(self._connections[0])
        self.applications = Applications(self._connections[1])
        self.settings = SettingsStore(self._connections[2], folder)
        self.log = RunLog(self._connections[3])
        self.checkpointer = make_checkpointer(self._connections[4])
        self.pay = PayReports(self._connections[5])
        self.runner = Runner(self.log)
        self.applications.close_attempts()
        self.gmail = Gmail(folder)
        self.email_problem: str | None = None  # Why there is no permission: a failed sign-in, or Google ended it.
        self._stopping = threading.Event()

    # ----- Reading -----

    def app_settings(self) -> AppSettings:
        return self.settings.load(self.config_dir)

    def match(self, job_id: str) -> Match:
        if match := self.matches.find(job_id):
            return match
        raise HTTPException(404, "There is no such job.")

    def preferences(self) -> Preferences:
        return with_resume(self.app_settings().preferences, self.settings.resumes())

    def row(self, match: Match, places: list[str], autopilot: Autopilot) -> JobRow:
        why, attempt = autopilot.why_yours(match), autopilot.attempt(match)
        applying = autopilot.is_trying(match) and not attempt.by_you
        return JobRow(
            **match.model_dump(),
            near_you=bool(places) and place_rank(match.place, places) == 0,
            can_fill=self.form_address(match) is not None and self.resume_for(match) is not None,
            pay=None if match.salary else self.pay.find(match, date.today()),
            agent="applying" if applying else "yours" if why else "next",
            why_yours=why,
            form=self.form_left(attempt) if attempt else None,
        )

    def form_address(self, match: Match) -> str | None:
        return form_address(match.url, INDIA["greenhouse"] | self.app_settings().sources.greenhouse, match.company)

    def form_left(self, attempt: Attempt) -> FormLeft | None:
        questions = self.unanswered(attempt)
        is_open = attempt.state == "trying"
        if attempt.state == "pressed" or (is_open and not attempt.by_you) or not (questions or attempt.by_you):
            return None
        return FormLeft(open=is_open, started=attempt.by_you, questions=questions)

    def answers_for(self, company: str = "", place: str | None = None, draft: dict[str, str] | None = None) -> Answers:
        """What the agent answers on the forms of a company. Claude is not asked."""
        return Answers(self._known(company, place, None, draft or {}))

    def _known(self, company: str, place: str | None, resume: Resume | None, draft: dict[str, str]) -> Known:
        resume = resume or next(iter(self.settings.resumes()), None)
        typed = [(key.rpartition("|")[0], value) for key, value in draft.items()]
        labels = Counter(label for label, _ in typed if label)  # Two questions of one form can have the same words.
        saved = self.applications.answers() | {label: value for label, value in typed if labels[label] == 1}
        return Known(resume=resume, saved=saved, wanted=self.preferences(), company=company, place=place)

    def thinking_answers(self, match: Match, resume: Resume, report: Report, drafts: bool) -> Answers:
        """The same, and Claude is asked about the questions that no rule answers."""
        draft = self.applications.draft(match.job_id, match.url)
        known, reader = self._known(match.company, match.place, resume, draft), make_form_reader()
        if reader is None or not self.app_settings().ask_claude:
            return Answers(known)
        assistant = Assistant(reader, self.applications, lambda step, detail: report(step, detail, match.title), drafts)
        return Answers(known, lambda questions: assistant.think(known, questions))

    def unanswered(self, attempt: Attempt) -> list[Question]:
        """The questions that stopped the agent and still have no answer. One for a detail is named after the detail."""
        match = self.matches.find(attempt.job_id)
        draft = self.applications.draft(attempt.job_id, attempt.url)
        answers = self.answers_for(attempt.company, match.place if match else None, draft)
        left = {}
        for text in attempt.questions:
            question = Question(text=text, options=attempt.options.get(text, []), kind="long" if text in attempt.long else "text")
            if not is_one_time(text) and not _is_answered(question, answers):
                named = _by_detail(question, answers)
                left.setdefault(plain(named.text), named)  # Two questions of one form can ask for the same detail.
        return list(left.values())

    def open_jobs(self) -> list[Match]:
        """Best first. Jobs that fit what you want now, and that you have not applied to or hidden.

        Old ones are left out, because they have often closed. A form that you started stays until you are done with it.
        """
        started = {key for a in self.applications.attempts() if a.by_you for key in (a.job_id, a.url) if key}
        wanted = self.preferences()
        applied, hidden = applied_keys(self.applications.all()), self.applications.hidden()
        oldest = date.today() - timedelta(days=MAX_JOB_AGE_DAYS)
        return [
            match
            for match in self.matches.all()
            if (started & {match.job_id, match.url} or (match.found_on >= oldest and still_suits(match, wanted)))
            and not (match.closes_on and match.closes_on < date.today())
            and not applied & {match.job_id, match.url, role_key(match.title, match.company)}
            and not hidden & {match.job_id, match.url}
        ]

    # ----- Work -----

    def workflow(self, llm: LLM | None = None) -> Workflow:
        """Made for each piece of work, so a changed date or LLM setting is picked up."""
        return Workflow(self.matches, self.applications, self.checkpointer, llm or make_llm())

    def delete_resume(self, name: str) -> bool:
        """Delete the file, its text, and every saved scoring that contains the text."""
        if active := self.log.active():
            form = "A form is open in Chrome. Close it" if active[0].kind == "form" else "The agent is working. Wait for it"
            raise HTTPException(409, f"{form}, then remove the resume.")
        if not self.settings.delete_resume(name):
            return False
        self.matches.forget(forget_resume(self.checkpointer, name))
        self.applications.forget_thoughts()
        self.applications.forget_seen_alerts()
        return True

    def start_search(self, title: str = "Find new jobs", find: Callable[[], Collected] | None = None) -> Run:
        if not self.settings.resumes():
            raise HTTPException(409, "Add your resume first.")
        kind = "import" if find else "search"  # Reading a file does not replace the regular search.
        return self.runner.start(kind, title, lambda report: (self._search(find, report)[0], None))

    def _search(self, find: Callable[[], Collected] | None, report: Report) -> tuple[str, bool]:
        """Score the jobs that `find` gives, or those of every source. Says what was done, and if nothing is left to do."""
        settings = self.app_settings()
        inputs = job_inputs(settings, self.settings.resumes())
        sources = with_default_sources(settings.sources, inputs["preferences"].locations)
        find = find or (lambda: find_jobs(sources, inputs["preferences"], self.folder))
        summary = self.workflow().search(find, sources.jobs_per_search, inputs, report)
        if summary.problems and not summary.found:
            raise WorkflowError("No source could be used. " + " ".join(summary.problems))
        self.start_applying()  # In its own run, at the same time as the salaries below.
        done = f"{summary.describe()}{self.look_up_pay(settings.pay_lookups, report)}"
        return done, not (summary.failures or summary.left_for_later)

    def look_up_pay(self, limit: int, report: Report) -> str:
        """For your best jobs first, because the number of web searches is limited."""
        finder = make_pay_finder()
        if finder is None:
            return ""
        wanted = self.pay.missing(self.open_jobs(), date.today(), limit)
        found = look_up_pay(wanted, self.pay, finder, date.today(), self._stopping, report)
        return f" Found the salary of {found} of {len(wanted)} roles on the web." if wanted else ""

    # ----- Email -----

    def email_address(self) -> str | None:
        """The address your applications are sent with: the one in your resume, unless you changed it."""
        resumes = self.settings.resumes()
        details = details_from(resumes[0]) if resumes else {}
        return self.applications.answers().get("Email") or details.get("Email")

    def email_view(self) -> EmailView:
        settings, connected = self.app_settings(), self.gmail.connected
        address = self.gmail.address or self.email_address()
        _, checked = self.log.last("updates")
        weekly = connected and settings.updates_every == "week"
        return EmailView(
            state="connected" if connected else "ready" if self.gmail.configured else "not set up",
            address=address,
            ask=settings.ask_for_email and not connected and address is not None,
            problem=self.email_problem,
            alerts_every=settings.alerts_every,
            last_alerts=self.log.last("alerts")[1],
            last_checked=checked,
            next_check=checked + PERIODS["week"] if weekly and checked else None,
        )

    def ask_for_email(self, ask: bool) -> None:
        self.settings.save(self.app_settings().model_copy(update={"ask_for_email": ask}))

    def finish_email_sign_in(self, state: str, code: str | None) -> None:
        self.gmail.finish_sign_in(state, code)
        self.email_problem = None
        self.ask_for_email(True)  # So that you are asked again if Google ends the permission.
        self._read_due_email(after_failure=True)

    def _read_due_email(self, after_failure: bool = False) -> None:
        """Job alerts and news about your applications each have their own schedule."""
        settings, now = self.app_settings(), datetime.now(UTC)

        def due(every: str, kind: str) -> bool:
            started, done = self.log.last(kind)
            return is_due(every, None if after_failure else started, done, now)

        if due(settings.updates_every, "updates"):
            self.start_updates()
        if self.settings.resumes() and due(settings.alerts_every, "alerts"):
            self.start_alerts()

    @contextmanager
    def _inbox(self) -> Iterator[None]:
        """Remembers why, if Google has ended the permission."""
        connected = self.gmail.connected
        try:
            yield
        except SourceError as error:
            if connected and not self.gmail.connected:
                self.email_problem = str(error)
            raise

    def start_updates(self) -> Run:
        """Read news about your applications. Job alert emails have their own run."""
        if not self.gmail.connected:
            raise HTTPException(409, "Allow the agent to read your email first, in Settings.")

        def work(report: Report) -> tuple[str, str | None]:
            with self._inbox():
                return read_updates(self.gmail, self.applications, report), None

        return self.runner.start("updates", "Check email for updates", work)

    def start_alerts(self) -> Run:
        """Read new job alert emails. No other email is opened."""

        def work(report: Report) -> tuple[str, str | None]:
            with self._inbox():
                alerts, email_ids = read_new_alerts(self.gmail, self.applications)
            for problem in alerts.problems:
                report("read job alerts", problem, None)
            finished = True
            if alerts.jobs:
                summary, finished = self._search(lambda: Collected(jobs=alerts.jobs), report)
            elif email_ids:
                one = len(email_ids) == 1
                summary = f"Read {len(email_ids)} new email{'' if one else 's'} from job sites."
                summary += f" {'It' if one else 'They'} had no jobs that can be used."
            else:
                summary = NO_NEW_ALERTS
            if finished:  # Otherwise they are read again next time, so no job is lost.
                self.applications.mark_alerts_seen(email_ids)
            return summary, None

        return self.runner.start("alerts", "Read job alerts from your email", work)

    # ----- Applying -----

    def autopilot(self) -> Autopilot:
        settings, resumes = self.app_settings(), self.settings.resumes()
        return Autopilot(
            on=settings.apply_alone,
            min_score=settings.apply_min_score,
            per_day=settings.applications_per_day,
            years=from_resumes(resumes).years,
            applications=self.applications.all(),
            attempts=self.applications.attempts(),
            is_answered=lambda attempt: not self.unanswered(attempt),
            form_address=self.form_address,
            has_file=lambda match: self.resume_for(match) is not None,
            today=date.today(),
        )

    def resume_for(self, match: Match) -> tuple[Resume, Path] | None:
        """The resume chosen for this job, with its file."""
        resume = next((r for r in self.settings.resumes() if r.name == match.resume_name), None)
        file = self.settings.resume_file(match.resume_name)
        return (resume, file) if resume and file else None

    def start_applying(self) -> Run | None:
        """Apply to every job the agent can finish by itself. None if there is nothing to do."""
        skip: set[str] = set()

        def next_job() -> Match | None:
            # Looked at again before each job, because you may have applied or changed a setting meanwhile.
            return None if self._stopping.is_set() else self.autopilot().next_job(self.open_jobs(), skip)

        if next_job() is None:
            return None

        def work(report: Report) -> tuple[str, str | None]:
            applicant, sent, not_opened = Applicant(self.applications, report), 0, 0
            while match := next_job():
                skip.add(match.job_id)
                try:
                    resume, file = self.resume_for(match)
                    answers = self.thinking_answers(match, resume, report, drafts=False)
                    outcome = applicant.apply_alone(match, self.form_address(match), answers, file)
                except PageDidNotOpen as error:
                    report("open form", f"{error} It will be tried again later.", match.title)
                    not_opened += 1
                    if not_opened == MAX_FAILURES_IN_A_ROW:
                        raise WorkflowError("Several pages did not open. Check your internet connection.") from error
                else:
                    sent, not_opened = sent + outcome.submitted, 0
            yours = len(skip) - sent
            return f"Applied to {sent} of {len(skip)} jobs.{f' {yours} are left for you, with the reason.' if yours else ''}", None

        return self.runner.start("apply", "Apply to jobs", work)

    def start_form(self, match: Match) -> Run:
        """Open one form, filled in, for you to send."""
        address = self.form_address(match)
        if address is None:
            raise HTTPException(409, "The agent cannot use this site's form. Open the posting and apply there.")
        if self.applications.for_job(match.job_id, match.url):
            raise HTTPException(409, "You already applied to this job.")
        attempt = self.autopilot().attempt(match)
        if attempt and attempt.state != "yours" and not attempt.by_you:
            raise HTTPException(409, "The agent is working on this form right now.")
        chosen = self.resume_for(match)
        if chosen is None:
            raise HTTPException(409, f"Add {match.resume_name} again in Settings. Forms need the file itself.")

        others = {run.job_id for run in self.log.active() if run.kind == "form"} - {match.job_id}
        if len(others) >= FORMS_AT_ONCE:
            raise HTTPException(409, f"{len(others)} forms are open in Chrome. Send or close one first. What you typed there is saved.")

        def work(report: Report) -> tuple[str, str | None]:
            resume, file = chosen
            answers = self.thinking_answers(match, resume, report, drafts=True)
            return Applicant(self.applications, report).open_for_you(match, address, answers, file, self._stopping).note, match.job_id

        return self.runner.start("form", f"Your form: {match.title} at {match.company}", work, match.job_id)

    def start_due_work(self) -> None:
        """Called regularly while the app is open."""
        settings, now = self.app_settings(), datetime.now(UTC)
        if self.settings.resumes() and is_due(settings.search_every, *self.log.last("search"), now):
            self.start_search()
        started, done = self.log.last("apply")
        # A new job or a new answer starts this at once. Here it is for what is left, such as a page that did not open.
        wait = PERIODS["hour"] if started == done else RETRY_AFTER
        if not started or now - started >= wait:
            self.start_applying()
        if self.gmail.connected:
            self._read_due_email()

    def close(self) -> None:
        self._stopping.set()  # Ends any wait for you in an application form.
        self.runner.close()
        for connection in self._connections:
            connection.close()


def create_app(folder: Path | None = None, config_dir: Path = Path("config"), scheduled: bool = True) -> FastAPI:
    load_dotenv(Path(".env"))
    services = Services(folder or data_dir(), config_dir)
    scheduler = Scheduler(services.start_due_work)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        with closing(services):
            if scheduled:
                scheduler.start()
            yield
            scheduler.stop()

    app = FastAPI(title="RoleRadar", lifespan=lifespan)
    app.state.services = services
    _add_guards(app)
    _add_job_routes(app, services)
    _add_application_routes(app, services)
    _add_settings_routes(app, services)
    if FRONTEND.is_dir():
        _serve_frontend(app)
    return app


def _add_guards(app: FastAPI) -> None:
    @app.middleware("http")
    async def only_this_app(request: Request, call_next):
        """Other websites open in the same browser must not be able to read or change anything here."""
        allowed = LOCAL_HOSTS | set(filter(None, os.environ.get("ROLERADAR_ALLOWED_HOSTS", "").split(",")))
        origin = request.headers.get("origin")
        if request.url.hostname not in allowed or (origin and urlsplit(origin).hostname not in allowed):
            return JSONResponse({"detail": "This address is not allowed to use RoleRadar."}, status_code=403)
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def explain_invalid(_request: Request, error: RequestValidationError) -> JSONResponse:
        problems = []
        for item in error.errors():
            field = " ".join(str(part).replace("_", " ") for part in item["loc"][1:] if isinstance(part, str))
            problems.append(f"{field}: {item['msg'].removeprefix('Value error, ')}".strip(": "))
        return JSONResponse({"detail": "; ".join(problems)}, status_code=422)

    async def explain_known(_request: Request, error: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=409 if isinstance(error, WorkflowError) else 400)

    for kind in KNOWN_ERRORS:
        app.add_exception_handler(kind, explain_known)


def _add_job_routes(app: FastAPI, services: Services) -> None:
    @app.get("/api/jobs")
    def jobs() -> JobsView:
        preferences, resumes, autopilot = services.preferences(), services.settings.resumes(), services.autopilot()
        every, (_, searched) = services.app_settings().search_every, services.log.last("search")
        return JobsView(
            titles=preferences.titles,
            places=[city_name(place) for place in preferences.locations],
            only_places=preferences.only_places,
            has_resume=bool(resumes),
            missing_files=[r.name for r in resumes if not services.settings.resume_file(r.name)],
            your_years=autopilot.years,
            applies_alone=autopilot.on,
            applied_today=autopilot.sent_today,
            last_search=searched,
            next_search=searched + PERIODS[every] if searched and every in PERIODS else None,
            jobs=[services.row(match, preferences.locations, autopilot) for match in newest_first(services.open_jobs())],
        )

    @app.get("/api/jobs/{job_id}")
    def job(job_id: str) -> JobView:
        match = services.match(job_id)
        state = services.workflow(MockLLM()).state(match)  # Reading never calls an LLM.
        if "recommendation" not in state:
            raise HTTPException(404, "The saved details of this job are missing.")
        autopilot = services.autopilot()
        shown = {name: state[name] for name in ("details", "scores", "evidence", "recommendation", "warnings")}
        return JobView(
            match=services.row(match, services.preferences().locations, autopilot),
            application=services.applications.for_job(job_id, match.url),
            your_years=autopilot.years,
            **shown,
        )

    @app.post("/api/search", status_code=202)
    def search() -> Run:
        return services.start_search()

    @app.post("/api/jobs/{job_id}/form", status_code=202)
    def form(job_id: str) -> Run:
        """Open the filled-in form in a window on this computer, for you to send."""
        return services.start_form(services.match(job_id))

    @app.put("/api/jobs/{job_id}/answers", status_code=204)
    def answer_form(job_id: str, changed: dict[str, str]) -> None:
        """Answers to what the form of this job still needs."""
        attempt = services.autopilot().attempt(services.match(job_id))
        if attempt is None or attempt.state != "yours":
            raise HTTPException(409, "This form is open in Chrome, so answer it there." if attempt else "This job has no open questions.")
        # A text about this job is kept for this form only. Other answers help with every form that asks the same.
        texts = {question.text for question in services.unanswered(attempt) if question.kind == "long"}
        if ours := {f"{asked}|": answer.strip() for asked, answer in changed.items() if asked in texts and answer.strip()}:
            form = attempt.job_id, attempt.url
            services.applications.save_draft(*form, services.applications.draft(*form) | ours)
        others = {asked: answer for asked, answer in changed.items() if asked not in texts and answer.strip()}
        services.applications.save_answers(others)
        services.start_applying()  # An answer can be all that was missing.

    @app.post("/api/jobs/{job_id}/applied")
    def applied(job_id: str) -> Application:
        """You applied yourself."""
        match = services.match(job_id)
        if known := services.applications.for_job(job_id, match.url):
            return known
        services.applications.close_form(job_id, match.url)
        return services.applications.save(application_for(match, "you"))

    @app.post("/api/jobs/{job_id}/hide", status_code=204)
    def hide(job_id: str) -> None:
        match = services.match(job_id)
        services.applications.hide(job_id, match.url)
        services.applications.close_form(job_id, match.url)

    @app.get("/api/runs")
    def runs() -> list[Run]:
        return services.log.recent()

    @app.get("/api/runs/{run_id}")
    def run(run_id: str) -> Run:
        if found := services.log.get(run_id):
            return found
        raise HTTPException(404, "There is no such run.")


def _add_application_routes(app: FastAPI, services: Services) -> None:
    def find(application_id: str) -> Application:
        if found := services.applications.get(application_id):
            return found
        raise HTTPException(404, "There is no such application.")

    @app.get("/api/applications")
    def applications() -> list[Application]:
        return services.applications.all()

    @app.post("/api/applications", status_code=201)
    def add(new: NewApplication) -> Application:
        applied_on = min(new.applied_on or date.today(), date.today())
        return services.applications.save(
            Application(
                id=new_id(),
                title=new.title.strip(),
                company=new.company.strip(),
                url=new.url,
                state="applied",
                applied_by="you",
                applied_on=applied_on,
                updated_on=applied_on,
            )
        )

    @app.patch("/api/applications/{application_id}")
    def change(application_id: str, changed: ApplicationChange) -> Application:
        current, today = find(application_id), date.today()
        update: dict = {"follow_up_on": changed.follow_up_on}
        if changed.state != current.state:
            update |= {"state": changed.state, "updated_on": today, "note": "", "from_email": False}
            update["applied_on"] = current.applied_on or today
        return services.applications.save(current.model_copy(update=update))

    @app.delete("/api/applications/{application_id}", status_code=204)
    def delete(application_id: str) -> None:
        find(application_id)
        services.applications.delete(application_id)

    @app.post("/api/updates", status_code=202)
    def updates() -> Run:
        """Read your email now, for both kinds of news."""
        run = services.start_updates()
        if services.settings.resumes():
            services.start_alerts()
        return run

    @app.post("/api/emails", status_code=202)
    async def import_email(request: Request) -> Run:
        """Read one email you saved as a file: a job alert, or an answer to an application. It is not kept."""
        message = await _read_body(request)
        if (alerts := read_alerts([message])).jobs:
            return services.start_search(f"Read {alerts.jobs[0].source} alert", lambda: alerts)
        if update := read_update(message):

            def work(report: Report) -> tuple[str, str | None]:
                changed = record_update(update, services.applications, report)
                return "Your applications are updated." if changed else "Nothing changed. See the log.", None

            return services.runner.start("email", f"Read email from {update.company}", work)
        raise HTTPException(
            422, "Nothing was found. Choose a LinkedIn or Naukri job alert, or an email about an application, as .eml."
        )

    @app.get("/api/answers")
    def answers() -> AnswersView:
        return AnswersView(
            details=services.answers_for().details(),
            saved=services.applications.answers(),
        )

    @app.put("/api/answers")
    def save_answers(changed: dict[str, str]) -> AnswersView:
        services.applications.save_answers(changed)
        services.start_applying()  # An answer can be all that was missing.
        return answers()


def _add_settings_routes(app: FastAPI, services: Services) -> None:
    @app.get("/api/settings")
    def settings() -> SettingsView:
        resumes = services.settings.resumes()
        return SettingsView(
            settings=services.app_settings(),
            resumes=[_resume_info(resume, services) for resume in resumes],
            from_resume=from_resumes(resumes),
            llm=_provider(),
            looks_up_pay=_provider() == "anthropic" or find_claude_code() is not None,
            adzuna=adzuna_key() is not None,
        )

    @app.put("/api/settings")
    def save_settings(changed: AppSettings) -> SettingsView:
        before = services.app_settings()
        # Only your answer to the permission question changes that setting, not a page opened before it.
        services.settings.save(changed.model_copy(update={"ask_for_email": before.ask_for_email}))
        looks_for_others = (before.preferences, before.scoring, before.sources) != (
            changed.preferences, changed.scoring, changed.sources,
        )  # fmt: skip
        if looks_for_others:
            services.applications.forget_seen_alerts()
        if looks_for_others and services.settings.resumes():
            services.start_search("Find jobs for your new settings")
        return settings()

    @app.put("/api/resumes/{name}")
    async def upload_resume(name: str, request: Request) -> ResumeInfo:
        """The file is sent as the request body."""
        content = await _read_body(request)
        resume = _read_upload(Path(name).name, content)
        services.settings.save_resume(resume, content)
        services.applications.forget_seen_alerts()
        return _resume_info(resume, services)

    @app.delete("/api/resumes/{name}", status_code=204)
    def delete_resume(name: str) -> None:
        if not services.delete_resume(name):
            raise HTTPException(404, "There is no such resume.")

    # ----- Email -----

    @app.get("/api/email")
    def email() -> EmailView:
        return services.email_view()

    @app.put("/api/email/client")
    async def add_google_client(request: Request) -> EmailView:
        """The file Google gives you in the one-time setup, sent as the request body."""
        services.gmail.save_client(await _read_body(request))
        services.email_problem = None
        return services.email_view()

    @app.post("/api/email/connect")
    def connect_email(request: Request) -> SignIn:
        address = services.email_address()
        if address is None:
            raise HTTPException(409, "Your resume shows no email address. Add it in Settings, under Your details.")
        services.email_problem = None
        # Google only sends people back to this exact form of address.
        return SignIn(url=services.gmail.sign_in_url(f"http://127.0.0.1:{request.url.port or 80}", address))

    @app.post("/api/email/decline")
    def decline_email() -> EmailView:
        services.ask_for_email(False)
        return services.email_view()

    @app.post("/api/email/disconnect")
    def disconnect_email() -> Problems:
        services.ask_for_email(False)
        if services.gmail.disconnect():
            return Problems(problems=[])
        return Problems(
            problems=["Disconnected here, but Google could not be told. Remove it at myaccount.google.com/connections."]
        )

    @app.get("/", include_in_schema=False)
    def home(state: str | None = None, code: str | None = None) -> Response:
        """The home page. Google also sends you here after you sign in, with a one-use code."""
        if state is None:
            return _page()
        try:
            services.finish_email_sign_in(state, code)
        except ConfigError as error:
            services.email_problem = str(error)
            return RedirectResponse("/settings#email", 303)
        return RedirectResponse("/applications", 303)


def newest_first(matches: list[Match]) -> list[Match]:
    """By the day a job was posted, or the day its alert came. Jobs without either come last. Best first within a day."""
    return sorted(matches, key=lambda match: match.posted_on or match.emailed_on or date.min, reverse=True)


def _is_answered(question: Question, answers: Answers) -> bool:
    """The kind of question was not kept, so one that asks you to agree is also looked up as a box to tick."""
    tick = question.model_copy(update={"kind": "tick"})
    return answers.get(question) is not None or (not question.options and answers.get(tick) is not None)


def _by_detail(question: Question, answers: Answers) -> Question:
    """ "Current CTC", "Current salary (in lakhs)" and so on are one question to you."""
    detail = answers.missing_detail(question)
    if not detail and not question.options:
        detail = answers.missing_detail(question.model_copy(update={"kind": "tick"}))
    if not detail:
        return question
    return Question(text=detail, options=["Yes", "No"] if detail in YES_OR_NO else [])


def _resume_info(resume: Resume, services: Services) -> ResumeInfo:
    has_file = services.settings.resume_file(resume.name) is not None
    return ResumeInfo(name=resume.name, lines=len(resume.lines), has_file=has_file)


async def _read_body(request: Request) -> bytes:
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "The file is larger than 5 MB.")
    return bytes(body)


def _read_upload(name: str, content: bytes) -> Resume:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / f"upload{Path(name).suffix}"
        path.write_bytes(content)
        try:
            return load_resume(path).model_copy(update={"name": name})
        except KNOWN_ERRORS as error:
            raise HTTPException(422, str(error).replace(path.name, name)) from error


def _serve_frontend(app: FastAPI) -> None:
    """Serve the built React app. Unknown pages get index.html, because React handles them."""
    app.mount("/assets", StaticFiles(directory=FRONTEND / "assets"))

    @app.get("/{path:path}", include_in_schema=False)
    def page(path: str) -> FileResponse:
        if path.startswith("api/"):
            raise HTTPException(404, "There is no such endpoint.")
        return _page()


def _page() -> Response:
    if not FRONTEND.is_dir():
        raise HTTPException(404, "The web pages are not built yet. Run: npm run build")
    return FileResponse(FRONTEND / "index.html", headers={"Cache-Control": "no-cache"})
