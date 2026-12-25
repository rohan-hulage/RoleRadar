"""Step 1: collect jobs from permitted sources. See docs/SOURCES.md for the terms."""

import json
import os
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from pydantic import BaseModel, TypeAdapter, ValidationError

from roleradar.models import Preferences, RawJob, SourcesConfig
from roleradar.places import in_india, names_of
from roleradar.roles import search_terms
from roleradar.sources import boards
from roleradar.sources.http import JobClient, SourceError

_JOBS = TypeAdapter(list[RawJob])
HIMALAYAS_PAGES = 2  # Of 20 jobs, for each job title.


class Collected(BaseModel):
    jobs: list[RawJob] = []
    problems: list[str] = []


class _Request(BaseModel):
    label: str
    url: str
    read: Callable[[object], list[RawJob]]
    secret: str = ""  # Added to the address only when it is sent, never to file names or messages.
    may_be_empty: bool = False  # A search that finds nothing is not a problem.


def adzuna_key() -> dict[str, str] | None:
    """Your own free key, if you added one. See docs/SOURCES.md."""
    app_id, key = os.environ.get("ROLERADAR_ADZUNA_APP_ID"), os.environ.get("ROLERADAR_ADZUNA_KEY")
    return {"app_id": app_id, "app_key": key} if app_id and key else None


def _requests(config: SourcesConfig, wanted: Preferences) -> list[_Request]:
    requests = []
    for name, make_url, read in (
        ("Greenhouse", boards.greenhouse_url, boards.read_greenhouse),
        ("Lever", boards.lever_url, boards.read_lever),
        ("Ashby", boards.ashby_url, boards.read_ashby),
    ):
        for company, board in getattr(config, name.lower()).items():
            requests.append(
                _Request(
                    label=f"{name} ({company})",
                    url=make_url(board),
                    read=lambda data, read=read, company=company: read(data, company),
                )
            )
    # General boards come last, so a company's own posting wins over a repost of it.
    # The two that can be searched are sent job titles, a country and a level. Nothing else about you is sent.
    terms = search_terms(wanted.titles)
    india = in_india([name for place in wanted.locations for name in names_of(place)])
    if config.himalayas:
        for page in range(1, HIMALAYAS_PAGES + 1):
            for term in terms:
                requests.append(
                    _Request(
                        label=f"Himalayas ({term})",
                        url=boards.himalayas_url(term, page, wanted.years, india),
                        read=boards.read_himalayas,
                        may_be_empty=True,
                    )
                )
    if india and (key := adzuna_key()):
        for term in terms:
            requests.append(
                _Request(
                    label=f"Adzuna ({term})",
                    url=boards.adzuna_url(term),
                    read=boards.read_adzuna,
                    secret=f"&{urlencode(key)}",
                    may_be_empty=True,
                )
            )
    if config.arbeitnow:
        requests.append(_Request(label="Arbeitnow", url=boards.ARBEITNOW_URL, read=boards.read_arbeitnow))
    if config.remoteok:
        requests.append(_Request(label="Remote OK", url=boards.REMOTEOK_URL, read=boards.read_remoteok))
    return requests


def collect_jobs(
    config: SourcesConfig, cache_dir: Path, wanted: Preferences | None = None, client: JobClient | None = None
) -> Collected:
    """Ask every enabled source. One failing source never stops the others."""
    by_host: dict[str, list[_Request]] = {}
    for request in _requests(config, wanted or Preferences()):
        by_host.setdefault(urlsplit(request.url).netloc, []).append(request)

    def ask(requests: list[_Request]) -> list[Collected]:
        own_client = client or JobClient()
        return [_collect_one(request, config.cache_hours, cache_dir, own_client) for request in requests]

    # Different hosts are asked at the same time. Each one still gets one request at a time, with a gap.
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = [result for group in pool.map(ask, by_host.values()) for result in group]
    return Collected(
        jobs=[job for result in results for job in result.jobs],
        problems=[problem for result in results for problem in result.problems],
    )


def _collect_one(request: _Request, cache_hours: float, cache_dir: Path, client: JobClient) -> Collected:
    cache = cache_dir / f"{_file_name(request.label, request.url)}.json"
    try:
        jobs = _read_cache(cache, cache_hours)
        if jobs is None:
            jobs = _read(request, client.get_json(request.url + request.secret))
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_bytes(_JOBS.dump_json(jobs))
    except SourceError as error:
        return Collected(problems=[f"{request.label}: {error}"])
    return Collected(jobs=jobs, problems=[] if jobs or request.may_be_empty else [f"{request.label}: it has no jobs right now."])


def _read(request: _Request, data: object) -> list[RawJob]:
    try:
        return request.read(data)
    except (KeyError, TypeError, AttributeError, ValueError) as error:
        raise SourceError("its reply was not in the expected format. The API may have changed.") from error


def _file_name(label: str, url: str) -> str:
    # The whole address is included, so changing a board name never reuses old jobs.
    # The number goes up when jobs hold new facts, such as the posting date.
    return "".join(c if c.isalnum() else "-" for c in f"3-{label}-{url.split('://')[1]}")[:180]


def _read_cache(path: Path, max_hours: float) -> list[RawJob] | None:
    try:
        if time.time() - path.stat().st_mtime > max_hours * 3600:
            return None
        return _JOBS.validate_json(path.read_bytes())
    except (OSError, ValidationError, json.JSONDecodeError):
        return None  # Missing or damaged. Ask the source again.
