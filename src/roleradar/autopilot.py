"""Decides which jobs the agent applies to by itself. For the others it says why they are yours."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta

from roleradar.applications import Application, Attempt
from roleradar.models import Match

RECENT = timedelta(days=30)
MAX_PER_COMPANY = 3  # In 30 days. Many applications to one company at once can count against you.
YEARS_MARGIN = 1  # You may be this many years short of what the job asks for.


@dataclass
class Autopilot:
    """A snapshot of everything the decision needs."""

    on: bool
    min_score: float
    per_day: int
    years: float | None  # Your experience, from your resume.
    applications: list[Application]
    attempts: list[Attempt]
    is_answered: Callable[[Attempt], bool]  # Whether every question that stopped the agent has an answer now.
    form_address: Callable[[Match], str | None]
    has_file: Callable[[Match], bool]  # Whether the file of the resume chosen for this job was kept.
    today: date

    def __post_init__(self) -> None:
        self._by_job = {key: a for a in self.attempts for key in (a.job_id, a.url) if key}
        # One company uses the same kind of form for all its jobs, so it is opened only once a month.
        self._bot_checks = {a.company for a in self.attempts if a.has_bot_check and self.today - a.tried_on < RECENT}
        sent = [a for a in self.applications if a.applied_by == "agent" and a.applied_on]
        self.sent_today = sum(a.applied_on == self.today for a in sent)
        self._sent_lately = [a.company for a in sent if self.today - a.applied_on < RECENT]

    def is_trying(self, match: Match) -> bool:
        attempt = self.attempt(match)
        return attempt is not None and attempt.state != "yours"

    def why_yours(self, match: Match) -> str | None:
        """None if the agent will apply."""
        attempt = self.attempt(match)
        if attempt and not self._can_try_again(attempt):
            return attempt.reason
        if match.partial:
            return f"{match.source} gave only a short extract. Check that the job is still open, and read it before you apply."
        if self.form_address(match) is None:
            return "This site has its own way to apply, which the agent cannot use."
        if self.years is not None and match.years_needed is not None and match.years_needed > self.years + YEARS_MARGIN:
            return "It asks for more experience than you have, so applying is your choice."
        if match.score < self.min_score or match.verdict == "not enough information":
            return f"The score is below {self.min_score:g}, so applying is your choice."
        if match.company in self._bot_checks:
            return "The form has a bot check, so only you can send it."
        if self._sent_lately.count(match.company) >= MAX_PER_COMPANY:
            return f"The agent already applied to {MAX_PER_COMPANY} jobs at {match.company} in the last 30 days."
        if not self.has_file(match):
            return f"The agent needs the file of {match.resume_name}. Add it again in Settings."
        return None if self.on else "Applying by itself is turned off in Settings."

    def next_job(self, matches: list[Match], skip: set[str]) -> Match | None:
        if self.sent_today >= self.per_day:
            return None
        return next((m for m in matches if m.job_id not in skip and self.why_yours(m) is None), None)

    def attempt(self, match: Match) -> Attempt | None:
        return self._by_job.get(match.job_id) or self._by_job.get(match.url or "")

    def _can_try_again(self, attempt: Attempt) -> bool:
        """Once you have answered everything that stopped the agent. A form that you opened is never sent without you."""
        open_again = attempt.state == "yours" and bool(attempt.questions) and not (attempt.has_bot_check or attempt.by_you)
        return open_again and self.is_answered(attempt)
