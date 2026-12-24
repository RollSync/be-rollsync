# Ditto fill-down: a cell holding a ditto mark ("-", '"', "do") takes the value
# of the same column in the row above. Rows must be filled in order.

from collections.abc import Iterable
from dataclasses import dataclass


class DittoMarks:
    def __init__(self, marks: Iterable[str]) -> None:
        self.marks = frozenset(mark.casefold() for mark in marks)

    def matches(self, value: str | None) -> bool:
        return value is not None and value.casefold() in self.marks


@dataclass(frozen=True)
class FilledRow:
    values: dict[str, str | None]
    # the columns whose value was copied from the row above
    filled: frozenset[str]


class DittoFiller:
    # fields are the columns where a ditto mark may be filled down.
    def __init__(self, marks: DittoMarks, fields: Iterable[str]) -> None:
        self.marks = marks
        self.fields = frozenset(fields)
        self.previous: dict[str, str | None] = {}

    # The row with its ditto marks replaced. A mark with nothing usable above
    # (first row, or an empty or unfilled cell above) is left as it is.
    def fill(self, values: dict[str, str | None]) -> FilledRow:
        result = dict(values)
        filled = set()
        for field in self.fields:
            above = self.previous.get(field)
            if (
                self.marks.matches(values.get(field))
                and above is not None
                and not self.marks.matches(above)
            ):
                result[field] = above
                filled.add(field)
        self.previous = result
        return FilledRow(values=result, filled=frozenset(filled))
