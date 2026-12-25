import pytest
from pydantic import ValidationError

from roleradar.evidence import match_resume
from roleradar.llm import MockLLM
from roleradar.models import JobDetails, Preferences, Requirement, Resume, Weights
from roleradar.scoring import gaps, score_job
from tests.conftest import sample_job


def test_weights_must_total_100():
    with pytest.raises(ValidationError, match="add up to 100"):
        Weights(must_have_skills=50, experience=20, nice_to_have_skills=10, title=10, location=10, salary=10)


def test_strong_job_score_is_the_sum_of_its_parts(resumes, preferences, scoring, today):
    details = MockLLM().extract_job(sample_job("backend_engineer"))
    card = score_job(details, match_resume(details, resumes[0], today), preferences, scoring)
    # 5 of 6 must-haves (33.3) + 20 + 1 of 2 nice-to-haves (5) + 10 + 10 + 10
    assert card.score == 88.3
    assert card.score == pytest.approx(sum(part.points for part in card.parts))


def test_job_with_no_facts_gets_the_neutral_score_and_says_so(resumes, preferences, scoring, today):
    details = JobDetails()
    card = score_job(details, match_resume(details, resumes[0], today), preferences, scoring)
    assert (card.score, card.coverage, card.verdict) == (50, 0, "not enough information")


def test_parts_without_a_preference_are_removed_not_awarded(resumes, scoring, today):
    details = JobDetails(requirements=[Requirement(any_of=["Rust"], must_have=True, quote="Rust")], min_years=1)
    card = score_job(details, match_resume(details, resumes[0], today), Preferences(), scoring)
    assert card.score == pytest.approx(33.3)  # 0 of 40 plus 20 of 20, scaled to 100


@pytest.mark.parametrize(("known", "missing", "points"), [(1, 0, 44.4), (3, 0, 66.7), (0, 1, 0), (1, 1, 33.3)])
def test_a_job_that_names_one_skill_does_not_earn_every_point(resumes, scoring, today, known, missing, points):
    names = ["Python", "FastAPI", "PostgreSQL"][:known] + ["Rust"] * missing
    details = JobDetails(requirements=[Requirement(any_of=[name], must_have=True, quote=name) for name in names])
    card = score_job(details, match_resume(details, resumes[0], today), Preferences(), scoring)
    assert next(p.points for p in card.parts if p.name == "must_have_skills") == pytest.approx(points, abs=0.1)


@pytest.mark.parametrize(("salary", "points"), [(3_000_000, 10), (2_250_000, 5), (1_000_000, 0)])
def test_salary_falls_to_zero_at_20_percent_below_minimum(resumes, preferences, scoring, today, salary, points):
    details = JobDetails(salary_max=salary, salary_currency="INR", salary_period="year")
    card = score_job(details, match_resume(details, resumes[0], today), preferences, scoring)
    assert next(p.points for p in card.parts if p.name == "salary") == points


def test_missing_experience_dates_earn_nothing_and_are_a_gap(preferences, scoring, today):
    details = JobDetails(min_years=3)
    evidence = match_resume(details, Resume(name="r", lines=["Worked at Acme"]), today)
    card = score_job(details, evidence, preferences, scoring)
    assert next(p.points for p in card.parts if p.name == "experience") == 0
    assert gaps(details, evidence) == ["3 years of experience (resume shows no dated experience)"]
