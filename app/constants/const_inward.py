# Receiving stock from a file: the columns read, how each value is checked,
# the messages shown in the review grid, and the draft's limits.

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType

from app.constants.const_files import FileType
from app.constants.const_rolls import RollNumberMode


# A draft is 'reading' while its file is read, then 'ready' for review.
class DraftStatus(StrEnum):
    READING = "reading"
    READY = "ready"


# How a value in a column is read.
class FieldKind(StrEnum):
    TEXT = "text"
    NUMBER = "number"
    FILM = "film"
    TREATMENT = "treatment"


# One column of the delivery file. Header names are compared ignoring case,
# spaces and punctuation ("Roll No." = "roll no" = "ROLLNO").
@dataclass(frozen=True)
class InwardFieldRule:
    key: str
    label: str
    kind: FieldKind
    aliases: tuple[str, ...]
    # the roll-numbering modes in which the column must be in the file and every row filled
    requiredIn: frozenset[RollNumberMode] = frozenset()
    # "-" (ditto) in this column copies the value from the row above
    ditto: bool = False
    # numbers: decimals kept (rounded half up), and the value must be below maximum
    places: int = 0
    maximum: Decimal | None = None
    # text: the longest value
    maxLength: int | None = None

    def isRequired(self, mode: RollNumberMode) -> bool:
        return mode in self.requiredIn


# Required whichever way rolls are numbered.
EVERY_MODE = frozenset(RollNumberMode)

ROLL_NO_FIELD = "rollNo"
FILM_FIELD = "film"
TREATMENT_FIELD = "treatment"
MICRON_FIELD = "micron"
WIDTH_FIELD = "widthMm"
LENGTH_FIELD = "lengthM"
MILL_WEIGHT_FIELD = "millWeightKg"
CORE_WEIGHT_FIELD = "coreWeightKg"
SCALE_WEIGHT_FIELD = "scaleWeightKg"
SUPPLIER_ROLL_NO_FIELD = "supplierRollNo"
LOCATION_FIELD = "locationCode"
REMARKS_FIELD = "remarks"

# Every column, in the order the review grid shows them. The maxima match the
# NUMERIC sizes of the rolls table (micron NUMERIC(5,1) holds less than 1000).
INWARD_FIELDS: tuple[InwardFieldRule, ...] = (
    InwardFieldRule(
        ROLL_NO_FIELD,
        "Roll no.",
        FieldKind.TEXT,
        ("roll no", "roll number", "roll", "roll #", "mill roll no", "roll code"),
        # in own mode RollSync numbers the rolls; the mill's number is kept when given
        requiredIn=frozenset({RollNumberMode.MILL}),
        maxLength=40,
    ),
    InwardFieldRule(
        FILM_FIELD,
        "Film",
        FieldKind.FILM,
        ("film", "type", "film type", "material", "quality"),
        requiredIn=EVERY_MODE,
        ditto=True,
    ),
    InwardFieldRule(
        TREATMENT_FIELD,
        "Treatment",
        FieldKind.TREATMENT,
        ("treatment", "trt", "treat", "treated"),
        ditto=True,
    ),
    InwardFieldRule(
        MICRON_FIELD,
        "Micron",
        FieldKind.NUMBER,
        ("micron", "mic", "microns", "thickness"),
        requiredIn=EVERY_MODE,
        ditto=True,
        places=1,
        maximum=Decimal(1000),
    ),
    InwardFieldRule(
        WIDTH_FIELD,
        "Width (mm)",
        FieldKind.NUMBER,
        ("width", "width mm", "size", "wd"),
        requiredIn=EVERY_MODE,
        ditto=True,
        places=1,
        maximum=Decimal(100000),
    ),
    InwardFieldRule(
        LENGTH_FIELD,
        "Length (m)",
        FieldKind.NUMBER,
        ("length", "length m", "mtr", "meter", "meters", "metres"),
        ditto=True,
        places=1,
        maximum=Decimal(100000000),
    ),
    InwardFieldRule(
        MILL_WEIGHT_FIELD,
        "Weight (kg)",
        FieldKind.NUMBER,
        ("weight", "wt", "net wt", "net weight", "qty", "quantity", "kg", "mill weight", "mill kg"),
        requiredIn=EVERY_MODE,
        places=2,
        maximum=Decimal(10000000),
    ),
    InwardFieldRule(
        CORE_WEIGHT_FIELD,
        "Core (kg)",
        FieldKind.NUMBER,
        ("core", "core wt", "core weight", "core kg"),
        ditto=True,
        places=2,
        maximum=Decimal(100000),
    ),
    InwardFieldRule(
        SCALE_WEIGHT_FIELD,
        "Scale weight (kg)",
        FieldKind.NUMBER,
        ("scale weight", "scale wt", "scale kg", "our weight"),
        places=2,
        maximum=Decimal(10000000),
    ),
    InwardFieldRule(
        SUPPLIER_ROLL_NO_FIELD,
        "Batch no.",
        FieldKind.TEXT,
        ("batch no", "batch", "lot no", "lot"),
        ditto=True,
        maxLength=40,
    ),
    InwardFieldRule(
        LOCATION_FIELD,
        "Location",
        FieldKind.TEXT,
        ("location", "loc", "loc code", "rack", "bay"),
        ditto=True,
        maxLength=20,
    ),
    InwardFieldRule(
        REMARKS_FIELD,
        "Remarks",
        FieldKind.TEXT,
        ("remarks", "remark", "note", "notes"),
        maxLength=500,
    ),
)

# The same columns by key.
INWARD_FIELD_RULES = MappingProxyType({rule.key: rule for rule in INWARD_FIELDS})

# Cell values meaning "same as the row above" (compared ignoring case): a hyphen,
# en and em dashes, a double quote, the ditto mark, and "do"/"ditto".
DITTO_MARKS = frozenset({"-", "\u2013", "\u2014", '"', "\u3003", "do", "do.", "ditto"})
# A cell like this ("Total", "Grand total:", "Sub-total") marks the slip's totals
# line, which is skipped when it has no roll number of its own.
TOTALS_ROW_PATTERN = r"^(?:grand|sub)?[\s-]*totals?\b"
# A number as people type it: "1,250", "352.4 kg", "20 mic". Commas are dropped first.
NUMBER_PATTERN = r"^(-?)(\d+(?:\.\d*)?|\.\d+)\s*(?:kgs?|mm|mtrs?|m|mic|microns?|µm?|μm?)?$"
THOUSANDS_SEPARATOR = ","
# Percentages in warnings are shown with this many decimals.
PERCENT_PLACES = 1
# kg of film = micron x width (mm) x length (m) x density (g/cm³) / this.
FILM_KG_DIVISOR = Decimal(1000000)

# Messages shown against a value in the review grid.
PROBLEM_REQUIRED = "Fill this in"
PROBLEM_NOT_NUMBER = "Enter a number"
PROBLEM_NOT_POSITIVE = "Must be more than 0"
PROBLEM_TOO_BIG = "Must be less than {maximum}"
PROBLEM_TOO_LONG = "Use at most {maxLength} characters"
PROBLEM_DITTO = 'Type the value: "-" copies only from a filled row above'
PROBLEM_UNKNOWN_FILM = "Not in the film list"
PROBLEM_INACTIVE_FILM = "This film is no longer used"
PROBLEM_UNKNOWN_TREATMENT = "Not in the treatment list"
PROBLEM_INACTIVE_TREATMENT = "This treatment is no longer used"
PROBLEM_ROLL_RECEIVED = "Already received in {inwardNo}"
PROBLEM_ROLL_REPEATED = "Same roll number as row {rowNo}"
PROBLEM_NOT_WEIGHED = "Weigh before confirming"
WARNING_SCALE_WEIGHT = "Scale weight is {percent}% {direction} the mill weight"
WARNING_SIZE_WEIGHT = "Weight is {percent}% {direction} what the size suggests ({expected} kg)"
DIRECTION_ABOVE = "above"
DIRECTION_BELOW = "below"

# Unfinished drafts one person may keep; a new upload beyond this is refused.
MAX_OPEN_DRAFTS_PER_USER = 10
# A draft still 'reading' after this long was cut off (the server stopped mid-file).
DRAFT_STALE_READING_MINUTES = 15
# The kinds of delivery file accepted.
INWARD_FILE_TYPES = (FileType.XLSX, FileType.CSV)
# How the inward records its source.
INWARD_SOURCE_EXCEL = "excel"
# Inwards an upload may match (same file, same invoice) are only confirmed ones.
INWARD_STATUS_CONFIRMED = "confirmed"
INWARD_STATUS_CANCELLED = "cancelled"
# Drafts removed per run of the staleDrafts job (the rest wait for the next run).
STALE_DRAFTS_PER_RUN = 100
# Where an uploaded delivery file's own problems are reported.

# Messages for a delivery, a draft or Confirm that can't go ahead.
DRAFT_NOT_FOUND = "Draft not found"
DRAFT_ROW_NOT_FOUND = "Row not found"
INWARD_NOT_FOUND = "Inward not found"
TOO_MANY_DRAFTS = "You have {count} unfinished deliveries. Confirm or discard one first"
SUPPLIER_INACTIVE = "This supplier is no longer active"
DATE_IN_FUTURE = "Can't be in the future"
FILE_MISSING_COLUMNS = "No column found for: {labels}. Check the header row"
FILE_REPEATED_COLUMN = "Two columns mean {label}. Keep one of them"
FILE_NO_ROWS = "No rolls found below the header row"
CONFIRM_NO_ROWS = "There are no rolls to receive"
# (one row, several rows): see pkg/utils/text.pluralOf
CONFIRM_HAS_PROBLEMS = (
    "1 row needs fixing before you confirm",
    "{count} rows need fixing before you confirm",
)
CONFIRM_HAS_WARNINGS = (
    "1 row has a weight warning. Accept it to confirm",
    "{count} rows have weight warnings. Accept them to confirm",
)
REQUEST_ID_USED = "This request was already used for another inward"
# The audit summary of a confirmed inward.
INWARD_CREATED_SUMMARY = (
    "Received {inwardNo}: 1 roll from {supplier}",
    "Received {inwardNo}: {count} rolls from {supplier}",
)
# Changing or cancelling an inward, and its files.
INWARD_IS_CANCELLED = "This inward is cancelled"
INWARD_ROLLS_MOVED = (
    "1 roll has moved, or was offered, loaded or counted, so this inward can't be cancelled",
    "{count} rolls have moved, or were offered, loaded or counted, so this inward can't be"
    " cancelled",
)
INWARD_NUMBER_CLASH = "A roll of this delivery has the same number as one in {inwardNo}"
INWARD_NO_FILE = "This inward has no original file"
INWARD_EDITED_SUMMARY = "Edited {inwardNo}: {fields}"
INWARD_CANCELLED_SUMMARY = (
    "Cancelled {inwardNo}, removing 1 roll: {reason}",
    "Cancelled {inwardNo}, removing {count} rolls: {reason}",
)
# The delivery details an edit may change, with the names the audit summary uses.
INWARD_DETAIL_LABELS = MappingProxyType(
    {
        "supplierId": "supplier",
        "supplierInvoiceNo": "invoice no.",
        "supplierInvoiceDate": "invoice date",
        "receivedOn": "received date",
    }
)
# The blank delivery file Receive stock offers: its sheet, file name and the
# width of each column (at least this, or its header and some room).
TEMPLATE_SHEET_TITLE = "Delivery"
TEMPLATE_FILE_NAME = "rollsync-delivery-template.xlsx"
TEMPLATE_MIN_COLUMN_WIDTH = 12
TEMPLATE_COLUMN_PADDING = 4


# Where an inward's packing-list check stands: no list yet, differences to
# decide, or all decided (inwards.recon_status).
class InwardReconStatus(StrEnum):
    NONE = "none"
    OPEN = "open"
    CLEAR = "clear"


INWARD_HAS_PACKING_LIST = (
    "The supplier's packing list was checked against this inward, so its supplier can't change"
)
