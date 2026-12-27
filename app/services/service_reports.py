# Excel downloads. The master list: every roll matching the Inventory filters,
# in the list's order, with no row limit. Rows come from the rolls service a
# batch at a time and go straight into a write-only workbook in a temporary
# file (in memory while small, on disk past EXPORT_SPOOL_BYTES); the finished
# file is then streamed out and removed. Workbook calls run on a worker thread.

import asyncio
import tempfile
from abc import ABC, abstractmethod
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import tzinfo
from typing import IO

from app.constants.const_files import DOWNLOAD_CHUNK_BYTES, FILE_MEDIA_TYPES, FileType
from app.constants.const_reports import (
    EXPORT_SPOOL_BYTES,
    MASTER_COLUMNS,
    MASTER_FILE_NAME,
    MASTER_SHEET_TITLE,
    ROLL_STATUS_LABELS,
    SHEET_MAX_ROWS,
    STATUS_COLUMN_KEY,
)
from app.constants.const_rolls import RollStatus
from app.core.response.factory import FileStream
from app.pkg.excel.xlsx_writer import CellValue, SheetColumn, SheetLayout, XlsxWriter
from app.pkg.files.file_store import BlockingStoredFile
from app.pkg.utils.time import todayIn
from app.repositories.repo_rolls import ExportRow
from app.schemas.schema_rolls import RollFilters, RollOrder
from app.services.service_rolls import RollExport, RollServiceInf

MASTER_LAYOUT = SheetLayout(
    title=MASTER_SHEET_TITLE,
    columns=tuple(
        SheetColumn(header=column.header, width=column.width) for column in MASTER_COLUMNS
    ),
)


@dataclass(frozen=True)
class ReportServiceDependencies:
    rolls: RollServiceInf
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
        self.batchRows = deps.batchRows
        self.zone = deps.zone

    # The finished workbook, ready to stream. Raises ValidationError for
    # filters that can't match; the temporary file is removed on any failure.
    async def masterWorkbook(self, request: MasterExport) -> FileStream:
        with ExitStack() as cleanup:
            spool = cleanup.enter_context(
                tempfile.SpooledTemporaryFile(max_size=EXPORT_SPOOL_BYTES)
            )
            await self.writeMaster(spool, request)
            spool.seek(0)
            cleanup.pop_all()
        return FileStream(
            chunks=BlockingStoredFile(spool, DOWNLOAD_CHUNK_BYTES).chunks(),
            fileName=MASTER_FILE_NAME.format(day=todayIn(self.zone).isoformat()),
            mediaType=FILE_MEDIA_TYPES[FileType.XLSX.value],
        )

    async def writeMaster(self, target: IO[bytes], request: MasterExport) -> None:
        writer = await asyncio.to_thread(XlsxWriter, MASTER_LAYOUT)
        export = RollExport(
            filters=request.filters,
            order=request.order,
            batchRows=self.batchRows,
            maxRows=SHEET_MAX_ROWS,
        )
        try:
            async for batch in self.rolls.exportRows(export):
                await asyncio.to_thread(writer.addRows, [masterRow(row) for row in batch])
        except BaseException:
            await asyncio.to_thread(writer.discard)
            raise
        await asyncio.to_thread(writer.save, target)


# The row's values in MASTER_COLUMNS order, the status in words.
def masterRow(row: ExportRow) -> list[CellValue]:
    return [
        ROLL_STATUS_LABELS[RollStatus(row.status)]
        if column.key == STATUS_COLUMN_KEY
        else getattr(row, column.key)
        for column in MASTER_COLUMNS
    ]
