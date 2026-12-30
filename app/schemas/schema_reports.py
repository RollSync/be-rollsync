# The Reports screen (design 13): closing stock as on a date, and the
# dispatch and inward summaries of a period. Each tab's Excel download takes
# the same query as the tab.

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.constants.const_reports import ClosingGroup, PeriodGroup, StockSource
from app.schemas.schema_common import ApiModel


# Closing stock "as on" a date: what was in stock (available or on hold) at
# the end of that day. Empty film or supplier lists mean every one.
@dataclass(frozen=True)
class ClosingStockQuery:
    asOn: date
    groupBy: ClosingGroup
    films: tuple[str, ...]
    supplierIds: tuple[int, ...]


# One spec's stock (grouped by supplier, the supplier it came from too).
class ClosingStockRowOut(ApiModel):
    film: str
    treatment: str | None
    micron: Decimal
    widthMm: Decimal
    rolls: int
    kg: Decimal


# A group of rows under one heading (a film, a supplier; by spec, a film too)
# with its subtotal.
class ClosingStockGroupOut(ApiModel):
    label: str
    rows: list[ClosingStockRowOut]
    rolls: int
    kg: Decimal
    specs: int


class ClosingStockTotalOut(ApiModel):
    rolls: int
    kg: Decimal
    groups: int
    specs: int


# source: where the figures come from (live stock for today, a month-end
# snapshot, or rebuilt from the movement history); note says it in words.
# financialYear: the Indian financial year asOn falls in ("2025-26").
class ClosingStockOut(ApiModel):
    asOn: date
    groupBy: ClosingGroup
    source: StockSource
    note: str
    financialYear: str
    groups: list[ClosingStockGroupOut]
    total: ClosingStockTotalOut


# A period, both days included, at most REPORT_MAX_RANGE_DAYS long and not
# after today. An empty film list means every film.
@dataclass(frozen=True)
class PeriodQuery:
    dateFrom: date
    dateTo: date
    groupBy: PeriodGroup
    films: tuple[str, ...]


# One line of a period summary: a customer or supplier (groupBy party), a
# film, or a spec. documents: how many dispatches or inwards it is in.
class PeriodRowOut(ApiModel):
    label: str
    documents: int
    rolls: int
    kg: Decimal


class PeriodTotalOut(ApiModel):
    documents: int
    rolls: int
    kg: Decimal


# maxRangeDays: the longest period the screen may ask for.
class PeriodSummaryOut(ApiModel):
    dateFrom: date
    dateTo: date
    groupBy: PeriodGroup
    rows: list[PeriodRowOut]
    total: PeriodTotalOut
    maxRangeDays: int
