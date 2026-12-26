"""Checks what the LLM wrote against the text it was given. Unsupported facts are dropped."""

import re

from roleradar.models import JobDetails, Requirement
from roleradar.skills import pattern

_NUMBER_WORDS = {
    word: number
    for number, word in enumerate(
        "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen".split(), start=1
    )
} | {"twenty": 20, "thirty": 30, "fifty": 50, "hundred": 100, "thousand": 1000, "million": 1_000_000}
_FILLER = {"experience", "knowledge", "skills", "skill", "ability", "strong", "years", "degree"}
_SALARY_UNITS = (1, 1_000, 100_000, 10_000_000)  # as written, k, lakh, crore


def _normal(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("’", "'")).strip().lower()


def numbers_in(text: str) -> set[float]:
    digits = {float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}
    words = {float(_NUMBER_WORDS[w]) for w in re.findall(r"[a-z]+", text.lower()) if w in _NUMBER_WORDS}
    return digits | words


def _states(amount: float, numbers: set[float]) -> bool:
    return any(amount / unit in numbers for unit in _SALARY_UNITS)


def amount_in(amount: float, text: str) -> bool:
    """True if the text has this amount, written in full or in thousands, lakhs, millions or crores."""
    numbers = numbers_in(text)
    return _states(amount, numbers) or amount / 1_000_000 in numbers


def check_job_details(details: JobDetails, job_text: str) -> tuple[JobDetails, list[str]]:
    """Blank out any field that the job text does not support."""
    text, numbers = _normal(job_text), numbers_in(job_text)
    clean, warnings = details.model_copy(deep=True), []

    for field in ("title", "company", "location"):
        value = getattr(clean, field)
        if value is not None and (not value.strip() or _normal(value) not in text):
            setattr(clean, field, None)
            warnings.append(f"Dropped {field} '{value}': it is not in the job text.")

    if clean.min_years is not None and clean.min_years not in numbers:
        warnings.append(f"Dropped {clean.min_years:g} years: that number is not in the job text.")
        clean.min_years = None
    for field in ("salary_min", "salary_max"):
        value = getattr(clean, field)
        if value is not None and not _states(value, numbers):
            setattr(clean, field, None)
            warnings.append(f"Dropped {field} {value:g}: that number is not in the job text.")

    supported = []
    for requirement in clean.requirements:
        names = [name for name in requirement.any_of if _named_in(name, requirement.quote)]
        if names and requirement.quote.strip() and _normal(requirement.quote) in text:
            supported.append(requirement.model_copy(update={"any_of": names}))
        else:
            warnings.append(f"Dropped requirement '{' or '.join(requirement.any_of)}': the job does not say it.")
    clean.requirements = _merge_repeats(supported)
    return clean, warnings


def _named_in(name: str, quote: str) -> bool:
    if not name.strip():
        return False
    words = set(re.findall(r"\w{3,}", name.lower())) - _FILLER
    return bool(pattern(name).search(quote)) or (bool(words) and all(word in quote.lower() for word in words))


def _merge_repeats(requirements: list[Requirement]) -> list[Requirement]:
    """List each requirement once. If it appears as both, must-have wins."""
    merged: dict[frozenset[str], Requirement] = {}
    for requirement in requirements:
        key = frozenset(name.lower() for name in requirement.any_of)
        if key not in merged or (requirement.must_have and not merged[key].must_have):
            merged[key] = requirement
    return list(merged.values())
