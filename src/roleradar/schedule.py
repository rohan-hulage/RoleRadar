"""Starts the regular work while the app is open: job searches and application updates."""

import logging
import threading
from collections.abc import Callable
from datetime import datetime, timedelta

PERIODS = {"day": timedelta(days=1), "week": timedelta(days=7)}
RETRY_AFTER = timedelta(hours=6)  # After a failure.
CHECK_EVERY_SECONDS = 600
FIRST_CHECK_SECONDS = 5


def is_due(every: str, last_started: datetime | None, last_done: datetime | None, now: datetime) -> bool:
    """Work missed while the app was closed is due as soon as it opens."""
    if every not in PERIODS or (last_started and now - last_started < RETRY_AFTER):
        return False
    return last_done is None or now - last_done >= PERIODS[every]


class Scheduler:
    def __init__(self, check: Callable[[], None]) -> None:
        self._check, self._stop = check, threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        wait = FIRST_CHECK_SECONDS
        while not self._stop.wait(wait):
            wait = CHECK_EVERY_SECONDS
            try:
                self._check()
            except Exception:  # One bad check must not end the schedule.
                logging.getLogger(__name__).exception("The scheduled check failed")
