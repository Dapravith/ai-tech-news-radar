"""Cambodia local time used for every published timestamp."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

TZ_KH = timezone(timedelta(hours=7))


def report_timestamp(value: datetime | None) -> str:
    """Display publication and collection records in Cambodia local time."""
    if not isinstance(value, datetime):
        return 'Not provided by source'
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(TZ_KH).strftime('%Y-%m-%d %H:%M:%S ICT')
