# Scanning in a stock count: every scan is stored (two counters may cover one
# bay), and its answer says whether the roll was counted, already counted, or
# isn't in RollSync. Counters see only their own scans.

from abc import ABC, abstractmethod
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_counts import COUNT_NOT_FOUND, COUNT_NOT_OPEN, CountStatus
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import ConflictError, ResourceNotFound, ValidationError
from app.models.model_counts import StockCount, StockCountLine
from app.repositories.repo_count_lines import CounterScans, CountLineRepositoryInf
from app.repositories.repo_counts import CountRepositoryInf
from app.repositories.repo_rolls import RollRepositoryInf
from app.schemas.schema_counts import (
    CountScanIn,
    CountScanResultOut,
    MyCountScansOut,
)
from app.services.service_count_views import scanOf
from app.services.service_counts import CountChange

# A scanned code matches at most this many rolls; the first is the one meant.
COUNT_LOOKUP_LIMIT = 1


# The caller's recent scans in one count.
@dataclass(frozen=True)
class MyScansQuery:
    countId: int
    limit: int


class CountScanServiceInf(ABC):
    @abstractmethod
    async def scan(
        self, context: AuthContext, change: CountChange[CountScanIn]
    ) -> CountScanResultOut: ...

    @abstractmethod
    async def myScans(self, context: AuthContext, query: MyScansQuery) -> MyCountScansOut: ...


@dataclass(frozen=True)
class CountScanServiceDependencies:
    session: AsyncSession
    counts: CountRepositoryInf
    lines: CountLineRepositoryInf
    rolls: RollRepositoryInf


class CountScanService(CountScanServiceInf):
    def __init__(self, deps: CountScanServiceDependencies) -> None:
        self.session = deps.session
        self.counts = deps.counts
        self.lines = deps.lines
        self.rolls = deps.rolls

    # A repeat or an unknown code is stored too (the admin sees it at close).
    # Raises ResourceNotFound, ValidationError (the count isn't open) and
    # ConflictError (a retried scan id that belongs to another count).
    async def scan(
        self, context: AuthContext, change: CountChange[CountScanIn]
    ) -> CountScanResultOut:
        body = change.body
        async with transaction(self.session):
            line = await self.lines.byClientScan(body.clientScanId)
            if line is None:
                await self.openCount(change.countId)
                matches = await self.rolls.byNumber(body.code, COUNT_LOOKUP_LIMIT)
                line = await self.lines.add(
                    StockCountLine(
                        countId=change.countId,
                        clientScanId=body.clientScanId,
                        rawCode=body.code,
                        rollId=matches[0].roll.id if matches else None,
                        locationScanned=body.location,
                        countedBy=context.userId,
                        deviceLabel=body.deviceLabel,
                        deviceScannedAt=body.deviceScannedAt,
                    )
                )
            if line.countId != change.countId:
                raise ConflictError()
            row = await self.lines.lineRow(line.id)
            mine = await self.lines.rollsCounted(change.countId, context.userId)
        if row is None:
            raise ConflictError()
        return CountScanResultOut(scan=scanOf(row), myScans=mine)

    # Raises ResourceNotFound.
    async def myScans(self, context: AuthContext, query: MyScansQuery) -> MyCountScansOut:
        async with transaction(self.session):
            if await self.counts.get(query.countId) is None:
                raise ResourceNotFound(COUNT_NOT_FOUND)
            mine = CounterScans(countId=query.countId, userId=context.userId, limit=query.limit)
            rows = await self.lines.recent(mine)
            total = await self.lines.total(query.countId, context.userId)
        return MyCountScansOut(total=total, scans=[scanOf(row) for row in rows])

    # The count, locked for share, open. Raises ResourceNotFound and ValidationError.
    async def openCount(self, countId: int) -> StockCount:
        count = await self.counts.lockShared(countId)
        if count is None:
            raise ResourceNotFound(COUNT_NOT_FOUND)
        if count.status != CountStatus.OPEN:
            raise ValidationError(COUNT_NOT_OPEN.format(status=count.status))
        return count
