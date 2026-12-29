# Ending holds on time. A hold past its expiry is closed and each of its rolls
# goes back to available stock (an "expire" move by the system), recorded in
# the audit log, and whoever made it is told. The holdExpiry job does this in
# batches; hold changes do it first for the rolls they touch, so a roll in an
# expired hold can be held again at once. holdWarnings tells people about
# holds ending soon.

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import ACTION_HOLD_EXPIRE, AuditEntity
from app.constants.const_holds import (
    HOLD_EXPIRE_BATCH,
    HOLD_EXPIRED_REASON,
    HOLD_EXPIRED_SUMMARY,
    HOLD_WARN_BATCH,
    HoldCloseReason,
    HoldStatus,
)
from app.constants.const_rolls import MovementType
from app.constants.const_settings import SETTING_ALERT_HOLD_EXPIRING_HOURS
from app.core.auth import SYSTEM_ACTOR
from app.core.database import transaction
from app.pkg.utils.text import pluralOf
from app.pkg.utils.time import nowUtc
from app.repositories.repo_holds import HoldRepositoryInf
from app.services.service_audit import AuditEntry, AuditServiceInf, changedFields
from app.services.service_hold_moves import HoldRollMover, RollsOut
from app.services.service_hold_notices import HoldEnded, HoldNoticesInf
from app.services.service_hold_rules import isDue
from app.services.service_settings import SettingsServiceInf


@dataclass(frozen=True)
class HoldExpiryServiceDependencies:
    session: AsyncSession
    holds: HoldRepositoryInf
    mover: HoldRollMover
    audit: AuditServiceInf
    notices: HoldNoticesInf
    settings: SettingsServiceInf


class HoldExpiryServiceInf(ABC):
    @abstractmethod
    async def expireHolds(self, holdIds: Sequence[int], now: datetime) -> None: ...

    @abstractmethod
    async def expireDue(self) -> int: ...

    @abstractmethod
    async def warnEndingSoon(self) -> int: ...


class HoldExpiryService(HoldExpiryServiceInf):
    def __init__(self, deps: HoldExpiryServiceDependencies) -> None:
        self.session = deps.session
        self.holds = deps.holds
        self.mover = deps.mover
        self.audit = deps.audit
        self.notices = deps.notices
        self.settings = deps.settings

    # End these holds if they are still active and due, in the caller's
    # transaction (holds are locked one at a time, in id order).
    async def expireHolds(self, holdIds: Sequence[int], now: datetime) -> None:
        for holdId in sorted(holdIds):
            hold = await self.holds.get(holdId, forUpdate=True)
            if hold is None or hold.status != HoldStatus.ACTIVE or not isDue(hold, now):
                continue
            row = await self.holds.row(holdId)
            rollIds = await self.holds.openRollIds(holdId)
            await self.mover.releaseRolls(
                RollsOut(
                    hold=hold,
                    rollIds=rollIds,
                    move=MovementType.EXPIRE,
                    userId=None,
                    reason=HOLD_EXPIRED_REASON,
                    at=now,
                )
            )
            before = {"status": hold.status, "rolls": len(rollIds)}
            self.mover.closeHold(hold, HoldCloseReason.EXPIRED, now)
            if row is None:
                continue
            summary = pluralOf(
                len(rollIds), HOLD_EXPIRED_SUMMARY, holdNo=hold.holdNo, customer=row.customerName
            )
            entry = AuditEntry(
                action=ACTION_HOLD_EXPIRE,
                entityType=AuditEntity.HOLD,
                entityId=hold.id,
                summary=summary,
                changes=changedFields(before, {"status": hold.status, "rolls": 0}),
            )
            await self.audit.record(SYSTEM_ACTOR, entry)
            await self.notices.expired(HoldEnded(row=row, releasedRolls=len(rollIds), at=now))

    # End every due hold, a batch per transaction. Returns how many ended.
    async def expireDue(self) -> int:
        ended = 0
        while True:
            async with transaction(self.session):
                now = nowUtc()
                holdIds = await self.holds.dueIds(now, HOLD_EXPIRE_BATCH)
                await self.expireHolds(holdIds, now)
            ended += len(holdIds)
            if len(holdIds) < HOLD_EXPIRE_BATCH:
                return ended

    # Warn about holds ending within alert_hold_expiring_hours (once per hold
    # and expiry). Returns how many were warned about.
    async def warnEndingSoon(self) -> int:
        async with transaction(self.session):
            hours = await self.settings.getInt(SETTING_ALERT_HOLD_EXPIRING_HOURS)
            now = nowUtc()
            end = now + timedelta(hours=hours)
            rows = await self.holds.endingUnwarned(now, end, HOLD_WARN_BATCH)
            warned = 0
            for row in rows:
                if await self.notices.endingSoon(row):
                    warned += 1
        return warned
