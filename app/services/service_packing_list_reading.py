# Reading a supplier's packing list (.xlsx or .csv) into lines to compare:
# the same reader and the same field rules as a delivery file, so "1,250.5
# kg" means the same in both. A file with a bad value is refused with the
# rows to fix. Blocking work: the caller runs it on a worker thread.

from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal
from typing import BinaryIO

from app.constants.const_files import FileType
from app.constants.const_inward import (
    FILM_FIELD,
    LENGTH_FIELD,
    MICRON_FIELD,
    MILL_WEIGHT_FIELD,
    PROBLEM_ROLL_REPEATED,
    TREATMENT_FIELD,
    WIDTH_FIELD,
)
from app.constants.const_reconciliation import (
    LIST_FIELDS,
    LIST_MORE_PROBLEMS,
    LIST_PROBLEMS_SHOWN,
    LIST_ROLL_NO_FIELD,
    LIST_ROLLS_FIELD,
    LIST_ROW_PROBLEM,
    RECON_EMPTY_LIST,
)
from app.constants.const_rolls import RollNumberMode
from app.core.errors.domain import ValidationError
from app.pkg.excel.sheet_reader import SheetError
from app.pkg.utils.text import pluralOf
from app.services.service_inward_reading import (
    DeliveryReaderInf,
    ReadRow,
    SheetColumns,
    SheetFile,
)
from app.services.service_inward_upload import sheetMessage
from app.services.service_recon_matching import ListLine, matchKey
from app.services.service_roll_fields import FieldReader, FieldRules, MasterCatalogs
from app.services.service_uploads import fileProblem

# The roll number is never required, so any numbering mode reads the same.
LIST_COLUMNS = SheetColumns(
    rules=LIST_FIELDS, mode=RollNumberMode.MILL, rollNoField=LIST_ROLL_NO_FIELD
)
LIST_RULES = {rule.key: rule for rule in LIST_FIELDS}


# A packing list to read, and the master lists its films and treatments
# must be in.
@dataclass(frozen=True)
class ListFile:
    source: BinaryIO
    fileType: FileType
    catalogs: MasterCatalogs


# One thing to fix: the row, the column and what is wrong.
@dataclass(frozen=True)
class RowProblem:
    rowNo: int
    column: str
    problem: str


class PackingListReader:
    def __init__(self, reader: DeliveryReaderInf) -> None:
        self.reader = reader

    # Every line of the list. Raises ValidationError (field "file") for a
    # file that can't be read, has no lines, or has values to fix.
    def lines(self, listFile: ListFile) -> list[ListLine]:
        fields = FieldReader(FieldRules(RollNumberMode.MILL, listFile.catalogs, readsDitto=True))
        lines: list[ListLine] = []
        problems: list[RowProblem] = []
        repeats = RepeatTracker()
        sheet = SheetFile(listFile.source, listFile.fileType, LIST_COLUMNS)
        try:
            with closing(self.reader.sheetRows(sheet)) as rows:
                for row in rows:
                    line, found = readLine(fields, row)
                    found = found or repeats.check(row, line)
                    problems += found
                    if line is not None and not found:
                        lines.append(line)
        except SheetError as err:
            raise fileProblem(sheetMessage(err)) from err
        if problems:
            raise problemsError(problems)
        if not lines:
            raise fileProblem(RECON_EMPTY_LIST)
        return lines


# The row as a line (numbered by its row in the file), or the problems that
# stop it being one.
def readLine(fields: FieldReader, row: ReadRow) -> tuple[ListLine | None, list[RowProblem]]:
    readings = {
        key: fields.readField(rule, row.values.get(key)) for key, rule in LIST_RULES.items()
    }
    problems = [
        RowProblem(row.rowNo, LIST_RULES[key].label, reading.problem)
        for key, reading in readings.items()
        if reading.problem is not None
    ]
    if problems:
        return None, problems
    count = readings[LIST_ROLLS_FIELD].number
    rollNo = readings[LIST_ROLL_NO_FIELD].value
    line = ListLine(
        lineNo=row.rowNo,
        supplierRollNo=rollNo,
        film=str(readings[FILM_FIELD].value),
        treatment=readings[TREATMENT_FIELD].value,
        micron=numberOf(readings[MICRON_FIELD].number),
        widthMm=numberOf(readings[WIDTH_FIELD].number),
        lengthM=readings[LENGTH_FIELD].number,
        rolls=1 if rollNo is not None or count is None else int(count),
        weightKg=numberOf(readings[MILL_WEIGHT_FIELD].number),
    )
    return line, []


# Finds a roll number listed twice, remembering the row each was first on.
class RepeatTracker:
    def __init__(self) -> None:
        self.seen: dict[str, int] = {}

    def check(self, row: ReadRow, line: ListLine | None) -> list[RowProblem]:
        key = matchKey(line.supplierRollNo) if line is not None else None
        if key is None:
            return []
        if key in self.seen:
            label = LIST_RULES[LIST_ROLL_NO_FIELD].label
            message = PROBLEM_ROLL_REPEATED.format(rowNo=self.seen[key])
            return [RowProblem(row.rowNo, label, message)]
        self.seen[key] = row.rowNo
        return []


def numberOf(value: Decimal | None) -> Decimal:
    return value if value is not None else Decimal(0)


# The first few problems in words, and how many more there are.
def problemsError(problems: Iterable[RowProblem]) -> ValidationError:
    found = list(problems)
    shown = [
        LIST_ROW_PROBLEM.format(rowNo=item.rowNo, column=item.column, problem=item.problem)
        for item in found[:LIST_PROBLEMS_SHOWN]
    ]
    more = len(found) - len(shown)
    if more:
        shown.append(pluralOf(more, LIST_MORE_PROBLEMS))
    return fileProblem("; ".join(shown))
