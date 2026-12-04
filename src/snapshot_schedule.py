"""Small shared UTC clock contract; coverage remains in bench/snapshot.py."""

from datetime import datetime, timedelta, timezone


def _utc(value):
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("snapshot time must be timezone-aware")
    return value.astimezone(timezone.utc)


def slot_start(now):
    """Use the existing 02:23 UTC anchor, including the previous-day slot."""
    now = _utc(now)
    anchor = now.replace(hour=2, minute=23, second=0, microsecond=0)
    interval = timedelta(hours=6)
    return anchor + ((now - anchor) // interval) * interval


def marker_due(marker, *, now):
    """A marker is derived evidence, not a workflow-success claim."""
    now = _utc(now)
    if not isinstance(marker, dict) or type(marker.get("schema")) is not int or marker["schema"] != 1:
        raise ValueError("invalid snapshot marker")
    generated = _utc(datetime.fromisoformat(marker["generated_at"]))
    if generated > now:
        raise ValueError("future snapshot marker")
    complete = marker["latest_complete_seen_at"]
    if complete is None:
        return True
    complete = _utc(datetime.fromisoformat(complete))
    if complete > generated:
        raise ValueError("future complete pass")
    return complete < slot_start(now)
