"""What to search for, read from your resumes. Used wherever you set no preference yourself."""

import re
from datetime import date

from roleradar.evidence import DATE_RANGE, HEADINGS, find_evidence, find_years, sections
from roleradar.models import Preferences, Resume, SourcesConfig
from roleradar.places import cities_in, in_india
from roleradar.safety import suspicious_lines
from roleradar.skills import find_skills
from roleradar.sources.companies import INDIA

_ROLE = re.compile(
    r"\b(?:engineer|developer|programmer|architect|analyst|scientist|manager|designer|consultant|administrator"
    r"|specialist|tester|lead|director|officer|executive|coordinator|associate|accountant|writer|recruiter)\b",
    re.IGNORECASE,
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


def with_default_sources(sources: SourcesConfig, places: list[str]) -> SourcesConfig:
    """The general job boards, and known companies in your country, unless you chose sources yourself."""
    if any([sources.arbeitnow, sources.remoteok, sources.himalayas, sources.greenhouse, sources.lever, sources.ashby]):
        return sources
    return sources.model_copy(update={"arbeitnow": True, "remoteok": True, "himalayas": True} | (INDIA if in_india(places) else {}))


def past_titles(resume: Resume) -> list[str]:
    """Job titles from the experience section, in the order written."""
    titles, unsafe = [], suspicious_lines(resume.lines)
    for i, (line, section) in enumerate(zip(resume.lines, sections(resume), strict=True)):
        if section != "experience" or not DATE_RANGE.search(line):
            continue
        # The title is on the dated line, or on the line just above it.
        for near in range(i, max(i - 2, -1), -1):
            part = re.split(r"\s*[,|–—•·@(]\s*|\s+-\s+|\s+at\s+", resume.lines[near])[0].strip()
            if near not in unsafe and _ROLE.search(part) and len(part.split()) <= 6:
                titles.append(part)
                break
    return _unique(titles)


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
