# The hold policy: the expiry staff and admins may choose, the target date,
# whether a hold can still change, and the actions it offers.

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.constants.const_holds import HoldStatus
from app.core.errors.domain import ValidationError
from app.core.permissions import Role
from app.models.model_holds import Hold
from app.services.service_hold_rules import ExpiryChoice, HoldClock, HoldPolicy
from tests.unit.services.test_roll_state import contextFor

POLICY = HoldPolicy()
NOW = datetime(2026, 12, 27, 18, 0, tzinfo=UTC)
CLOCK = HoldClock(now=NOW, defaultDays=2, zone=ZoneInfo("Asia/Kolkata"))


def holdOf(status: HoldStatus, expiresAt: datetime | None) -> Hold:
    return Hold(status=status, expiresAt=expiresAt)


@pytest.mark.parametrize(
    ("expiresAt", "extends", "problem"),
    [
        (NOW + timedelta(days=2, minutes=4), False, None),
        (
            NOW + timedelta(days=2, minutes=6),
            False,
            "Only an admin can hold for longer than 2 days",
        ),
        (NOW + timedelta(days=30), True, None),
        (None, False, "Only an admin can hold without an expiry"),
        (None, True, None),
        (NOW, True, "Choose a time in the future"),
    ],
)
def testTheExpiryChoice(expiresAt: datetime | None, extends: bool, problem: str | None) -> None:
    choice = ExpiryChoice(expiresAt, extends)
    if problem is None:
        POLICY.ensureExpiry(choice, CLOCK)
        return
    with pytest.raises(ValidationError, match=problem):
        POLICY.ensureExpiry(choice, CLOCK)


def testTodayIsTheBusinessDay() -> None:
    # 18:00 UTC is 23:30 in India: still the 27th there, ending at its midnight.
    assert CLOCK.today().day == 27
    assert CLOCK.endOfToday() == datetime(2026, 12, 28, tzinfo=ZoneInfo("Asia/Kolkata"))
    POLICY.ensureTarget(CLOCK.today(), CLOCK)
    with pytest.raises(ValidationError):
        POLICY.ensureTarget(CLOCK.today() - timedelta(days=1), CLOCK)


def testTheRulesFollowTheRole() -> None:
    staff = POLICY.rulesFor(contextFor(Role.STAFF), CLOCK)
    assert staff.latestExpiresAt == NOW + timedelta(days=2)
    admin = POLICY.rulesFor(contextFor(Role.ADMIN), CLOCK)
    assert (admin.latestExpiresAt, admin.noExpiryAllowed) == (None, True)
    assert POLICY.rulesFor(contextFor(Role.VIEWER), CLOCK).canCreate is False


def testOnlyAnOpenHoldOffersActions() -> None:
    admin = contextFor(Role.ADMIN)
    active = holdOf(HoldStatus.ACTIVE, NOW + timedelta(hours=1))
    assert set(POLICY.actionsOf(active, admin, NOW).model_dump().values()) == {True}
    staff = POLICY.actionsOf(active, contextFor(Role.STAFF), NOW)
    assert (staff.release, staff.changeExpiry) == (True, False)
    due = holdOf(HoldStatus.ACTIVE, NOW - timedelta(minutes=1))
    assert set(POLICY.actionsOf(due, admin, NOW).model_dump().values()) == {False}
    with pytest.raises(ValidationError, match="expired"):
        POLICY.ensureOpen(due, NOW)
    with pytest.raises(ValidationError, match="closed"):
        POLICY.ensureOpen(holdOf(HoldStatus.CLOSED, None), NOW)
