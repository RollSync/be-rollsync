# The Reports screen (design 13). Closing stock as on a date comes from live
# stock (today), a month-end snapshot (when one covers the day and no supplier
# is asked for), or the movement history; the dispatch and inward summaries
# sum a period. Each tab's download holds the same figures as the screen.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo

from app.constants.const_reports import (
    CLOSING_COLUMNS,
    CLOSING_DAY_LABEL,
    CLOSING_FILE_NAME,
    CLOSING_SHEET_TITLE,
    DISPATCH_COLUMNS,
    DISPATCH_FILE_NAME,
    DISPATCH_SHEET_TITLE,
    INWARD_COLUMNS,
    INWARD_FILE_NAME,
    INWARD_SHEET_TITLE,
    NOTE_LABEL,
    PERIOD_FROM_LABEL,
    PERIOD_TO_LABEL,
    REPORT_DAY_FORMAT,
    REPORT_MAX_RANGE_DAYS,
    STOCK_SOURCE_NOTES,
    ClosingGroup,
    ReportColumn,
    StockSource,
)
from app.core.errors.domain import ValidationError
from app.core.response.factory import FileStream
from app.pkg.utils.time import endOfDay, todayIn
from app.repositories.repo_stock_reports import (
    ClosingFetch,
    ClosingRow,
    PeriodFetch,
    StockReportRepositoryInf,
)
from app.schemas.schema_reports import (
    ClosingStockOut,
    ClosingStockQuery,
    PeriodQuery,
    PeriodSummaryOut,
)
from app.services.service_report_tables import (
    closingGroupsOf,
    closingSheetRows,
    closingTotalOf,
    financialYearOf,
    periodSheetRows,
    periodSummaryOf,
)
from app.services.service_workbooks import WorkbookMaker, WorkbookRequest, layoutOf, oneBatch

PERIOD_FROM = "dateFrom"
PERIOD_TO = "dateTo"
CLOSING_DAY = "asOn"
FUTURE_DAY = "Pick today or an earlier day"
PERIOD_BACKWARDS = "Must be on or after the start date"
PERIOD_TOO_LONG = f"Pick at most {REPORT_MAX_RANGE_DAYS} days"


@dataclass(frozen=True)
class StockReportServiceDependencies:
    reports: StockReportRepositoryInf
    workbooks: WorkbookMaker
    zone: tzinfo


# How a closing-stock query is read: from where, and up to which moment.
@dataclass(frozen=True)
class ClosingPlan:
    source: StockSource
    at: datetime | None


# A period download: its sheet title, columns and file name.
@dataclass(frozen=True)
class PeriodSheet:
    title: str
    columns: tuple[ReportColumn, ...]
    fileName: str


class StockReportServiceInf(ABC):
    @abstractmethod
    async def closingStock(self, query: ClosingStockQuery) -> ClosingStockOut: ...

    @abstractmethod
    async def closingWorkbook(self, query: ClosingStockQuery) -> FileStream: ...

    @abstractmethod
    async def dispatchSummary(self, query: PeriodQuery) -> PeriodSummaryOut: ...

    @abstractmethod
    async def dispatchWorkbook(self, query: PeriodQuery) -> FileStream: ...

    @abstractmethod
    async def inwardSummary(self, query: PeriodQuery) -> PeriodSummaryOut: ...

    @abstractmethod
    async def inwardWorkbook(self, query: PeriodQuery) -> FileStream: ...


class StockReportService(StockReportServiceInf):
    def __init__(self, deps: StockReportServiceDependencies) -> None:
        self.reports = deps.reports
        self.workbooks = deps.workbooks
        self.zone = deps.zone

    # Raises ValidationError for a day after today.
    async def closingStock(self, query: ClosingStockQuery) -> ClosingStockOut:
        plan = await self.closingPlan(query)
        rows = await self.closingRows(query, plan)
        groups = closingGroupsOf(rows, query.groupBy)
        return ClosingStockOut(
            asOn=query.asOn,
            groupBy=query.groupBy,
            source=plan.source,
            note=STOCK_SOURCE_NOTES[plan.source].format(day=query.asOn.strftime(REPORT_DAY_FORMAT)),
            financialYear=financialYearOf(query.asOn),
            groups=groups,
            total=closingTotalOf(rows, len(groups)),
        )

    async def closingWorkbook(self, query: ClosingStockQuery) -> FileStream:
        report = await self.closingStock(query)
        layout = layoutOf(
            CLOSING_SHEET_TITLE,
            headersOf(CLOSING_COLUMNS),
            preamble=((CLOSING_DAY_LABEL, query.asOn), (NOTE_LABEL, report.note)),
        )
        return await self.workbooks.stream(
            WorkbookRequest(
                layout=layout,
                batches=oneBatch(closingSheetRows(report)),
                fileName=CLOSING_FILE_NAME.format(asOn=query.asOn.isoformat()),
            )
        )

    async def dispatchSummary(self, query: PeriodQuery) -> PeriodSummaryOut:
        self.ensurePeriod(query)
        return periodSummaryOf(query, await self.reports.dispatchFigures(periodFetchOf(query)))

    async def dispatchWorkbook(self, query: PeriodQuery) -> FileStream:
        summary = await self.dispatchSummary(query)
        return await self.periodWorkbook(
            summary, PeriodSheet(DISPATCH_SHEET_TITLE, DISPATCH_COLUMNS, DISPATCH_FILE_NAME)
        )

    async def inwardSummary(self, query: PeriodQuery) -> PeriodSummaryOut:
        self.ensurePeriod(query)
        return periodSummaryOf(query, await self.reports.inwardFigures(periodFetchOf(query)))

    async def inwardWorkbook(self, query: PeriodQuery) -> FileStream:
        summary = await self.inwardSummary(query)
        return await self.periodWorkbook(
            summary, PeriodSheet(INWARD_SHEET_TITLE, INWARD_COLUMNS, INWARD_FILE_NAME)
        )

    async def periodWorkbook(self, summary: PeriodSummaryOut, sheet: PeriodSheet) -> FileStream:
        layout = layoutOf(
            sheet.title,
            headersOf(sheet.columns),
            preamble=((PERIOD_FROM_LABEL, summary.dateFrom), (PERIOD_TO_LABEL, summary.dateTo)),
        )
        fileName = sheet.fileName.format(
            dateFrom=summary.dateFrom.isoformat(), dateTo=summary.dateTo.isoformat()
        )
        return await self.workbooks.stream(
            WorkbookRequest(
                layout=layout, batches=oneBatch(periodSheetRows(summary)), fileName=fileName
            )
        )

    # Today is live; a month end with a snapshot (and no supplier asked for)
    # reads the snapshot; any other day is rebuilt from the movements.
    async def closingPlan(self, query: ClosingStockQuery) -> ClosingPlan:
        today = todayIn(self.zone)
        if query.asOn > today:
            raise ValidationError.ofField(CLOSING_DAY, FUTURE_DAY)
        if query.asOn == today:
            return ClosingPlan(StockSource.LIVE, None)
        at = endOfDay(query.asOn, self.zone)
        if snapshotMayServe(query) and await self.reports.hasSnapshot(at):
            return ClosingPlan(StockSource.SNAPSHOT, at)
        return ClosingPlan(StockSource.HISTORY, at)

    async def closingRows(self, query: ClosingStockQuery, plan: ClosingPlan) -> list[ClosingRow]:
        if plan.source == StockSource.SNAPSHOT and plan.at is not None:
            return await self.reports.snapshotRows(plan.at, query.films)
        fetch = ClosingFetch(
            at=plan.at,
            films=query.films,
            supplierIds=query.supplierIds,
            bySupplier=query.groupBy == ClosingGroup.SUPPLIER,
        )
        return await self.reports.closingRows(fetch)

    # Raises ValidationError for a period that ends after today, runs
    # backwards, or is longer than REPORT_MAX_RANGE_DAYS.
    def ensurePeriod(self, query: PeriodQuery) -> None:
        if query.dateTo > todayIn(self.zone):
            raise ValidationError.ofField(PERIOD_TO, FUTURE_DAY)
        if query.dateTo < query.dateFrom:
            raise ValidationError.ofField(PERIOD_TO, PERIOD_BACKWARDS)
        if (query.dateTo - query.dateFrom).days + 1 > REPORT_MAX_RANGE_DAYS:
            raise ValidationError.ofField(PERIOD_FROM, PERIOD_TOO_LONG)


# The last moment of a day in the business's time zone.
# Snapshots hold no supplier, and exist only for month ends.
def snapshotMayServe(query: ClosingStockQuery) -> bool:
    lastOfMonth = (query.asOn + timedelta(days=1)).day == 1
    return lastOfMonth and query.groupBy != ClosingGroup.SUPPLIER and not query.supplierIds


def periodFetchOf(query: PeriodQuery) -> PeriodFetch:
    return PeriodFetch(
        dateFrom=query.dateFrom, dateTo=query.dateTo, group=query.groupBy, films=query.films
    )


def headersOf(columns: tuple[ReportColumn, ...]) -> list[tuple[str, int]]:
    return [(column.header, column.width) for column in columns]
