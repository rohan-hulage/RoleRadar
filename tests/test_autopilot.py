"""Which jobs the agent applies to by itself."""

from datetime import date, timedelta

import pytest

from roleradar.applications import Application, Applications, Attempt
from roleradar.autopilot import Autopilot
from tests.test_experience_and_pay import match

TODAY = date(2026, 12, 25)


def pilot(**changes):
    normal = {
        "on": True, "min_score": 60, "per_day": 50, "years": 3.2, "applications": [], "attempts": [],
        "is_answered": lambda attempt: attempt.questions == ["Notice period?"], "form_address": lambda _: "https://form",
        "has_file": lambda _: True, "today": TODAY,
    }  # fmt: skip
    return Autopilot(**normal | changes)


def sent(company="Acme", days_ago=0, by="agent"):
    day = TODAY - timedelta(days=days_ago)
    return Application(
        id="1", title="x", company=company, state="applied", applied_by=by, applied_on=day, updated_on=day
    )


def attempt(job_id="1", **changes):
    normal = {"url": None, "company": "Acme", "state": "yours", "reason": "Because.", "tried_on": TODAY}
    return Attempt(job_id=job_id, **normal | changes)


@pytest.mark.parametrize(
    ("job", "changes", "reason"),
    [
        ({}, {}, None),
        ({"years_needed": 4}, {}, None),
        ({"years_needed": 5}, {}, "more experience"),
        ({"score": 59}, {}, "below 60"),
        ({"verdict": "not enough information"}, {}, "below 60"),
        ({"partial": True}, {}, "short extract"),
        ({}, {"form_address": lambda _: None}, "own way to apply"),
        ({}, {"has_file": lambda _: False}, "needs the file of r"),
        ({}, {"on": False}, "turned off"),
        ({}, {"attempts": [attempt("2", has_bot_check=True)]}, "bot check"),  # Another job at the same company.
        ({}, {"attempts": [attempt("2", has_bot_check=True, tried_on=TODAY - timedelta(days=31))]}, None),
        ({}, {"applications": [sent()] * 3}, "already applied to 3"),
        ({}, {"applications": [sent(by="you")] * 3}, None),
        ({}, {"attempts": [attempt()]}, "Because."),
        ({}, {"attempts": [attempt(questions=["Notice period?"])]}, None),  # Answered since.
        ({}, {"attempts": [attempt(questions=["Notice period?", "Why us?"])]}, "Because."),
        ({}, {"attempts": [attempt(questions=["Notice period?"], has_bot_check=True)]}, "Because."),
    ],
)
def test_who_applies(job, changes, reason):
    why = pilot(**changes).why_yours(match("1", **job))
    assert why is None if reason is None else reason in why


def test_the_daily_limit_stops_the_agent():
    assert pilot(per_day=2, applications=[sent("A"), sent("B")]).next_job([match("1")], set()) is None
    assert pilot(per_day=2, applications=[sent("A"), sent("B", 1)]).next_job([match("1")], set()).job_id == "1"
    assert pilot().next_job([match("1"), match("2")], {"1"}).job_id == "2"


def test_a_form_cut_off_by_a_restart_is_handled_safely(applications):
    applications.save_attempt(attempt("1", state="trying"))
    applications.save_attempt(attempt("2", state="pressed"))
    applications.close_attempts()
    [left] = applications.attempts()  # The first was not sent, so it is simply tried again.
    assert (left.job_id, left.state) == ("2", "yours") and "confirmation email" in left.reason


def test_unfinished_forms_from_an_older_version_are_not_applications(applications: Applications):
    applications._run("INSERT INTO applications VALUES ('1', ?)", ('{"id": "1", "state": "needs_you"}',))
    assert applications.all() == []
