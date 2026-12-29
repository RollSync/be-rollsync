# Excel downloads. The master list: every roll matching the Inventory filters,
# in the list's order, with no row limit. Rows come from the rolls service a
# batch at a time and go straight into the workbook (WorkbookMaker).

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import tzinfo

from app.constants.const_reports import (
    MASTER_COLUMNS,
    MASTER_FILE_NAME,
    MASTER_SHEET_TITLE,
    ROLL_STATUS_LABELS,
    SHEET_MAX_ROWS,
    STATUS_COLUMN_KEY,
)
from app.constants.const_rolls import RollStatus
from app.core.response.factory import FileStream
from app.pkg.excel.xlsx_writer import CellValue, SheetColumn, SheetLayout
from app.pkg.utils.time import todayIn
from app.repositories.repo_rolls import ExportRow
from app.schemas.schema_rolls import RollFilters, RollOrder
from app.services.service_rolls import RollExport, RollServiceInf
from app.services.service_workbooks import RowBatch, WorkbookMaker, WorkbookRequest

MASTER_LAYOUT = SheetLayout(
    title=MASTER_SHEET_TITLE,
    columns=tuple(
        SheetColumn(header=column.header, width=column.width) for column in MASTER_COLUMNS
    ),
)


@dataclass(frozen=True)
class ReportServiceDependencies:
    rolls: RollServiceInf
    workbooks: WorkbookMaker
    # rows read and written per batch (EXPORT_BATCH_ROWS)
    batchRows: int
    # the business's time zone, for the date in file names
    zone: tzinfo


# Which rolls a master download holds, and in what order.
@dataclass(frozen=True)
class MasterExport:
    filters: RollFilters
    order: RollOrder


class ReportServiceInf(ABC):
    @abstractmethod
    async def masterWorkbook(self, request: MasterExport) -> FileStream: ...


class ReportService(ReportServiceInf):
    def __init__(self, deps: ReportServiceDependencies) -> None:
        self.rolls = deps.rolls
        self.workbooks = deps.workbooks
        self.batchRows = deps.batchRows
        self.zone = deps.zone

    # The finished workbook, ready to stream. Raises ValidationError for
    # filters that can't match.
    async def masterWorkbook(self, request: MasterExport) -> FileStream:
        return await self.workbooks.stream(
            WorkbookRequest(
                layout=MASTER_LAYOUT,
                batches=self.masterBatches(request),
                fileName=MASTER_FILE_NAME.format(day=todayIn(self.zone).isoformat()),
            )
        )

    async def masterBatches(self, request: MasterExport) -> AsyncIterator[RowBatch]:
        export = RollExport(
            filters=request.filters,
            order=request.order,
            batchRows=self.batchRows,
            maxRows=SHEET_MAX_ROWS,
        )
        async for batch in self.rolls.exportRows(export):
            yield [masterRow(row) for row in batch]


# The row's values in MASTER_COLUMNS order, the status in words.
def masterRow(row: ExportRow) -> list[CellValue]:
    return [
        ROLL_STATUS_LABELS[RollStatus(row.status)]
        if column.key == STATUS_COLUMN_KEY
        else getattr(row, column.key)
        for column in MASTER_COLUMNS
    ]
