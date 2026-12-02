from __future__ import annotations

from datetime import datetime, timedelta

BUSY_LIMIT = timedelta(hours=2)
BUSY_RETRY = timedelta(minutes=1)
BUSY_TOO_LONG = "Claude war über zwei Stunden lang ausgelastet. Versuch es später noch einmal."


def busy_since(
    reason: str | None, since: datetime | None, busy_reason: str, now: datetime
) -> datetime | None:
    """When the API has been refusing since, or None once that is longer than BUSY_LIMIT."""
    if reason != busy_reason or since is None:
        return now
    return since if now - since <= BUSY_LIMIT else None
