"""What a job pays: as the posting states it, or as reported by others on the web."""

import re
from datetime import date, timedelta

from pydantic import BaseModel

from roleradar.grounding import amount_in
from roleradar.models import JobDetails, Match
from roleradar.roles import names_a_job
from roleradar.storage import Store

KEEP_DAYS = 60  # Reported salaries change slowly, and searches are limited.
_PER_YEAR = {"year": 1, "month": 12}
_SYMBOLS = {"USD": "$", "EUR": "€", "GBP": "£"}
_RANGE = re.compile(r"^\W*RANGE\W+([A-Z]{3})\s+([\d,]+)(?:\s*(?:-|–|to)\s*([\d,]+))?\s+per year\W*$", re.MULTILINE)


class Quote(BaseModel):
    url: str
    title: str
    text: str


class PayReport(BaseModel):
    """Pay found on the web. Without an amount, nothing reliable was found."""

    amount: str | None = None  # Such as "₹19–22 lakh a year".
    about: str = ""  # Whose pay it is: the exact role, or only something close to it.
    quotes: list[Quote] = []
    looked_on: date


def stated_pay(details: JobDetails) -> str | None:
    if not details.salary_currency or details.salary_period not in _PER_YEAR:
        return None
    amounts = [amount for amount in (details.salary_min, details.salary_max) if amount]
    return show_pay(details.salary_currency, [amount * _PER_YEAR[details.salary_period] for amount in amounts])


def show_pay(currency: str, yearly: list[float]) -> str | None:
    """None if the numbers cannot be a salary, such as "$500" from a sentence about funding."""
    lowest, highest = (100_000, 100_000_000) if currency == "INR" else (5_000, 5_000_000)
    if not yearly or sorted(yearly) != yearly or not all(lowest <= amount <= highest for amount in yearly):
        return None
    if currency == "INR":
        shown = "–".join(dict.fromkeys(f"{amount / 100_000:.1f}".removesuffix(".0") for amount in yearly))
        return f"₹{shown} lakh a year"
    symbol = _SYMBOLS.get(currency, f"{currency} ")
    return f"{symbol}{'–'.join(dict.fromkeys(f'{amount:,.0f}' for amount in yearly))} a year"


def read_report(answer: str, quotes: list[Quote], today: date) -> PayReport:
    """Keep an answer from the web only if every number in it is in a quoted source."""
    nothing = PayReport(looked_on=today)
    found = _RANGE.search(answer)
    quotes = [quote for quote in quotes if re.match(r"https?://", quote.url)]
    if not found or not quotes:
        return nothing
    amounts = [float(number.replace(",", "")) for number in found.groups()[1:] if number]
    if not all(any(amount_in(amount, quote.text) for quote in quotes) for amount in amounts):
        return nothing
    backing = [quote for quote in quotes if any(amount_in(amount, quote.text) for amount in amounts)]
    shown = show_pay(found[1], amounts)
    about = " ".join(_RANGE.sub("", answer).split())[:300]
    return PayReport(amount=shown, about=about, quotes=backing, looked_on=today) if shown else nothing


class PayReports(Store):
    """Shared by jobs with the same company, role and experience, so each is looked up once."""

    schema = "CREATE TABLE IF NOT EXISTS pay_reports (role TEXT PRIMARY KEY, value TEXT NOT NULL);"

    def find(self, match: Match, today: date) -> PayReport | None:
        rows = self._run("SELECT value FROM pay_reports WHERE role = ?", (_role(match),))
        report = PayReport.model_validate_json(rows[0][0]) if rows else None
        return report if report and today - report.looked_on <= timedelta(days=KEEP_DAYS) else None

    def save(self, match: Match, report: PayReport) -> None:
        self._run("INSERT OR REPLACE INTO pay_reports VALUES (?, ?)", (_role(match), report.model_dump_json()))

    def missing(self, matches: list[Match], today: date, limit: int) -> list[Match]:
        """One job for each role whose pay is not known yet, in the order given."""
        wanted: dict[str, Match] = {}
        for match in matches:
            if not match.salary and self.find(match, today) is None:
                wanted.setdefault(_role(match), match)
        return list(wanted.values())[:limit]


def plain_title(title: str) -> str:
    """The role without team names or codes: "Staff Software Engineer, Identity (Go)" is a Staff Software Engineer."""
    parts = [part.strip(" )]") for part in re.split(r"\s*[,(\[|:]|\s+[-–—]\s*|\s*_", title)]
    # "REMOTE (INDIA): AI Engineer" starts with a note, so the first part that names a job is used.
    plain = next((part for part in parts if names_a_job(part)), parts[0]) or title
    # An intern's pay is nothing like an engineer's.
    is_intern = re.search(r"\bintern(ship)?\b", title, re.IGNORECASE)
    return f"{plain} Intern" if is_intern and "intern" not in plain.lower() else plain


def _role(match: Match) -> str:
    return "|".join([match.company.lower(), plain_title(match.title).lower(), match.experience or ""])
