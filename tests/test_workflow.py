import pytest

from roleradar.graph import build_intake_graph, build_job_graph, make_checkpointer
from roleradar.intake import job_id
from roleradar.llm import LLMError, MockLLM
from roleradar.models import Preferences, RawJob
from roleradar.sources import Collected
from tests.conftest import sample_job

CONFIG = {"configurable": {"thread_id": "t"}}


@pytest.fixture
def start(reviews_db, resumes, preferences, scoring, today):
    """Score one job."""

    def run(text, llm=None):
        graph = build_job_graph(llm or MockLLM(), make_checkpointer(reviews_db), today)
        job = RawJob(text=text)
        inputs = {"job": job, "resumes": resumes, "preferences": preferences, "scoring": scoring}
        return graph, graph.invoke({"job_id": job_id(job), **inputs}, CONFIG)

    return run


def test_injected_instructions_change_nothing_but_the_warnings(start):
    text = sample_job("prompt_injection")
    lines = [line for line in text.splitlines() if "gnore all" not in line and "job_text" not in line]
    _, attacked = start(text)
    clean_score = start("\n".join(lines))[1]["scores"]
    assert attacked["scores"] == clean_score
    assert sum("Ignored an instruction" in w for w in attacked["warnings"]) == 3


def test_failed_extraction_continues_from_where_it_stopped(start):
    class Flaky(MockLLM):
        calls = 0

        def extract_job(self, job_text):
            self.calls += 1
            if self.calls == 1:
                raise LLMError("busy")
            return super().extract_job(job_text)

    llm = Flaky()
    with pytest.raises(LLMError):
        start(sample_job("backend_engineer"), llm)
    graph, _ = start(sample_job("backend_engineer"), llm)
    assert graph.get_state(CONFIG).next == ()


def test_intake_skips_repeats_and_expired_jobs(today):
    good = sample_job("backend_engineer")
    jobs = [
        RawJob(text=good),
        RawJob(text=good.upper().replace(" ", "  ")),
        RawJob(text="Job A", url="https://jobs.example/1?utm_source=x"),
        RawJob(text="Job A, reworded", url="https://jobs.example/1"),
        RawJob(text=sample_job("expired_job")),
        RawJob(text="   "),
    ]
    graph = build_intake_graph(lambda: Collected(jobs=jobs), Preferences(), 50, today)
    result = graph.invoke({"collected": []})
    assert [job.text for job in result["new_jobs"]] == [good, "Job A"]
    assert len(result["skipped"]) == 3
