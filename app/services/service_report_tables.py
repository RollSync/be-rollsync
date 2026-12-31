# Shaping report figures into the screen's groups and the download's rows:
# subtotals per group, a grand total, and labels in words. Pure functions,
# no database.

from collections.abc import Callable, Sequence
from datetime import date
from decimal import Decimal
from itertools import groupby

from app.constants.const_reports import (
    FINANCIAL_YEAR_FORMAT,
    FINANCIAL_YEAR_START_MONTH,
    GRAND_TOTAL_LABEL,
    GROUP_TOTAL_LABEL,
    NO_SUPPLIER_LABEL,
    REPORT_MAX_RANGE_DAYS,
    ClosingGroup,
    PeriodGroup,
)
from app.pkg.excel.xlsx_writer import CellValue
from app.repositories.repo_stock_reports import ClosingRow, PeriodFigures, PeriodRow
from app.schemas.schema_reports import (
    ClosingStockGroupOut,
    ClosingStockOut,
    ClosingStockRowOut,
    ClosingStockTotalOut,
    PeriodQuery,
    PeriodRowOut,
    PeriodSummaryOut,
    PeriodTotalOut,
)
from app.services.service_spec_text import specText

type SpecKey = tuple[str, str | None, Decimal, Decimal]


# Rows under a heading per film (by spec or film) or per supplier. Grouped by
# film, a group carries only its subtotal (rows stay empty).
def closingGroupsOf(rows: Sequence[ClosingRow], group: ClosingGroup) -> list[ClosingStockGroupOut]:
    keyOf = closingKeyOf(group)
    groups = []
    for label, members in groupby(sorted(rows, key=keyOf), key=keyOf):
        found = list(members)
        groups.append(
            ClosingStockGroupOut(
                label=label,
                rows=[] if group == ClosingGroup.FILM else [closingRowOut(row) for row in found],
                rolls=sum(row.rolls for row in found),
                kg=sum((row.kg for row in found), Decimal(0)),
                specs=len({specKeyOf(row) for row in found}),
            )
        )
    return groups


def closingKeyOf(group: ClosingGroup) -> Callable[[ClosingRow], str]:
    if group == ClosingGroup.SUPPLIER:
        return lambda row: row.supplier or NO_SUPPLIER_LABEL
    return lambda row: row.film


# Every spec is counted once, even when it came from two suppliers.
def closingTotalOf(rows: Sequence[ClosingRow], groups: int) -> ClosingStockTotalOut:
    return ClosingStockTotalOut(
        rolls=sum(row.rolls for row in rows),
        kg=sum((row.kg for row in rows), Decimal(0)),
        groups=groups,
        specs=len({specKeyOf(row) for row in rows}),
    )


def closingRowOut(row: ClosingRow) -> ClosingStockRowOut:
    return ClosingStockRowOut(
        film=row.film,
        treatment=row.treatment,
        micron=row.micron,
        widthMm=row.widthMm,
        rolls=row.rolls,
        kg=row.kg,
    )


def specKeyOf(row: ClosingRow) -> SpecKey:
    return (row.film, row.treatment, row.micron, row.widthMm)


# The Indian financial year a day falls in: 31 Mar 2026 is in "2025-26".
def financialYearOf(day: date) -> str:
    start = day.year if day.month >= FINANCIAL_YEAR_START_MONTH else day.year - 1
    return FINANCIAL_YEAR_FORMAT.format(start=start, end=(start + 1) % 100)


# The download's rows: each group's rows (the group named on its first row),
# its subtotal, then the grand total. Grouped by film, one row per film.
def closingSheetRows(report: ClosingStockOut) -> list[list[CellValue]]:
    lines: list[list[CellValue]] = []
    for group in report.groups:
        if report.groupBy == ClosingGroup.FILM:
            lines.append([group.label, None, None, None, None, group.rolls, group.kg])
            continue
        for index, row in enumerate(group.rows):
            name = group.label if index == 0 else None
            lines.append(
                [name, row.film, row.treatment, row.micron, row.widthMm, row.rolls, row.kg]
            )
        label = GROUP_TOTAL_LABEL.format(label=group.label)
        lines.append([label, None, None, None, None, group.rolls, group.kg])
    total = report.total
    lines.append([GRAND_TOTAL_LABEL, None, None, None, None, total.rolls, total.kg])
    return lines


# A period summary with each line labelled: the party, the film or the spec.
# The total's document count is distinct (one dispatch may hold two films).
def periodSummaryOf(query: PeriodQuery, figures: PeriodFigures) -> PeriodSummaryOut:
    rows = figures.rows
    return PeriodSummaryOut(
        dateFrom=query.dateFrom,
        dateTo=query.dateTo,
        groupBy=query.groupBy,
        rows=[periodRowOut(row, query.groupBy) for row in rows],
        total=PeriodTotalOut(
            documents=figures.documents,
            rolls=sum(row.rolls for row in rows),
            kg=sum((row.kg for row in rows), Decimal(0)),
        ),
        maxRangeDays=REPORT_MAX_RANGE_DAYS,
    )


def periodRowOut(row: PeriodRow, group: PeriodGroup) -> PeriodRowOut:
    return PeriodRowOut(
        label=periodLabelOf(row, group), documents=row.documents, rolls=row.rolls, kg=row.kg
    )


def periodLabelOf(row: PeriodRow, group: PeriodGroup) -> str:
    if group == PeriodGroup.PARTY:
        return row.party or NO_SUPPLIER_LABEL
    if group == PeriodGroup.FILM:
        return row.film or ""
    return specText(row.film, row.treatment, row.micron, row.widthMm)


def periodSheetRows(summary: PeriodSummaryOut) -> list[list[CellValue]]:
    lines: list[list[CellValue]] = [
        [row.label, row.documents, row.rolls, row.kg] for row in summary.rows
    ]
    total = summary.total
    lines.append([GRAND_TOTAL_LABEL, total.documents, total.rolls, total.kg])
    return lines
