from datetime import UTC, date, datetime, time, timedelta, tzinfo

RFC3339_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


# The current time as a timezone-aware UTC datetime.
def nowUtc() -> datetime:
    return datetime.now(UTC)


# The timestamp in UTC, treating a naive value as already being UTC.
def toUtc(value: datetime) -> datetime:
    aware = value if value.tzinfo else value.replace(tzinfo=UTC)
    return aware.astimezone(UTC)


# The timestamp as RFC 3339 in UTC, e.g. "2026-12-19T08:30:00Z".
def formatRfc3339(value: datetime) -> str:
    return toUtc(value).strftime(RFC3339_FORMAT)


# Today's date where the business is (the TIMEZONE setting's zone).
def todayIn(zone: tzinfo) -> date:
    return datetime.now(zone).date()


# When the day starts in the zone (local midnight, timezone-aware).
def startOfDay(day: date, zone: tzinfo) -> datetime:
    return datetime.combine(day, time.min, tzinfo=zone)


# The last moment of the day in the zone (the next midnight less 1 µs).
def endOfDay(day: date, zone: tzinfo) -> datetime:
    return startOfDay(day + timedelta(days=1), zone) - timedelta(microseconds=1)
