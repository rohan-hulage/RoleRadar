"""Step 1: collect jobs from permitted sources. See docs/SOURCES.md for the terms."""

import hashlib
import json
import os
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from urllib.parse import urlencode

from pydantic import BaseModel, TypeAdapter, ValidationError

from roleradar.models import Preferences, RawJob, SourcesConfig
from roleradar.places import in_india, names_of
from roleradar.roles import search_terms
from roleradar.sources import boards, foundit
from roleradar.sources.http import NOT_CHANGED, JobClient, SourceError, site_of

_JOBS = TypeAdapter(list[RawJob])
HIMALAYAS_PAGES = 2  # Of 20 jobs, for each job title.
FRESH_HOURS = 0.75  # A source is not asked again within this time.
ADZUNA_HOURS = 6  # Its free key allows a limited number of searches a day.


class Collected(BaseModel):
    jobs: list[RawJob] = []
    problems: list[str] = []


class _Request(BaseModel):
    label: str
    url: str
    read: Callable[[object], list[RawJob]]
    secret: str = ""  # Added to the address only when it is sent, never to file names or messages.
    is_feed: bool = False  # Text, not JSON.
    may_be_empty: bool = False  # A search that finds nothing is not a problem.
    fresh_hours: float = FRESH_HOURS


def adzuna_key() -> dict[str, str] | None:
    """Your own free key, if you added one. See docs/SOURCES.md."""
    app_id, key = os.environ.get("ROLERADAR_ADZUNA_APP_ID"), os.environ.get("ROLERADAR_ADZUNA_KEY")
    return {"app_id": app_id, "app_key": key} if app_id and key else None


def _requests(config: SourcesConfig, wanted: Preferences) -> list[_Request]:
    requests = []
    for kind, one in boards.HIRING_SYSTEMS.items():
        for company, board in getattr(config, kind).items():
            requests.append(
                _Request(
                    label=f"{one.name} ({company})",
                    url=one.url(board),
                    read=lambda data, one=one, company=company, board=board: one.read(data, company, board),
                    is_feed=one.is_feed,
                )
            )
    # General boards come last, so a company's own posting wins over a repost of it.
    # Those that can be searched are sent job titles, a country and a level. Nothing else about you is sent.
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
    if config.jobicy:
        for term in terms:
            requests.append(
                _Request(
                    label=f"Jobicy ({term})", url=boards.jobicy_url(term, india), read=boards.read_jobicy, may_be_empty=True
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
                    fresh_hours=ADZUNA_HOURS,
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
    wanted = wanted or Preferences()
    by_site: dict[str, list[_Request]] = {}
    for request in _requests(config, wanted):
        by_site.setdefault(site_of(request.url), []).append(request)

    def ask(requests: list[_Request]) -> list[Collected]:
        own_client = client or JobClient()
        return [_collect_one(request, cache_dir, own_client) for request in requests]

    # Different sites are asked at the same time. Each one still gets one request at a time, with a gap.
    with ThreadPoolExecutor(max_workers=6) as pool:
        index = pool.submit(_collect_foundit, wanted, cache_dir, client or JobClient()) if config.foundit else None
        results = [result for group in pool.map(ask, by_site.values()) for result in group]
        results += [index.result()] if index else []
    return Collected(
        jobs=[job for result in results for job in result.jobs],
        problems=[problem for result in results for problem in result.problems],
    )


def _collect_one(request: _Request, cache_dir: Path, client: JobClient) -> Collected:
    cache = cache_dir / f"{_file_name(request.label, request.url)}.json"
    version_file = cache.with_suffix(".version")
    try:
        jobs = _read_cache(cache)
        if jobs is None or _hours_old(cache) > request.fresh_hours:
            # A board that has not changed says so, and does not send all its jobs again.
            version = version_file.read_text(encoding="utf-8") if jobs is not None and version_file.exists() else None
            if request.is_feed:
                data, version = client.get_text(request.url), None
            else:
                data, version = client.get_json(request.url + request.secret, version)
            if data is NOT_CHANGED and jobs is not None:
                cache.touch()
            else:
                jobs = _read(request, data)
                cache.parent.mkdir(parents=True, exist_ok=True)
                version_file.unlink(missing_ok=True)  # Never left beside jobs of another version.
                cache.write_bytes(_JOBS.dump_json(jobs))
                if version:
                    version_file.write_text(version, encoding="utf-8")
    except SourceError as error:
        return Collected(problems=[f"{request.label}: {error}"])
    return Collected(jobs=jobs, problems=[] if jobs or request.may_be_empty else [f"{request.label}: it has no jobs right now."])


def _collect_foundit(wanted: Preferences, cache_dir: Path, client: JobClient) -> Collected:
    """Only the jobs that fit are kept, so other preferences need another look at its index."""
    looked_for = wanted.model_dump_json(include={"titles", "locations", "only_places", "years"})
    cache = cache_dir / f"1-Foundit-{hashlib.sha256(looked_for.encode()).hexdigest()[:12]}.json"
    jobs = _read_cache(cache)
    if jobs is None or _hours_old(cache) > foundit.FRESH_HOURS:
        try:
            jobs = foundit.collect(client, wanted, date.today())
        except SourceError as error:
            return Collected(problems=[f"Foundit: {error}"])
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(_JOBS.dump_json(jobs))
    return Collected(jobs=jobs)


def _read(request: _Request, data: object) -> list[RawJob]:
    try:
        return request.read(data)
    except (KeyError, TypeError, AttributeError, ValueError) as error:
        raise SourceError("its reply was not in the expected format. The API may have changed.") from error


def _file_name(label: str, url: str) -> str:
    # The whole address is included, so changing a board name never reuses old jobs.
    # The number goes up when jobs hold new facts, such as the posting date.
    return "".join(c if c.isalnum() else "-" for c in f"3-{label}-{url.split('://')[1]}")[:180]


def _hours_old(path: Path) -> float:
    return (time.time() - path.stat().st_mtime) / 3600


def _read_cache(path: Path) -> list[RawJob] | None:
    try:
        return _JOBS.validate_json(path.read_bytes())
    except (OSError, ValidationError, json.JSONDecodeError):
        return None  # Missing or damaged. Ask the source again.
