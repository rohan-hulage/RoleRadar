"""Foundit (formerly Monster India), read from the index of open jobs that it publishes for programs.

Its job pages refuse programs, so they are never opened. The address of each job holds its title, company and city, and
no description. The index does not give the posting date, but job numbers go up with time, which shows it to within days.
"""

import re
from collections.abc import Iterable
from datetime import date, timedelta

from pydantic import BaseModel

from roleradar.intake import wrong_level
from roleradar.models import Preferences, RawJob
from roleradar.places import cities_in, place_rank
from roleradar.roles import is_other_work, search_terms
from roleradar.sources.boards import labelled_job
from roleradar.sources.http import JobClient, SourceError

INDEX = "https://www.foundit.in/xmlsitemap/"
FRESH_HOURS = 12  # The index changes once a day.
MAX_AGE_DAYS = 21
MAX_FILES = 20
_ENTRY = re.compile(r"<loc>https://www\.foundit\.in/job/([a-z0-9-]+)-(\d+)</loc>\s*<lastmod>(\d{4}-\d\d-\d\d)")
_COMPANY = re.compile(r"/search/([a-z0-9-]+?)-\d+-jobs-career</loc>")
_PLACE = re.compile(r"/search/jobs-in-([a-z0-9-]+)</loc>")
_MOST_PLACE_WORDS = 6
_SPELLING = {
    word.lower(): word
    for word in "AI API AWS BI CI CD CRM DBA DevOps DevSecOps ERP ETL GCP GenAI HR II III IT IV JP LLM LLP ML MLOps QA SAP SQL SRE"
    " UI UX VMware and of in for to with".split()
} | {"amp": "&"} | dict.fromkeys(("nbsp", "ndash", "mdash", "quot"), "")  # Left over from HTML.


class Entry(BaseModel):
    """One line of the index."""

    words: str  # title-company-city
    number: int
    changed_on: date


def collect(client: JobClient, wanted: Preferences, today: date) -> list[RawJob]:
    """The jobs of the last weeks with a title and place that you want.

    Without a description there is nothing else to go by, so the title must have the whole name of the work, such as
    "DevOps Engineer".
    """
    files = re.findall(r"/(active-jobs-sitemap\d+\.xml\.gz)</loc>", client.get_text(f"{INDEX}sitemap-index.xml"))
    if not files:
        raise SourceError("its index was not in the expected format. It may have changed.")
    companies = set(_COMPANY.findall(client.get_text(f"{INDEX}jobs-by-company-sitemap.xml.gz")))
    places = {*_PLACE.findall(client.get_text(f"{INDEX}jobs-by-locations-sitemap.xml.gz")), "india"}
    entries = [entry for file in files[:MAX_FILES] for entry in read_index(client.get_text(INDEX + file))]
    return choose(entries, companies, places, wanted, today)


def read_index(text: str) -> list[Entry]:
    return [Entry(words=words, number=int(number), changed_on=day) for words, number, day in _ENTRY.findall(text)]


def choose(
    entries: Iterable[Entry], companies: set[str], places: set[str], wanted: Preferences, today: date
) -> list[RawJob]:
    names = "|".join(re.escape(term) for term in search_terms(wanted.titles))
    named = re.compile(rf"\b(?:{names})\b", re.IGNORECASE)
    jobs: dict[tuple[str, str, str], RawJob] = {}
    for entry, posted_on in _with_dates(entries):  # Newest first.
        if posted_on < today - timedelta(days=MAX_AGE_DAYS):
            break
        if (parts := split(entry.words, companies, places)) is None:
            continue
        title = _in_words(parts[0])
        if not names or not named.search(title) or is_other_work(title, wanted.titles):
            continue
        if (place := _place(parts[2], wanted)) is None:
            continue
        job = labelled_job(
            source="Foundit",
            url=f"https://www.foundit.in/job/{entry.words}-{entry.number}",
            title=title,
            company=_in_words(parts[1]),
            places=[place],
            posted=posted_on.isoformat(),
            body=f"Job number: {entry.number}",
        ).model_copy(update={"partial": True})
        if not wrong_level(job, wanted):
            jobs[parts] = job  # Some jobs are posted again and again. The oldest one stays, so it is listed once.
    return list(jobs.values())


def _with_dates(entries: Iterable[Entry]) -> Iterable[tuple[Entry, date]]:
    """Newest first. A job cannot be newer than any change to a job with a higher number."""
    latest = date.max
    for entry in sorted(entries, key=lambda entry: entry.number, reverse=True):
        latest = min(latest, entry.changed_on)
        yield entry, latest


def split(words: str, companies: set[str], places: set[str]) -> tuple[str, str, str] | None:
    """Title, company and place. None unless both the company and the place are in Foundit's own lists."""
    parts = words.split("-")
    best: tuple[int, int] | None = None
    for end in range(len(parts) - 1, max(1, len(parts) - 1 - _MOST_PLACE_WORDS), -1):
        if "-".join(parts[end:]) not in places:
            continue
        start = next((i for i in range(1, end) if "-".join(parts[i:end]) in companies), None)
        if start is not None and (best is None or end - start > best[1] - best[0]):
            best = (start, end)
    return best and ("-".join(parts[: best[0]]), "-".join(parts[best[0] : best[1]]), "-".join(parts[best[1] :]))


def _in_words(slug: str) -> str:
    """ "aws-cloud-engineer" as "AWS Cloud Engineer"."""
    text = " ".join(filter(None, (_SPELLING.get(word, word.capitalize()) for word in slug.split("-"))))
    return text[:1].upper() + text[1:]


def _place(slug: str, wanted: Preferences) -> str | None:
    """None if it does not suit you. If you chose cities, a town that is not known well enough does not."""
    name = slug.replace("-", " ").title()
    if name in ("India", "Remote"):
        return "India" if name == "India" else "India (Remote)"
    city = cities_in(name)
    place = f"{(city or [name])[0]}, India"
    rank = place_rank(place, wanted.locations, wanted.only_places)
    return None if rank is None or (wanted.only_places and not city) else place
