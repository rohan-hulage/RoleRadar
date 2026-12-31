"""Links that open a job site's own search, already filtered, in your browser.

These sites forbid programs, or block them, so the app never opens the links itself. It only writes them for you to click.
The filters are those that each site took from a link on 30 and 31 December 2026.
"""

import re
from urllib.parse import quote, urlencode

from pydantic import BaseModel

from roleradar.places import city_name, in_india, names_of, state_of

REMOTE, INDIA = "Remote", "India"


class SiteLink(BaseModel):
    site: str
    search: str  # What it looks for, in words.
    url: str
    filters: list[str]  # What the site's search is filtered by, in words.


def site_places(places: list[str]) -> list[str]:
    """Where you can search: your own cities, remote jobs and, if you look for work there, the whole of India."""
    cities = [city_name(place) for place in places if place.title() not in (REMOTE, INDIA)]
    return list(dict.fromkeys([*cities, REMOTE, *([INDIA] if in_india(places) else [])]))


def site_links(titles: list[str], places: list[str], years: float | None, in_country: bool = True) -> list[SiteLink]:
    """Searches for any of the titles in any of the places, in as few links as each site allows.

    All sites but LinkedIn only have jobs in India.
    """
    titles, places = list(dict.fromkeys(titles)), list(dict.fromkeys(map(city_name, places)))
    if not titles:
        return []
    whole_years = None if years is None else round(years)
    here = [place for place in places if (in_country if place == REMOTE else in_india([place]))]
    # Remote is a filter of its own on these two, and would also apply to the cities, so it gets its own link.
    return [
        *(_naukri(titles, group, whole_years) for group in _remote_apart(here)),
        *(_linkedin(titles, group, in_country) for group in _remote_apart(places)),
        *(_indeed(titles, place) for place in here),
        *([_instahyre(titles, here, whole_years)] if here else []),
    ]


def _remote_apart(places: list[str]) -> list[list[str]]:
    return [group for group in ([p for p in places if p != REMOTE], [p for p in places if p == REMOTE]) if group]


def _naukri(titles: list[str], places: list[str], years: int | None) -> SiteLink:
    remote = places == [REMOTE]
    names = ", ".join(_plain(titles)).lower()
    words = {"k": names, "l": None if remote else ", ".join(places).lower(), "wfhType": 2 if remote else None}
    words |= {"experience": years, "jobAge": 30, "sort": "f"}
    path = f"{_dashed(names)}-jobs" + ("" if remote else f"-in-{_dashed(places[0])}")
    filters = [_years(years), "last 30 days", "newest first"]
    return _link("Naukri", titles, places, f"https://www.naukri.com/{path}", words, filters)


def _linkedin(titles: list[str], places: list[str], in_country: bool) -> SiteLink:
    """It reads the search words as a sentence, cities included. It sorts loosely, so only one week is asked for."""
    remote = places == [REMOTE]
    where = ([INDIA] if in_country else []) if remote else places
    words = {"keywords": " in ".join(filter(None, [_any_of(titles), _any_of(where)])), "f_WT": 2 if remote else None}
    words |= {"f_TPR": f"r{7 * 24 * 3600}", "sortBy": "DD"}
    return _link("LinkedIn", titles, places, "https://www.linkedin.com/jobs/search/", words, ["last 7 days"])


def _indeed(titles: list[str], place: str) -> SiteLink:
    """It takes one place at a time."""
    query = titles[0] if len(titles) == 1 else " or ".join(f"({title})" for title in _plain(titles))
    words = {"q": query, "l": ", ".join(filter(None, [place, state_of(place)])), "sort": "date", "fromage": 14}
    return _link("Indeed", titles, [place], "https://in.indeed.com/jobs", words, ["last 14 days", "newest first"])


def _instahyre(titles: list[str], places: list[str], years: int | None) -> SiteLink:
    # Without a place it searches everywhere, and it only has jobs in India.
    listed = None if INDIA in places else ",".join(map(_instahyre_name, places))
    words = {"skills": ",".join(_plain(titles)) if len(titles) > 1 else titles[0], "location": listed, "years": years}
    return _link("Instahyre", titles, places, "https://www.instahyre.com/search-jobs/", words, [_years(years)])


def _instahyre_name(place: str) -> str:
    if place == REMOTE:
        return "Work From Home"
    return "Bangalore" if "Bangalore" in names_of(place) else place  # The only name it lists for Bengaluru.


def _plain(titles: list[str]) -> list[str]:
    """Without the signs that separate one title from the next."""
    return [" ".join(re.sub(r'[,()"]', " ", title).split()) for title in titles]


def _any_of(names: list[str]) -> str:
    return " or ".join(filter(None, [", ".join(names[:-1]), *names[-1:]]))


def _link(
    site: str, titles: list[str], places: list[str], address: str, words: dict[str, str | int | None], filters: list[str | None]
) -> SiteLink:
    query = urlencode({key: value for key, value in words.items() if value is not None}, quote_via=quote)
    roles = titles[0] if len(titles) == 1 else f"{len(titles)} roles"
    where = f"{len(places)} places" if len(places) > 1 else "remote" if places == [REMOTE] else places[0]
    search = f"{roles}, remote" if where == "remote" else f"{roles} in {where}"
    return SiteLink(site=site, search=search, url=f"{address}?{query}", filters=[t for t in ["role", "place", *filters] if t])


def _years(years: int | None) -> str | None:
    return None if years is None else f"{years} {'year' if years == 1 else 'years'} of experience"


def _dashed(text: str) -> str:
    return "-".join(re.findall(r"[a-z0-9]+", text.lower()))
