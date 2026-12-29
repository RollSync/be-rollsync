# Excel downloads: the master list's columns (each one a field of the export
# row, with its header and width), file name and how it is built.

from dataclasses import dataclass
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
