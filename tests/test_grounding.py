from roleradar.grounding import check_job_details
from roleradar.models import JobDetails, Requirement


def test_job_facts_the_text_does_not_support_are_dropped():
    invented = JobDetails(
        title="Data Lead",
        company="Acme",
        min_years=9,
        salary_max=200_000,
        requirements=[
            Requirement(any_of=["Python"], must_have=True, quote="We use Python"),
            Requirement(any_of=["Rust"], must_have=True, quote="Rust is required"),
            Requirement(any_of=["Rust"], must_have=True, quote="We use Python"),
        ],
    )
    details, warnings = check_job_details(invented, "Acme is hiring. We use Python. Pay is up to $120k.")
    assert details.company == "Acme"
    assert (details.title, details.min_years, details.salary_max) == (None, None, None)
    assert [r.any_of for r in details.requirements] == [["Python"]]
    assert len(warnings) == 5
