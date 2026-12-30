"""Which job titles fit the ones you want."""

import pytest

from roleradar.intake import MIN_TITLE_MATCH, still_suits
from roleradar.models import Preferences
from roleradar.roles import is_other_work, role_fit, search_terms
from tests.test_experience_and_pay import match

WANTED = ["AWS Cloud Engineer", "Cloud Engineer", "AI Automation Engineer"]


def fits(title, wanted=WANTED):
    return max(role_fit(title, want) for want in wanted) >= MIN_TITLE_MATCH


@pytest.mark.parametrize(
    "title",
    [
        "AWS Cloud Engineer", "Senior DevOps Engineer", "Site Reliability Engineer II", "Platform Engineer III",
        "DevSecOps Engineer", "Software Engineer, DevOps", "Engineer II (Infrastructure Engineer) 3+ YEARS",
        "Lead – MLOps & LLMOps", "#12 - DevOps Engineer (Remote)", "AI Engineer / AI Automation Specialist",
        "Applied AI Engineer - AI Finance Agent", "Automation Engineer", "Cloud Consultant", "GCP Cloud Administrator",
    ],
)  # fmt: skip
def test_the_same_work_under_another_name_fits(title):
    assert fits(title)


@pytest.mark.parametrize(
    "title",
    [
        "Software Engineer", "Backend Engineer", "Frontend Engineer", "Android Developer", "Data Engineer",
        "Sales Engineer, Cloud", "Presales - AWS", "AI GTM Engineer", "Cloud Audit Manager", "Audit Analyst",
        "QA Automation Engineer", "Automation Engineer — SDET", "Automation Engineer - PLC", "Salesforce DevOps Engineer",
        "Product Management - AI Product", "Compliance Analyst - AI Governance", "Software Engineer - AI Tools",
        "Backend Software Engineer - Java, AWS", "AI Native Builder - Frontend", "Cloud Computing Engineer (Trainer)",
        "AI Video Editor", "Generative AI Animator", "AI Code Reviewer", "CRM & AI Solutions Specialist", "Fraud Engineer - AI Specialist", "Pastry Chef",
    ],
)  # fmt: skip
def test_other_work_does_not_fit(title):
    assert not fits(title)


def test_your_exact_title_fits_best():
    assert role_fit("AWS Cloud Engineer", "AWS Cloud Engineer") == 1 > role_fit("DevOps Engineer", "AWS Cloud Engineer") > 0


def test_other_jobs_are_only_unwanted_if_you_did_not_ask_for_them():
    assert is_other_work("Sales Engineer", WANTED) and not is_other_work("Sales Engineer", ["Sales Manager"])
    assert not is_other_work("Consultant", WANTED)


def test_the_search_uses_other_names_too():
    terms = search_terms(["Cloud Engineer"])
    assert terms[0] == "Cloud Engineer" and "DevOps Engineer" in terms and len(terms) == len(set(terms))
    assert search_terms(["Pastry Chef"]) == ["Pastry Chef"]
    assert len(search_terms(WANTED)) == 8


@pytest.mark.parametrize(
    ("changes", "suits"),
    [
        ({"title": "Cloud Engineer", "place": "Pune", "years_needed": 3}, True),
        ({"title": "DevOps Engineer", "place": "India", "work_mode": "remote"}, True),
        ({"title": "DevOps Engineer", "place": "Delhi"}, False),
        ({"title": "Cloud Engineer", "place": "Pune", "years_needed": 6}, False),
        ({"title": "Frontend Engineer", "place": "Pune"}, False),
    ],
)
def test_a_job_found_earlier_is_judged_by_what_you_want_now(changes, suits):
    wanted = Preferences(titles=WANTED, locations=["Pune"], years=3.4, only_places=True)
    assert still_suits(match("a", **changes), wanted) is suits


@pytest.mark.parametrize(
    ("wanted", "yes", "no"),
    [
        ("Digital Marketing Manager", ["Marketing Manager", "SEO Executive"], ["Project Manager", "Audit Manager", "Business Development Manager"]),
        ("Mechanical Design Engineer", ["Senior Mechanical Engineer", "Mechanical Engineer"], ["Civil Engineer", "Firmware Engineer", "Electrical Engineer"]),
        ("Senior Accountant", ["Accountant", "Tax Analyst"], ["Legal Counsel", "Account Executive", "Staff Nurse"]),
        ("Staff Nurse", ["Senior Staff Nurse", "Nurse"], ["Staff Engineer", "Primary Teacher"]),
        ("Senior Merchandiser", ["Merchandiser"], ["Senior Buyer"]),
        ("Primary Teacher", ["Maths Teacher"], ["Primary Care Nurse"]),
        ("Project Manager", ["Senior Project Manager"], ["Marketing Manager", "Restaurant Manager"]),
        ("SAP Consultant", ["SAP FICO Consultant"], ["Salesforce Consultant"]),
    ],
)
def test_work_outside_it(wanted, yes, no):
    assert [title for title in [*yes, *no] if fits(title, [wanted])] == yes


def test_a_manager_of_something_else_does_other_work():
    wanted = ["Digital Marketing Manager"]
    assert all(is_other_work(title, wanted) for title in ("Audit Manager", "Product Manager", "Sales Manager"))
    assert not is_other_work("Marketing Lead", wanted)
