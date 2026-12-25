"""A free, offline stand-in for an LLM. It reads jobs with simple patterns.

It only knows the skills in skills.py, so use a real provider for real jobs.
"""

import re

from roleradar.experience import years_asked
from roleradar.models import JobDetails, Requirement, WorkMode
from roleradar.skills import find_skills

_MUST = re.compile(r"\b(requirements?|must[- ]haves?|qualifications|what you(?:'ll)? need|you have)\b", re.I)
_NICE = re.compile(r"\b(nice[- ]to[- ]haves?|preferred|bonus|a plus|optional|good to have)\b", re.I)
_MUST_SENTENCE = re.compile(r"\b(must|required?|requires|need|proficien\w+|experience (?:with|in))\b", re.I)
_NOT_NEEDED = re.compile(r"\b(not (?:required|needed|necessary)|no .{0,30}(?:required|needed))\b", re.I)
_SALARY = re.compile(
    r"(₹|\$|€|£|\b(?:INR|USD|EUR|GBP)\b)\s*(\d[\d,.]*)\s*(k|lakhs?|lpa)?"
    r"(?:\s*(?:-|–|to)\s*(?:₹|\$|€|£|INR|USD|EUR|GBP)?\s*(\d[\d,.]*)\s*(k|lakhs?|lpa)?)?",
    re.I,
)
_CURRENCIES = {"₹": "INR", "$": "USD", "€": "EUR", "£": "GBP"}
_UNITS = {"k": 1_000, "lakh": 100_000, "lakhs": 100_000, "lpa": 100_000}


class MockLLM:
    name = "mock"

    def extract_job(self, job_text: str) -> JobDetails:
        lines = [line.strip() for line in job_text.splitlines() if line.strip()]
        asked = years_asked(job_text)
        return JobDetails(
            title=_label(lines, "job title", "title", "role") or _first_line_title(lines),
            company=_label(lines, "company"),
            location=_place(lines),
            work_mode=_work_mode(job_text),
            min_years=asked.minimum if asked else None,
            requirements=_requirements(lines),
            **_salary(job_text),
        )



def _label(lines: list[str], *names: str) -> str | None:
    for line in lines:
        key, colon, value = line.partition(":")
        if colon and value.strip() and key.strip().lower() in names:
            return value.strip()
    return None


def _first_line_title(lines: list[str]) -> str | None:
    if lines and len(lines[0]) <= 60 and not lines[0].endswith((".", "!", "?", ":")) and ":" not in lines[0]:
        return lines[0]
    return None


def _place(lines: list[str]) -> str | None:
    value = _label(lines, "location") or ""
    # Work mode words are only trimmed from the ends, so the place stays exactly as written.
    mode = r"(?:remote|hybrid|on-?site)"
    place = re.sub(rf"^\W*{mode}\b[\s,;/|–-]*|[\s,;/|–-]*\(?\b{mode}\)?\W*$", "", value, flags=re.I)
    return place.strip(" ,;-–/|") or None


def _work_mode(text: str) -> WorkMode | None:
    for mode, words in ((WorkMode.HYBRID, r"hybrid"), (WorkMode.REMOTE, r"remote"), (WorkMode.ONSITE, r"on-?site")):
        if re.search(rf"\b{words}\b", text, re.I) and not re.search(rf"\b(?:no|not) (?:\w+ )?{words}\b", text, re.I):
            return mode
    return None


def _salary(text: str) -> dict[str, float | str | None]:
    match = _SALARY.search(text)
    if not match:
        return {}
    symbol, low, low_unit, high, high_unit = match.groups()
    unit = _UNITS.get((low_unit or high_unit or "").lower(), 1)
    nearby = text[match.start() : match.end() + 25].lower()
    period = next(
        (name for name, words in (("hour", r"hour|/hr"), ("month", r"month"), ("year", r"year|annu|lpa|yr"))
         if re.search(words, nearby)),
        None,
    )  # fmt: skip
    return {
        "salary_min": float(low.replace(",", "").rstrip(".")) * unit,
        "salary_max": float(high.replace(",", "").rstrip(".")) * unit if high else None,
        "salary_currency": _CURRENCIES.get(symbol, symbol.upper()),
        "salary_period": period,
    }


def _requirements(lines: list[str]) -> list[Requirement]:
    found: list[Requirement] = []
    section: bool | None = None  # True: must-have. False: nice-to-have. None: neither.
    for line in lines:
        is_heading = len(line) <= 50 and line.endswith(":")
        if is_heading:
            section = False if _NICE.search(line) else True if _MUST.search(line) else None
            continue
        for sentence in re.split(r"(?<=[.;])\s+", line.lstrip("-•* ")):
            if _NOT_NEEDED.search(sentence):
                continue
            if _NICE.search(sentence):
                must_have: bool | None = False
            else:
                must_have = section if section is not None else (True if _MUST_SENTENCE.search(sentence) else None)
            if must_have is not None:
                found += [
                    Requirement(any_of=names, must_have=must_have, quote=sentence) for names in _groups(sentence)
                ]
    return found


def _groups(sentence: str) -> list[list[str]]:
    """'Python and SQL' is two requirements. 'Python or Java' is one that either skill meets."""
    skills = find_skills(sentence)
    if re.search(r"\bor\b", sentence) and not re.search(r"\band\b", sentence):
        return [skills] if skills else []
    return [[skill] for skill in skills]
