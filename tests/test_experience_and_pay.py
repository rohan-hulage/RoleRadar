"""What the job asks for and what it pays, as shown on a job card."""

import sqlite3
from contextlib import closing
from datetime import date

import pytest

from roleradar.experience import years_asked, years_needed
from roleradar.intake import wrong_level
from roleradar.matches import Matches
from roleradar.models import JobDetails, Match, Preferences, RawJob
from roleradar.pay import PayReport, PayReports, plain_title, stated_pay

TODAY = date(2026, 12, 25)


@pytest.mark.parametrize(
    ("text", "shown", "minimum"),
    [
        ("5-8 years of professional experience", "5–8 years", 5),
        ("- 8+ years in Java\n- 2+ years with CI", "8+ years", 8),
        ("At least 6 years of development", "6+ years", 6),
        ("Minimum five (5) years' experience", "5+ years", 5),
        ("Experience: 0 to 2 yrs", "0–2 years", 0),
        ("8-10+ years of industry experience", "8–10+ years", 8),
        ("1 year of testing", "1 year", 1),
        ("10+ years in business development", "10+ years", 10),
        ("3+ years of Go\n- 10+ years preferred", "3+ years", 3),
    ],
)
def test_the_experience_asked_for_is_read(text, shown, minimum):
    asked = years_asked(text)
    assert (asked.text, asked.minimum) == (shown, minimum)


@pytest.mark.parametrize(
    "text",
    [
        "We were the first to IPO in over 20 years.", "Our user base has grown 4x in the last 2 years.",
        "Founded 15 years ago.", "A 4-year vesting plan, 1 year cliff.", "We have been in business 12 years.",
        "Over the past 5 years, we grew.", "Strong Python.", "A 35 year old company",
    ],
)  # fmt: skip
def test_other_years_are_not_experience(text):
    assert years_asked(text) is None


def test_jobs_for_another_level_are_left_out():
    def wrong(title, text="Go", years=2.8):
        return wrong_level(RawJob(title=title, text=text), Preferences(years=years))

    assert wrong("Engineer", "4+ years of Go") and not wrong("Engineer", "3+ years of Go")
    assert wrong("Staff Engineer") and wrong("Senior Engineer") and not wrong("Senior Engineer", "3+ years of Go")
    assert not wrong("Engineer", "12+ years of Go", years=None)  # Your resume has no dates.
    assert wrong("Cloud Intern") and not wrong("Cloud Intern", years=0.5)
    assert years_needed("Engineer", None) is None


@pytest.mark.parametrize(
    ("low", "high", "currency", "period", "shown"),
    [
        (2_500_000, 4_000_000, "INR", "year", "₹25–40 lakh a year"),
        (100_000, None, "INR", "month", "₹12 lakh a year"),
        (120_000, 150_000, "USD", "year", "$120,000–150,000 a year"),
        (500, None, "USD", "year", None),  # Not a salary.
        (120_000, None, "USD", None, None), (None, None, "INR", "year", None),
    ],
)  # fmt: skip
def test_stated_pay_is_shown_only_when_complete(low, high, currency, period, shown):
    details = JobDetails(salary_min=low, salary_max=high, salary_currency=currency, salary_period=period)
    assert stated_pay(details) == shown


def match(ident, title="Staff Engineer", company="Acme", **changes):
    shared = {"inputs_id": "i", "url": None, "source": "Lever", "score": 80, "verdict": "v", "resume_name": "r"}
    return Match(job_id=ident, title=title, company=company, found_on=TODAY, **shared | changes)


def test_the_same_role_is_looked_up_once():
    assert plain_title("Staff Software Engineer, Identity (Go)") == "Staff Software Engineer"
    assert plain_title("Software Engineer (CPD) - Winter Intern") == "Software Engineer Intern"
    assert plain_title("Lead Software Engineer (10+ years)_ROR - #12000") == "Lead Software Engineer"
    assert plain_title("REMOTE (INDIA): AI Engineer") == "AI Engineer"
    with closing(sqlite3.connect(":memory:", check_same_thread=False)) as connection:
        reports = PayReports(connection)
        jobs = [match("1"), match("2", "Staff Engineer - Search"), match("3", salary="₹20 lakh a year"), match("4", "SRE")]
        assert [job.job_id for job in reports.missing(jobs, TODAY, 9)] == ["1", "4"]
        reports.save(jobs[0], PayReport(looked_on=TODAY))  # Nothing found is remembered too.
        assert [job.job_id for job in reports.missing(jobs, TODAY, 9)] == ["4"]
        assert reports.find(jobs[1], date(2027, 3, 1)) is None


def test_jobs_saved_by_an_older_version_wait_for_the_next_search():
    with closing(sqlite3.connect(":memory:", check_same_thread=False)) as connection:
        old = "job_id inputs_id title company url source score verdict resume_name gaps matched place found_on partial"
        connection.execute(f"CREATE TABLE matches ({', '.join(old.split())}, PRIMARY KEY (job_id))")
        row = ("1", "i", "Engineer", "Acme", None, "Lever", 80, "v", "r", "[]", "[]", None, "2026-12-25", 0)
        connection.execute(f"INSERT INTO matches VALUES ({', '.join('?' * 14)})", row)
        store = Matches(connection)
        assert store.all() == [] and store.find("1").version == 1
        store.save(match("1"))
        assert [job.job_id for job in store.all()] == ["1"]
