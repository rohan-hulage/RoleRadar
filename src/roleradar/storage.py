"""Shared SQLite handling. Each store has its own connection and lock, so threads cannot collide."""

import sqlite3
import threading
from pathlib import Path


def connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, check_same_thread=False, timeout=15)
    connection.execute("PRAGMA secure_delete = ON")  # Deleted text is overwritten, not only marked as free.
    return connection


class Store:
    schema = ""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._db = connection
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.executescript(self.schema)

    def _run(self, sql: str, values: tuple | list = ()) -> list[tuple]:
        """Run one statement, commit it, and return any rows."""
        with self._lock, self._db:
            return self._db.execute(sql, values).fetchall()
