# Reading a delivery file (.xlsx or .csv) into rows of the review grid: the
# header row is found by column names and their aliases, ditto marks are
# filled down, and the slip's totals line is skipped. Blocking work: callers
# run it on a worker thread, a batch of rows at a time.

import re
from abc import ABC, abstractmethod
from collections.abc import Generator
from contextlib import closing
from dataclasses import dataclass
from typing import BinaryIO

from app.constants.const_files import (
    CSV_DELIMITERS,
    CSV_ENCODINGS,
    CSV_SNIFF_BYTES,
    SHEET_HEADER_SEARCH_ROWS,
    SHEET_MAX_BLANK_RUN,
    SHEET_MAX_CELL_CHARS,
    SHEET_MAX_COLUMNS,
    UPLOAD_CHUNK_BYTES,
    XLSX_MAX_UNZIPPED_BYTES,
    XLSX_MAX_ZIP_ENTRIES,
    FileType,
)
from app.constants.const_inward import (
    DITTO_MARKS,
    INWARD_FIELDS,
    ROLL_NO_FIELD,
    TOTALS_ROW_PATTERN,
)
from app.constants.const_rolls import RollNumberMode
from app.pkg.excel.csv_reader import CsvOptions, CsvReader
from app.pkg.excel.ditto import DittoFiller, DittoMarks
from app.pkg.excel.sheet_reader import CellLimits, SheetReader
from app.pkg.excel.table_scanner import ColumnSpec, DataRow, ScanLimits, TableScanner
from app.pkg.excel.xlsx_reader import XlsxLimits, XlsxReader

CELL_LIMITS = CellLimits(maxColumns=SHEET_MAX_COLUMNS, maxCellChars=SHEET_MAX_CELL_CHARS)


# The file to read and how its rolls are numbered (which decides the required columns).
@dataclass(frozen=True)
class DeliveryFile:
    source: BinaryIO
    fileType: FileType
    mode: RollNumberMode


# One row as read: its row number in the file, its values by field key, and
# the fields copied from the row above.
@dataclass(frozen=True)
class ReadRow:
    rowNo: int
    values: dict[str, str | None]
    filled: frozenset[str]


class DeliveryReaderInf(ABC):
    # Raises SheetError (from app.pkg.excel) for a file it can't read.
    @abstractmethod
    def rows(self, delivery: DeliveryFile) -> Generator[ReadRow]: ...


class DeliveryReader(DeliveryReaderInf):
    # maxRows: the most rows a file may have (IMPORT_MAX_ROWS).
    def __init__(self, maxRows: int) -> None:
        self.maxRows = maxRows
        self.dittoMarks = DittoMarks(DITTO_MARKS)
        self.totalsPattern = re.compile(TOTALS_ROW_PATTERN)

    # Closing this generator closes the readers under it at once (while the
    # file is still open), not whenever they are garbage-collected.
    def rows(self, delivery: DeliveryFile) -> Generator[ReadRow]:
        scanner = TableScanner(columnsFor(delivery.mode), self.scanLimits())
        filler = DittoFiller(self.dittoMarks, [rule.key for rule in INWARD_FIELDS if rule.ditto])
        with (
            closing(sheetReader(delivery).rows()) as sheetRows,
            closing(scanner.scan(sheetRows)) as rows,
        ):
            for row in rows:
                if self.isTotalsRow(row):
                    continue
                filled = filler.fill(row.values)
                yield ReadRow(rowNo=row.number, values=filled.values, filled=filled.filled)

    def scanLimits(self) -> ScanLimits:
        return ScanLimits(
            headerSearchRows=SHEET_HEADER_SEARCH_ROWS,
            maxBlankRun=SHEET_MAX_BLANK_RUN,
            maxRows=self.maxRows,
        )

    # A cell says "Total" and the row has no roll number besides that label.
    def isTotalsRow(self, row: DataRow) -> bool:
        rollNo = row.values.get(ROLL_NO_FIELD)
        if rollNo is not None and not self.isTotalsLabel(rollNo):
            return False
        return any(cell is not None and self.isTotalsLabel(cell) for cell in row.cells)

    def isTotalsLabel(self, text: str) -> bool:
        return self.totalsPattern.match(text.casefold()) is not None


# The header names each column is known by: its label, its key and its aliases.
def columnsFor(mode: RollNumberMode) -> list[ColumnSpec]:
    return [
        ColumnSpec(
            key=rule.key,
            aliases=(rule.label, rule.key, *rule.aliases),
            required=rule.isRequired(mode),
        )
        for rule in INWARD_FIELDS
    ]


def sheetReader(delivery: DeliveryFile) -> SheetReader:
    if delivery.fileType == FileType.XLSX:
        limits = XlsxLimits(
            cells=CELL_LIMITS,
            maxUnzippedBytes=XLSX_MAX_UNZIPPED_BYTES,
            maxZipEntries=XLSX_MAX_ZIP_ENTRIES,
        )
        return XlsxReader(delivery.source, limits)
    options = CsvOptions(
        cells=CELL_LIMITS,
        encodings=CSV_ENCODINGS,
        delimiters=CSV_DELIMITERS,
        sniffBytes=CSV_SNIFF_BYTES,
        chunkBytes=UPLOAD_CHUNK_BYTES,
    )
    return CsvReader(delivery.source, options)
