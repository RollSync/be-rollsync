# What may be done with holds, decided in one place: the expiry a caller may
# choose (staff up to now + hold_default_days, admins any or none), whether a
# hold can still change, and what the caller may do with it. The New hold
# rules, hold details' actions and the changes all ask the same policy.

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo

from app.constants.const_holds import (
    HOLD_CLOSED,
    HOLD_EXPIRED,
    HOLD_EXPIRY_GRACE_MINUTES,
    HOLD_EXPIRY_IN_PAST,
    HOLD_EXPIRY_REQUIRED,
    HOLD_EXPIRY_TOO_LATE,
    HOLD_MAX_ROLLS,
    HOLD_TARGET_IN_PAST,
    HoldStatus,
)
from app.constants.const_settings import SETTING_HOLD_DEFAULT_DAYS
from app.core.auth import AuthContext
from app.core.errors.domain import ValidationError
from app.core.permissions import Permission
from app.models.model_holds import Hold
from app.pkg.utils.time import nowUtc
from app.schemas.schema_holds import HoldActionsOut, HoldRulesOut
from app.services.service_settings import SettingsServiceInf


# The moment a choice is checked against, the hold length in days and the
# business time zone (for "today").
@dataclass(frozen=True)
class HoldClock:
    now: datetime
    defaultDays: int
    zone: tzinfo

    def today(self) -> date:
        return self.now.astimezone(self.zone).date()

    # When today ends in the business time zone.
    def endOfToday(self) -> datetime:
        tomorrow = self.today() + timedelta(days=1)
        return datetime.combine(tomorrow, time.min, tzinfo=self.zone)

    def defaultExpiry(self) -> datetime:
        return self.now + timedelta(days=self.defaultDays)


# An expiry someone chose (None = no expiry), and whether they may hold
# longer than the default (EXTEND_HOLDS).
@dataclass(frozen=True)
class ExpiryChoice:
    expiresAt: datetime | None
    extends: bool


class HoldPolicy:
    def rulesFor(self, context: AuthContext, clock: HoldClock) -> HoldRulesOut:
        extends = context.can(Permission.EXTEND_HOLDS)
        return HoldRulesOut(
            defaultDays=clock.defaultDays,
            defaultExpiresAt=clock.defaultExpiry(),
            latestExpiresAt=None if extends else clock.defaultExpiry(),
            noExpiryAllowed=extends,
            canCreate=context.can(Permission.MANAGE_HOLDS),
            canChangeExpiry=extends,
            maxRolls=HOLD_MAX_ROLLS,
        )

    # Raises ValidationError (field expiresAt) for an expiry in the past, none
    # or past the default without EXTEND_HOLDS. A little grace covers the time
    # between reading the rules and saving.
    def ensureExpiry(self, choice: ExpiryChoice, clock: HoldClock) -> None:
        expiresAt = choice.expiresAt
        if expiresAt is None:
            if not choice.extends:
                raise ValidationError.ofField("expiresAt", HOLD_EXPIRY_REQUIRED)
            return
        if expiresAt <= clock.now:
            raise ValidationError.ofField("expiresAt", HOLD_EXPIRY_IN_PAST)
        latest = clock.defaultExpiry() + timedelta(minutes=HOLD_EXPIRY_GRACE_MINUTES)
        if not choice.extends and expiresAt > latest:
            reason = HOLD_EXPIRY_TOO_LATE.format(days=clock.defaultDays)
            raise ValidationError.ofField("expiresAt", reason)

    # Raises ValidationError (field targetDispatchDate) for a past date.
    def ensureTarget(self, target: date | None, clock: HoldClock) -> None:
        if target is not None and target < clock.today():
            raise ValidationError.ofField("targetDispatchDate", HOLD_TARGET_IN_PAST)

    # Raises ValidationError when the hold is closed or already past its expiry
    # (the expiry job is about to release it).
    def ensureOpen(self, hold: Hold, now: datetime) -> None:
        if hold.status != HoldStatus.ACTIVE:
            raise ValidationError(HOLD_CLOSED)
        if isDue(hold, now):
            raise ValidationError(HOLD_EXPIRED)

    def actionsOf(self, hold: Hold, context: AuthContext, now: datetime) -> HoldActionsOut:
        changeable = hold.status == HoldStatus.ACTIVE and not isDue(hold, now)
        manages = changeable and context.can(Permission.MANAGE_HOLDS)
        return HoldActionsOut(
            addRolls=manages,
            release=manages,
            edit=manages,
            changeExpiry=manages and context.can(Permission.EXTEND_HOLDS),
        )


# The clock now, with the hold length from settings.
async def clockOf(settings: SettingsServiceInf, zone: tzinfo) -> HoldClock:
    days = await settings.getInt(SETTING_HOLD_DEFAULT_DAYS)
    return HoldClock(now=nowUtc(), defaultDays=days, zone=zone)


def isDue(hold: Hold, now: datetime) -> bool:
    return hold.expiresAt is not None and hold.expiresAt <= now
