"""Finds job sources by itself: the public job list of each company that the agent comes across.

The names come from job alerts and general job boards. Many companies publish all their open jobs on a hiring system such as
Greenhouse or Keka, under an address made from their name. Only that name is sent, one request a second to each system.
"""

import re
import sqlite3
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

from pydantic import BaseModel

from roleradar.intake import role_key
from roleradar.models import RawJob, SourcesConfig
from roleradar.places import in_india
from roleradar.sources import boards
from roleradar.sources.companies import INDIA
from roleradar.sources.http import JobClient, NoSuchBoard, SourceError
from roleradar.storage import Store

COMPANY_LISTS = {one.name for one in boards.HIRING_SYSTEMS.values()}  # They give every open job of a company. Other sources give some.
KINDS = " ".join(sorted(boards.HIRING_SYSTEMS))
COMPANIES_PER_RUN = 25  # About a minute.
LOOK_AGAIN_DAYS = 30  # A company can start or stop using one of them.
MAX_FAILURES_IN_A_ROW = 3
# Words that a company's name has in one place and lacks in another.
_EXTRA = {"private", "pvt", "limited", "ltd", "inc", "llc", "llp", "corp", "corporation", "company", "co", "gmbh", "the",
          "technologies", "technology", "solutions", "services", "software", "systems", "labs", "group", "global",
          "india"}  # fmt: skip


class Board(BaseModel):
    """The public job list of one company."""

    kind: str  # A key of boards.HIRING_SYSTEMS.
    name: str  # In its address.
    jobs: int


class Companies(Store):
    """Every company the agent came across, and where its own job list is."""

    schema = """
    CREATE TABLE IF NOT EXISTS companies (
        key       TEXT PRIMARY KEY,
        name      TEXT NOT NULL,
        kind      TEXT,
        board     TEXT,
        looked_on TEXT,
        kinds     TEXT
    );
    """

    def __init__(self, connection: sqlite3.Connection) -> None:
        super().__init__(connection)
        if "kinds" not in {column for _, column, *_ in self._run("PRAGMA table_info(companies)")}:
            self._run("ALTER TABLE companies ADD COLUMN kinds TEXT")
        self._known = {name.lower() for companies in INDIA.values() for name in companies}

    def meet(self, names: Iterable[str]) -> None:
        for name in names:
            if _main_words(name) and name.lower() not in self._known:
                self._run("INSERT OR IGNORE INTO companies (key, name) VALUES (?, ?)", (name.lower(), name))

    def to_look_up(self, today: date, limit: int) -> list[str]:
        """New ones first, then those that were looked up long ago, or before the agent knew all of today's hiring systems."""
        before = (today - timedelta(days=LOOK_AGAIN_DAYS)).isoformat()
        rows = self._run(
            "SELECT name FROM companies WHERE looked_on IS NULL OR looked_on < ? OR kinds IS NOT ? ORDER BY looked_on IS NOT NULL, looked_on, rowid",
            (before, KINDS),
        )
        return [name for (name,) in rows if name.lower() not in self._known][:limit]

    def save(self, name: str, board: Board | None, today: date) -> bool:
        """Returns whether this is a new source."""
        [(before,)] = self._run("SELECT board FROM companies WHERE key = ?", (name.lower(),))
        values = (board.kind if board else None, board.name if board else None, today.isoformat(), KINDS, name.lower())
        self._run("UPDATE companies SET kind = ?, board = ?, looked_on = ?, kinds = ? WHERE key = ?", values)
        return board is not None and before is None

    def found(self) -> dict[str, dict[str, str]]:
        """Kind -> company -> board, without those that are known already. One board is listed once."""
        found: dict[str, dict[str, str]] = {kind: {} for kind in boards.HIRING_SYSTEMS}
        for kind, name, board in self._run("SELECT kind, name, board FROM companies WHERE board IS NOT NULL ORDER BY rowid"):
            if board not in {*INDIA.get(kind, {}).values(), *found[kind].values()}:
                found[kind][name] = board
        return found

    def looked_up(self) -> int:
        return self._run("SELECT count(*) FROM companies WHERE looked_on IS NOT NULL")[0][0]


def all_sources(places: list[str], found: dict[str, dict[str, str]]) -> SourcesConfig:
    """Where the agent looks: the general job boards, companies known to hire in your country, and those it found."""
    here = in_india(places)
    known = INDIA if here else {}
    lists = {kind: known.get(kind, {}) | found.get(kind, {}) for kind in boards.HIRING_SYSTEMS}
    return SourcesConfig(arbeitnow=True, remoteok=True, himalayas=True, jobicy=True, foundit=here, **lists)


def company_dates(found: Iterable[RawJob]) -> dict[tuple[str, str], date]:
    """The day a company itself posted each role, by title and company. The newest, if it has several with that title."""
    dates: dict[tuple[str, str], date] = {}
    for job in found:
        if job.source in COMPANY_LISTS and job.posted_on and (role := role_key(job)):
            dates[role] = max(job.posted_on, dates.get(role, job.posted_on))
    return dates


def companies_in(jobs: list[RawJob], places: list[str]) -> set[str]:
    """Companies that hire where you are, and whose own job list the agent may not know."""
    here = in_india(places)
    return {
        job.company
        for job in jobs
        if job.company and job.source not in COMPANY_LISTS and (job.partial or not here or in_india([job.place or ""]))
    }


def look_up(
    companies: list[str],
    places: list[str],
    stopping: Callable[[], bool] = lambda: False,
    make_client: Callable[[], JobClient] = JobClient,
) -> dict[str, Board | None]:
    """The job list of each company, or None if it has none with jobs in your country.

    A company is missing from the result if a site could not be reached or the app is stopping, so that it is tried again.
    """
    kinds = list(boards.HIRING_SYSTEMS)
    with ThreadPoolExecutor(len(kinds)) as pool:  # One request at a time for each site.
        answers = list(pool.map(lambda kind: _ask(kind, companies, places, stopping, make_client()), kinds))
    result = {}
    for company in companies:
        found = [answer[company] for answer in answers if company in answer]
        board = next(filter(None, found), None)
        if board or len(found) == len(answers):
            result[company] = board
    return result


def _ask(
    kind: str, companies: list[str], places: list[str], stopping: Callable[[], bool], client: JobClient
) -> dict[str, Board | None]:
    result, failures = {}, 0
    for company in companies:
        if stopping():
            break
        try:
            result[company] = _board_of(company, kind, places, client)
            failures = 0
        except SourceError:
            failures += 1
            if failures == MAX_FAILURES_IN_A_ROW:
                break
    return result


def _board_of(company: str, kind: str, places: list[str], client: JobClient) -> Board | None:
    one = boards.HIRING_SYSTEMS[kind]
    for name in _addresses(company, kind):
        try:
            board = boards.keka_board(name, client.get_text(boards.keka_page_url(name))) if kind == "keka" else name
            if board is None:
                continue
            owner = None
            if one.about_url:
                about, _ = client.get_json(one.about_url(board))
                owner = str(about.get("name")) if isinstance(about, dict) else ""
                if _is_another(company, owner):
                    continue
            data = client.get_text(one.url(board)) if one.is_feed else client.get_json(one.url(board))[0]
            if kind == "zoho" and "<rss" not in data[:500]:  # Its way to say that there is no such site.
                continue
            if one.owner:
                owner = one.owner(data)
            jobs = one.read(data, "", board)
        except NoSuchBoard:
            continue
        except (KeyError, TypeError, AttributeError, ValueError) as error:
            raise SourceError("its reply was not in the expected format.") from error
        # The list can have the legal name of the company, or none. The jobs then have to name the company.
        if _is_another(company, owner or "") or not (same_company(company, owner or "") or _describe(jobs, company)):
            continue
        if any(in_india([job.place or ""]) for job in jobs) if in_india(places) else jobs:
            return Board(kind=kind, name=board, jobs=len(jobs))
    return None


def _addresses(company: str, kind: str) -> list[str]:
    names = board_names(company)
    return [f"{name}.zohorecruit.{end}" for name in names for end in ("in", "com")] if kind == "zoho" else names


def board_names(company: str) -> list[str]:
    """What the address of its list may be. "Sigmoid Labs Pvt Ltd" can be sigmoidlabspvtltd or sigmoid."""
    words, main = _words(company), _main_words(company)
    return list(dict.fromkeys(filter(None, ["".join(main), "".join(words), "-".join(main)])))


def same_company(one: str, other: str) -> bool:
    """Also if one is written "NextWave" and the other "Next Wave"."""
    return bool(_main_words(one)) and "".join(_main_words(one)) == "".join(_main_words(other))


def _is_another(company: str, owner: str) -> bool:
    """ "Tarn Hotels" is not "Tarn"."""
    return not same_company(company, owner) and not set(_main_words(company)).isdisjoint(_main_words(owner))


def _describe(jobs: list[RawJob], company: str) -> bool:
    """Another company can have the same address, so at least half of the jobs must name this one."""
    name = re.compile(rf"\b{r'[\W_]*'.join(map(re.escape, _main_words(company)))}\b", re.IGNORECASE)
    return bool(jobs) and sum(bool(name.search(job.text)) for job in jobs) * 2 >= len(jobs)


def _words(name: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", name.lower())


def _main_words(name: str) -> list[str]:
    return [word for word in _words(name) if word not in _EXTRA]
