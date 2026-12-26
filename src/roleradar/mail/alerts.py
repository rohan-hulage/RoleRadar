"""Turns the job alert emails of Naukri, LinkedIn, Indeed, Cutshort and others into jobs.

Links in an email are never opened. Each one is reduced to the job's public address,
because the original can contain codes that identify you or sign you in.
"""

import email
import email.policy
import re
from collections import Counter
from datetime import date
from email.message import EmailMessage
from email.utils import parseaddr, parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import unquote, urlencode

from roleradar.models import RawJob
from roleradar.sources import Collected
from roleradar.sources.boards import html_to_text, labelled_job

# Sender address, or a domain with its subdomains -> the name shown to the user.
SENDERS = {
    "jobalerts-noreply@linkedin.com": "LinkedIn",
    "naukri.com": "Naukri",
    "indeed.com": "Indeed",
    "indeedemail.com": "Indeed",
    "indeedmail.com": "Indeed",
    "cutshort.io": "Cutshort",
    "instahyre.com": "Instahyre",
    "foundit.in": "Foundit",
    "hirist.tech": "Hirist",
    "hirist.com": "Hirist",
    "wellfound.com": "Wellfound",
}
MAX_CARD_LINES = 8
_CONFIRMATIONS = "indeedapply@indeed.com"  # Says that you applied, so it holds no new jobs.
_SUGGESTIONS = "@match.indeed.com"

# How each site writes the address of one job, and the public address made from it.
_JOB_LINKS = [
    (re.compile(rf"https?://(?:[\w-]+\.)?{pattern}", re.IGNORECASE), address)
    for pattern, address in (
        (r"linkedin\.com/(?:comm/)?jobs/view/(?:[\w%-]*-)?(\d{6,})", "https://www.linkedin.com/jobs/view/{}"),
        (r"naukri\.com/(?:jd/)?(job-listings-[\w-]*\d{6,})", "https://www.naukri.com/{}"),
        (r"indeed\.com/[^\s\"<>]*?[?&]jk=([0-9a-f]{16})\b", "https://in.indeed.com/viewjob?jk={}"),
        (r"cutshort\.io/job/([\w-]+-\w{8})\b", "https://cutshort.io/job/{}"),
        (r"instahyre\.com/(job-\d+[\w-]*)", "https://www.instahyre.com/{}/"),
        (r"foundit\.in/job/([\w-]*\d{6,})", "https://www.foundit.in/job/{}"),
        (r"hirist\.(?:tech|com)/j/([\w-]*\d{5,})", "https://www.hirist.tech/j/{}"),
        (r"wellfound\.com/jobs/(\d{5,}[\w-]*)", "https://wellfound.com/jobs/{}"),
    )
]

# Buttons, badges and ages. They say nothing about the job itself.
_NOISE = re.compile(
    r"^(?:view(?: this)?(?: job| details)?|(?:easy )?apply(?: now)?|save|new|promoted|actively (?:recruiting|hiring)"
    r"|be an early applicant|fast growing|posted .*|(?:just|few) .* ago|\d+\+? .* ago|\d+\+? (?:connections?|applicants?"
    r"|(?:school|company) alum\w*).*|\d\.\d|\W*)$",
    re.IGNORECASE,
)
_FOOTER = re.compile(
    r"\b(?:unsubscribe|manage (?:your )?(?:job )?alerts?|(?:see|view) all|this email was|you are receiving|©|copyright"
    r"|privacy policy)",
    re.IGNORECASE,
)


def read_alerts(messages: list[bytes]) -> Collected:
    """Sites also send other email, so a site is only a problem if none of its emails holds a job."""
    found, emails, readable = Collected(), Counter(), set()
    for message in messages:
        parsed = email.message_from_bytes(message, policy=email.policy.default)
        if _address(parsed) == _CONFIRMATIONS:
            continue
        source = _source(parsed) or "an unknown sender"
        emails[source] += 1
        if jobs := read_alert(message):
            found.jobs += jobs
            readable.add(source)
    found.problems += [
        f"Email: found no jobs in the {count} emails from {source}. They may be other news, or have a new layout."
        for source, count in emails.items()
        if source not in readable
    ]
    return found


def read_alert(message: bytes) -> list[RawJob]:
    """The jobs in one alert. An email from anyone else gives none."""
    parsed = email.message_from_bytes(message, policy=email.policy.default)
    came_on = _day(parsed)
    return [job.model_copy(update={"emailed_on": came_on}) for job in _jobs_in(parsed)]


def _jobs_in(parsed: EmailMessage) -> list[RawJob]:
    source = _source(parsed)
    body = parsed.get_body(preferencelist=("html",)) if source else None
    if body is None:
        return []
    try:
        markup = body.get_content()
        if _address(parsed).endswith(_SUGGESTIONS):
            return _suggestion(str(parsed["Subject"] or ""), markup)
        reader = _CardReader()
        reader.feed(markup)
        reader.close()
    except (LookupError, ValueError):  # A character set that does not exist, or a broken part.
        return []
    jobs = [_job(source, url, lines) for url, lines in reader.cards.items()]
    return [job for job in jobs if job]


def is_genuine(message: bytes) -> bool:
    """Gmail's own check that the sender address was not forged."""
    parsed = email.message_from_bytes(message, policy=email.policy.default)
    # Gmail adds its result at the top. One lower down could have come with the email.
    result = str((parsed.get_all("Authentication-Results") or [""])[0])
    return result.strip().lower().startswith("mx.google.com") and bool(re.search(r"\bdmarc=pass\b", result, re.IGNORECASE))


def _suggestion(subject: str, markup: str) -> list[RawJob]:
    """Indeed also sends one job at a time, as "Title @ Company". Its links only hold codes that identify you.

    So the job's address is a search on Indeed for the same title and company.
    """
    title, at, company = subject.rpartition(" @ ")
    lines = [_visible(line) for line in html_to_text(markup).splitlines()]
    start = next((i for i, line in enumerate(lines) if at and line.startswith(f"{company} · ")), None)
    if start is None:
        return []
    details = lines[start + 1 :]
    # After the job come notes about your own profile there.
    end = next((i for i, line in enumerate(details) if line.startswith(("View full job", "Learn more", "Keep your profile"))), 0)
    skip = re.compile(r"This is a bad match|Meets your minimum.*|Job (?:details|description preview):", re.IGNORECASE)
    kept = [line for line in details[:end] if line and not _NOISE.match(line) and not skip.fullmatch(line)]
    job = labelled_job(
        source="Indeed",
        url="https://in.indeed.com/jobs?" + urlencode({"q": f"{title} {company}"}),
        title=title,
        company=company,
        places=[lines[start].partition(" · ")[2]],
        body="\n".join(kept),
    )
    return [job.model_copy(update={"partial": True})]


def _day(message: EmailMessage) -> date | None:
    try:
        return parsedate_to_datetime(str(message["Date"])).date()
    except (TypeError, ValueError):
        return None


def _address(message: EmailMessage) -> str:
    senders = message.get_all("From") or []
    return parseaddr(str(senders[0]))[1].lower() if len(senders) == 1 else ""


def _source(message: EmailMessage) -> str | None:
    address = _address(message)
    domain = address.rpartition("@")[2]
    return next((name for sender, name in SENDERS.items() if address == sender or f".{domain}".endswith(f".{sender}")), None)


def _job_url(link: str) -> str | None:
    link = unquote(link)
    found = ((pattern.search(link), address) for pattern, address in _JOB_LINKS)
    return next((address.format(match[1]) for match, address in found if match), None)


class _CardReader(HTMLParser):
    """Collects the lines of text that belong to each job link, in reading order."""

    _BREAKS = {"p", "div", "br", "td", "tr", "table", "li", "h1", "h2", "h3", "h4", "a"}
    _HIDDEN = {"style", "script", "title"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.cards: dict[str, list[str]] = {}
        self._current: str | None = None
        self._line = ""
        self._hidden = False

    def handle_starttag(self, tag, attrs):
        if tag in self._BREAKS:
            self._end_line()
        if tag in self._HIDDEN:
            self._hidden = True
        if tag == "a" and (url := _job_url(dict(attrs).get("href") or "")):
            self._current = url
            self.cards.setdefault(url, [])

    def handle_endtag(self, tag):
        if tag in self._BREAKS:
            self._end_line()
        if tag in self._HIDDEN:
            self._hidden = False

    def handle_data(self, data):
        if not self._hidden:
            self._line += data

    def close(self):
        super().close()
        self._end_line()

    def _end_line(self) -> None:
        line, self._line = _visible(self._line), ""
        if _FOOTER.search(line):
            self._current = None
        if not line or self._current is None or _NOISE.match(line):
            return
        card = self.cards[self._current]
        if line not in card and len(card) < MAX_CARD_LINES:
            card.append(line)


def _visible(line: str) -> str:
    return " ".join(re.sub(r"[\u200b-\u200f\u034f\ufeff\u00ad]", "", line).split())


def _job(source: str, url: str, lines: list[str]) -> RawJob | None:
    if not lines:
        return None
    title, *rest = lines
    company, place = _company_and_place(url, title, rest)
    other = [line for line in rest if line not in (company, place, f"{company} · {place}")]
    job = labelled_job(source=source, url=url, title=title, company=company, places=[place], body="\n".join(other))
    return job.model_copy(update={"partial": True})


def _company_and_place(url: str, title: str, lines: list[str]) -> tuple[str | None, str | None]:
    """Only what the email clearly states. Anything else stays as an unlabelled line."""
    for line in lines:
        company, dot, place = line.partition(" · ")
        if dot:
            return company.strip(), place.strip()
    # Naukri's address spells out title, company and place in that order, which confirms each line.
    rest = url.partition("job-listings-")[2]
    if not rest.startswith(_slug(title)):
        return None, None
    rest = rest.removeprefix(_slug(title)).strip("-")
    found: list[str | None] = [None, None]
    for index in range(2):
        for line in lines:
            # A long name is cut off, as in "Oakrill Tec...", so its last word does not count.
            slug = _slug(line.rpartition(" ")[0] if line.endswith("...") else line.removeprefix("Hybrid - "))
            before, match, after = f"-{rest}-".partition(f"-{slug}-") if slug else ("", "", "")
            if match and (index or not before):  # The end of a cut-off company can stand before the place.
                found[index], rest = line, after.strip("-")
                break
    return found[0], found[1]


def _slug(text: str) -> str:
    return "-".join(re.findall(r"[a-z0-9]+", text.lower()))
