# What every spreadsheet reader gives back: one row at a time, as text cells,
# numbered the way the user sees the rows in Excel. Readers never hold the
# whole sheet in memory.

from abc import ABC, abstractmethod
from collections.abc import Generator, Sequence
from dataclasses import dataclass


# The file is not a spreadsheet the reader can open, or breaks a limit.
# message is safe to show to the user.
class SheetError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class SheetRow:
    # 1 for the first row of the sheet (the first record of a CSV file)
    number: int
    # trimmed text; None for an empty cell
    cells: tuple[str | None, ...]


@dataclass(frozen=True)
class CellLimits:
    # cells to the right of this many columns are ignored
    maxColumns: int
    # a longer cell makes the file unreadable (SheetError)
    maxCellChars: int


class SheetReader(ABC):
    def __init__(self, limits: CellLimits) -> None:
        self.limits = limits

    # The sheet's rows from the top, empty rows included. Raises SheetError.
    @abstractmethod
    def rows(self) -> Generator[SheetRow]: ...

    # The row with each cell trimmed (empty -> None), cut to maxColumns and
    # without trailing empty cells. Raises SheetError for a cell over maxCellChars.
    def rowOf(self, number: int, cells: Sequence[str | None]) -> SheetRow:
        cleaned: list[str | None] = []
        for cell in cells[: self.limits.maxColumns]:
            text = cell.strip() if cell is not None else ""
            if len(text) > self.limits.maxCellChars:
                raise SheetError(
                    f"Row {number} has a cell longer than {self.limits.maxCellChars} characters"
                )
            cleaned.append(text or None)
        while cleaned and cleaned[-1] is None:
            cleaned.pop()
        return SheetRow(number=number, cells=tuple(cleaned))
