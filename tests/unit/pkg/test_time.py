from datetime import UTC, datetime, timedelta, timezone

from app.pkg.utils.time import formatRfc3339, nowUtc, toUtc


def testNowIsAware() -> None:
    assert nowUtc().tzinfo is UTC


def testNaiveIsTreatedAsUtcAndOffsetsAreConverted() -> None:
    assert toUtc(datetime(2026, 12, 19, 8, 0)) == datetime(2026, 12, 19, 8, 0, tzinfo=UTC)
    ist = timezone(timedelta(hours=5, minutes=30))
    assert formatRfc3339(datetime(2026, 12, 19, 14, 0, tzinfo=ist)) == "2026-12-19T08:30:00Z"
