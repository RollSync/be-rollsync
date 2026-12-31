# Reading a delivery file or a supplier's packing list (.xlsx or .csv) into
# rows: the header row is found by column names and their aliases, ditto
# marks are filled down, and the slip's totals line is skipped. Blocking
# work: callers run it on a worker thread, a batch of rows at a time.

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
    InwardFieldRule,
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


# A sheet's columns: the rules each column is read by, and the column whose
# value tells a roll's row from the totals line.
@dataclass(frozen=True)
class SheetColumns:
    rules: tuple[InwardFieldRule, ...]
    mode: RollNumberMode
    rollNoField: str


# Any sheet to read: the file and its columns.
@dataclass(frozen=True)
class SheetFile:
    source: BinaryIO
    fileType: FileType
    columns: SheetColumns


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

    # Any sheet by its own columns; raises SheetError as rows does.
    @abstractmethod
    def sheetRows(self, sheet: SheetFile) -> Generator[ReadRow]: ...


class DeliveryReader(DeliveryReaderInf):
    # maxRows: the most rows a file may have (IMPORT_MAX_ROWS).
    def __init__(self, maxRows: int) -> None:
        self.maxRows = maxRows
        self.dittoMarks = DittoMarks(DITTO_MARKS)
        self.totalsPattern = re.compile(TOTALS_ROW_PATTERN)

    def rows(self, delivery: DeliveryFile) -> Generator[ReadRow]:
        columns = SheetColumns(rules=INWARD_FIELDS, mode=delivery.mode, rollNoField=ROLL_NO_FIELD)
        return self.sheetRows(SheetFile(delivery.source, delivery.fileType, columns))

    # Closing this generator closes the readers under it at once (while the
    # file is still open), not whenever they are garbage-collected.
    def sheetRows(self, sheet: SheetFile) -> Generator[ReadRow]:
        columns = sheet.columns
        scanner = TableScanner(columnsFor(columns), self.scanLimits())
        filler = DittoFiller(self.dittoMarks, [rule.key for rule in columns.rules if rule.ditto])
        with (
            closing(sheetReader(sheet).rows()) as sheetRows,
            closing(scanner.scan(sheetRows)) as rows,
        ):
            for row in rows:
                if self.isTotalsRow(row, columns.rollNoField):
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
    def isTotalsRow(self, row: DataRow, rollNoField: str) -> bool:
        rollNo = row.values.get(rollNoField)
        if rollNo is not None and not self.isTotalsLabel(rollNo):
            return False
        return any(cell is not None and self.isTotalsLabel(cell) for cell in row.cells)

    def isTotalsLabel(self, text: str) -> bool:
        return self.totalsPattern.match(text.casefold()) is not None


# The header names each column is known by: its label, its key and its aliases.
def columnsFor(columns: SheetColumns) -> list[ColumnSpec]:
    return [
        ColumnSpec(
            key=rule.key,
            aliases=(rule.label, rule.key, *rule.aliases),
            required=rule.isRequired(columns.mode),
        )
        for rule in columns.rules
    ]


def sheetReader(sheet: SheetFile) -> SheetReader:
    if sheet.fileType == FileType.XLSX:
        limits = XlsxLimits(
            cells=CELL_LIMITS,
            maxUnzippedBytes=XLSX_MAX_UNZIPPED_BYTES,
            maxZipEntries=XLSX_MAX_ZIP_ENTRIES,
        )
        return XlsxReader(sheet.source, limits)
    options = CsvOptions(
        cells=CELL_LIMITS,
        encodings=CSV_ENCODINGS,
        delimiters=CSV_DELIMITERS,
        sniffBytes=CSV_SNIFF_BYTES,
        chunkBytes=UPLOAD_CHUNK_BYTES,
    )
    return CsvReader(sheet.source, options)
