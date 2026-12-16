"""Times. The story runs on US Eastern Daylight Time; everything is held in UTC."""
import datetime as dt
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
UTC = dt.timezone.utc


def et(text):
    """'2025-06-14 23:22[:10]' in Eastern time, as an aware UTC datetime."""
    text = text if text.count(":") == 2 else text + ":00"
    return dt.datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=ET).astimezone(UTC)


def local(t):
    return t.astimezone(ET)


def iso(t):
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def apple(t):
    """Seconds since 2001-01-01, the epoch of Apple databases."""
    return int(t.timestamp()) - 978307200


def filetime(t):
    return (int(t.timestamp()) + 11644473600) * 10_000_000


def chrome(t):
    return (int(t.timestamp()) + 11644473600) * 1_000_000


def mail_date(t):
    return local(t).strftime("%a, %d %b %Y %H:%M:%S %z")
