"""What to search for, read from your resumes. Used wherever you set no preference yourself."""

import re
from calendar import month_name
from collections.abc import Callable, Iterator
from datetime import date

from roleradar.evidence import (
    DATE_RANGE,
    HEADINGS,
    find_evidence,
    find_years,
    months_in,
    sections,
)
from roleradar.models import Preferences, Resume
from roleradar.places import cities_in
from roleradar.safety import suspicious_lines
from roleradar.skills import find_skills

_ROLE = re.compile(
    r"\b(?:engineer|developer|programmer|architect|analyst|scientist|manager|designer|consultant|administrator"
    r"|specialist|tester|lead|director|officer|executive|coordinator|associate|accountant|writer|recruiter"
    # Work outside IT.
    r"|nurse|doctor|physician|surgeon|dentist|pharmacist|therapist|physiotherapist|dietitian|counsell?or|psychologist"
    r"|teacher|lecturer|professor|tutor|trainer|instructor|principal|librarian|auditor|bookkeeper|cashier|clerk|banker"
    r"|adviser|advisor|planner|buyer|merchandiser|supervisor|technician|operator|electrician|surveyor|inspector|assistant"
    r"|representative|receptionist|secretary|(?:insurance|estate|travel|service|support) agent|editor|journalist|reporter|photographer|illustrator|animator|chef|cook"
    r"|lawyer|advocate|paralegal|strategist|head)\b",
    re.IGNORECASE,
)
_SCHOOL = re.compile(r"\b(?:university|institute|college|school|academy|polytechnic|IIT|NIT|IIIT|BITS)\b", re.IGNORECASE)
_DEGREE = re.compile(
    r"\b(?:Ph\.? ?D|(?:Bachelor|Master|Doctor)(?:['’]?s)?(?: of (?:Computer |Business |Applied )?[A-Z][a-z]+)?"
    r"|[BM]\.? ?(?:Tech|Sc|Com|Eng)|[BM]\.?(?:E|S|A|CA|BA)|[BM]\.C\.A)\b\.?"
)
_TRAINEE = re.compile(r"\b(?:intern(?:ship)?|trainee|apprentice)\b", re.IGNORECASE)


def with_resume(preferences: Preferences, resumes: list[Resume]) -> Preferences:
    """Your own preferences, with the gaps filled from your resumes."""
    found = from_resumes(resumes)
    return preferences.model_copy(
        update={
            "titles": preferences.titles or found.titles,
            "locations": preferences.locations or found.locations,
            # Titles you chose are followed strictly. Otherwise a job may also fit through its skills.
            "skills": [] if preferences.titles else found.skills,
            "years": found.years,
            "only_places": bool(preferences.locations),
        }
    )


def from_resumes(resumes: list[Resume]) -> Preferences:
    titles = _unique(title for resume in resumes for title in past_titles(resume))
    return Preferences(
        titles=[title for title in titles if not _TRAINEE.search(title)] or titles,
        locations=_unique(place for resume in resumes for place in home_places(resume)),
        skills=_unique(skill for resume in resumes for skill in _shown_skills(resume)),
        years=max((years for r in resumes if (years := find_years(r, date.today()).years) is not None), default=None),
    )


def past_titles(resume: Resume) -> list[str]:
    """Job titles from the experience section, in the order written."""
    return _unique(title for title, _ in _dated_titles(resume))


def years_as(resume: Resume, suits: Callable[[str], bool], today: date) -> float:
    """Years in the dated jobs whose title suits. Jobs at the same time are counted once."""
    now = today.year * 12 + today.month - 1
    months = {month for title, line in _dated_titles(resume) if suits(title) for month in months_in(line, now)}
    return round(len(months) / 12, 1)


def _dated_titles(resume: Resume) -> Iterator[tuple[str, str]]:
    """Each job title, with the line that has its dates."""
    unsafe = suspicious_lines(resume.lines)
    for i, (line, section) in enumerate(zip(resume.lines, sections(resume), strict=True)):
        if section != "experience" or not DATE_RANGE.search(line):
            continue
        # The title is on the dated line, or on the line just above it. It mostly comes first, but some write the company first.
        near = [resume.lines[n] for n in (i, i - 1) if n >= 0 and n not in unsafe]
        parts = [re.split(r"\s*[,|–—•·@(]\s*|\s+-\s+|\s+at\s+", text) for text in near]
        first, later = [each[0].strip() for each in parts], [part.strip() for part in parts[0][1:]] if parts else []
        titles = [part for part in first if _ROLE.search(part)] + [part for part in later if _is_surely_a_title(part)]
        if title := next((part for part in titles if len(part.split()) <= 6), None):
            yield title, line


def _is_surely_a_title(part: str) -> bool:
    """For text that does not come first. "Marketing Manager" is one, and "for nurse training" is not."""
    return part[:1].isupper() and any(role.end() == len(part) for role in _ROLE.finditer(part))


def current_job(resume: Resume) -> tuple[str, str] | None:
    """The title and company of the job you have now, if the resume writes them on one line with the dates.

    None if you left your last job, or if it is not clear which part is which.
    """
    unsafe = suspicious_lines(resume.lines)
    for i, (line, section) in enumerate(zip(resume.lines, sections(resume), strict=True)):
        dates = DATE_RANGE.search(line)
        if section != "experience" or i in unsafe or not dates or not dates[7]:
            continue
        parts = [part.strip(" ().") for part in re.split(r"\s*[,|•·@]\s*|\s+[-–—]\s+|\s+at\s+", line[: dates.start()] + line[dates.end() :])]
        parts = [part for part in parts if part and not cities_in(part)]
        if len(parts) == 2 and _ROLE.search(parts[0]) and not _ROLE.search(parts[1]):
            return parts[0], parts[1]
        if len(parts) == 2 and _is_surely_a_title(parts[1]) and not _ROLE.search(parts[0]):  # Some write the company first.
            return parts[1], parts[0]
        return None
    return None


def education(resume: Resume) -> dict[str, str]:
    """Your latest degree, by the names that forms use, if the resume writes it on one line with its dates and school near it."""
    unsafe, inside = suspicious_lines(resume.lines), False
    for i, line in enumerate(resume.lines):
        if any(heading.match(line) for heading in HEADINGS.values()):
            inside = line.lower().startswith("education")
            continue
        degree = _DEGREE.search(line)
        if not inside or not degree or i in unsafe:
            continue
        found = {"Degree": degree[0].strip()}
        if subject := re.match(r"\s*(?:degree\s*)?(?:in|,|-|–|:|\()\s*([A-Z][A-Za-z&]+(?: (?:and |& )?[A-Z][A-Za-z&]+){0,4})", DATE_RANGE.sub("|", line[degree.end() :])):
            found["Field of study"] = subject[1]
        near = [line, *(resume.lines[n] for n in (i - 1, i + 1) if 0 <= n < len(resume.lines) and n not in unsafe)]
        parts = [part.strip() for each in near for part in re.split(r"\s*[,|•·]\s*|\s+[-–—]\s+", DATE_RANGE.sub("|", each))]
        schools = [part for part in parts if _SCHOOL.search(part) and not _DEGREE.search(part)]
        if schools:
            found["School"] = schools[0]
            # "Hill College, Hill University" names the university of the college.
            both = next(each for each in near if schools[0] in each)
            if university := next((part for part in schools[1:] if part in both and "university" in part.lower()), None):
                found["University"] = university
        if dates := DATE_RANGE.search(line):
            start_name, start_number, start, end_name, end_number, end, _ = dates.groups()
            stated = {
                "Education start month": _month(start_name, start_number), "Education start year": start,
                "Education end month": _month(end_name, end_number), "Education end year": end,
            }  # fmt: skip
            found |= {name: value for name, value in stated.items() if value}
        return found
    return {}


def _month(name: str | None, number: str | None) -> str | None:
    if name:
        return next(month for month in month_name if month.lower().startswith(name.lower()) and month)
    return month_name[int(number)] if number and 1 <= int(number) <= 12 else None


def home_places(resume: Resume) -> list[str]:
    """The city next to your name, or else the one in your latest dated job. Empty if neither names one."""
    lines, unsafe = resume.lines, suspicious_lines(resume.lines)
    first_heading = next(
        (i for i, line in enumerate(lines) if any(heading.match(line) for heading in HEADINGS.values())), len(lines)
    )
    header = range(min(first_heading, 8))
    in_experience = [i for i, section in enumerate(sections(resume)) if section == "experience"]
    latest = next((i for i in in_experience if DATE_RANGE.search(lines[i])), None)
    # The place can be on the dated line or on the lines either side of it.
    latest_job = [i for i in in_experience if latest is not None and abs(i - latest) <= 1]
    for group in (header, latest_job):
        text = "\n".join(lines[i] for i in group if i not in unsafe)
        if names := cities_in(text):
            return names
    return []


def _shown_skills(resume: Resume) -> list[str]:
    """Skills the resume claims. "Learning Kubernetes" does not count, as in scoring."""
    return [skill for skill in find_skills("\n".join(resume.lines)) if find_evidence(resume, skill)]


def _unique(items) -> list[str]:
    return list(dict.fromkeys(items))
