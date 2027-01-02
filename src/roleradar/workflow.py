"""The job agent's work: find and score jobs, look up what they pay, and apply."""

import re
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from pydantic import BaseModel

from roleradar.applicant import Answers
from roleradar.applications import (
    NOT_CONFIRMED,
    Application,
    Applications,
    Attempt,
    new_id,
)
from roleradar.apply import (
    NOT_SENT,
    ApplyError,
    ChromeMissing,
    Outcome,
    PageDidNotOpen,
    apply_alone,
    open_for_you,
)
from roleradar.config import ConfigError
from roleradar.graph import build_intake_graph, build_job_graph, inputs_id, match_from
from roleradar.intake import MAX_AGE_DAYS, clean_url, job_id
from roleradar.llm import LLM, LLMError, PayFinder
from roleradar.matches import Matches
from roleradar.models import JobState, Match, Preferences, RawJob, SourcesConfig
from roleradar.pay import PayReports
from roleradar.resume import ResumeError
from roleradar.screen import ScreenError, Screens
from roleradar.sources import Collected, collect_jobs
from roleradar.sources.finder import COMPANY_LISTS, companies_in, company_dates
from roleradar.sources.http import SourceError

MAX_FAILURES_IN_A_ROW = 3
OPEN_IN_CHROME = "The form is open in Chrome. What you type there is saved."
_LEFT = {"questions", "options", "long"}  # What a form still needs.

# Called after each step with the step name, what happened, and the job title if there is one.
Report = Callable[[str, str, str | None], None]


class WorkflowError(Exception):
    """The request does not fit the current state of things. The message is safe to show."""


SEARCHES_AT_ONCE = 3  # Salaries looked up at the same time.
KNOWN_ERRORS = (WorkflowError, LLMError, ConfigError, ResumeError, SourceError, ApplyError, ScreenError)


class SearchSummary(BaseModel):
    found: int
    skipped: int
    too_old: int
    unsuitable: int
    too_senior: int
    to_score: int
    left_for_later: int
    scored: int = 0
    closed: int = 0
    companies: set[str] = set()  # Their own job lists may not be known yet.
    failures: list[str] = []
    problems: list[str] = []

    def describe(self) -> str:
        parts = [
            f"Looked at {self.found} jobs and added {self.scored} for you.",
            f"{self.unsuitable} have other titles or places, and {self.skipped} were already seen, repeated or expired.",
            f"{self.too_old} were posted more than {MAX_AGE_DAYS} days ago." if self.too_old else "",
            f"{self.too_senior} are for another level of experience." if self.too_senior else "",
            f"{self.left_for_later} more fit and are left for the next search." if self.left_for_later else "",
            f"Took {self.closed} off your list, because {'it has' if self.closed == 1 else 'they have'} closed." if self.closed else "",
            *self.failures,
        ]
        return " ".join(filter(None, parts))


# ---------- Finding and scoring jobs ----------


class Workflow:
    def __init__(self, matches: Matches, applications: Applications, checkpointer: SqliteSaver, llm: LLM) -> None:
        self._matches = matches
        self._applications = applications
        self._today = date.today()
        self._llm = llm
        self._graph = build_job_graph(llm, checkpointer, self._today)

    def search(
        self, find: Callable[[], Collected], limit: int, inputs: JobState, report: Report, on_list: set[str] | None = None
    ) -> SearchSummary:
        """Find jobs and score the ones that may suit you.

        `on_list` has the IDs of the jobs you see now. Give it if `find` asks every source, to take closed ones off.
        """
        intake = build_intake_graph(find, inputs["preferences"], limit, self._today, known=self._why_known(inputs))
        result = _run_intake(intake, report)
        summary = SearchSummary(
            found=len(result["collected"]),
            skipped=len(result["skipped"]),
            too_old=result["too_old"],
            unsuitable=result["unsuitable"],
            too_senior=result["too_senior"],
            to_score=len(result["new_jobs"]),
            left_for_later=result["left_for_later"],
            problems=result["problems"],
            companies=companies_in(result["collected"], inputs["preferences"].locations),
            closed=0 if on_list is None else self.remove_closed(result["collected"], on_list, report),
        )
        failed_in_a_row = 0
        for job in result["new_jobs"]:
            try:
                self.score(job, inputs, report)
            except LLMError as error:
                failed_in_a_row += 1
                summary.failures.append(f"Could not score {job.title or 'a job'}: {error}")
                report("extract", summary.failures[-1], job.title)
                if failed_in_a_row == MAX_FAILURES_IN_A_ROW:
                    summary.failures.append("Stopped, because the LLM keeps failing. The rest will be tried next time.")
                    break
            else:
                failed_in_a_row = 0
                summary.scored += 1
        if on_list is not None:
            self.use_company_dates(result["collected"])
        return summary

    def use_company_dates(self, found: list[RawJob]) -> None:
        """An alert email does not say when a job was posted, and a job board may post an old one again.

        If the company's own list has the same job, its date counts. So a job that is too old does not come back that way.
        """
        dates = company_dates(found)
        for match in self._matches.all():
            posted = dates.get(role_key(match.title, match.company))
            if match.source not in COMPANY_LISTS and posted and (match.posted_on is None or posted < match.posted_on):
                self._matches.save(match.model_copy(update={"posted_on": posted}))

    def remove_closed(self, found: list[RawJob], on_list: set[str], report: Report) -> int:
        """Take jobs off your list that their company no longer lists. `found` is what every source gave just now.

        A list that could not be read has no jobs here, so nothing is removed because of it. A job from an alert email,
        such as LinkedIn's, is compared by title if the company's own list was read. Foundit's index has every job of the last
        weeks. The other job boards are not compared, because they still give the job themselves.
        """
        index = {job.url for job in found if job.source == "Foundit"}
        links: dict[tuple[str, str], set[str | None]] = {}
        titles: dict[str, list[set[str]]] = {}
        for job in found:
            if job.source in COMPANY_LISTS and job.company:
                links.setdefault((job.source, job.company), set()).add(job.url)
                titles.setdefault(job.company.lower(), []).append(title_words(job.title or ""))
        already, removed = self._matches.closed(), 0
        for match in self._matches.all():
            if match.source in COMPANY_LISTS:
                listed = links.get((match.source, match.company))
                is_open = None if listed is None else match.url in listed
            elif match.source == "Foundit" and not match.emailed_on:
                is_open = match.url in index if index else None
            else:  # The same title, or one that says more, may be the same job.
                listed = titles.get(match.company.lower()) if match.partial else None
                is_open = None if listed is None else any(title_words(match.title) <= title for title in listed)
            is_closed = bool(already & {match.job_id, match.url})
            if is_open and is_closed:
                self._matches.reopen(match)
            elif is_open is False and not is_closed:
                self._matches.close(match)
                if match.job_id in on_list:  # Not one that you applied to or hid.
                    removed += 1
                    why = "It has left Foundit or is over 3 weeks old" if match.source == "Foundit" else f"{match.company} no longer lists it"
                    report("check for closed jobs", f"{why}, so it is off your list.", match.title)
        return removed

    def score(self, job: RawJob, inputs: JobState, report: Report) -> Match:
        state: JobState = {"job_id": job_id(job), "job": job, **inputs}
        scored_with = inputs_id(inputs, self._llm.name)
        config = _thread(state["job_id"], scored_with)
        saved = self._graph.get_state(config)
        if saved.next or not saved.values:
            # None continues a run that stopped part-way. Finished steps are not repeated.
            self._stream(None if saved.next else state, config, report)
        match = match_from(self._graph.get_state(config).values, scored_with, self._today)
        self._matches.save(match)
        return match

    def state(self, match: Match) -> JobState:
        return self._graph.get_state(_thread(match.job_id, match.inputs_id)).values

    def _why_known(self, inputs: JobState) -> Callable[[RawJob], str | None]:
        scored = self._matches.scored_with(inputs_id(inputs, self._llm.name))
        hidden = self._applications.hidden()
        applied = applied_keys(self._applications.all())

        def why(job: RawJob) -> str | None:
            keys = {job_id(job), job.url}
            if applied & (keys | {role_key(job.title, job.company)}):
                return "you already applied"
            return "you are not interested" if hidden & keys else "already scored" if scored & keys else None

        return why

    def _stream(self, given: JobState | None, config: dict, report: Report) -> None:
        # Progress is saved to disk in the background, so follow the stream rather than reading it back.
        state = dict(given or self._graph.get_state(config).values)
        for update in self._graph.stream(given, config, stream_mode="updates"):
            for step, changes in update.items():
                state |= changes
                title = state["job"].title or state["details"].title or "Untitled role"
                report(step, _describe(step, changes, state), title)


def applied_keys(applications: list[Application]) -> set:
    """Everything that identifies the jobs you applied to: ID, link, and title with company."""
    keys = {key for a in applications for key in (a.job_id, clean_url(a.url), role_key(a.title, a.company))}
    return keys - {None}


def role_key(title: str | None, company: str | None) -> tuple[str, str] | None:
    return (title.strip().lower(), company.strip().lower()) if title and company else None


def title_words(title: str) -> set[str]:
    words = re.findall(r"[a-z0-9+#]+", title.lower())
    return {_SHORT.get(word, word) for word in words}


_SHORT = {"sr": "senior", "jr": "junior", "engg": "engineer"}


def find_jobs(sources: SourcesConfig, preferences: Preferences, folder: Path) -> Collected:
    """Every source except your email, which is read in its own run."""
    return collect_jobs(sources, folder / "cache", preferences)


# ---------- What jobs pay ----------


def look_up_pay(
    jobs: list[Match], reports: PayReports, finder: PayFinder, today: date, stop: threading.Event, report: Report
) -> int:
    """Search the web for the pay of each role. Returns how many were found."""
    failed = threading.Event()

    def look_up(job: Match) -> bool:
        if stop.is_set() or failed.is_set():
            return False
        try:
            result = finder.find_pay(job, today)
        except LLMError as error:
            if not failed.is_set():
                failed.set()  # The next one would fail too. The rest are looked up after the next search.
                report("look up salary", f"Stopped. {error}", job.title)
            return False
        reports.save(job, result)
        report("look up salary", result.amount or "No source reports it.", f"{job.title} at {job.company}")
        return result.amount is not None

    with ThreadPoolExecutor(max_workers=SEARCHES_AT_ONCE) as pool:
        return sum(pool.map(look_up, jobs))


# ---------- Applying ----------


class Applicant:
    """Applies to one job at a time, and records how each went."""

    def __init__(self, applications: Applications, report: Report) -> None:
        self._applications, self._report = applications, report

    def apply_alone(self, match: Match, address: str, answers: Answers, file: Path) -> Outcome:
        """The agent sends it, or leaves it to you with the reason. Never tried twice after pressing Submit."""
        attempt = self._begin(match)

        def before_submit() -> None:
            self._applications.save_attempt(attempt.model_copy(update={"state": "pressed"}))

        try:
            outcome = apply_alone(address, answers, file, self._step(match), before_submit)
        except (ChromeMissing, PageDidNotOpen):
            self._applications.forget_attempt(match.job_id)  # Nothing was sent, so it can be tried later.
            raise
        except ApplyError as error:
            pressed = any(a.job_id == match.job_id and a.state == "pressed" for a in self._applications.attempts())
            outcome = Outcome(pressed_submit=pressed, note=str(error))
        if outcome.pressed_submit and not outcome.submitted:
            outcome = outcome.model_copy(update={"note": NOT_CONFIRMED})
        self._finish(match, attempt, outcome, "agent")
        return outcome

    def open_for_you(self, match: Match, address: str, answers: Answers, file: Path, stop: threading.Event, screens: Screens) -> Outcome:
        """Fill in the form in a window, for you to check and send.

        What you type is saved as you go, and filled in again if you open the form later. Once you have sent it, your
        answers are also kept for the next form.
        """
        earlier = next((a for a in self._applications.attempts() if a.job_id == match.job_id or (a.url and a.url == match.url)), None)
        known = earlier.model_dump(include={*_LEFT, "has_bot_check"}) if earlier else {}
        attempt = self._begin(match, by_you=True, reason=OPEN_IN_CHROME, **known)

        def keep(typed: dict[str, str], left: Outcome) -> None:
            nonlocal attempt
            attempt = attempt.model_copy(update=left.model_dump(include=_LEFT))
            self._applications.save_draft(match.job_id, match.url, typed)
            self._applications.save_attempt(attempt)

        try:
            typed = self._applications.draft(match.job_id, match.url)
            with screens.open(match.job_id) as screen:
                place = {"display": screen.display} if screen else {}
                stop = screen.closed if screen else stop
                outcome = open_for_you(address, answers, file, self._step(match), stop, typed=typed, keep=keep, **place)
        except (ApplyError, ScreenError) as error:
            outcome = Outcome(note=str(error), **attempt.model_dump(include=_LEFT))
        except Exception:
            self._applications.save_attempt(attempt.model_copy(update={"state": "yours", "reason": NOT_SENT}))
            raise
        self._finish(match, attempt, outcome, "you")
        if learned := answers.to_keep(outcome.learned):
            self._applications.save_answers(learned)
            self._report("remember", f"Your answers are kept for the next form: {', '.join(learned)}.", match.title)
        return outcome

    def _begin(self, match: Match, **known) -> Attempt:
        attempt = Attempt(
            job_id=match.job_id, url=match.url, company=match.company, state="trying", tried_on=date.today(), **known
        )
        self._applications.save_attempt(attempt)
        return attempt

    def _finish(self, match: Match, attempt: Attempt, outcome: Outcome, sent_by: str) -> None:
        self._report("result", outcome.note, match.title)
        # You may have marked it as applied, or as not for you, while the form was open. That is kept.
        applied = self._applications.for_job(match.job_id, match.url) is not None
        if outcome.submitted and not applied:
            self._applications.save(application_for(match, sent_by, outcome.note, outcome.filled))
        if outcome.submitted or applied or self._applications.hidden() & {match.job_id, match.url}:
            self._applications.close_form(match.job_id, match.url)
        else:
            result = {"state": "yours", "reason": outcome.note, "has_bot_check": outcome.has_bot_check or attempt.has_bot_check}
            self._applications.save_attempt(attempt.model_copy(update=result | outcome.model_dump(include=_LEFT)))

    def _step(self, match: Match) -> Callable[[str, str], None]:
        return lambda step, detail: self._report(step, detail, match.title)


def application_for(match: Match, sent_by: str, note: str = "", filled: dict[str, str] | None = None) -> Application:
    """A new application, sent today."""
    today = date.today()
    shared = match.model_dump(include={"title", "company", "url", "source", "job_id", "score"})
    return Application(
        id=new_id(), state="applied", applied_by=sent_by, applied_on=today, updated_on=today, note=note,
        filled=filled or {}, **shared,
    )  # fmt: skip


# ---------- Words for the activity screen ----------


def _thread(job: str, scored_with: str) -> dict:
    """The same job, resumes and settings continue the same saved run."""
    return {"configurable": {"thread_id": f"{job}-{scored_with}"}}


def _run_intake(graph, report: Report) -> dict:
    result: dict = {}
    for update in graph.stream({"collected": []}, stream_mode="updates"):
        for step, changes in update.items():
            result |= changes
            report(step, _describe_intake(step, changes), None)
            for problem in changes.get("problems", []):
                report(step, f"Source problem. {problem}", None)
    return result


def _describe_intake(step: str, changes: dict) -> str:
    if step == "collect":
        return f"Found {len(changes['collected'])} jobs."
    if step == "remove_duplicates_and_expired":
        old = f" {changes['too_old']} were posted more than {MAX_AGE_DAYS} days ago." if changes["too_old"] else ""
        return f"Kept {len(changes['new_jobs'])} and skipped {len(changes['skipped'])}.{old}"
    return (
        f"Chose {len(changes['new_jobs'])} to score. {changes['unsuitable']} have other titles or places, "
        f"{changes['too_senior']} are for another level of experience, and "
        f"{changes['left_for_later']} are left for the next search."
    )


def _describe(step: str, changes: dict, state: JobState) -> str:
    if step == "extract":
        details, warnings = changes["details"], len(changes["warnings"])
        return f"Read {len(details.requirements)} requirements." + (f" {warnings} warnings." if warnings else "")
    if step == "find_evidence":
        best = max(sum(bool(m.evidence) for m in entry.matches) for entry in changes["evidence"])
        return f"Your resume shows {best} of {len(state['details'].requirements)}."
    if step == "score":
        best_card = max(changes["scores"], key=lambda card: card.score)
        return f"{best_card.score:g} out of 100: {best_card.verdict}."
    return f"Best resume: {changes['recommendation'].resume_name}."
