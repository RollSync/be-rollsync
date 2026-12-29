# Writes a one-sheet .xlsx a row at a time with openpyxl's write-only mode:
# rows go to a temporary file as they are added, so memory stays flat however
# many rows there are. A sheet may open with label/value lines (an invoice's
# details) and a blank line; the header row below them is bold and stays in
# view. Every call blocks (it writes to disk): run it on a worker thread.

import io
from collections.abc import Buffer, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import IO

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

# What a cell may hold.
type CellValue = str | int | Decimal | date | datetime | None


# One column: its header and its width in characters.
@dataclass(frozen=True)
class SheetColumn:
    header: str
    width: int


# The sheet's title, its columns, and the label/value lines above the header.
@dataclass(frozen=True)
class SheetLayout:
    title: str
    columns: tuple[SheetColumn, ...]
    preamble: tuple[tuple[str, CellValue], ...] = ()


class XlsxWriter:
    def __init__(self, layout: SheetLayout) -> None:
        self.workbook = Workbook(write_only=True)
        self.sheet = self.workbook.create_sheet(layout.title)
        # a blank line separates the preamble from the header
        headerRow = len(layout.preamble) + 2 if layout.preamble else 1
        self.sheet.freeze_panes = f"A{headerRow + 1}"
        for index, column in enumerate(layout.columns, start=1):
            self.sheet.column_dimensions[get_column_letter(index)].width = column.width
        for label, value in layout.preamble:
            self.sheet.append([self.boldCell(label), value])
        if layout.preamble:
            self.sheet.append([])
        self.sheet.append([self.boldCell(column.header) for column in layout.columns])

    def addRows(self, rows: Iterable[Sequence[CellValue]]) -> None:
        for row in rows:
            self.sheet.append(list(row))

    # Write the finished workbook to target. The writer can't be used after.
    def save(self, target: IO[bytes]) -> None:
        self.workbook.save(target)

    # Give up on the workbook. openpyxl removes the temporary file it keeps
    # each sheet in only when the workbook is saved, so it is saved to nowhere.
    def discard(self) -> None:
        self.workbook.save(DiscardedBytes())

    def boldCell(self, text: str) -> WriteOnlyCell:
        cell = WriteOnlyCell(self.sheet, value=text)
        cell.font = Font(bold=True)
        return cell


# A write-only stream that keeps nothing.
class DiscardedBytes(io.RawIOBase):
    def writable(self) -> bool:
        return True

    def write(self, data: Buffer) -> int:
        return memoryview(data).nbytes
