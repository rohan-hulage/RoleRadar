"""A read-only Gmail connection, and readers for job alerts and application updates. See docs/EMAIL.md."""

from roleradar.mail.alerts import is_genuine, read_alert, read_alerts
from roleradar.mail.gmail import Gmail
from roleradar.mail.updates import read_update

__all__ = ["Gmail", "is_genuine", "read_alert", "read_alerts", "read_update"]
