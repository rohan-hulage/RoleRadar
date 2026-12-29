"""Step 2: identify jobs, skip duplicates and expired ones, and shortlist by title."""

import hashlib
import re
from datetime import date, datetime, timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from roleradar.experience import years_asked, years_needed
from roleradar.models import Match, Preferences, RawJob, WorkMode
from roleradar.places import place_rank
from roleradar.roles import is_other_work
from roleradar.scoring import title_match
from roleradar.skills import find_skills

MAX_TEXT = 40_000
MAX_AGE_DAYS = 30  # Older postings have often been filled, even if the company still lists them.
MIN_TITLE_MATCH = 0.6  # The same kind of work, or most of the words.
MIN_SHARED_SKILLS = 4  # Enough to consider a job whose title is different.
MAX_MISSING_YEARS = 1  # A job that asks for more than this above your own experience is left out.
ENOUGH_SKILLS = 8  # More shared skills than this do not move a job higher.

_TRAINEE = re.compile(r"\b(?:intern(?:ship)?|trainee|apprentice\w*|fresher\w*)\b", re.IGNORECASE)
_KEEP_WHOLE = ("himalayas.app", "adzuna.")  # Their terms ask for the link unchanged.
_CLOSED = re.compile(
    r"\b(no longer accepting applications|(?:position|job|role) (?:has been filled|is closed|has expired))\b", re.IGNORECASE
)
_DEADLINE = re.compile(
    r"\b(?:apply (?:by|before)|applications? clos\w+|closing date|deadline|expires?|valid (?:until|through))\b"
    r"[^\n\d]{0,20}?"
    r"(\d{4}-\d{2}-\d{2}|\d{1,2}(?:st|nd|rd|th)? [A-Za-z]{3,9},? \d{4}|[A-Za-z]{3,9} \d{1,2}(?:st|nd|rd|th)?,? \d{4})",
    re.IGNORECASE,
)
_DATE_FORMATS = ("%Y-%m-%d", "%d %B %Y", "%d %b %Y", "%B %d %Y", "%b %d %Y")


def job_id(job: RawJob) -> str:
    """The same words give the same ID, whatever the spacing, case or punctuation."""
    words = " ".join(re.findall(r"\w+", job.text.lower()))
    return hashlib.sha256(words.encode()).hexdigest()[:12]


def clean_url(url: str | None) -> str | None:
    """Drop tracking codes so the same posting has one address."""
    if not url:
        return None
    try:
        parts = urlsplit(url.strip())
    except ValueError:  # Not a valid link. Keep it as the user's own note.
        return url.strip()
    if any(site in parts.netloc.lower() for site in _KEEP_WHOLE):
        return url.strip()
    query = [(k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith("utm_")]
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), urlencode(query), ""))


def role_key(job: RawJob) -> tuple[str, str] | None:
    """Boards repost each other's jobs, so the same role may arrive from two sources."""
    return (job.title.lower(), job.company.lower()) if job.title and job.company else None


def shortlist(jobs: list[RawJob], preferences: Preferences) -> list[RawJob]:
    """Jobs worth scoring, before any LLM cost. The best fit on place, title and skills comes first."""
    ranks = {job_id(job): place_rank(job.place, preferences.locations, preferences.only_places) for job in jobs}
    # Thousands of jobs may be collected, so those tied to another country are dropped before the slower checks.
    # An alert you set up yourself counts as a choice of place, unless you also chose places in Settings.
    jobs = [job for job in jobs if ranks[job_id(job)] is not None or (job.partial and not preferences.only_places)]
    yours = set(preferences.skills)  # Empty if you chose titles yourself. Then the slow look at each text is not needed.
    skills = {job_id(job): len(yours.intersection(find_skills(job.text))) if yours else 0 for job in jobs}

    def suitable(job: RawJob) -> bool:
        if not preferences.titles or job.title is None or title_match(job.title, preferences) >= MIN_TITLE_MATCH:
            return True
        if is_other_work(job.title, preferences.titles):
            return False
        # Without titles of your own, your skills also count, and so do alerts you set up yourself.
        return bool(preferences.skills) and (job.partial or skills[job_id(job)] >= MIN_SHARED_SKILLS)

    def fit(job: RawJob) -> tuple[int, bool, float]:
        place, rank = (job.place or "").lower(), ranks[job_id(job)]
        mode_fits = any(mode.value in place for mode in preferences.work_modes)
        skill_share = min(skills[job_id(job)] / ENOUGH_SKILLS, 1)
        return 1 if rank is None else rank, not mode_fits, -(title_match(job.title or "", preferences) + skill_share)

    return sorted(filter(suitable, jobs), key=fit)


def wrong_level(job: RawJob, preferences: Preferences) -> bool:
    """It asks for much more experience than you have, or is a traineeship and you have worked before."""
    return _wrong_level(job.title, years_needed(job.title, years_asked(job.text)), preferences.years)


def _wrong_level(title: str | None, needed: float | None, years: float | None) -> bool:
    if years is None:
        return False
    return (needed or 0) > years + MAX_MISSING_YEARS or (years >= 1 and bool(_TRAINEE.search(title or "")))


def still_suits(match: Match, preferences: Preferences) -> bool:
    """Whether a job found earlier fits what you want now, so that a changed setting takes effect at once."""
    place = f"{match.place or ''} {'Remote' if match.work_mode == WorkMode.REMOTE else ''}".strip()
    if place_rank(place, preferences.locations, preferences.only_places) is None:
        return False
    if _wrong_level(match.title, match.years_needed, preferences.years):
        return False
    if not preferences.titles or title_match(match.title, preferences) >= MIN_TITLE_MATCH:
        return True
    return bool(preferences.skills) and not is_other_work(match.title, preferences.titles)


def is_too_old(posted_on: date | None, today: date) -> bool:
    return posted_on is not None and today - posted_on > timedelta(days=MAX_AGE_DAYS)


def expired_reason(text: str, today: date) -> str | None:
    if match := _CLOSED.search(text):
        return f"it says '{match[0]}'"
    if match := _DEADLINE.search(text):
        closes = _parse_date(match[1])
        if closes and closes < today:
            return f"it closed on {closes.isoformat()}"
    return None


def _parse_date(text: str) -> date | None:
    text = re.sub(r"(?<=\d)(?:st|nd|rd|th)\b", "", text).replace(",", "")
    for date_format in _DATE_FORMATS:
        try:
            return datetime.strptime(text, date_format).date()
        except ValueError:
            continue
    return None
