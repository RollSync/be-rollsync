# Excel downloads: the master list's columns (each one a field of the export
# row, with its header and width), file name and how it is built.

from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from app.constants.const_files import BYTES_PER_MB
from app.constants.const_rolls import RollStatus


# One column of a download: the row field it shows, its header and its width
# in characters.
@dataclass(frozen=True)
class ReportColumn:
    key: str
    header: str
    width: int


MASTER_SHEET_TITLE = "Rolls"
# {day} is today in the business's time zone (2026-12-25).
MASTER_FILE_NAME = "rollsync-master-{day}.xlsx"
MASTER_COLUMNS = (
    ReportColumn("rollNo", "Roll no.", 16),
    ReportColumn("millRollNo", "Mill no.", 16),
    ReportColumn("film", "Film", 18),
    ReportColumn("treatment", "Treatment", 16),
    ReportColumn("micron", "Micron", 9),
    ReportColumn("widthMm", "Width (mm)", 11),
    ReportColumn("lengthM", "Length (m)", 11),
    ReportColumn("millWeightKg", "Mill weight (kg)", 15),
    ReportColumn("millWeightBasis", "Basis", 8),
    ReportColumn("coreWeightKg", "Core (kg)", 10),
    ReportColumn("scaleWeightKg", "Scale weight (kg)", 16),
    ReportColumn("supplierRollNo", "Batch no.", 14),
    ReportColumn("locationCode", "Location", 12),
    ReportColumn("remarks", "Remarks", 30),
    ReportColumn("status", "Status", 12),
    ReportColumn("supplier", "Supplier", 22),
    ReportColumn("inwardNo", "Inward no.", 12),
    ReportColumn("receivedOn", "Received on", 12),
    ReportColumn("supplierInvoiceNo", "Invoice no.", 16),
    ReportColumn("supplierInvoiceDate", "Invoice date", 12),
)
# The column showing the status, in words (ROLL_STATUS_LABELS).
STATUS_COLUMN_KEY = "status"
# How each status reads in a download.
ROLL_STATUS_LABELS = MappingProxyType(
    {
        RollStatus.AVAILABLE: "Available",
        RollStatus.ON_HOLD: "On hold",
        RollStatus.DISPATCHED: "Dispatched",
        RollStatus.WRITTEN_OFF: "Written off",
        RollStatus.MISSING: "Missing",
    }
)
# How a true flag reads in a download (false is left blank).
YES = "Yes"
# Rows a sheet holds below its header (Excel's limit is 1,048,576 rows).
SHEET_MAX_ROWS = 1_048_575
# A download is built in a temporary file that stays in memory up to this
# size and moves to disk past it.
EXPORT_SPOOL_BYTES = 8 * BYTES_PER_MB


# How the closing-stock report groups its rows: by film (rows are specs), by
# film alone, or by the supplier the rolls came from (rows are specs).
class ClosingGroup(StrEnum):
    SPEC = "spec"
    FILM = "film"
    SUPPLIER = "supplier"


# How a period summary groups its lines: by customer (dispatches) or supplier
# (inwards), by film, or by spec.
class PeriodGroup(StrEnum):
    PARTY = "party"
    FILM = "film"
    SPEC = "spec"


# Where closing-stock figures come from: live stock (today), a month-end
# snapshot (stock_snapshots), or the movement history (roll_status_as_of).
class StockSource(StrEnum):
    LIVE = "live"
    SNAPSHOT = "snapshot"
    HISTORY = "history"


# What the closing-stock note says for each source; {day} reads "31 Mar 2026".
STOCK_SOURCE_NOTES = MappingProxyType(
    {
        StockSource.LIVE: "Stock as it stands now: available and on-hold rolls.",
        StockSource.SNAPSHOT: (
            "Stock as it stood at the end of {day}, from the month-end snapshot. "
            "Rolls received later are not counted."
        ),
        StockSource.HISTORY: (
            "Stock as it stood at the end of {day}, rebuilt from the movement history. "
            "Rolls received later are not counted."
        ),
    }
)
REPORT_DAY_FORMAT = "%-d %b %Y"
# Statuses that make up closing stock: what is on the shelves and still ours.
# Missing rolls are not in it (they are not on the shelves).
CLOSING_STATUSES = ("available", "on_hold")
# What a month-end snapshot keeps: the rolls still ours (missing ones too).
SNAPSHOT_STATUSES = ("available", "on_hold", "missing")
# The Indian financial year runs from 1 April: "2025-26".
FINANCIAL_YEAR_START_MONTH = 4
FINANCIAL_YEAR_FORMAT = "{start}-{end:02d}"
# The longest period a dispatch or inward summary covers (a year, leap day
# included).
REPORT_MAX_RANGE_DAYS = 366
# How a group reads when its rolls came with no supplier.
NO_SUPPLIER_LABEL = "No supplier"

# Report downloads: sheet titles and file names ({day} is today, {asOn} the
# report's date, {dateFrom} and {dateTo} the period).
CLOSING_SHEET_TITLE = "Closing stock"
CLOSING_FILE_NAME = "rollsync-closing-stock-{asOn}.xlsx"
DISPATCH_SHEET_TITLE = "Dispatch summary"
DISPATCH_FILE_NAME = "rollsync-dispatches-{dateFrom}-to-{dateTo}.xlsx"
INWARD_SHEET_TITLE = "Inward summary"
INWARD_FILE_NAME = "rollsync-inwards-{dateFrom}-to-{dateTo}.xlsx"
SUMMARY_SHEET_TITLE = "Stock by spec"
SUMMARY_FILE_NAME = "rollsync-summary-{day}.xlsx"
CLOSING_COLUMNS = (
    ReportColumn("group", "Group", 22),
    ReportColumn("film", "Film", 18),
    ReportColumn("treatment", "Treatment", 18),
    ReportColumn("micron", "Micron", 9),
    ReportColumn("widthMm", "Width (mm)", 11),
    ReportColumn("rolls", "Rolls", 9),
    ReportColumn("kg", "Net wt (kg)", 14),
)
DISPATCH_COLUMNS = (
    ReportColumn("label", "Group", 30),
    ReportColumn("documents", "Dispatches", 11),
    ReportColumn("rolls", "Rolls", 9),
    ReportColumn("kg", "Net wt (kg)", 14),
)
INWARD_COLUMNS = (
    ReportColumn("label", "Group", 30),
    ReportColumn("documents", "Inwards", 10),
    ReportColumn("rolls", "Rolls", 9),
    ReportColumn("kg", "Net wt (kg)", 14),
)
SUMMARY_COLUMNS = (
    ReportColumn("film", "Film", 18),
    ReportColumn("treatment", "Treatment", 18),
    ReportColumn("micron", "Micron", 9),
    ReportColumn("widthMm", "Width (mm)", 11),
    ReportColumn("availableRolls", "Available rolls", 15),
    ReportColumn("availableKg", "Available (kg)", 14),
    ReportColumn("heldRolls", "On hold rolls", 13),
    ReportColumn("heldKg", "On hold (kg)", 13),
)
# Lines above a report download's table.
CLOSING_DAY_LABEL = "As on"
NOTE_LABEL = "Note"
PERIOD_FROM_LABEL = "From"
PERIOD_TO_LABEL = "To"
# Labels of the subtotal and total rows in downloads.
GROUP_TOTAL_LABEL = "{label} total"
GRAND_TOTAL_LABEL = "Grand total"
