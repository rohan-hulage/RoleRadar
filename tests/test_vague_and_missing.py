"""Jobs and resumes that leave things out. Missing facts must stay missing, never guessed."""

import pytest
from docx import Document
from reportlab.pdfgen.canvas import Canvas

from roleradar.evidence import find_evidence, match_resume
from roleradar.llm import MockLLM
from roleradar.models import JobDetails, Preferences, Requirement, Resume, WorkMode
from roleradar.resume import ResumeError, load_resume
from roleradar.scoring import score_job
from tests.conftest import sample_job


@pytest.fixture
def part(resumes, preferences, scoring, today):
    """Score a job against the backend resume and return one part of the score."""

    def get(name, details, prefs=None):
        card = score_job(details, match_resume(details, resumes[0], today), prefs or preferences, scoring)
        return next(p for p in card.parts if p.name == name)

    return get


@pytest.mark.parametrize(
    "text",
    [
        sample_job("vague_job"),
        "Hiring now!",
        "We need someone great. Apply today!",
        "🚀🚀🚀",
        "नौकरी उपलब्ध है",
    ],
)
def test_vague_jobs_extract_nothing_and_are_labelled(text, resumes, preferences, scoring, today):
    details = MockLLM().extract_job(text)
    assert details.requirements == []
    assert (details.min_years, details.salary_max, details.company, details.location) == (None, None, None, None)
    card = score_job(details, match_resume(details, resumes[0], today), preferences, scoring)
    assert card.verdict == "not enough information"


def test_one_matching_skill_does_not_make_a_vague_job_a_strong_match(resumes, scoring, preferences, today):
    details = MockLLM().extract_job("Hiring now! Python required.")
    card = score_job(details, match_resume(details, resumes[0], today), preferences, scoring)
    assert card.verdict == "not enough information"


@pytest.mark.parametrize(
    "missing", [{"salary_period": None}, {"salary_currency": None}, {"salary_currency": "USD"}, {"salary_max": None}]
)
def test_incomplete_or_foreign_salary_is_unknown(part, missing):
    salary = {"salary_max": 3e6, "salary_currency": "INR", "salary_period": "year"} | missing
    assert part("salary", JobDetails(**salary)).status == "unknown"


def test_monthly_salary_is_compared_by_the_year(part):
    details = JobDetails(salary_max=250_000, salary_currency="INR", salary_period="month")
    assert part("salary", details).points == 10


def test_remote_job_without_a_place_is_not_marked_down(part):
    assert part("location", JobDetails(work_mode=WorkMode.REMOTE)).points == 10


def test_blank_preferences_count_as_no_preference(part):
    blank = Preferences(titles=[" "], locations=[""])
    details = JobDetails(title="Chef", location="Oslo")
    assert part("title", details, blank).status == "not_applicable"
    assert part("location", details, blank).status == "not_applicable"


def test_resume_with_only_a_name_matches_nothing(scoring, preferences, today):
    details = MockLLM().extract_job(sample_job("backend_engineer"))
    evidence = match_resume(details, Resume(name="r", lines=["Sam Sample"]), today)
    assert not any(match.evidence for match in evidence.matches)
    assert evidence.years.years is None


@pytest.mark.parametrize(
    "line",
    [
        "Seeking a role using Rust",
        "Looking to work with Rust",
        "Would like to use Rust professionally",
        "Aspiring Rust developer",
    ],
)
def test_wishes_are_not_evidence(line):
    assert find_evidence(Resume(name="r", lines=[line]), "Rust") == []


def test_a_skill_stated_before_a_wish_is_still_evidence():
    resume = Resume(name="r", lines=["Python developer looking for a backend role"])
    assert find_evidence(resume, "Python")


def test_a_requirement_with_no_known_skill_is_a_gap_not_a_match(resumes, today):
    details = JobDetails(requirements=[Requirement(any_of=["Fluent Norwegian"], must_have=True, quote="x")])
    assert match_resume(details, resumes[0], today).matches[0].evidence == []


def test_docx_tables_are_read(tmp_path):
    document = Document()
    row = document.add_table(rows=1, cols=2).rows[0]
    row.cells[0].text, row.cells[1].text = "Languages", "Python"
    document.save(str(tmp_path / "cv.docx"))
    assert load_resume(tmp_path / "cv.docx").lines == ["Languages | Python"]


def test_a_large_name_is_not_joined_with_the_line_under_it(tmp_path):
    canvas = Canvas(str(tmp_path / "cv.pdf"))
    for y, size, text in ((784, 21, "Maya Rao"), (772, 9, "Pune, Maharashtra | maya@example.com"), (750, 9, "SUMMARY")):
        canvas.setFont("Helvetica", size)
        canvas.drawString(200, y, text)
    canvas.save()
    lines = load_resume(tmp_path / "cv.pdf").lines
    assert lines == ["Maya Rao", "Pune, Maharashtra | maya@example.com", "SUMMARY"]


def test_scanned_pdf_without_text_is_refused(tmp_path):
    canvas = Canvas(str(tmp_path / "scan.pdf"))
    canvas.rect(50, 50, 100, 100, fill=1)
    canvas.save()
    with pytest.raises(ResumeError, match="no readable text"):
        load_resume(tmp_path / "scan.pdf")
