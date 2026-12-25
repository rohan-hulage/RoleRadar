"""From collected jobs to scored matches."""

from datetime import date

import pytest

from roleradar.applications import Application
from roleradar.graph import build_intake_graph, make_checkpointer
from roleradar.intake import shortlist
from roleradar.llm import LLMError, MockLLM
from roleradar.models import Preferences, RawJob
from roleradar.sources import Collected
from roleradar.workflow import Workflow
from tests.conftest import sample_job


def job(title, company="Acme", place="", source="Lever", n=0, body="Requirements:\n- Python"):
    text = f"Title: {title}\nCompany: {company}\nLocation: {place}\n{body}\nRef {n}"
    return RawJob(text=text, title=title, company=company, place=place, source=source, url=f"https://x.example/{source}/{n}")


def test_shortlist_keeps_fitting_titles_and_puts_fitting_places_first():
    jobs = [
        job("Backend Engineer", place="Remote"),
        job("Backend Engineer", place="Oslo"),
        job("Frontend Engineer", place="Pune"),
        job("Senior Backend Engineer (Python)", place="Pune, India"),
        job("Sales Lead"),
    ]
    kept = shortlist(jobs, Preferences(titles=["Backend Engineer"], locations=["Pune"]))
    assert [j.title for j in kept] == ["Senior Backend Engineer (Python)", "Backend Engineer"]


def test_no_preferred_titles_keeps_everything():
    assert len(shortlist([job("Chef"), job("Pilot")], Preferences())) == 2


def test_same_role_from_two_boards_is_kept_once_but_two_openings_on_one_board_stay(today):
    jobs = [
        job("Backend Engineer", n=1),
        job("Backend Engineer", n=2),
        job("backend engineer", "ACME", source="Arbeitnow", n=3),
        job("Backend Engineer", "Other", source="Arbeitnow", n=4),
    ]
    graph = build_intake_graph(lambda: Collected(jobs=jobs), Preferences(), 50, today)
    result = graph.invoke({"collected": []})
    assert [j.url[-1] for j in result["new_jobs"]] == ["1", "2", "4"]


def test_control_codes_in_job_text_cannot_reach_the_terminal():
    assert job("Back\x1b[2Jend\x07").title == "Back[2Jend"


STRONG = RawJob(text=sample_job("backend_engineer"), title="Senior Backend Engineer", company="Quillfeather Systems",
                source="Lever", url="https://x.example/strong")  # fmt: skip


@pytest.fixture
def search(matches, applications, reviews_db, resumes, preferences, scoring):
    """Run a search over chosen jobs instead of the network."""

    def run(*jobs, limit=50, resume=0, problems=()):
        inputs = {"resumes": [resumes[resume]], "preferences": preferences, "scoring": scoring}
        workflow = Workflow(matches, applications, make_checkpointer(reviews_db), MockLLM())
        found = Collected(jobs=list(jobs), problems=list(problems))
        return workflow.search(lambda: found, limit, inputs, lambda *_: None)

    return run


def test_suitable_jobs_are_scored(search, matches):
    summary = search(STRONG, job("Chef", n=9), problems=["Lever (Moss): offline."])
    assert (summary.scored, summary.unsuitable, summary.problems) == (1, 1, ["Lever (Moss): offline."])
    [match] = matches.all()
    assert (match.score, match.url) == (88.3, "https://x.example/strong")
    assert "Python" in match.matched and match.gaps == ["Kubernetes", "Terraform"]


def test_limit_then_the_rest_next_time_then_nothing(search):
    jobs = [job("Backend Engineer", company=f"C{n}", n=n) for n in range(3)]
    first, second, third = (search(*jobs, limit=2) for _ in range(3))
    assert (first.scored, first.left_for_later) == (2, 1)
    assert (second.scored, second.skipped) == (1, 2)
    assert (third.scored, third.skipped) == (0, 3)


def test_a_changed_resume_scores_the_job_again(search, matches):
    search(STRONG)
    assert search(STRONG, resume=1).scored == 1
    assert [match.score for match in matches.all()] == [56.7]


def test_failed_jobs_are_reported_and_tried_next_time(search, monkeypatch):
    original = MockLLM.extract_job

    def fail_once(self, text):
        monkeypatch.setattr(MockLLM, "extract_job", original)
        raise LLMError("busy")

    monkeypatch.setattr(MockLLM, "extract_job", fail_once)
    jobs = [job("Backend Engineer", company=f"C{n}", n=n) for n in range(2)]
    first = search(*jobs)
    assert first.scored == 1 and "busy" in first.describe()
    assert search(*jobs).scored == 1


def test_jobs_you_applied_to_or_hid_are_not_offered_again(search, applications):
    applied = Application(id="1", title="backend engineer", company="ACME", state="applied", applied_by="email",
                          updated_on=date(2026, 12, 1))  # fmt: skip
    applications.save(applied)
    applications.hide("another-text", STRONG.url)
    summary = search(STRONG, job("Backend Engineer", n=1), job("Backend Engineer", "Other", n=2))
    assert (summary.scored, summary.skipped) == (1, 2)
