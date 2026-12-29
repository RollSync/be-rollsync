# The stock sheet: available rolls (never those on hold) grouped by spec, as
# a summary with text to paste into WhatsApp, or as Excel by spec or by roll.

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_dates import DISPLAY_DATE_FORMAT
from app.constants.const_offers import (
    OFFER_ROLL_COUNT,
    STOCK_ROLL_COLUMNS,
    STOCK_ROLLS_FILE_NAME,
    STOCK_SHEET_MAX_SPECS,
    STOCK_SHEET_TITLE,
    STOCK_SUMMARY_COLUMNS,
    STOCK_SUMMARY_FILE_NAME,
    STOCK_TEXT_HEADING,
    STOCK_TEXT_LINE,
    STOCK_TEXT_TOTAL,
    StockSheetView,
)
from app.constants.const_rolls import RollSort, SortOrder
from app.core.database import transaction
from app.core.response.factory import FileStream
from app.pkg.utils.money import indianGrouped
from app.pkg.utils.text import pluralOf
from app.pkg.utils.time import todayIn
from app.repositories.repo_rolls import ExportQuery, RollRepositoryInf
from app.repositories.repo_stock import StockRepositoryInf, StockSpecRow
from app.schemas.schema_offers import StockSheetOut, StockSheetRowOut
from app.schemas.schema_rolls import RollFilters, RollOrder
from app.services.service_spec_text import specText
from app.services.service_workbooks import (
    RowBatch,
    WorkbookMaker,
    WorkbookRequest,
    layoutOf,
    oneBatch,
)


class StockSheetServiceInf(ABC):
    @abstractmethod
    async def summary(self, filters: RollFilters) -> StockSheetOut: ...

    @abstractmethod
    async def workbook(self, filters: RollFilters, view: StockSheetView) -> FileStream: ...


@dataclass(frozen=True)
class StockSheetServiceDependencies:
    session: AsyncSession
    stock: StockRepositoryInf
    rolls: RollRepositoryInf
    workbooks: WorkbookMaker
    # rows read and written per batch (EXPORT_BATCH_ROWS)
    batchRows: int
    zone: ZoneInfo


class StockSheetService(StockSheetServiceInf):
    def __init__(self, deps: StockSheetServiceDependencies) -> None:
        self.session = deps.session
        self.stock = deps.stock
        self.rolls = deps.rolls
        self.workbooks = deps.workbooks
        self.batchRows = deps.batchRows
        self.zone = deps.zone

    async def summary(self, filters: RollFilters) -> StockSheetOut:
        async with transaction(self.session):
            rows = await self.stock.specRows(filters, STOCK_SHEET_MAX_SPECS)
        rolls = sum(row.rolls for row in rows)
        totalKg = sum((row.totalKg for row in rows), Decimal(0))
        return StockSheetOut(
            rows=[
                StockSheetRowOut(
                    film=row.film,
                    treatment=row.treatment,
                    micron=row.micron,
                    widthMm=row.widthMm,
                    rolls=row.rolls,
                    totalKg=row.totalKg,
                )
                for row in rows
            ],
            specs=len(rows),
            rolls=rolls,
            totalKg=totalKg,
            text=self.textOf(rows, rolls, totalKg),
        )

    async def workbook(self, filters: RollFilters, view: StockSheetView) -> FileStream:
        summary = view == StockSheetView.SUMMARY
        columns: Sequence[tuple[str, int]] = (
            STOCK_SUMMARY_COLUMNS if summary else STOCK_ROLL_COLUMNS
        )
        batches = self.specBatches(filters) if summary else self.rollBatches(filters)
        fileName = STOCK_SUMMARY_FILE_NAME if summary else STOCK_ROLLS_FILE_NAME
        return await self.workbooks.stream(
            WorkbookRequest(
                layout=layoutOf(STOCK_SHEET_TITLE, columns),
                batches=batches,
                fileName=fileName.format(day=todayIn(self.zone).isoformat()),
            )
        )

    async def specBatches(self, filters: RollFilters) -> AsyncIterator[RowBatch]:
        async with transaction(self.session):
            rows = await self.stock.specRows(filters, STOCK_SHEET_MAX_SPECS)
        async for batch in oneBatch(
            [
                [row.film, row.treatment, row.micron, row.widthMm, row.rolls, row.totalKg]
                for row in rows
            ]
        ):
            yield batch

    # Every matching roll, by roll number, a batch at a time.
    async def rollBatches(self, filters: RollFilters) -> AsyncIterator[RowBatch]:
        query = ExportQuery(
            filters=filters,
            order=RollOrder(sort=RollSort.ROLL_NO, order=SortOrder.ASC),
            batchRows=self.batchRows,
        )
        async with transaction(self.session):
            async for batch in self.rolls.exportRows(query):
                yield [
                    [
                        row.rollNo,
                        row.film,
                        row.treatment,
                        row.micron,
                        row.widthMm,
                        row.millWeightKg,
                        row.scaleWeightKg,
                        row.locationCode,
                    ]
                    for row in batch
                ]

    # The lines ready to paste into WhatsApp.
    def textOf(self, rows: list[StockSpecRow], rolls: int, totalKg: Decimal) -> str:
        day = todayIn(self.zone).strftime(DISPLAY_DATE_FORMAT)
        lines = [STOCK_TEXT_HEADING.format(day=day), ""]
        lines.extend(
            STOCK_TEXT_LINE.format(
                spec=specText(row.film, row.treatment, row.micron, row.widthMm),
                rolls=pluralOf(row.rolls, OFFER_ROLL_COUNT),
                kg=indianGrouped(row.totalKg),
            )
            for row in rows
        )
        lines.extend(
            [
                "",
                STOCK_TEXT_TOTAL.format(
                    rolls=pluralOf(rolls, OFFER_ROLL_COUNT), kg=indianGrouped(totalKg)
                ),
            ]
        )
        return "\n".join(lines)
