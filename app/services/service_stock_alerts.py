# The hourly checks. Low stock: a level whose free stock falls below its
# minimum opens an alert and tells everyone who wants low-stock emails, once;
# the alert closes when free stock is back the recovery margin above the
# level (so stock hovering at the line doesn't send again and again).
# Integrity: rolls whose status disagrees with the rest of the records open
# one urgent alert to admins, closed when the check comes back clean.

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_alerts import (
    INTEGRITY_EVENT_KEY_FORMAT,
    INTEGRITY_ISSUES_KEY,
    INTEGRITY_ROLLS_KEY,
    INTEGRITY_ROLLS_SHOWN,
    INTEGRITY_SUBJECT_KEY,
    INTEGRITY_TITLE,
    ROLL_COUNT,
    SUBJECT_INTEGRITY,
)
from app.constants.const_notify import (
    KIND_INTEGRITY,
    KIND_LOW_STOCK,
    TEMPLATE_INTEGRITY,
    TEMPLATE_LOW_STOCK,
)
from app.constants.const_settings import SETTING_LOW_STOCK_RECOVER_MARGIN_PCT
from app.constants.const_stock_levels import (
    LEVEL_SUBJECT_KEY_FORMAT,
    LOW_STOCK_EVENT_KEY_FORMAT,
    SUBJECT_LOW_STOCK,
)
from app.core.database import transaction
from app.models.model_users import User
from app.pkg.utils.numbers import groupedDecimal
from app.pkg.utils.text import pluralOf
from app.pkg.utils.time import nowUtc
from app.repositories.repo_alerts import AlertClose, AlertOpen, AlertRepositoryInf
from app.repositories.repo_integrity import IntegrityIssue, IntegrityRepositoryInf
from app.repositories.repo_stock_levels import LevelStatus, StockLevelRepositoryInf
from app.repositories.repo_users import UserRepositoryInf
from app.services.service_notify import Notice, NotifyServiceInf, recipientOf
from app.services.service_settings import SettingsServiceInf
from app.services.service_spec_text import specText

HUNDRED = Decimal(100)


# What one low-stock run did.
@dataclass(frozen=True)
class LowStockRun:
    opened: int
    closed: int


@dataclass(frozen=True)
class StockAlertServiceDependencies:
    session: AsyncSession
    levels: StockLevelRepositoryInf
    alerts: AlertRepositoryInf
    integrity: IntegrityRepositoryInf
    users: UserRepositoryInf
    notify: NotifyServiceInf
    settings: SettingsServiceInf


class StockAlertServiceInf(ABC):
    @abstractmethod
    async def checkLowStock(self) -> LowStockRun: ...

    # Returns how many rolls the check found.
    @abstractmethod
    async def checkIntegrity(self) -> int: ...


class StockAlertService(StockAlertServiceInf):
    def __init__(self, deps: StockAlertServiceDependencies) -> None:
        self.session = deps.session
        self.levels = deps.levels
        self.alerts = deps.alerts
        self.integrity = deps.integrity
        self.users = deps.users
        self.notify = deps.notify
        self.settings = deps.settings

    async def checkLowStock(self) -> LowStockRun:
        opened = closed = 0
        async with transaction(self.session):
            margin = await self.settings.getNumber(SETTING_LOW_STOCK_RECOVER_MARGIN_PCT)
            recipients: Sequence[User] | None = None
            for status in await self.levels.statuses():
                subjectKey = LEVEL_SUBJECT_KEY_FORMAT.format(levelId=status.level.id)
                if status.isLow and status.lowSince is None:
                    if recipients is None:
                        recipients = await self.users.listActive()
                    opened += await self.openLow(status, subjectKey, recipients)
                elif status.lowSince is not None and recovered(status, margin):
                    await self.alerts.close(AlertClose((KIND_LOW_STOCK,), subjectKey, nowUtc()))
                    closed += 1
        return LowStockRun(opened=opened, closed=closed)

    # Returns 1 when the alert opened (and was sent), 0 when it was open already.
    async def openLow(
        self, status: LevelStatus, subjectKey: str, recipients: Sequence[User]
    ) -> int:
        level = status.level
        spec = specText(level.film, level.treatment, level.micron, level.widthMm)
        subject = SUBJECT_LOW_STOCK.format(spec=spec)
        payload = {
            "levelId": level.id,
            "spec": spec,
            "freeKg": groupedDecimal(status.freeKg),
            "freeRolls": status.freeRolls,
            "minKg": groupedDecimal(level.minKg) if level.minKg is not None else None,
            "minRolls": level.minRolls,
        }
        alertId = await self.alerts.open(AlertOpen(KIND_LOW_STOCK, subjectKey, subject, payload))
        if alertId is None:
            return 0
        eventKey = LOW_STOCK_EVENT_KEY_FORMAT.format(alertId=alertId)
        notice = Notice(KIND_LOW_STOCK, TEMPLATE_LOW_STOCK, subject, eventKey, payload)
        for user in recipients:
            await self.notify.queue(recipientOf(user), notice)
        return 1

    async def checkIntegrity(self) -> int:
        async with transaction(self.session):
            issues = await self.integrity.issues()
            if not issues:
                closing = AlertClose((KIND_INTEGRITY,), INTEGRITY_SUBJECT_KEY, nowUtc())
                await self.alerts.close(closing)
                return 0
            rolls = len({issue.rollId for issue in issues})
            alert = AlertOpen(
                kind=KIND_INTEGRITY,
                subjectKey=INTEGRITY_SUBJECT_KEY,
                title=INTEGRITY_TITLE.format(rolls=pluralOf(rolls, ROLL_COUNT)),
                lastValue={
                    INTEGRITY_ROLLS_KEY: rolls,
                    INTEGRITY_ISSUES_KEY: sorted({issue.issue for issue in issues}),
                },
            )
            alertId = await self.alerts.open(alert)
            if alertId is None:
                await self.alerts.refresh(alert)
            else:
                await self.tellAdmins(alertId, issues, rolls)
        return rolls

    async def tellAdmins(self, alertId: int, issues: Sequence[IntegrityIssue], rolls: int) -> None:
        shown = issues[:INTEGRITY_ROLLS_SHOWN]
        notice = Notice(
            kind=KIND_INTEGRITY,
            template=TEMPLATE_INTEGRITY,
            subject=SUBJECT_INTEGRITY.format(rolls=pluralOf(rolls, ROLL_COUNT)),
            eventKey=INTEGRITY_EVENT_KEY_FORMAT.format(alertId=alertId),
            payload={
                "rolls": pluralOf(rolls, ROLL_COUNT),
                "issues": [
                    {"rollNo": issue.rollNo, "status": issue.status, "issue": issue.issue}
                    for issue in shown
                ],
                "more": len(issues) - len(shown),
            },
        )
        for user in await self.users.listActiveAdmins():
            await self.notify.queue(recipientOf(user), notice)


# Back the margin above every minimum the level sets.
def recovered(status: LevelStatus, marginPct: Decimal) -> bool:
    factor = 1 + marginPct / HUNDRED
    level = status.level
    kgBack = level.minKg is None or status.freeKg >= level.minKg * factor
    rollsBack = level.minRolls is None or status.freeRolls >= level.minRolls * factor
    return kgBack and rollsBack
