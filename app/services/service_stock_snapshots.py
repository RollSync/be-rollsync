# The month-end stock snapshot: the job asks every day; once a month has
# ended its closing stock is written (from the movements, so a late run
# records the right moment), and Reports reads it instantly from then on.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import transaction
from app.pkg.utils.time import endOfDay, todayIn
from app.repositories.repo_stock_reports import StockReportRepositoryInf


@dataclass(frozen=True)
class StockSnapshotServiceDependencies:
    session: AsyncSession
    reports: StockReportRepositoryInf
    zone: ZoneInfo


class StockSnapshotServiceInf(ABC):
    # Returns the rows written (0 when last month's snapshot is there already).
    @abstractmethod
    async def snapshotDue(self) -> int: ...


class StockSnapshotService(StockSnapshotServiceInf):
    def __init__(self, deps: StockSnapshotServiceDependencies) -> None:
        self.session = deps.session
        self.reports = deps.reports
        self.zone = deps.zone

    async def snapshotDue(self) -> int:
        lastMonthEnd = todayIn(self.zone).replace(day=1) - timedelta(days=1)
        periodEnd = endOfDay(lastMonthEnd, self.zone)
        async with transaction(self.session):
            if await self.reports.hasSnapshot(periodEnd):
                return 0
            return await self.reports.writeSnapshot(periodEnd)
