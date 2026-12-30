"""The email agent. It only reads your email.

News about your applications it handles itself. The jobs in job alerts it gives to the job agent, which scores them.
Each agent has its own queue and schedule, so a long search does not hold up your email, and the other way round.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from roleradar.activity import NO_NEW_ALERTS, RunLog, Runner
from roleradar.applicant import details_from
from roleradar.applications import Applications, EmailUpdate
from roleradar.mail import Gmail, read_alerts, read_update
from roleradar.models import RawJob, Run
from roleradar.schedule import PERIODS, is_due
from roleradar.settings import SettingsStore
from roleradar.sources.http import SourceError
from roleradar.workflow import Report, WorkflowError

SCORING = "alert jobs"  # The kind of run in which the job agent scores the jobs it was given.


class EmailView(BaseModel):
    state: Literal["not set up", "ready", "connected"]
    address: str | None  # The inbox that is read, or the one the agent asks for.
    ask: bool  # Your permission is needed, and you have not said "Not now".
    problem: str | None
    alerts_every: str  # hour, day, week or never
    last_alerts: datetime | None  # When job alert emails were last read.
    last_checked: datetime | None  # When news about your applications was last read.
    next_check: datetime | None


class EmailAgent:
    def __init__(
        self,
        gmail: Gmail,
        settings: SettingsStore,
        config_dir: Path,
        applications: Applications,
        log: RunLog,
        runner: Runner,
        score: Callable[[list[RawJob], Callable[[], None]], None],
    ) -> None:
        """`score` gives jobs to the job agent, which calls back once it has scored them all."""
        self.gmail = gmail
        self.problem: str | None = None  # Why there is no permission: a failed sign-in, or Google ended it.
        self._settings, self._config_dir, self._applications = settings, config_dir, applications
        self._log, self._runner, self._score = log, runner, score

    # ----- Your permission -----

    def address(self) -> str | None:
        """The address your applications are sent with: the one in your resume, unless you changed it."""
        resumes = self._settings.resumes()
        details = details_from(resumes[0]) if resumes else {}
        return self._applications.answers().get("Email") or details.get("Email")

    def view(self) -> EmailView:
        settings, connected = self._settings.load(self._config_dir), self.gmail.connected
        address = self.gmail.address or self.address()
        _, checked = self._log.last("updates")
        weekly = connected and settings.updates_every == "week"
        return EmailView(
            state="connected" if connected else "ready" if self.gmail.configured else "not set up",
            address=address,
            # A new person is not asked before the one-time setup, which is in Settings.
            ask=settings.ask_for_email and self.gmail.configured and not connected and address is not None,
            problem=self.problem,
            alerts_every=settings.alerts_every,
            last_alerts=self._log.last("alerts")[1],
            last_checked=checked,
            next_check=checked + PERIODS["week"] if weekly and checked else None,
        )

    def ask(self, ask: bool) -> None:
        settings = self._settings.load(self._config_dir)
        self._settings.save(settings.model_copy(update={"ask_for_email": ask}))

    def finish_sign_in(self, state: str, code: str | None) -> None:
        self.gmail.finish_sign_in(state, code)
        self.problem = None
        self.ask(True)  # So that you are asked again if Google ends the permission.
        self.start_due_work(after_failure=True)

    # ----- Work -----

    def start_due_work(self, after_failure: bool = False) -> None:
        """Called regularly while the app is open. Each kind of email has its own schedule."""
        if not self.gmail.connected:
            return
        settings, now = self._settings.load(self._config_dir), datetime.now(UTC)

        def due(every: str, kind: str) -> bool:
            started, done = self._log.last(kind)
            return is_due(every, None if after_failure else started, done, now)

        if due(settings.updates_every, "updates"):
            self.start_updates()
        if self._settings.resumes() and due(settings.alerts_every, "alerts"):
            self.start_alerts()

    def start_updates(self) -> Run:
        """Read news about your applications. Job alert emails have their own run."""
        if not self.gmail.connected:
            raise WorkflowError("Allow the agent to read your email first, in Settings.")

        def work(report: Report) -> tuple[str, str | None]:
            read = changed = 0
            with self._inbox():
                for email_id, message in self.gmail.updates(self._applications.seen_emails()):
                    read += 1
                    if update := read_update(message):
                        changed += self._record(update, report)
                    self._applications.mark_seen(email_id)
            return f"Read {read} new emails and updated {changed} applications.", None

        return self._runner.start("updates", "Check email for updates", work)

    def start_alerts(self) -> Run:
        """Read new job alert emails. No other email is opened."""

        def work(report: Report) -> tuple[str, str | None]:
            if any(run.kind == SCORING for run in self._log.active()):
                return "The job agent is still scoring the jobs from the last alerts.", None
            with self._inbox():
                emails = list(self.gmail.alerts(self._applications.seen_alerts()))
            if not emails:
                return NO_NEW_ALERTS, None
            alerts = read_alerts([message for _, message in emails if message])
            for problem in alerts.problems:
                report("read job alerts", problem, None)
            opened = f"Read {len(emails)} new email{'' if len(emails) == 1 else 's'} from job sites."

            def close_emails() -> None:
                self._applications.mark_alerts_seen([email_id for email_id, _ in emails])

            if not alerts.jobs:
                close_emails()
                return f"{opened} {'It' if len(emails) == 1 else 'They'} had no jobs that can be used.", None
            self._score(alerts.jobs, close_emails)  # Until all are scored, the emails count as new. So no job is lost.
            return f"{opened} Gave {len(alerts.jobs)} job{'' if len(alerts.jobs) == 1 else 's'} to the job agent.", None

        return self._runner.start("alerts", "Read job alerts from your email", work)

    def start_file(self, update: EmailUpdate) -> Run:
        """News from one email that you saved as a file."""

        def work(report: Report) -> tuple[str, str | None]:
            changed = self._record(update, report)
            return "Your applications are updated." if changed else "Nothing changed. See the log.", None

        return self._runner.start("email", f"Read email from {update.company}", work)

    def _record(self, update: EmailUpdate, report: Report) -> bool:
        application, what = self._applications.apply_update(update)
        report("read email", what, update.title)
        return application is not None

    @contextmanager
    def _inbox(self) -> Iterator[None]:
        """Remembers why, if Google has ended the permission."""
        connected = self.gmail.connected
        try:
            yield
        except SourceError as error:
            if connected and not self.gmail.connected:
                self.problem = str(error)
            raise
