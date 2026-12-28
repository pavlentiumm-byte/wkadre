"""One fixed Moscow wall clock for the synthetic Saint Petersburg pilot.

Wall times are stored without offsets, intentionally interpreted as UTC+03
regardless of the host timezone. Epoch timestamps (sessions, DB audit times)
are unchanged. Multi-timezone scheduling is not implemented.
"""
from datetime import datetime, timedelta, timezone

MSK=timezone(timedelta(hours=3),"MSK")
LABEL="МСК (UTC+03)"

def utc_now():
    return datetime.now(timezone.utc)

def pilot_now(instant=None):
    """Return a naive Moscow wall time for comparisons with persisted naive values."""
    aware=utc_now() if instant is None else instant
    if aware.tzinfo is None or aware.utcoffset() is None:
        raise ValueError("An aware UTC instant is required.")
    return aware.astimezone(MSK).replace(tzinfo=None)

def pilot_today(instant=None):
    return pilot_now(instant).date()
