"""Turns each API's reply into plain-text jobs.

Facts the API gives separately (title, place, pay) become labelled lines at the top of
the text. A fact the API does not state is left out, never guessed.
"""

import html
import re
from collections.abc import Callable
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import NamedTuple
from urllib.parse import quote, urlencode
from xml.etree import ElementTree

from roleradar.models import RawJob

ARBEITNOW_URL = "https://www.arbeitnow.com/api/job-board-api"
REMOTEOK_URL = "https://remoteok.com/api"
JOBICY_URL = "https://jobicy.com/api/jobs"
HIMALAYAS_URL = "https://himalayas.app/jobs/api/search"
ADZUNA_URL = "https://api.adzuna.com/v1/api/jobs/in/search/1"
_LEVELS = [(1.5, "Entry-level"), (6, "Entry-level,Mid-level"), (99, "Mid-level,Senior")]  # Up to so many years.


def greenhouse_url(board: str) -> str:
    return f"https://boards-api.greenhouse.io/v1/boards/{quote(board, safe='')}/jobs?content=true"


def greenhouse_about_url(board: str) -> str:
    """The name of the company."""
    return f"https://boards-api.greenhouse.io/v1/boards/{quote(board, safe='')}"


def lever_url(board: str) -> str:
    return f"https://api.lever.co/v0/postings/{quote(board, safe='')}?mode=json"


def ashby_url(board: str) -> str:
    return f"https://api.ashbyhq.com/posting-api/job-board/{quote(board, safe='')}?includeCompensation=true"


def himalayas_url(words: str, page: int, years: float | None, india: bool) -> str:
    level = next((name for limit, name in _LEVELS if years is not None and years < limit), None)
    asked = {"q": words, "country": "IN" if india else None, "seniority": level, "ai_training": "hide", "page": page if page > 1 else None}
    return f"{HIMALAYAS_URL}?{urlencode({name: value for name, value in asked.items() if value})}"


def read_himalayas(data) -> list[RawJob]:
    """Remote jobs. Its terms ask for its own link, unchanged, and for closed jobs to be removed."""
    return [
        labelled_job(
            source="Himalayas",
            url=job["applicationLink"],
            title=job["title"],
            company=job["companyName"],
            places=[_countries(job.get("locationRestrictions") or [])],
            mode="Remote",
            salary=_salary(
                job.get("minSalary"), job.get("maxSalary"), job.get("currency"), _HIMALAYAS_PERIODS.get(job.get("salaryPeriod"))
            ),
            closes=_number(job.get("expiryDate")),
            posted=_number(job.get("pubDate")),
            body=html_to_text(job["description"]),
        )
        for job in data["jobs"]
    ]


_HIMALAYAS_PERIODS = {"annual": "year", "monthly": "month", "hourly": "hour"}


def jobicy_url(words: str, india: bool) -> str:
    asked = {"count": 100, "tag": words, "geo": "apac" if india else None}  # It has no list for India alone.
    return f"{JOBICY_URL}?{urlencode({name: value for name, value in asked.items() if value})}"


def read_jobicy(data) -> list[RawJob]:
    """Remote jobs of the last 7 days. Its rules ask to name Jobicy and to keep its own link."""
    return [
        labelled_job(
            source="Jobicy",
            url=job["url"],
            title=html.unescape(job["jobTitle"]),
            company=html.unescape(job["companyName"]),
            places=[_regions(job.get("jobGeo") or "")],
            mode="Remote",
            salary=_salary(
                _number(job.get("salaryMin")), _number(job.get("salaryMax")), job.get("salaryCurrency"),
                _PERIODS.get(job.get("salaryPeriod")),
            ),
            closes=job.get("expiryDate"),
            posted=job.get("pubDate"),
            body=html_to_text(job["jobDescription"]),
        )
        for job in data["jobs"]
    ]  # fmt: skip


_PERIODS = {"yearly": "year", "monthly": "month", "hourly": "hour"}


def _regions(text: str) -> str:
    """ "APAC,  EMEA,  USA" is open to India too, so APAC is named and the rest are counted."""
    names = [_one_line(name) for name in text.split(",")]
    return f"APAC and {len(names) - 1} other regions" if "APAC" in names and len(names) > 1 else ", ".join(names)


def _countries(names: list[str]) -> str:
    """Some jobs list dozens of countries, so India is named first and the rest are counted."""
    names = sorted(names, key=lambda name: name != "India")
    return ", ".join(names) if len(names) <= 3 else f"{names[0]} and {len(names) - 1} other countries"


def _number(value: str | float | None) -> float | None:
    return float(value) if value else None


def adzuna_url(words: str) -> str:
    """Jobs in India. The key is added when the request is sent, so that it is never stored or shown."""
    return f"{ADZUNA_URL}?{urlencode({'what': words, 'results_per_page': 50, 'max_days_old': 30, 'sort_by': 'relevance'})}"


def read_adzuna(data) -> list[RawJob]:
    """Only the first lines of each description are given, so these jobs are marked as partial."""
    return [
        labelled_job(
            source="Adzuna",
            url=job["redirect_url"],
            title=html_to_text(job["title"]),
            company=(job.get("company") or {}).get("display_name"),
            places=[(job.get("location") or {}).get("display_name")],
            # Adzuna's own estimates are left out.
            salary=None
            if str(job.get("salary_is_predicted")) == "1"
            else _salary(job.get("salary_min"), job.get("salary_max"), "INR", "year"),
            posted=job.get("created"),
            body=html_to_text(job.get("description") or ""),
        ).model_copy(update={"partial": True})
        for job in data["results"]
    ]


def read_arbeitnow(data) -> list[RawJob]:
    return [
        labelled_job(
            source="Arbeitnow",
            url=job["url"],
            title=job["title"],
            company=job["company_name"],
            places=[job.get("location")],
            # False does not say whether the job is hybrid or on site, so nothing is claimed.
            mode="Remote" if job.get("remote") else None,
            posted=job.get("created_at"),
            body=html_to_text(job["description"]),
        )
        for job in data["data"]
    ]


# Remote OK's anti-spam line. The tag in it is the reader's own IP address, encoded.
_REMOTEOK_TAG = re.compile(r"Please mention the word\b.*", re.DOTALL)


def read_remoteok(data) -> list[RawJob]:
    jobs = []
    for job in data:
        if "position" not in job:  # The first item is a legal notice.
            continue
        body = _REMOTEOK_TAG.sub("", html_to_text(_fix_encoding(job["description"])))
        jobs.append(
            labelled_job(
                source="Remote OK",
                url=job["url"],
                title=_fix_encoding(job["position"]),
                company=_fix_encoding(job["company"]),
                places=[_fix_encoding(job.get("location") or "")],
                mode="Remote",
                posted=job.get("date"),
                # salary_min and salary_max have no stated currency, so they are not used.
                body=body,
            )
        )
    return jobs


def read_greenhouse(data, company: str) -> list[RawJob]:
    return [
        labelled_job(
            source="Greenhouse",
            url=job["absolute_url"],
            title=job["title"],
            company=company,
            places=[(job.get("location") or {}).get("name")],
            closes=job.get("application_deadline"),
            posted=job.get("first_published"),
            body=html_to_text(html.unescape(job["content"])),  # The HTML arrives escaped.
        )
        for job in data["jobs"]
    ]


_LEVER_PERIODS = {"per-year-salary": "year", "per-month-salary": "month", "per-hour-wage": "hour"}


def read_lever(data, company: str) -> list[RawJob]:
    jobs = []
    for job in data:
        places = job.get("categories") or {}
        pay = job.get("salaryRange") or {}
        lists = [f"{part['text'].rstrip(':')}:\n{html_to_text(part['content'])}" for part in job.get("lists") or []]
        jobs.append(
            labelled_job(
                source="Lever",
                url=job["hostedUrl"],
                title=job["text"],
                company=company,
                places=places.get("allLocations") or [places.get("location")],
                mode=_mode(job.get("workplaceType")),
                posted=job.get("createdAt"),
                salary=_salary(
                    pay.get("min"), pay.get("max"), pay.get("currency"), _LEVER_PERIODS.get(pay.get("interval"))
                ),
                body="\n".join([job.get("descriptionPlain") or "", *lists, job.get("additionalPlain") or ""]),
            )
        )
    return jobs


_ASHBY_PERIODS = {"1 YEAR": "year", "1 MONTH": "month", "1 HOUR": "hour"}


def read_ashby(data, company: str) -> list[RawJob]:
    jobs = []
    for job in data["jobs"]:
        if not job.get("isListed", True):
            continue
        parts = (job.get("compensation") or {}).get("summaryComponents") or []
        pay = next((part for part in parts if part.get("compensationType") == "Salary"), {})
        jobs.append(
            labelled_job(
                source="Ashby",
                url=job["jobUrl"],
                title=job["title"],
                company=company,
                places=[job.get("location"), *(p.get("location") for p in job.get("secondaryLocations") or [])],
                mode=_mode(job.get("workplaceType")),
                posted=job.get("publishedAt"),
                salary=_salary(
                    pay.get("minValue"), pay.get("maxValue"), pay.get("currencyCode"),
                    _ASHBY_PERIODS.get(pay.get("interval")),
                ),
                body=html_to_text(job["descriptionHtml"]),
            )
        )  # fmt: skip
    return jobs


# A Keka board is "acme/<the number of its careers page>". The number is only on that page.
_KEKA_NUMBER = re.compile(r"/ats/documents/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})/")
_KEKA_PERIODS = {3: "month", 4: "year"}  # With any other number, the unit of the pay is not clear.


def keka_page_url(name: str) -> str:
    return f"https://{name}.keka.com/careers/"


def keka_board(name: str, page: str) -> str | None:
    number = _KEKA_NUMBER.search(page)
    return f"{name}/{number[1]}" if number else None


def keka_about_url(board: str) -> str:
    return f"{keka_page_url(board.split('/')[0])}api/organization/default/careerportalinfo"


def keka_url(board: str) -> str:
    name, number = board.split("/")
    return f"{keka_page_url(name)}api/embedjobs/default/active/{number}"


def read_keka(data, company: str, board: str) -> list[RawJob]:
    jobs = []
    for job in data:
        places = [
            ", ".join(filter(None, (place.get("city"), place.get("countryName")))) if place.get("city") else place.get("name")
            for place in job.get("jobLocations") or []
        ]
        pay, years = job.get("salaryRange") or {}, _one_line(job.get("experience") or "")
        period = _KEKA_PERIODS.get(pay.get("salaryPeriod"))
        jobs.append(
            labelled_job(
                source="Keka",
                url=f"{keka_page_url(board.split('/')[0])}jobdetails/{job['id']}",
                title=job["title"],
                company=company,
                places=places,
                experience=f"{years} years" if re.search(r"\d$", years) else years,
                salary=_salary(pay.get("minimum"), pay.get("maximum"), pay.get("currency"), period) if period else None,
                posted=job.get("publishedOn"),
                body=html_to_text(job.get("description") or ""),
            )
        )
    return jobs


def zoho_url(board: str) -> str:
    """Its feed. A board is "acme.zohorecruit.in" or, for companies elsewhere, "acme.zohorecruit.com"."""
    return f"https://{board}/jobs/Careers/rss"


_ZOHO_HEAD = re.compile(r"\s*Category:[^<]*(?:<br\s*/?>\s*)*Location:\s*([^<]*?)\s*<br\s*/?>", re.IGNORECASE)
_PLACE_LINE = re.compile(r"^[ \t]*(?:job |work )?location[ \t]*[:\-–][ \t]*(\S.{1,79})$", re.IGNORECASE | re.MULTILINE)


def read_zoho(text: str, company: str) -> list[RawJob]:
    jobs = []
    for item in read_feed(text)[1]:
        body = item.findtext("description") or ""
        head = _ZOHO_HEAD.match(body)
        words = html_to_text(body[head.end() :] if head else body)
        stated = html.unescape(head[1]) if head else ""
        if not stated and (line := _PLACE_LINE.search(words)):  # Many leave the field empty and write it in the text.
            stated = line[1]
        jobs.append(
            labelled_job(
                source="Zoho Recruit",
                url=item.findtext("link") or "",
                title=item.findtext("title") or "",
                company=company,
                places=[stated],
                posted=_feed_date(item.findtext("pubDate")),
                body=words,
            )
        )
    return jobs


def teamtailor_url(board: str) -> str:
    return f"https://{board}.teamtailor.com/jobs.rss?per_page=200"


_TT = "{https://teamtailor.com/locations}"
_TEAMTAILOR_MODES = {"fully": "Remote", "hybrid": "Hybrid"}


def read_teamtailor(text: str, company: str) -> list[RawJob]:
    jobs = []
    for item in read_feed(text)[1]:
        places = [
            ", ".join(filter(None, (place.findtext(f"{_TT}city") or place.findtext(f"{_TT}name"), place.findtext(f"{_TT}country"))))
            for place in item.iter(f"{_TT}location")
        ]
        jobs.append(
            labelled_job(
                source="Teamtailor",
                url=item.findtext("link") or "",
                title=item.findtext("title") or "",
                company=company,
                places=places,
                mode=_TEAMTAILOR_MODES.get(item.findtext("remoteStatus") or ""),
                posted=_feed_date(item.findtext("pubDate")),
                body=html_to_text(item.findtext("description") or ""),
            )
        )
    return jobs


def read_feed(text: str) -> tuple[str, list[ElementTree.Element]]:
    """The title of an RSS feed and its items."""
    head = text.split("<item", 1)[0]
    if "<rss" not in head or "<!DOCTYPE" in head or "<!ENTITY" in head:  # Entities can make a small file huge.
        raise ValueError("not a feed")
    try:
        channel = ElementTree.fromstring(text.strip().encode()).find("channel")
    except ElementTree.ParseError as error:
        raise ValueError("a damaged feed") from error
    return ("", []) if channel is None else (channel.findtext("title") or "", channel.findall("item"))


def _feed_date(text: str | None) -> str | None:
    """In the last days of December, Zoho writes "Mon, 28 Dec 2027" for a day in 2026. The weekday shows the right year."""
    try:
        day = parsedate_to_datetime(text or "").date()
        before = day.replace(year=day.year - 1)
    except (ValueError, TypeError):
        return None
    names = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
    named = (text or "").strip()[:3]
    return (before if names[day.weekday()] != named == names[before.weekday()] else day).isoformat()


class CompanyList(NamedTuple):
    """How to read the public job list that a hiring system keeps for each company."""

    name: str
    url: Callable[[str], str]
    read: Callable[..., list[RawJob]]  # The reply, the company and the board.
    is_feed: bool = False
    about_url: Callable[[str], str] | None = None  # Says whose list it is.
    owner: Callable[..., str] | None = None  # The same, from the list itself.


# Each gives every open job of a company.
HIRING_SYSTEMS = {
    "greenhouse": CompanyList("Greenhouse", greenhouse_url, lambda data, company, _: read_greenhouse(data, company), about_url=greenhouse_about_url),
    "lever": CompanyList("Lever", lever_url, lambda data, company, _: read_lever(data, company)),
    "ashby": CompanyList("Ashby", ashby_url, lambda data, company, _: read_ashby(data, company)),
    "keka": CompanyList("Keka", keka_url, read_keka, about_url=keka_about_url),
    "zoho": CompanyList(
        "Zoho Recruit", zoho_url, lambda text, company, _: read_zoho(text, company), is_feed=True,
        owner=lambda text: re.sub(r"\s*-\s*Careers$", "", read_feed(text)[0]),
    ),
    "teamtailor": CompanyList(
        "Teamtailor", teamtailor_url, lambda text, company, _: read_teamtailor(text, company), is_feed=True, owner=lambda text: read_feed(text)[0]
    ),
}  # fmt: skip


def labelled_job(
    *,
    source: str,
    url: str,
    title: str,
    company: str | None,
    places: list[str | None],
    body: str,
    mode: str | None = None,
    salary: str | None = None,
    experience: str | None = None,
    closes: str | float | None = None,
    posted: str | float | None = None,
) -> RawJob:
    """A job whose known facts are labelled lines at the top of its text."""
    title, company = _one_line(title), _one_line(company or "") or None
    place = "; ".join(dict.fromkeys(_one_line(p) for p in places if p and p.strip()))
    if mode and mode.lower() not in place.lower():
        place = f"{place} ({mode})" if place else mode
    labels = {
        "Title": title,
        "Company": company,
        "Location": place,
        "Experience": experience,
        "Salary": salary,
        "Apply by": _date(closes),
    }
    head = "\n".join(f"{label}: {value}" for label, value in labels.items() if value)
    return RawJob(
        text=f"{head}\n\n{body.strip()}",
        source=source,
        url=url,
        title=title,
        company=company,
        place=place or None,
        posted_on=_date(posted),
        closes_on=_date(closes),
    )


def _date(value: str | float | None) -> date | None:
    """APIs give an ISO date, or seconds or milliseconds since 1970."""
    try:
        if isinstance(value, int | float):
            return datetime.fromtimestamp(value / 1000 if value > 1e11 else value, UTC).date()
        return date.fromisoformat(value[:10]) if value else None
    except (ValueError, OverflowError, OSError):
        return None


def _mode(value: str | None) -> str | None:
    return {"remote": "Remote", "hybrid": "Hybrid", "onsite": "Onsite", "on-site": "Onsite"}.get((value or "").lower())


def _salary(low: float | None, high: float | None, currency: str | None, period: str | None) -> str | None:
    """Only a complete salary is worth stating."""
    amounts = [f"{amount:g}" if amount < 1e5 else f"{amount:.0f}" for amount in (low, high) if amount]
    if not amounts or not currency or not period:
        return None
    return f"{currency} {' - '.join(amounts)} per {period}"


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _fix_encoding(text: str) -> str:
    """Remote OK sends UTF-8 text that was decoded as Latin-1: 'We\\xe2\\x80\\x99re' for 'We’re'."""
    try:
        return text.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text


class _TextMaker(HTMLParser):
    _BLOCKS = {"p", "div", "br", "ul", "ol", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "blockquote"}
    _HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
    _HIDDEN = {"script", "style"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._hidden = 0
        self._bullet = False

    def handle_starttag(self, tag, attrs):
        if tag in self._HIDDEN:
            self._hidden += 1
        if tag in self._BLOCKS:
            self.parts.append("\n")
        if tag == "li":
            self._bullet = True

    def handle_endtag(self, tag):
        if tag in self._HIDDEN:
            self._hidden = max(0, self._hidden - 1)
        if tag in self._HEADINGS:
            self.parts.append(":")
        if tag in self._BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._hidden:
            return
        if self._bullet and data.strip():
            self.parts.append("- ")
            self._bullet = False
        self.parts.append(re.sub(r"\s+", " ", data))


_LEFTOVER_TAG = re.compile(r"</(?:p|div|ul|ol|li|h[1-6]|strong|span)>", re.IGNORECASE)


def html_to_text(markup: str) -> str:
    """Plain text that keeps lines, bullets and headings."""
    text = _strip_tags(markup)
    if _LEFTOVER_TAG.search(text):  # Some employers paste HTML inside HTML, so one more pass is needed.
        text = _strip_tags(text.replace("\n", "<br>"))
    return text


def _strip_tags(markup: str) -> str:
    maker = _TextMaker()
    maker.feed(markup)
    maker.close()
    lines = [_one_line(line) for line in "".join(maker.parts).splitlines()]
    return "\n".join(re.sub(r"[:?]+:$", ":", line) for line in lines if line not in ("", ":"))
