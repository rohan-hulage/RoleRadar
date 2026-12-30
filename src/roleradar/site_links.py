"""Links that open a job site's own search, already filtered, in your browser.

These sites forbid programs, or block them, so the app never opens the links itself. It only writes them for you to click.
The filters are those that each site took from a link on 30 December 2026.
"""

import re
from urllib.parse import quote, urlencode

from pydantic import BaseModel

from roleradar.places import city_name, in_india, names_of, state_of


class SiteLink(BaseModel):
    site: str
    url: str
    filters: list[str]  # What the site's search is filtered by, in words.


def site_links(title: str, place: str, years: float | None) -> list[SiteLink]:
    """One link for each site. All but LinkedIn only have jobs in India."""
    city = city_name(place)
    links = [_linkedin(title, city)]
    if in_india([city]):
        whole_years = None if years is None else round(years)
        links = [_naukri(title, city, whole_years), *links, _indeed(title, city), _instahyre(title, city, whole_years)]
    return links


def _naukri(title: str, city: str, years: int | None) -> SiteLink:
    words = {"k": title.lower(), "l": city.lower(), "experience": years, "jobAge": 30, "sort": "f"}
    path = f"{_dashed(title)}-jobs-in-{_dashed(city)}"
    return _link("Naukri", f"https://www.naukri.com/{path}", words, ["title", "city", _years(years), "last 30 days", "newest first"])


def _linkedin(title: str, city: str) -> SiteLink:
    """It drops a city of its own from the link, but takes one in the search words. It sorts loosely, so only one week is asked for."""
    words = {"keywords": f"{title} in {city}", "f_TPR": f"r{7 * 24 * 3600}", "sortBy": "DD"}
    return _link("LinkedIn", "https://www.linkedin.com/jobs/search/", words, ["title", "city", "last 7 days"])


def _indeed(title: str, city: str) -> SiteLink:
    words = {"q": title, "l": ", ".join(filter(None, [city, state_of(city)])), "sort": "date", "fromage": 14}
    return _link("Indeed", "https://in.indeed.com/jobs", words, ["title", "city", "last 14 days", "newest first"])


def _instahyre(title: str, city: str, years: int | None) -> SiteLink:
    listed = "Bangalore" if "Bangalore" in names_of(city) else city  # The only name it lists for Bengaluru.
    words = {"skills": title, "location": listed, "years": years}
    return _link("Instahyre", "https://www.instahyre.com/search-jobs/", words, ["title", "city", _years(years)])


def _link(site: str, address: str, words: dict[str, str | int | None], filters: list[str | None]) -> SiteLink:
    query = urlencode({key: value for key, value in words.items() if value is not None}, quote_via=quote)
    return SiteLink(site=site, url=f"{address}?{query}", filters=[text for text in filters if text])


def _years(years: int | None) -> str | None:
    return None if years is None else f"{years} {'year' if years == 1 else 'years'} of experience"


def _dashed(text: str) -> str:
    return "-".join(re.findall(r"[a-z0-9]+", text.lower()))
