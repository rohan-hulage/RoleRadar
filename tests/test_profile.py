"""Search settings read from a resume."""

import pytest

from roleradar.intake import shortlist
from roleradar.models import Preferences, RawJob, Resume
from roleradar.profile import current_job, from_resumes, with_resume


def resume(*experience, header=("Asha Rao", "Bangalore, India | asha@example.com")):
    return Resume(name="r", lines=[*header, "Experience", *experience, "Skills", "Python, SQL, AWS, React, Docker"])


def test_titles_places_and_skills_are_read():
    found = from_resumes([resume("Software Engineer, Acme, 2023 - Present", "Data Engineer | Beta | 2021 - 2023")])
    assert found.titles == ["Software Engineer", "Data Engineer"]
    assert found.locations == ["Bengaluru", "Bangalore"]
    assert found.skills == ["Python", "SQL", "AWS", "React", "Docker"]


@pytest.mark.parametrize(
    ("lines", "titles", "now"),
    [
        (["Staff Nurse - Harbour Hospital, Kochi", "Jan 2020 – Present"], ["Staff Nurse"], None),
        (["Kitebird Media | Marketing Manager | 03/2022 - Present"], ["Marketing Manager"], ("Marketing Manager", "Kitebird Media")),
        (["Maths Teacher, Banyan School, June 2019 to till date"], ["Maths Teacher"], ("Maths Teacher", "Banyan School")),
        (["Senior Accountant, Bluefern, 2021 till date"], ["Senior Accountant"], ("Senior Accountant", "Bluefern")),
        (["Sales Executive", "Copperleaf Foods | Chennai | 2020 - Present"], ["Sales Executive"], None),
        (["Harbour Trust, for nurse training, 2020 - Present", "Harbour Trust, Nurse Training, 2019 - 2020"], [], None),  # Not titles.
    ],
)
def test_titles_outside_it_and_other_ways_to_write_them(lines, titles, now):
    read = resume(*lines)
    assert from_resumes([read]).titles == titles and current_job(read) == now


def test_teaching_experience_is_work_experience():
    lines = ["Farah Sheikh", "Teaching Experience", "Primary Teacher, Little Acorns, 2016 to 2019", "Education", "B.Ed, 2015"]
    assert from_resumes([Resume(name="cv", lines=lines)]).titles == ["Primary Teacher"]


def test_intern_titles_are_used_only_if_there_is_nothing_else():
    job, internship = "Software Engineer, Acme, 2023 - Present", "Developer Intern, Beta, 2022 - 2023"
    assert from_resumes([resume(job, internship)]).titles == ["Software Engineer"]
    assert from_resumes([resume(internship)]).titles == ["Developer Intern"]


@pytest.mark.parametrize(
    ("header", "experience", "places"),
    [
        (("Asha Rao",), "Engineer, Acme, Pune, 2023 - Present", ["Pune"]),  # Falls back to the latest job.
        (("Asha Rao", "Hyderabad"), "Engineer, Acme, Pune, 2023 - Present", ["Hyderabad"]),
        (("Asha Rao",), "Engineer, Acme, 2023 - Present", []),  # Never guessed.
    ],
)
def test_places(header, experience, places):
    assert from_resumes([resume(experience, header=header)]).locations == places


def test_your_own_preferences_win():
    mine = Preferences(titles=["Designer"], locations=["Delhi"])
    used = with_resume(mine, [resume("Software Engineer, Acme, 2023 - Present")])
    assert (used.titles, used.locations, used.skills) == (["Designer"], ["Delhi"], [])


def test_skills_bring_in_other_titles_and_decide_the_order():
    def job(title, text="", **more):
        return RawJob(text=f"{title}\n{text}", title=title, **more)

    jobs = [
        job("Software Engineer"),
        job("Software Engineer II", "Python, SQL, AWS"),
        job("AI Developer", "Python, SQL, AWS, React and Docker"),
        job("Pastry Chef", "Python the snake"),
        job("Platform Wizard", partial=True),  # From an alert you set up yourself.
    ]
    from_resume = with_resume(Preferences(), [resume("Software Engineer, Acme, 2023 - Present")])
    assert [j.title for j in shortlist(jobs, from_resume)] == [
        "Software Engineer II", "AI Developer", "Software Engineer", "Platform Wizard",
    ]  # fmt: skip
    strict = Preferences(titles=["Software Engineer"])
    assert {j.title for j in shortlist(jobs, strict)} == {"Software Engineer", "Software Engineer II", "AI Developer"}


def test_a_salary_of_12_in_india_means_12_lakh():
    assert Preferences(min_salary=12, currency="INR").min_salary == 1_200_000
    assert Preferences(min_salary=1_200_000, currency="INR").min_salary == 1_200_000
    assert Preferences(min_salary=12, currency="USD").min_salary == 12


def test_a_skill_still_being_learned_is_not_listed():
    lines = ["Experience", "Software Engineer, Acme, 2023 - Present", "Built APIs in Python", "Currently learning Kubernetes"]
    assert from_resumes([Resume(name="r", lines=lines)]).skills == ["Python"]
