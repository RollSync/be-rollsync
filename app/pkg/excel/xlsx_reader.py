# Reads the active sheet of an .xlsx workbook with openpyxl's read-only mode,
# which streams rows from the file. The workbook's shared text table is still
# loaded whole, so the zip is checked first: a file that would unpack to more
# than maxUnzippedBytes (a "zip bomb") is refused before openpyxl opens it.

import zipfile
from collections.abc import Generator
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from typing import BinaryIO
from xml.etree.ElementTree import ParseError

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from app.pkg.excel.sheet_reader import CellLimits, SheetError, SheetReader, SheetRow
from app.pkg.utils.numbers import plainDecimal

WORKBOOK_PART = "xl/workbook.xml"
UNREADABLE_MESSAGE = "This file can't be read as an Excel workbook (.xlsx)"
TRUE_TEXT = "TRUE"
FALSE_TEXT = "FALSE"
# Errors openpyxl and the zip/XML readers raise on a damaged or unexpected file.
READ_ERRORS = (
    zipfile.BadZipFile,
    InvalidFileException,
    ParseError,
    KeyError,
    ValueError,
    TypeError,
    OSError,
    EOFError,
)


@dataclass(frozen=True)
class XlsxLimits:
    cells: CellLimits
    maxUnzippedBytes: int
    maxZipEntries: int


class XlsxReader(SheetReader):
    def __init__(self, source: BinaryIO, limits: XlsxLimits) -> None:
        super().__init__(limits.cells)
        self.source = source
        self.zipLimits = limits

    def rows(self) -> Generator[SheetRow]:
        self.checkZip()
        try:
            workbook = load_workbook(self.source, read_only=True, data_only=True)
        except READ_ERRORS as err:
            raise SheetError(UNREADABLE_MESSAGE) from err
        try:
            if not workbook.worksheets:
                raise SheetError(UNREADABLE_MESSAGE)
            sheet = (
                workbook.active
                if workbook.active in workbook.worksheets
                else workbook.worksheets[0]
            )
            values = sheet.iter_rows(min_row=1, max_col=self.limits.maxColumns, values_only=True)
            for number, cells in enumerate(values, start=1):
                yield self.rowOf(number, [textOf(cell) for cell in cells])
        except READ_ERRORS as err:
            raise SheetError(UNREADABLE_MESSAGE) from err
        finally:
            workbook.close()

    # Raises SheetError when the file isn't a workbook or would unpack too big.
    def checkZip(self) -> None:
        try:
            with zipfile.ZipFile(self.source) as archive:
                parts = archive.infolist()
                names = {part.filename for part in parts}
        except (zipfile.BadZipFile, OSError) as err:
            raise SheetError(UNREADABLE_MESSAGE) from err
        finally:
            self.source.seek(0)
        if WORKBOOK_PART not in names:
            raise SheetError(UNREADABLE_MESSAGE)
        unpacked = sum(part.file_size for part in parts)
        if len(parts) > self.zipLimits.maxZipEntries or unpacked > self.zipLimits.maxUnzippedBytes:
            raise SheetError(
                "This workbook is too big to read. Save only the delivery's sheet and try again"
            )


# A cell value as the user would read it: 12.0 as "12", dates as YYYY-MM-DD,
# no exponent notation.
def textOf(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return TRUE_TEXT if value else FALSE_TEXT
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return plainDecimal(Decimal(repr(value)))
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == time() else value.isoformat()
    if isinstance(value, date | time):
        return value.isoformat()
    return str(value)
