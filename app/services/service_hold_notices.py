# Telling people about holds: "ending soon" once per expiry time (an open
# alert per hold, closed when the hold closes or its expiry changes, so a new
# expiry can warn again) and "expired" once. Each goes to whoever made the
# hold, or to every active admin when that person is no longer active. When an
# admin dispatches rolls held for another customer, the other admins are told
# ("override used"). The notices are queued in the caller's transaction and
# respect each person's email choices.

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from app.constants.const_notify import (
    HOLD_EXPIRED_EVENT_KEY_FORMAT,
    HOLD_EXPIRING_EVENT_KEY_FORMAT,
    HOLD_SUBJECT_KEY_FORMAT,
    KIND_HOLD_EXPIRED,
    KIND_HOLD_EXPIRING,
    KIND_OVERRIDE_USED,
    OVERRIDE_EVENT_KEY_FORMAT,
    OVERRIDE_ROLLS,
    SUBJECT_HOLD_EXPIRED,
    SUBJECT_HOLD_EXPIRING,
    SUBJECT_OVERRIDE_USED,
    TEMPLATE_HOLD_EXPIRED,
    TEMPLATE_HOLD_EXPIRING,
    TEMPLATE_OVERRIDE_USED,
)
from app.models.model_users import User
from app.pkg.utils.text import pluralOf
from app.pkg.utils.time import formatRfc3339
from app.repositories.repo_alerts import AlertClose, AlertOpen, AlertRepositoryInf
from app.repositories.repo_holds import HoldRow
from app.repositories.repo_users import UserRepositoryInf
from app.services.service_notify import Notice, NotifyServiceInf, recipientOf


@dataclass(frozen=True)
class HoldNoticesDependencies:
    users: UserRepositoryInf
    alerts: AlertRepositoryInf
    notify: NotifyServiceInf


# A hold that ended, and how many rolls went back to stock.
@dataclass(frozen=True)
class HoldEnded:
    row: HoldRow
    releasedRolls: int
    at: datetime


# Rolls held for other customers that an admin dispatched anyway, and why.
@dataclass(frozen=True)
class OverrideUsed:
    userId: int
    by: str
    dispatchId: int
    dispatchNo: str
    customer: str
    rolls: int
    reason: str


class HoldNoticesInf(ABC):
    @abstractmethod
    async def endingSoon(self, row: HoldRow) -> bool: ...

    @abstractmethod
    async def expired(self, ended: HoldEnded) -> None: ...

    @abstractmethod
    async def settled(self, holdId: int, at: datetime) -> None: ...

    @abstractmethod
    async def overrideUsed(self, used: OverrideUsed) -> None: ...


class HoldNotices(HoldNoticesInf):
    def __init__(self, deps: HoldNoticesDependencies) -> None:
        self.users = deps.users
        self.alerts = deps.alerts
        self.notify = deps.notify

    # Opens the hold's ending-soon alert and tells its people; False (and
    # nothing sent) when the alert is already open. The warning is useless once
    # the hold ends, so a hold ending in quiet hours is warned about at once.
    async def endingSoon(self, row: HoldRow) -> bool:
        hold = row.hold
        if hold.expiresAt is None:
            return False
        subject = SUBJECT_HOLD_EXPIRING.format(holdNo=hold.holdNo, customer=row.customerName)
        opened = await self.alerts.open(
            AlertOpen(
                kind=KIND_HOLD_EXPIRING,
                subjectKey=subjectKeyOf(hold.id),
                title=subject,
                lastValue={"expiresAt": formatRfc3339(hold.expiresAt)},
            )
        )
        if opened is None:
            return False
        eventKey = HOLD_EXPIRING_EVENT_KEY_FORMAT.format(
            holdId=hold.id, expiresAt=formatRfc3339(hold.expiresAt)
        )
        payload = payloadOf(row) | {"expiresAt": formatRfc3339(hold.expiresAt)}
        notice = Notice(
            KIND_HOLD_EXPIRING,
            TEMPLATE_HOLD_EXPIRING,
            subject,
            eventKey,
            payload,
            expiresAt=hold.expiresAt,
        )
        await self.send(row, notice)
        return True

    async def expired(self, ended: HoldEnded) -> None:
        row = ended.row
        hold = row.hold
        await self.settled(hold.id, ended.at)
        subject = SUBJECT_HOLD_EXPIRED.format(holdNo=hold.holdNo, customer=row.customerName)
        payload = payloadOf(row) | {
            "expiredAt": formatRfc3339(ended.at),
            "releasedRolls": ended.releasedRolls,
        }
        eventKey = HOLD_EXPIRED_EVENT_KEY_FORMAT.format(holdId=hold.id)
        await self.send(
            row, Notice(KIND_HOLD_EXPIRED, TEMPLATE_HOLD_EXPIRED, subject, eventKey, payload)
        )

    # The hold closed or its expiry changed: its ending-soon alert is over.
    async def settled(self, holdId: int, at: datetime) -> None:
        closing = AlertClose(kinds=(KIND_HOLD_EXPIRING,), subjectKey=subjectKeyOf(holdId), at=at)
        await self.alerts.close(closing)

    # Every other active admin hears of it.
    async def overrideUsed(self, used: OverrideUsed) -> None:
        rolls = pluralOf(used.rolls, OVERRIDE_ROLLS)
        notice = Notice(
            kind=KIND_OVERRIDE_USED,
            template=TEMPLATE_OVERRIDE_USED,
            subject=SUBJECT_OVERRIDE_USED.format(by=used.by, dispatchNo=used.dispatchNo),
            eventKey=OVERRIDE_EVENT_KEY_FORMAT.format(dispatchId=used.dispatchId),
            payload={
                "by": used.by,
                "dispatchId": used.dispatchId,
                "dispatchNo": used.dispatchNo,
                "customer": used.customer,
                "rolls": rolls,
                "reason": used.reason,
            },
        )
        for user in await self.users.listActiveAdmins():
            if user.id != used.userId:
                await self.notify.queue(recipientOf(user), notice)

    async def send(self, row: HoldRow, notice: Notice) -> None:
        for user in await self.peopleOf(row):
            await self.notify.queue(recipientOf(user), notice)

    # Whoever made the hold, or every active admin when they are not active.
    async def peopleOf(self, row: HoldRow) -> Sequence[User]:
        creator = await self.users.getById(row.hold.createdBy)
        if creator is not None and creator.isActive:
            return [creator]
        return await self.users.listActiveAdmins()


def subjectKeyOf(holdId: int) -> str:
    return HOLD_SUBJECT_KEY_FORMAT.format(holdId=holdId)


def payloadOf(row: HoldRow) -> dict[str, object]:
    hold = row.hold
    return {
        "holdId": hold.id,
        "holdNo": hold.holdNo,
        "customer": row.customerName,
        "rollCount": row.rollCount,
        "totalKg": str(row.totalKg),
    }
