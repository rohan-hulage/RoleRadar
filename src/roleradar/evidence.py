"""Finds the resume lines that prove a requirement. No line means no match."""

import re
from datetime import date

from roleradar.models import (
    Evidence,
    JobDetails,
    RequirementMatch,
    Resume,
    ResumeEvidence,
    YearsFound,
)
from roleradar.safety import suspicious_lines
from roleradar.skills import pattern

MAX_QUOTES = 2

# "No experience with Kubernetes" and "currently learning Rust" are not evidence.
_NOT_A_CLAIM = re.compile(
    r"\bno (?:\w+ )?(?:experience|knowledge|exposure|background)\b"
    r"|\b(?:not|never|haven['’]?t|have not)(?: yet)? (?:used|worked|familiar|experienced|proficient|touched)\b"
    r"|\b(?:without|lack|lacking) (?:any )?(?:experience|knowledge)\b"
    r"|\b(?:currently|still|now) learning\b|^\W*learning\b"
    r"|\b(?:want|wants|hoping|hope|plan|planning|keen|eager)\b.{0,20}\blearn"
    r"|\binterested in\b",
    re.IGNORECASE,
)
# A wish only affects what comes after it: "Python developer looking for a role" still shows Python.
_WISH = re.compile(r"\b(?:seeking|looking (?:for|to)|would (?:like|love) to|aspiring)\b", re.IGNORECASE)
_SENTENCE = re.compile(r"(?<=[.;!?])\s+|\bbut\b", re.IGNORECASE)

HEADINGS = {
    "experience": re.compile(
        r"^(?:work |professional |relevant |employment |career |teaching |clinical |industry )?(?:experience|employment|history|work history)\W*$", re.I
    ),
    "other": re.compile(
        r"^(?:education|(?:technical |key |core )?skills|projects|personal projects|certifications?"
        r"|summary|profile|objective|languages|interests|awards|publications|volunteering)(?: (?:and|&) .{0,20})?\W*$",
        re.I,
    ),
}

_MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), start=1)}
_MONTH = r"(?:(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+|(\d{1,2})/)?"
_YEAR = r"((?:19|20)\d\d)"
DATE_RANGE = re.compile(
    rf"\b{_MONTH}{_YEAR}\s*(?:-|–|—|to|till)\s*(?:{_MONTH}{_YEAR}|(present|current|now|today|(?:till )?date|till now))\b", re.IGNORECASE
)
_STATED_YEARS = re.compile(r"\b(\d{1,2}(?:\.\d)?)\+?\s*(?:years|yrs)\b.{0,40}\bexperience\b", re.IGNORECASE)


def _claims(line: str, name: str, previous: str = "") -> bool:
    """True if the line states the skill as something the person has."""
    # A sentence can wrap onto this line, so carry over an unfinished last sentence.
    carried = _SENTENCE.split(previous)[-1] if previous and previous[-1] not in ".:;!?" else ""
    for index, sentence in enumerate(_SENTENCE.split(line)):
        if match := pattern(name).search(sentence):
            before = f"{carried} " if index == 0 else ""
            is_wish = _WISH.search(before + sentence[: match.start()])
            if not is_wish and not _NOT_A_CLAIM.search(before + sentence):
                return True
    return False


def sections(resume: Resume) -> list[str]:
    found, current = [], "other"
    for line in resume.lines:
        for section, heading in HEADINGS.items():
            if heading.match(line):
                current = section
        found.append(current)
    return found


def find_evidence(resume: Resume, name: str) -> list[Evidence]:
    """Exact resume lines that mention the skill. Work experience comes first."""
    section_of, unsafe = sections(resume), suspicious_lines(resume.lines)
    found = [
        (section_of[i] != "experience", i, line)
        for i, line in enumerate(resume.lines)
        if i not in unsafe and _claims(line, name, resume.lines[i - 1] if i else "")
    ]
    return [Evidence(line_no=i + 1, quote=line) for _, i, line in sorted(found)[:MAX_QUOTES]]


def find_years(resume: Resume, today: date) -> YearsFound:
    """Total work experience from the dates in the experience section.

    Overlapping jobs are counted once. Education dates are ignored. If there are no
    job dates, fall back to a stated total such as "6 years of experience".
    """
    months: set[int] = set()
    evidence: list[Evidence] = []
    unsafe = suspicious_lines(resume.lines)
    now = today.year * 12 + today.month - 1
    for i, (line, section) in enumerate(zip(resume.lines, sections(resume), strict=True)):
        if section != "experience" or i in unsafe:
            continue
        if worked := months_in(line, now):
            months |= worked
            evidence.append(Evidence(line_no=i + 1, quote=line))
    if months:
        return YearsFound(years=round(len(months) / 12, 1), evidence=evidence)

    for i, line in enumerate(resume.lines):
        if (match := _STATED_YEARS.search(line)) and i not in unsafe:
            return YearsFound(years=float(match[1]), evidence=[Evidence(line_no=i + 1, quote=line)])
    return YearsFound(years=None, evidence=[])


def skill_years(resume: Resume, name: str, today: date) -> float | None:
    """Years in the dated jobs whose own lines show the skill. None if no dated job shows it."""
    months: set[int] = set()
    job: set[int] = set()
    unsafe, now = suspicious_lines(resume.lines), today.year * 12 + today.month - 1
    for i, (line, section) in enumerate(zip(resume.lines, sections(resume), strict=True)):
        if section != "experience" or i in unsafe:
            continue
        job = months_in(line, now) or job
        if _claims(line, name, resume.lines[i - 1] if i else ""):
            months |= job
    return round(len(months) / 12, 1) if months else None


def months_in(line: str, now: int) -> set[int]:
    """The months covered by the dates on this line."""
    months: set[int] = set()
    for match in DATE_RANGE.finditer(line):
        start_name, start_no, start_year, end_name, end_no, end_year, _present = match.groups()
        start = _month_index(start_year, start_name, start_no)
        has_end_month = bool(end_name or end_no)
        end = _month_index(end_year, end_name, end_no) + has_end_month if end_year else now + 1
        months.update(range(start, min(end, now + 1)))
    return months


def _month_index(year: str, month_name: str | None, month_no: str | None) -> int:
    month = _MONTHS[month_name.lower()] if month_name else int(month_no or 1)
    return int(year) * 12 + min(max(month, 1), 12) - 1


def match_resume(details: JobDetails, resume: Resume, today: date) -> ResumeEvidence:
    matches = []
    for requirement in details.requirements:
        evidence = next((e for name in requirement.any_of if (e := find_evidence(resume, name))), [])
        matches.append(RequirementMatch(requirement=requirement, evidence=evidence))
    return ResumeEvidence(resume_name=resume.name, matches=matches, years=find_years(resume, today))
