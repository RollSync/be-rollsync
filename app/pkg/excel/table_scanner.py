# Turns a sheet's rows into records: finds the header row (title lines above
# it are skipped), maps its cells to known columns by name or alias, and yields
# each data row as {column key: text}. Empty rows are skipped; a long run of
# them ends the table.

import re
from collections.abc import Generator, Iterator, Sequence
from dataclasses import dataclass

from app.pkg.excel.sheet_reader import SheetError, SheetRow

HEADER_IGNORED = re.compile(r"[^0-9a-z]")


@dataclass(frozen=True)
class ColumnSpec:
    key: str
    # header names that mean this column, compared by headerKey()
    aliases: tuple[str, ...]
    required: bool


@dataclass(frozen=True)
class ScanLimits:
    headerSearchRows: int
    maxBlankRun: int
    maxRows: int


@dataclass(frozen=True)
class DataRow:
    number: int
    values: dict[str, str | None]
    # every cell of the row, the columns not matched included
    cells: tuple[str | None, ...]


# No row near the top names every required column. missing lists the keys the
# closest row lacked.
class MissingColumns(SheetError):
    def __init__(self, missing: Sequence[str]) -> None:
        super().__init__(f"Missing columns: {', '.join(missing)}")
        self.missing = tuple(missing)


# Two header cells name the same column.
class RepeatedColumn(SheetError):
    def __init__(self, key: str) -> None:
        super().__init__(f"Two columns mean {key}")
        self.key = key


class TooManyRows(SheetError):
    def __init__(self, maxRows: int) -> None:
        super().__init__(f"The file has more than {maxRows:,} rows")
        self.maxRows = maxRows


# "Roll No." -> "rollno": lower case, letters and digits only.
def headerKey(text: str) -> str:
    return HEADER_IGNORED.sub("", text.casefold())


class TableScanner:
    def __init__(self, columns: Sequence[ColumnSpec], limits: ScanLimits) -> None:
        self.limits = limits
        self.required = [column.key for column in columns if column.required]
        self.keyOf = {
            headerKey(alias): column.key for column in columns for alias in column.aliases
        }

    # Raises MissingColumns, RepeatedColumn or TooManyRows (and the reader's SheetError).
    def scan(self, rows: Iterator[SheetRow]) -> Generator[DataRow]:
        positions = self.findHeader(rows)
        blankRun = 0
        count = 0
        for row in rows:
            values = {key: cellAt(row, index) for key, index in positions.items()}
            if all(value is None for value in values.values()):
                blankRun += 1
                if blankRun >= self.limits.maxBlankRun:
                    return
                continue
            blankRun = 0
            count += 1
            if count > self.limits.maxRows:
                raise TooManyRows(self.limits.maxRows)
            yield DataRow(number=row.number, values=values, cells=row.cells)

    # Column key -> cell index, from the first row (within headerSearchRows)
    # naming every required column. Consumes the rows up to and including it.
    def findHeader(self, rows: Iterator[SheetRow]) -> dict[str, int]:
        closestMissing = self.required
        for row, _ in zip(rows, range(self.limits.headerSearchRows), strict=False):
            positions = self.positionsIn(row)
            missing = [key for key in self.required if key not in positions]
            if not missing:
                return positions
            if len(missing) < len(closestMissing):
                closestMissing = missing
        raise MissingColumns(closestMissing)

    def positionsIn(self, row: SheetRow) -> dict[str, int]:
        positions: dict[str, int] = {}
        repeated: str | None = None
        for index, cell in enumerate(row.cells):
            key = self.keyOf.get(headerKey(cell)) if cell else None
            if key is None:
                continue
            if key in positions:
                repeated = key
            positions.setdefault(key, index)
        if repeated is not None and all(key in positions for key in self.required):
            raise RepeatedColumn(repeated)
        return positions


def cellAt(row: SheetRow, index: int) -> str | None:
    return row.cells[index] if index < len(row.cells) else None
