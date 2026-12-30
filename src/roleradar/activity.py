"""Runs agent work in the background, one piece at a time, and records every step."""

import logging
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from roleradar.models import Run, RunEvent
from roleradar.storage import Store
from roleradar.workflow import KNOWN_ERRORS, Report

NO_NEW_ALERTS = "No new job alert emails."
NO_NEW_SOURCES = "No new job sources this time."
FORMS_AT_ONCE = 3  # Windows that wait for you.

# The work reports each step, then returns a summary and the job it was about, if any.
Work = Callable[[Report], tuple[str, str | None]]


class RunLog(Store):
    schema = """
    CREATE TABLE IF NOT EXISTS runs (
        run_id TEXT PRIMARY KEY, kind TEXT, title TEXT, status TEXT, summary TEXT,
        job_id TEXT, started_at TEXT, finished_at TEXT
    );
    CREATE TABLE IF NOT EXISTS run_events (run_id TEXT, at TEXT, step TEXT, detail TEXT, job TEXT);
    CREATE INDEX IF NOT EXISTS run_events_by_run ON run_events (run_id);
    """
    _COLUMNS = ["run_id", "kind", "title", "status", "summary", "job_id", "started_at", "finished_at"]

    def save(self, run: Run) -> None:
        row = run.model_dump(mode="json")
        marks = ", ".join("?" * len(self._COLUMNS))
        self._run(f"INSERT OR REPLACE INTO runs VALUES ({marks})", [row[c] for c in self._COLUMNS])

    def add_event(self, run_id: str, event: RunEvent) -> None:
        row = event.model_dump(mode="json")
        self._run("INSERT INTO run_events VALUES (?, ?, ?, ?, ?)", (run_id, *row.values()))

    def recent(self, limit: int = 20) -> list[Run]:
        """Latest first. Of the hourly work that found nothing, only the last one of each kind is worth showing."""
        found_nothing = (
            "kind IN ('search', 'alerts', 'alert jobs', 'sources') AND status = 'done'"
            f" AND (summary LIKE 'Looked at % jobs and added 0 for you.%' OR summary IN ('{NO_NEW_ALERTS}', '{NO_NEW_SOURCES}'))"
        )
        rows = self._run(
            f"SELECT * FROM runs WHERE NOT ({found_nothing})"
            f" OR started_at IN (SELECT max(started_at) FROM runs WHERE {found_nothing} GROUP BY kind) ORDER BY started_at DESC LIMIT ?",
            (limit,),
        )
        return [Run(**dict(zip(self._COLUMNS, row, strict=True))) for row in rows]

    def active(self) -> list[Run]:
        rows = self._run("SELECT * FROM runs WHERE status IN ('queued', 'running')")
        return [Run(**dict(zip(self._COLUMNS, row, strict=True))) for row in rows]

    def get(self, run_id: str) -> Run | None:
        rows = self._run("SELECT * FROM runs WHERE run_id = ?", (run_id,))
        if not rows:
            return None
        events = self._run("SELECT at, step, detail, job FROM run_events WHERE run_id = ? ORDER BY rowid", (run_id,))
        return Run(
            **dict(zip(self._COLUMNS, rows[0], strict=True)),
            events=[RunEvent(at=at, step=step, detail=detail, job=job) for at, step, detail, job in events],
        )

    def last(self, kind: str) -> tuple[datetime | None, datetime | None]:
        """When this kind of run last started, and when one last finished well."""
        [(started, done)] = self._run(
            "SELECT max(started_at), max(CASE WHEN status = 'done' THEN started_at END) FROM runs WHERE kind = ?", (kind,)
        )
        return tuple(datetime.fromisoformat(at) if at else None for at in (started, done))

    def close_interrupted(self) -> None:
        """Anything still marked as running belongs to a server that has stopped."""
        self._run(
            "UPDATE runs SET status = 'failed', summary = 'The server stopped during this run. Start it again.'"
            " WHERE status IN ('queued', 'running')"
        )


class Runner:
    def __init__(self, log: RunLog) -> None:
        self._log = log
        # In each lane runs take turns. The email agent has its own, and gives jobs to the main one, so it is closed first.
        # Forms opened for you have their own too, because they can wait a long time.
        sizes = {"Email agent": 1, "main": 1, "apply": 1, "form": FORMS_AT_ONCE}
        self._lanes = {name: ThreadPoolExecutor(size) for name, size in sizes.items()}
        log.close_interrupted()

    def start(self, kind: str, title: str, work: Work, job_id: str | None = None) -> Run:
        """Queue the work. Asking twice for the same work returns the run already in progress."""
        for run in self._log.active():
            if (run.kind, run.title, run.job_id) == (kind, title, job_id):
                return run
        run = self._new(kind, title, job_id, "queued")
        lane = self._lanes.get(run.agent) or self._lanes.get(kind) or self._lanes["main"]
        try:
            lane.submit(self._do, run, work)
        except RuntimeError:  # The app is closing. The work that asked for this can still finish well.
            run.status, run.summary, run.finished_at = "failed", "RoleRadar was stopped before this began.", _now()
            self._log.save(run)
        return run

    def close(self) -> None:
        for pool in self._lanes.values():
            pool.shutdown(wait=True, cancel_futures=True)

    def _new(self, kind: str, title: str, job_id: str | None, status: str) -> Run:
        run = Run(
            run_id=uuid.uuid4().hex[:12], kind=kind, title=title, status=status, job_id=job_id, started_at=_now()
        )
        self._log.save(run)
        return run

    def _do(self, run: Run, work: Work) -> None:
        def report(step: str, detail: str, job: str | None = None) -> None:
            self._log.add_event(run.run_id, RunEvent(at=_now(), step=step, detail=detail, job=job))

        run.status = "running"
        self._log.save(run)
        try:
            run.summary, job_id = work(report)
            run.job_id = job_id or run.job_id
            run.status = "done"
        except Exception as error:
            run.status = "failed"
            if isinstance(error, KNOWN_ERRORS):
                run.summary = str(error)
            else:
                logging.getLogger(__name__).exception("Run %s failed", run.run_id)
                run.summary = "Something unexpected went wrong. The server log has the details."
        finally:
            run.finished_at = _now()
            self._log.save(run)


def _now() -> datetime:
    return datetime.now(UTC)
