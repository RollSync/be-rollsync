# The daily summary email: the job calls sendDue every few minutes; within an
# hour after digest_time (local) it reads the figures once and queues the
# summary for every active user. Each user's preference decides whether it
# goes (on for admins unless they turn it off, off for others unless they
# turn it on). Sent once a day: a digest already queued today stops it.

from abc import ABC, abstractmethod
from dataclasses import dataclass, replace
from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_digest import (
    DIGEST_EVENT_KEY_FORMAT,
    DIGEST_LIST_LIMIT,
    DIGEST_WINDOW,
    SUBJECT_DIGEST,
)
from app.constants.const_notify import KIND_DIGEST, TEMPLATE_DIGEST
from app.constants.const_rolls import RollStatus
from app.constants.const_settings import SETTING_DIGEST_ENABLED, SETTING_DIGEST_TIME
from app.core.database import transaction
from app.core.permissions import Permission, Role, hasPermission
from app.models.model_users import User
from app.pkg.utils.time import endOfDay, nowUtc
from app.repositories.repo_digest import DigestRepositoryInf
from app.repositories.repo_outbox import OutboxRepositoryInf
from app.repositories.repo_overview import OverviewRepositoryInf, RollFigure, Window
from app.repositories.repo_stock_levels import StockLevelRepositoryInf
from app.repositories.repo_users import UserRepositoryInf
from app.services.service_digest_content import (
    DigestFigures,
    DigestReader,
    readerPayload,
    sharedPayload,
    shortDay,
)
from app.services.service_notify import Notice, NotifyServiceInf, recipientOf
from app.services.service_settings import SettingsServiceInf

NO_STOCK = RollFigure(rolls=0, kg=Decimal(0))


@dataclass(frozen=True)
class DigestServiceDependencies:
    session: AsyncSession
    figures: OverviewRepositoryInf
    digest: DigestRepositoryInf
    levels: StockLevelRepositoryInf
    users: UserRepositoryInf
    outbox: OutboxRepositoryInf
    notify: NotifyServiceInf
    settings: SettingsServiceInf
    zone: ZoneInfo


class DigestServiceInf(ABC):
    # Returns how many messages were queued (0 when it isn't time, or was sent).
    @abstractmethod
    async def sendDue(self) -> int: ...


class DigestService(DigestServiceInf):
    def __init__(self, deps: DigestServiceDependencies) -> None:
        self.session = deps.session
        self.figures = deps.figures
        self.digest = deps.digest
        self.levels = deps.levels
        self.users = deps.users
        self.outbox = deps.outbox
        self.notify = deps.notify
        self.settings = deps.settings
        self.zone = deps.zone

    async def sendDue(self) -> int:
        now = nowUtc().astimezone(self.zone)
        eventKey = DIGEST_EVENT_KEY_FORMAT.format(day=now.date().isoformat())
        async with transaction(self.session):
            if not await self.isDue(now) or await self.outbox.hasEvent(eventKey):
                return 0
            figures = await self.read(now)
            shared = sharedPayload(figures)
            notice = Notice(
                kind=KIND_DIGEST,
                template=TEMPLATE_DIGEST,
                subject=SUBJECT_DIGEST.format(day=shortDay(now)),
                eventKey=eventKey,
                payload=shared,
                expiresAt=endOfDay(now.date(), self.zone),
            )
            queued = 0
            for user in await self.users.listActive():
                payload = shared | readerPayload(figures, readerOf(user))
                personal = replace(notice, payload=payload)
                queued += await self.notify.queue(recipientOf(user), personal)
        return queued

    # On, and within the window after today's digest_time.
    async def isDue(self, now: datetime) -> bool:
        if not await self.settings.getBool(SETTING_DIGEST_ENABLED):
            return False
        at = time.fromisoformat(await self.settings.getText(SETTING_DIGEST_TIME))
        start = datetime.combine(now.date(), at, tzinfo=self.zone)
        return start <= now < start + DIGEST_WINDOW

    async def read(self, now: datetime) -> DigestFigures:
        yesterday = now - timedelta(days=1)
        held = (await self.figures.stockByStatus()).get(RollStatus.ON_HOLD, NO_STOCK)
        return DigestFigures(
            now=now,
            films=await self.figures.availableByFilm(),
            holdsEnding=await self.figures.holdsEnding(
                Window(start=now, end=endOfDay(now.date(), self.zone)), DIGEST_LIST_LIMIT
            ),
            activeHolds=await self.figures.activeHolds(),
            heldStock=held,
            dispatches=await self.digest.dispatchesOn(yesterday.date()),
            inwards=await self.digest.inwardsOn(yesterday.date()),
            yesterday=yesterday,
            lowLevels=[status for status in await self.levels.statuses() if status.isLow],
            openWork=await self.digest.openWork(),
        )


def readerOf(user: User) -> DigestReader:
    firstName = user.fullName.split()[0] if user.fullName.strip() else user.fullName
    return DigestReader(
        firstName=firstName, seesCounts=hasPermission(Role(user.role), Permission.SCAN_COUNTS)
    )
