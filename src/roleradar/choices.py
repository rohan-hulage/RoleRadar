"""Finds the choice on a form that says the same as an answer. If none does, or several could, none is chosen."""

import re

from roleradar.places import names_of

_MEAN_THE_SAME = [
    re.compile(pattern)
    for pattern in (
        r"(?:cis ?)?(?:male|man)",
        r"(?:cis ?)?(?:female|woman)",
        r"bachelor(?: ?s)?(?: degree| of .*)?|b ?tech|b ?e|b ?sc|undergraduate(?: degree)?",
        r"master(?: ?s)?(?: degree| of .*)?|m ?tech|m ?sc|post ?graduate(?: degree)?",
        r"ph ?d|doctorate|doctoral degree",
        r"(?:i )?(?:do not|don t|would rather not|prefer not|decline|choose not)\b.*\b(?:say|answer|disclose|identify|specify|share|wish|state)\b.*",
    )
]
DECLINE = _MEAN_THE_SAME[-1]
# Lists of schools are often older than the university's present name.
_UNIVERSITIES = [
    ["Savitribai Phule Pune University", "University of Pune", "Pune University"],
    ["University of Mumbai", "Mumbai University", "University of Bombay"],
    ["Visvesvaraya Technological University", "VTU"],
    ["Dr. A.P.J. Abdul Kalam Technical University", "Uttar Pradesh Technical University"],
]
# Each unit -> what it measures, and how much of it.
_UNITS = {
    "day": ("days", 1), "week": ("days", 7), "month": ("days", 30), "year": ("years", 1), "yr": ("years", 1),
    "lakh": ("lakh", 1), "lac": ("lakh", 1), "lpa": ("lakh", 1), "crore": ("lakh", 100),
}  # fmt: skip
_AMOUNT = re.compile(r"(\d+(?:\.\d+)?)")
_UNIT = re.compile(r"(days?|weeks?|months?|years?|yrs?|lakhs?|lacs?|lpa|crores?)\b", re.IGNORECASE)
_BELOW = re.compile(r"<|\b(?:less than|under|below|up ?to|within|at most)\b", re.IGNORECASE)
_ABOVE = re.compile(r">|\d\s*\+|\b(?:more|over|above|at least|greater)\b", re.IGNORECASE)


def plain(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.lower()))


_ONE_TIME = re.compile(r"\b(?:security|verification|confirmation|authentication|one time) (?:code|pin|password)\b|\b(?:otp|passcode)\b")


def is_one_time(question: str) -> bool:
    """A code that a site sends you works once, so it is never kept."""
    return bool(_ONE_TIME.search(plain(question)))


def university_names(name: str) -> list[str]:
    """The name you gave, and then the other names of the same university."""
    same = next((names for names in _UNIVERSITIES if plain(name) in map(plain, names)), [])
    return [name, *(other for other in same if plain(other) != plain(name))]


def pick(options: list[str], answer: str) -> str | None:
    wanted = plain(answer)
    names = {option: plain(option) for option in options}
    cities = names_of(answer) if len(wanted.split()) <= 3 else []  # Bangalore is also Bengaluru.
    tests = [
        lambda name: name == wanted,
        lambda name: name.startswith(f"{wanted} "),  # "Yes, I am" for "yes", and "India +91" for "India".
        lambda name: any(same.fullmatch(name) and same.fullmatch(wanted) for same in _MEAN_THE_SAME),
        lambda name: any(name == plain(city) or name.startswith(f"{plain(city)} ") for city in cities),
        # "Yes, I live there" for "yes".
        lambda name: wanted.startswith(f"{name} ") and not any(c.isdigit() for c in name),
    ]
    for test in tests:
        if found := [option for option, name in names.items() if name and test(name)]:
            return found[0] if len(found) == 1 else None
    return _in_range(options, answer)


def amount(text: str) -> tuple[float, str | None] | None:
    """ "2 months" is 60 days, and "0.5 crore" is 50 lakh."""
    if not (number := _AMOUNT.search(text.replace(",", ""))):
        return None
    kind, size = _unit(text)
    return float(number[1]) * size, kind


def _unit(text: str) -> tuple[str | None, float]:
    found = _UNIT.search(text)
    if not found:
        return None, 1
    word = found[1].lower().removesuffix("s")
    return _UNITS[word]


def _in_range(options: list[str], answer: str) -> str | None:
    """The one range that holds the number. For "30 days", neither is chosen if both 15-30 and 30-45 are offered."""
    if not (wanted := amount(answer)):
        return None
    value, kind = wanted
    fits, inside = [], []
    for option in options:
        numbers = [float(number) for number in _AMOUNT.findall(option.replace(",", ""))]
        option_kind, size = _unit(option)
        if not 1 <= len(numbers) <= 2 or (kind and option_kind and kind != option_kind):
            continue
        low, high = numbers[0], numbers[-1]
        if len(numbers) == 1 and _BELOW.search(option):
            low = 0
        elif len(numbers) == 1 and _ABOVE.search(option):
            high = float("inf")
        if low * size <= value <= high * size:
            fits.append(option)
            if value < high * size:
                inside.append(option)
    if len(fits) == 1:
        return fits[0]
    if not fits and kind == "years" and value != int(value):
        return _in_range(options, f"{int(value)} years")  # Whole years, never rounded up.
    if len(fits) > 1 and all(_ABOVE.search(option) for option in fits):
        return max(fits, key=lambda option: float(_AMOUNT.findall(option)[0]))  # Of "1+" and "2+" years, the closest one.
    # Having worked for 3 years is the start of "3-5 years", not the end of "1-3 years".
    return inside[0] if kind == "years" and len(inside) == 1 else None
