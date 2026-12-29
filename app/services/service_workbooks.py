# Builds Excel downloads: rows arrive a batch at a time and go straight into a
# write-only workbook in a temporary file (in memory while small, on disk past
# EXPORT_SPOOL_BYTES); the finished file is then streamed out and removed.
# Workbook calls run on a worker thread. Every Excel download uses it.

import asyncio
import tempfile
from collections.abc import AsyncIterator, Sequence
from contextlib import ExitStack
from dataclasses import dataclass
from typing import IO

from app.constants.const_files import DOWNLOAD_CHUNK_BYTES, FILE_MEDIA_TYPES, FileType
from app.constants.const_reports import EXPORT_SPOOL_BYTES
from app.core.response.factory import FileStream
from app.pkg.excel.xlsx_writer import CellValue, SheetColumn, SheetLayout, XlsxWriter
from app.pkg.files.file_store import BlockingStoredFile

type RowBatch = Sequence[Sequence[CellValue]]


# One workbook to build: its layout, its rows in batches, and the file name.
@dataclass(frozen=True)
class WorkbookRequest:
    layout: SheetLayout
    batches: AsyncIterator[RowBatch]
    fileName: str


class WorkbookMaker:
    # The finished workbook, ready to stream. Whatever reading the batches
    # raises is raised here; the temporary file is removed on any failure.
    async def stream(self, request: WorkbookRequest) -> FileStream:
        with ExitStack() as cleanup:
            spool = cleanup.enter_context(
                tempfile.SpooledTemporaryFile(max_size=EXPORT_SPOOL_BYTES)
            )
            await self.write(spool, request)
            spool.seek(0)
            cleanup.pop_all()
        return FileStream(
            chunks=BlockingStoredFile(spool, DOWNLOAD_CHUNK_BYTES).chunks(),
            fileName=request.fileName,
            mediaType=FILE_MEDIA_TYPES[FileType.XLSX.value],
        )

    async def write(self, target: IO[bytes], request: WorkbookRequest) -> None:
        writer = await asyncio.to_thread(XlsxWriter, request.layout)
        try:
            async for batch in request.batches:
                await asyncio.to_thread(writer.addRows, batch)
        except BaseException:
            await asyncio.to_thread(writer.discard)
            raise
        await asyncio.to_thread(writer.save, target)


# Rows already in memory (a dispatch, a hold), as one batch.
async def oneBatch(rows: RowBatch) -> AsyncIterator[RowBatch]:
    yield rows


# The layout of columns given as (header, width) pairs.
def layoutOf(
    title: str,
    columns: Sequence[tuple[str, int]],
    preamble: tuple[tuple[str, CellValue], ...] = (),
) -> SheetLayout:
    return SheetLayout(
        title=title,
        columns=tuple(SheetColumn(header=header, width=width) for header, width in columns),
        preamble=preamble,
    )
