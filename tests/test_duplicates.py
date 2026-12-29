from datetime import timedelta

import pytest

from roleradar.graph import build_intake_graph
from roleradar.intake import clean_url, expired_reason, job_id
from roleradar.models import Preferences, RawJob
from roleradar.sources import Collected


@pytest.fixture
def intake(today):
    def run(*jobs, known=lambda _job: None):
        graph = build_intake_graph(lambda: Collected(jobs=list(jobs)), Preferences(), 50, today, known)
        return graph.invoke({"collected": []})

    return run


def test_layout_changes_do_not_hide_a_duplicate():
    assert job_id(RawJob(text="Data Engineer\n- Python")) == job_id(RawJob(text="  data engineer • PYTHON "))


def test_a_changed_requirement_is_a_different_job():
    assert job_id(RawJob(text="3 years of Python")) != job_id(RawJob(text="5 years of Python"))


def test_a_known_job_is_skipped_with_the_reason(intake):
    result = intake(RawJob(text="Old job"), known=lambda job: "you already applied")
    assert (result["new_jobs"], result["skipped"]) == ([], ["Old job: you already applied."])


def test_a_job_posted_more_than_30_days_ago_is_not_looked_at(intake, today):
    ages = {"Today": 0, "Limit": 30, "Over": 31, "Ancient": 400}
    jobs = [RawJob(text=name, posted_on=today - timedelta(days=ago)) for name, ago in ages.items()]
    result = intake(*jobs, RawJob(text="No date"))
    assert [job.text for job in result["new_jobs"]] == ["Today", "Limit", "No date"]
    assert result["too_old"] == 2


def test_links_that_differ_by_job_number_are_different_jobs(intake):
    jobs = [RawJob(text=f"Job {n}", url=f"https://jobs.example/view?id={n}") for n in (1, 2)]
    assert len(intake(*jobs)["new_jobs"]) == 2


def test_jobs_without_links_are_not_treated_as_the_same_job(intake):
    assert len(intake(RawJob(text="A"), RawJob(text="B"))["new_jobs"]) == 2


def test_malformed_link_is_kept_as_written():
    assert clean_url("http://[broken") == "http://[broken"


@pytest.mark.parametrize(
    "text",
    [
        "Apply by 24 December 2026",
        "Applications close: 2nd January 2024",
        "Deadline: Jan 5th, 2025",
        "Closing date 2026-12-01",
        "This position has been filled.",
        "We are no longer accepting applications",
    ],
)
def test_expired(text, today):
    assert expired_reason(text, today)


@pytest.mark.parametrize(
    "text",
    [
        "Apply by 25 December 2026",
        "Apply by 01/02/2024",
        "Apply by 45 Smarch 2024",
        "Able to meet deadlines. Founded 5 May 2019.",
        "No closing date",
    ],
)
def test_not_clearly_expired_jobs_are_kept(text, today):
    """This includes a deadline of today, and dates that could be read two ways."""
    assert expired_reason(text, today) is None
