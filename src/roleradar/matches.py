"""Stores the scored jobs in SQLite."""

import json
import sqlite3

from roleradar.models import MATCH_VERSION, Match
from roleradar.storage import Store

_COLUMNS = list(Match.model_fields)
PARTIAL_RANK = 60  # Where jobs without a score go in the list.


class Matches(Store):
    schema = """
    CREATE TABLE IF NOT EXISTS matches (
        job_id      TEXT PRIMARY KEY,
        inputs_id   TEXT NOT NULL,
        title       TEXT NOT NULL,
        company     TEXT NOT NULL,
        url         TEXT,
        source      TEXT NOT NULL,
        score       REAL NOT NULL,
        verdict     TEXT NOT NULL,
        resume_name TEXT NOT NULL,
        gaps        TEXT NOT NULL,
        matched     TEXT NOT NULL,
        place       TEXT,
        found_on    TEXT NOT NULL,
        partial     INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS closed (key TEXT PRIMARY KEY, by_you INTEGER NOT NULL);
    """

    def __init__(self, connection: sqlite3.Connection) -> None:
        super().__init__(connection)
        saved = {column for _, column, *_ in self._run("PRAGMA table_info(matches)")}
        for column in [name for name in _COLUMNS if name not in saved]:
            self._run(f"ALTER TABLE matches ADD COLUMN {column}")

    def save(self, match: Match) -> None:
        """A job scored again with a new resume or new settings replaces its old match."""
        row = match.model_dump(mode="json")
        values = [json.dumps(row[c]) if isinstance(row[c], list) else row[c] for c in _COLUMNS]
        marks = ", ".join("?" * len(_COLUMNS))
        self._run(f"INSERT OR REPLACE INTO matches ({', '.join(_COLUMNS)}) VALUES ({marks})", values)
        # A source gives each job one address, so this is its older text.
        self._run("DELETE FROM matches WHERE url = ? AND job_id != ?", (match.url, match.job_id))

    def scored_with(self, inputs_id: str) -> set[str]:
        """The IDs and links of jobs already scored with these same resumes and settings.

        Alert jobs saved before the date of the email was kept are read once more, to add it.
        """
        no_date = "partial AND posted_on IS NULL AND emailed_on IS NULL"
        rows = self._run(f"SELECT job_id, url FROM matches WHERE inputs_id = ? AND NOT ({no_date})", (inputs_id,))
        return {key for row in rows for key in row if key}

    def forget(self, inputs_ids: set[str]) -> None:
        """Do not list jobs with these scores. The next search scores them again if they still fit.

        Jobs from alert emails stay, because a search does not find those again.
        """
        for scored in inputs_ids:
            self._run("UPDATE matches SET version = 0, inputs_id = '' WHERE inputs_id = ? AND NOT partial", (scored,))

    def close(self, match: Match, by_you: bool = False) -> None:
        """The job no longer takes applications, so it is not listed."""
        for key in filter(None, (match.job_id, match.url)):
            self._run("INSERT OR REPLACE INTO closed VALUES (?, ?)", (key, by_you))

    def reopen(self, match: Match) -> None:
        """Its company lists it again. What you said yourself is kept."""
        self._run("DELETE FROM closed WHERE NOT by_you AND key IN (?, ?)", (match.job_id, match.url))

    def closed(self) -> set[str]:
        """The IDs and links of closed jobs."""
        return {key for (key,) in self._run("SELECT key FROM closed")}

    def find(self, job_id: str) -> Match | None:
        found = self._matches("WHERE job_id = ?", (job_id,))
        return found[0] if found else None

    def all(self) -> list[Match]:
        """Best first. Jobs without a full description come after the good ones, and jobs that say too little come last.

        Jobs read by an older version are left out until the next search reads them again.
        """
        order = "NOT partial AND verdict = 'not enough information', CASE WHEN partial THEN ? ELSE score END DESC, found_on DESC"
        return self._matches(f"WHERE version = ? ORDER BY {order}", (MATCH_VERSION, PARTIAL_RANK))

    # ----- Rows to models -----

    def _matches(self, clause: str = "", values: tuple = ()) -> list[Match]:
        rows = self._run(f"SELECT {', '.join(_COLUMNS)} FROM matches {clause}", values)
        return [Match.model_validate(_decode(row)) for row in rows]


def _decode(row: tuple) -> dict:
    data = dict(zip(_COLUMNS, row, strict=True))
    return data | {"version": data["version"] or 1} | {name: json.loads(data[name]) for name in ("gaps", "matched")}
