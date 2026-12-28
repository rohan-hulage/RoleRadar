"""Cities, and whether a job's place suits you."""

import difflib
import re
from functools import lru_cache

# Each city with its other common name, because job boards use both.
_INDIA = [
    ["Bengaluru", "Bangalore"], ["Mumbai", "Bombay"], ["Gurugram", "Gurgaon"], ["Chennai", "Madras"],
    ["Kolkata", "Calcutta"], ["Kochi", "Cochin"], ["Thiruvananthapuram", "Trivandrum"], ["Mysuru", "Mysore"],
    ["Mangaluru", "Mangalore"], ["Hubballi", "Hubli"], ["Belagavi", "Belgaum"], ["Pune"], ["Hyderabad"],
    ["Navi Mumbai"], ["New Delhi"], ["Delhi"], ["Noida"], ["Ahmedabad"], ["Jaipur"], ["Indore"], ["Nagpur"],
    ["Nashik"], ["Coimbatore"], ["Chandigarh"], ["Lucknow"], ["Bhopal"], ["Vadodara"], ["Surat"],
    ["Visakhapatnam"], ["Bhubaneswar"],
]  # fmt: skip
_ELSEWHERE = [
    ["London"], ["Berlin"], ["Munich"], ["Hamburg"], ["Amsterdam"], ["Dublin"], ["Paris"], ["Madrid"],
    ["Barcelona"], ["Lisbon"], ["Zurich"], ["Stockholm"], ["Warsaw"], ["New York"], ["San Francisco"],
    ["Seattle"], ["Austin"], ["Boston"], ["Chicago"], ["Toronto"], ["Vancouver"], ["Singapore"], ["Dubai"],
    ["Sydney"], ["Melbourne"], ["Tokyo"],
]  # fmt: skip
_STATES = {
    "Karnataka": ["Bengaluru", "Mysuru", "Mangaluru", "Hubballi", "Belagavi"],
    "Maharashtra": ["Mumbai", "Navi Mumbai", "Pune", "Nagpur", "Nashik"], "Haryana": ["Gurugram"],
    "Tamil Nadu": ["Chennai", "Coimbatore"], "West Bengal": ["Kolkata"], "Kerala": ["Kochi", "Thiruvananthapuram"],
    "Telangana": ["Hyderabad"], "Delhi": ["New Delhi", "Delhi"], "Uttar Pradesh": ["Noida", "Lucknow"],
    "Gujarat": ["Ahmedabad", "Vadodara", "Surat"], "Rajasthan": ["Jaipur"], "Madhya Pradesh": ["Indore", "Bhopal"],
    "Chandigarh": ["Chandigarh"], "Andhra Pradesh": ["Visakhapatnam"], "Odisha": ["Bhubaneswar"],
}  # fmt: skip
# Words that do not tie a job to another country.
_OPEN = {"remote", "hybrid", "onsite", "on", "site", "office", "in", "or", "and", "worldwide", "anywhere", "global",
         "globally", "apac", "asia", "work", "from", "home", "multiple", "locations", "other", "regions"}  # fmt: skip


def cities_in(text: str) -> list[str]:
    """The names of the first known city in the text, or an empty list."""
    return next((names for names in [*_INDIA, *_ELSEWHERE] if _mentions(text, names)), [])


def state_of(city: str) -> str | None:
    """The Indian state a known city is in."""
    return next((state for state, cities in _STATES.items() if names_of(city)[0] in cities), None)


def in_india(places: list[str]) -> bool:
    return any(_mentions(place, ["India", *(name for names in _INDIA for name in names)]) for place in places)


_CITIES = {name.lower(): name for names in [*_INDIA, *_ELSEWHERE] for name in names}


@lru_cache(maxsize=1000)  # Asked for every job, and slow.
def city_name(typed: str) -> str:
    """The right spelling of a city: "Hydrabad" is Hyderabad."""
    close = difflib.get_close_matches(typed.lower(), _CITIES, n=1, cutoff=0.85)
    return _CITIES[close[0]] if close else typed


def names_of(place: str) -> list[str]:
    """Every name of a city, because Bangalore is also Bengaluru."""
    name = city_name(place)
    return next((names for names in [*_INDIA, *_ELSEWHERE] if name in names), None) or cities_in(place) or [place]


def is_in(place: str, wanted: str) -> bool:
    return _mentions(place, names_of(wanted))


def place_rank(place: str | None, wanted: list[str], only: bool = False) -> int | None:
    """0: a place you want. 1: may suit you. None: tied to another country or, with `only`, to another city.

    Only India is known well enough to rule a job out. Elsewhere, nothing is ruled out.
    """
    if not place or not wanted:
        return 1
    if any(is_in(place, name) for name in wanted):
        return 0
    if not in_india([name for city in wanted for name in names_of(city)]):
        return 1
    if in_india([place]):
        elsewhere = only and cities_in(place) and not _mentions(place, ["Remote"])
        return None if elsewhere else 1
    return None if set(re.findall(r"[^\W\d_]+", place.lower())) - _OPEN else 1


def _mentions(text: str, names: list[str]) -> bool:
    return bool(re.search(rf"\b(?:{'|'.join(map(re.escape, names))})\b", text, re.IGNORECASE))
