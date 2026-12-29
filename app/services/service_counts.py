# Stock counts, read side: the bays a scope can name, how many rolls a scope
# covers, the open count, the list of counts, one count with its counters, and
# the variance with the fixes each row may take (also as a workbook). In a
# blind count a counter sees only their own tally; people who manage counts
# see everything.

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_counts import (
    COUNT_LOCATION_MAX_LENGTH,
    COUNT_NOT_FOUND,
    COUNT_SHEET_COLUMNS,
    COUNT_SHEET_FILE_NAME,
    COUNT_SHEET_TITLE,
    CountResult,
    CountResultFilter,
    CountStatus,
)
from app.constants.const_loads import SCAN_CODE_MAX_LENGTH
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import ResourceNotFound
from app.core.pagination import Page, PageParams, PageResult
from app.core.permissions import Permission
from app.core.response.factory import FileStream
from app.models.model_counts import StockCount
from app.repositories.repo_count_lines import CountLineRepositoryInf
from app.repositories.repo_count_results import CountResultRepositoryInf, ResultSlice
from app.repositories.repo_counts import CountRepositoryInf, CountScopeKey
from app.schemas.schema_common import PersonOut
from app.schemas.schema_counts import (
    CountCounterOut,
    CountCurrentOut,
    CountDetailOut,
    CountExpectedOut,
    CountListItemOut,
    CountPageOut,
    CountPageQuery,
    CountResultOut,
    CountResultPageOut,
    CountResultQuery,
    CountScopeIn,
    CountScopeOptionsOut,
    CountTotalsOut,
)
from app.services.service_count_views import (
    actionsOf,
    listItemOf,
    refOf,
    resultOf,
    scopeKeyOf,
    scopeOf,
    sheetRowOf,
)
from app.services.service_roll_history import personOf
from app.services.service_workbooks import RowBatch, WorkbookMaker, WorkbookRequest, layoutOf


# A request about one count: which count, and what was sent.
@dataclass(frozen=True)
class CountChange[T]:
    countId: int
    body: T


class CountServiceInf(ABC):
    @abstractmethod
    async def scopeOptions(self) -> CountScopeOptionsOut: ...

    @abstractmethod
    async def expected(self, scope: CountScopeIn) -> CountExpectedOut: ...

    @abstractmethod
    async def current(self, context: AuthContext) -> CountCurrentOut: ...

    @abstractmethod
    async def listCounts(self, query: CountPageQuery) -> CountPageOut: ...

    @abstractmethod
    async def getCount(self, context: AuthContext, countId: int) -> CountDetailOut: ...

    @abstractmethod
    async def results(self, query: CountResultQuery) -> CountResultPageOut: ...

    @abstractmethod
    async def resultsSheet(self, countId: int) -> FileStream: ...


@dataclass(frozen=True)
class CountServiceDependencies:
    session: AsyncSession
    counts: CountRepositoryInf
    lines: CountLineRepositoryInf
    variance: CountResultRepositoryInf
    workbooks: WorkbookMaker
    # rows read and written per batch of the workbook (EXPORT_BATCH_ROWS)
    batchRows: int


class CountService(CountServiceInf):
    def __init__(self, deps: CountServiceDependencies) -> None:
        self.session = deps.session
        self.counts = deps.counts
        self.lines = deps.lines
        self.variance = deps.variance
        self.workbooks = deps.workbooks
        self.batchRows = deps.batchRows

    async def scopeOptions(self) -> CountScopeOptionsOut:
        async with transaction(self.session):
            locations = await self.counts.locations()
        return CountScopeOptionsOut(
            locations=locations, locationMaxLength=COUNT_LOCATION_MAX_LENGTH
        )

    async def expected(self, scope: CountScopeIn) -> CountExpectedOut:
        key = CountScopeKey(
            scope.location, scope.film, scope.treatment, scope.micron, scope.widthMm
        )
        async with transaction(self.session):
            return CountExpectedOut(rolls=await self.counts.expectedTotal(key))

    async def current(self, context: AuthContext) -> CountCurrentOut:
        async with transaction(self.session):
            count = await self.counts.openCount()
        if count is None:
            return CountCurrentOut(count=None, scanCodeMaxLength=SCAN_CODE_MAX_LENGTH)
        detail = await self.getCount(context, count.id)
        return CountCurrentOut(count=detail, scanCodeMaxLength=SCAN_CODE_MAX_LENGTH)

    async def listCounts(self, query: CountPageQuery) -> CountPageOut:
        async with transaction(self.session):
            result = await self.counts.pageRows(query)
        items = [listItemOf(row) for row in result.items]
        page = Page[CountListItemOut].build(
            PageResult(items=items, total=result.total), query.params
        )
        return CountPageOut(**page.model_dump())

    # Raises ResourceNotFound.
    async def getCount(self, context: AuthContext, countId: int) -> CountDetailOut:
        async with transaction(self.session):
            row = await self.counts.row(countId)
            if row is None:
                raise ResourceNotFound(COUNT_NOT_FOUND)
            count = row.count
            seesAll = context.can(Permission.MANAGE_COUNTS) or not count.isBlind
            counters = await self.lines.counters(countId)
            scanned = await self.lines.rollsCounted(countId, None)
            expected = count.expectedRolls
            if count.status == CountStatus.OPEN:
                expected = await self.counts.expectedTotal(scopeKeyOf(count)) if seesAll else None
            totals = await self.totalsOf(count)
        mine = next(
            (counter.scanned for counter in counters if counter.userId == context.userId), 0
        )
        shown = [counter for counter in counters if seesAll or counter.userId == context.userId]
        return CountDetailOut(
            id=count.id,
            countNo=count.countNo,
            status=CountStatus(count.status),
            scope=scopeOf(count, row.recountOfNo),
            isBlind=count.isBlind,
            recountOf=refOf(count.recountOfId, row.recountOfNo),
            notes=count.notes,
            startedBy=PersonOut(id=count.startedBy, fullName=row.startedByName),
            startedAt=count.startedAt,
            closedBy=personOf(count.closedBy, row.closedByName),
            closedAt=count.closedAt,
            approvedBy=personOf(count.approvedBy, row.approvedByName),
            approvedAt=count.approvedAt,
            cancelledBy=personOf(count.cancelledBy, row.cancelledByName),
            cancelledAt=count.cancelledAt,
            cancelReason=count.cancelReason,
            scanned=scanned,
            myScans=mine,
            counters=[
                CountCounterOut(
                    user=PersonOut(id=counter.userId, fullName=counter.fullName),
                    scanned=counter.scanned,
                )
                for counter in shown
            ],
            expected=expected,
            totals=totals,
            actions=actionsOf(count, context),
            version=count.version,
        )

    # Raises ResourceNotFound.
    async def results(self, query: CountResultQuery) -> CountResultPageOut:
        async with transaction(self.session):
            count = await self.counts.get(query.countId)
            if count is None:
                raise ResourceNotFound(COUNT_NOT_FOUND)
            page = await self.variance.pageRows(
                ResultSlice(query.countId, query.result, query.params)
            )
            totals = await self.totalsOf(count)
        items = [resultOf(row) for row in page.items]
        built = Page[CountResultOut].build(PageResult(items=items, total=page.total), query.params)
        empty = CountTotalsOut(
            expected=0, matched=0, wrongLocation=0, missing=0, leftDuringCount=0, unexpected=0
        )
        return CountResultPageOut(**built.model_dump(), totals=totals or empty)

    # Raises ResourceNotFound.
    async def resultsSheet(self, countId: int) -> FileStream:
        async with transaction(self.session):
            count = await self.counts.get(countId)
            if count is None:
                raise ResourceNotFound(COUNT_NOT_FOUND)
        return await self.workbooks.stream(
            WorkbookRequest(
                layout=layoutOf(COUNT_SHEET_TITLE, COUNT_SHEET_COLUMNS),
                batches=self.sheetBatches(countId),
                fileName=COUNT_SHEET_FILE_NAME.format(countNo=count.countNo),
            )
        )

    async def sheetBatches(self, countId: int) -> AsyncIterator[RowBatch]:
        offset = 0
        async with transaction(self.session):
            while True:
                params = PageParams(page=offset // self.batchRows + 1, limit=self.batchRows)
                query = ResultSlice(countId, CountResultFilter.DIFFERENCES, params)
                page = await self.variance.pageRows(query)
                if page.items:
                    yield [sheetRowOf(row) for row in page.items]
                offset += self.batchRows
                if offset >= page.total:
                    return

    # The totals frozen at close (None while the count is open).
    async def totalsOf(self, count: StockCount) -> CountTotalsOut | None:
        if count.expectedRolls is None:
            return None
        found = await self.variance.totals(count.id)
        return CountTotalsOut(
            expected=count.expectedRolls,
            matched=found[CountResult.MATCHED],
            wrongLocation=found[CountResult.WRONG_LOCATION],
            missing=found[CountResult.MISSING],
            leftDuringCount=found[CountResult.LEFT_DURING_COUNT],
            unexpected=found[CountResult.UNEXPECTED],
        )
