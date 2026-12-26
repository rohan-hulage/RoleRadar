"""Every job you applied to, however it got here, and what has happened since."""

import json
import re
import uuid
from datetime import date
from typing import Literal

from pydantic import BaseModel

from roleradar.apply import NOT_SENT
from roleradar.models import FormAnswer
from roleradar.scoring import words
from roleradar.storage import Store

State = Literal["applied", "interview", "offer", "rejected"]
_PROGRESS = ["applied", "interview", "offer", "rejected"]
NOT_CONFIRMED = (
    "The agent pressed Submit, but no confirmation was seen. Look for a confirmation email before you apply again."
)
_COMPANY_ENDINGS = {"inc", "ltd", "limited", "llc", "pvt", "private", "gmbh", "corp", "corporation", "co", "the"}


class Application(BaseModel):
    id: str
    title: str | None
    company: str
    url: str | None = None
    source: str | None = None
    job_id: str | None = None
    score: float | None = None
    state: State
    applied_by: Literal["you", "agent", "email"]
    applied_on: date | None = None
    updated_on: date
    follow_up_on: date | None = None
    note: str = ""  # How it was sent, or the line of the email behind the latest status.
    from_email: bool = False  # The latest status came from an email.
    filled: dict[str, str] = {}  # What the agent put in the form.


class Attempt(BaseModel):
    """A form the agent opened but did not send, so the job is yours to finish."""

    job_id: str
    url: str | None
    company: str
    # trying: working on it now. pressed: Submit was pressed and the result is not known yet.
    state: Literal["trying", "pressed", "yours"]
    reason: str = ""
    questions: list[str] = []  # Required, and not answered by your resume or saved answers.
    options: dict[str, list[str]] = {}  # The choices of those questions that have some.
    long: list[str] = []  # Those that ask for a text about this job.
    by_you: bool = False  # You opened the form, so only you send it.
    has_bot_check: bool = False
    tried_on: date


class EmailUpdate(BaseModel):
    """What one email says about an application."""

    state: State
    company: str
    title: str | None
    quote: str
    received: date


class Applications(Store):
    schema = """
    CREATE TABLE IF NOT EXISTS applications (id TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS hidden (key TEXT PRIMARY KEY);
    CREATE TABLE IF NOT EXISTS answers (question TEXT PRIMARY KEY, answer TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS thoughts (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS seen_emails (id TEXT PRIMARY KEY);
    CREATE TABLE IF NOT EXISTS seen_alerts (id TEXT PRIMARY KEY);
    CREATE TABLE IF NOT EXISTS attempts (job_id TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS drafts (form TEXT PRIMARY KEY, value TEXT NOT NULL);
    """

    def all(self) -> list[Application]:
        # An older version also kept unfinished forms here.
        rows = self._run("SELECT value FROM applications WHERE json_extract(value, '$.state') != 'needs_you'")
        found = [Application.model_validate_json(value) for (value,) in rows]
        return sorted(found, key=lambda item: (item.applied_on or item.updated_on, item.updated_on), reverse=True)

    def get(self, wanted: str) -> Application | None:
        return next((item for item in self.all() if item.id == wanted), None)

    def for_job(self, job_id: str, url: str | None) -> Application | None:
        return next((a for a in self.all() if a.job_id == job_id or (url and a.url == url)), None)

    def save(self, application: Application) -> Application:
        self._run(
            "INSERT OR REPLACE INTO applications VALUES (?, ?)", (application.id, application.model_dump_json())
        )
        return application

    def delete(self, wanted: str) -> bool:
        return bool(self._run("DELETE FROM applications WHERE id = ? RETURNING id", (wanted,)))

    # ----- Forms the agent did not send -----

    def attempts(self) -> list[Attempt]:
        return [Attempt.model_validate_json(value) for (value,) in self._run("SELECT value FROM attempts")]

    def save_attempt(self, attempt: Attempt) -> None:
        self._run("INSERT OR REPLACE INTO attempts VALUES (?, ?)", (attempt.job_id, attempt.model_dump_json()))

    def forget_attempt(self, job_id: str) -> None:
        self._run("DELETE FROM attempts WHERE job_id = ?", (job_id,))

    def close_attempts(self) -> None:
        """Called when the app starts. Whatever was still going on then was cut off."""
        for attempt in self.attempts():
            if attempt.state == "trying" and attempt.by_you:
                self.save_attempt(attempt.model_copy(update={"state": "yours", "reason": NOT_SENT}))
            elif attempt.state == "trying":
                self.forget_attempt(attempt.job_id)
            elif attempt.state == "pressed":
                self.save_attempt(attempt.model_copy(update={"state": "yours", "reason": NOT_CONFIRMED}))

    # A form is known by its link, because the ID of a job changes with the text of its posting.

    def draft(self, job_id: str, url: str | None) -> dict[str, str]:
        """What you typed in a form that is not sent yet, by "question|name on the form"."""
        rows = self._run("SELECT value FROM drafts WHERE form = ?", (url or job_id,))
        return json.loads(rows[0][0]) if rows else {}

    def save_draft(self, job_id: str, url: str | None, typed: dict[str, str]) -> None:
        self._run("INSERT OR REPLACE INTO drafts VALUES (?, ?)", (url or job_id, json.dumps(typed)))

    def close_form(self, job_id: str, url: str | None) -> None:
        """You applied, or do not want this job."""
        self.forget_attempt(job_id)
        self._run("DELETE FROM drafts WHERE form = ?", (url or job_id,))

    # ----- Jobs you are not interested in -----

    def hide(self, job_id: str, url: str | None) -> None:
        """Remembered by link as well, because the text of a posting can change."""
        for key in filter(None, (job_id, url)):
            self._run("INSERT OR IGNORE INTO hidden VALUES (?)", (key,))

    def hidden(self) -> set[str]:
        return {key for (key,) in self._run("SELECT key FROM hidden")}

    # ----- Answers for application forms -----

    def answers(self) -> dict[str, str]:
        return dict(self._run("SELECT question, answer FROM answers"))

    def save_answers(self, answers: dict[str, str]) -> None:
        """A blank answer removes the saved one."""
        for question, answer in answers.items():
            self._run("DELETE FROM answers WHERE question = ?", (question,))
            if answer.strip():
                self._run("INSERT INTO answers VALUES (?, ?)", (question, answer.strip()))

    # ----- Claude's checked answers, kept so that each question is thought about once -----

    def thought(self, key: str) -> FormAnswer | None:
        rows = self._run("SELECT value FROM thoughts WHERE key = ?", (key,))
        return FormAnswer.model_validate_json(rows[0][0]) if rows else None

    def remember_thought(self, key: str, answer: FormAnswer) -> None:
        self._run("INSERT OR REPLACE INTO thoughts VALUES (?, ?)", (key, answer.model_dump_json()))

    def forget_thoughts(self) -> None:
        """They quote the resume, so they go when it is removed."""
        self._run("DELETE FROM thoughts")

    # ----- Job alert emails -----
    # Kept apart from the emails read for updates, because one email can be read for both.

    def seen_alerts(self) -> set[str]:
        return {email_id for (email_id,) in self._run("SELECT id FROM seen_alerts")}

    def mark_alerts_seen(self, email_ids: list[str]) -> None:
        for email_id in email_ids:
            self._run("INSERT OR IGNORE INTO seen_alerts VALUES (?)", (email_id,))

    def forget_seen_alerts(self) -> None:
        """You want other jobs now, so recent alerts are worth reading again."""
        self._run("DELETE FROM seen_alerts")

    # ----- Updates from email -----

    def seen_emails(self) -> set[str]:
        return {email_id for (email_id,) in self._run("SELECT id FROM seen_emails")}

    def mark_seen(self, email_id: str) -> None:
        self._run("INSERT OR IGNORE INTO seen_emails VALUES (?)", (email_id,))

    def apply_update(self, update: EmailUpdate) -> tuple[Application | None, str]:
        """Update the application the email is about. Returns it, with what happened."""
        role = f"{update.title or 'a role'} at {update.company}"
        same = [a for a in self.all() if same_company(a.company, update.company)]
        if update.title:
            exact = [a for a in same if a.title and _similar(a.title, update.title)]
            # An application whose title is not known could be this one.
            same = exact or [a for a in same if a.title is None]
        if not same:
            new = Application(
                id=new_id(),
                title=update.title,
                company=update.company,
                state=update.state,
                applied_by="email",
                applied_on=update.received if update.state == "applied" else None,
                updated_on=update.received,
                note=update.quote,
                from_email=True,
            )
            return self.save(new), f"Added {role}: {update.state}."
        if len(same) > 1:
            if update.state == "applied":
                return None, f"Already listed: {role}."
            return None, f"{update.company} wrote '{update.quote}', but you have {len(same)} applications there. Check it."
        [current] = same
        if update.state == current.state == "interview" and update.received >= current.updated_on:
            changes = {"updated_on": update.received, "note": update.quote, "from_email": True}
            return self.save(current.model_copy(update=changes)), f"New interview email for {role}."
        later = _PROGRESS.index(update.state) > _PROGRESS.index(current.state)
        if not later or update.received < (current.applied_on or update.received) or current.state == "rejected":
            return None, f"Nothing new for {role}."
        changes = {"state": update.state, "updated_on": update.received, "note": update.quote, "from_email": True}
        changes |= {"title": current.title or update.title}
        changes |= {"applied_on": current.applied_on or (update.received if update.state == "applied" else None)}
        return self.save(current.model_copy(update=changes)), f"{role} is now: {update.state}."


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def same_company(one: str, other: str) -> bool:
    first, second = "".join(_company_words(one)), "".join(_company_words(other))  # "Bluefinch" is "Blue Finch".
    return bool(first) and first == second


def _company_words(name: str) -> list[str]:
    return [word for word in re.findall(r"\w+", name.lower()) if word not in _COMPANY_ENDINGS]


def _similar(one: str, other: str) -> bool:
    first, second = words(one), words(other)
    return bool(first and second) and (first <= second or second <= first)


def answer_for(question: str, answers: dict[str, str]) -> str | None:
    """Your saved answer to the same question, ignoring case, spacing and the required mark."""
    return next((answer for asked, answer in answers.items() if _plain(asked) == _plain(question)), None)


def _plain(question: str) -> str:
    return " ".join(re.findall(r"\w+", question.lower()))

