# The packing-list check of an inward (design 30): matching the supplier's
# list with the rolls received, and the decisions an admin takes.

from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType

from app.constants.const_files import FileType
from app.constants.const_inward import (
    FILM_FIELD,
    INWARD_FIELD_RULES,
    LENGTH_FIELD,
    MICRON_FIELD,
    MILL_WEIGHT_FIELD,
    TREATMENT_FIELD,
    WIDTH_FIELD,
    FieldKind,
    InwardFieldRule,
)


# per_roll: the list names each roll (matched on the supplier's roll number);
# per_spec: it gives totals per spec only.
class ReconMode(StrEnum):
    PER_ROLL = "per_roll"
    PER_SPEC = "per_spec"


class ReconLevel(StrEnum):
    ROLL = "roll"
    SPEC = "spec"


class ReconResult(StrEnum):
    MATCHED = "matched"
    MISSING = "missing"
    EXTRA = "extra"
    WEIGHT_MISMATCH = "weight_mismatch"
    SPEC_MISMATCH = "spec_mismatch"


# accept: take it as it came; claim: ask the supplier for the difference;
# reject: send the roll back, so it is written off (only a received roll that
# is still available).
class ReconDecision(StrEnum):
    ACCEPT = "accept"
    CLAIM = "claim"
    REJECT = "reject"


# open while a difference is undecided, decided once every one is.
class ReconStatus(StrEnum):
    OPEN = "open"
    DECIDED = "decided"


# The decisions each result allows. A missing roll has nothing to send back.
DECISIONS_BY_RESULT = MappingProxyType(
    {
        ReconResult.MATCHED: (),
        ReconResult.MISSING: (ReconDecision.ACCEPT, ReconDecision.CLAIM),
        ReconResult.EXTRA: (ReconDecision.ACCEPT, ReconDecision.REJECT),
        ReconResult.WEIGHT_MISMATCH: (
            ReconDecision.ACCEPT,
            ReconDecision.CLAIM,
            ReconDecision.REJECT,
        ),
        ReconResult.SPEC_MISMATCH: (
            ReconDecision.ACCEPT,
            ReconDecision.CLAIM,
            ReconDecision.REJECT,
        ),
    }
)
# Differences listed in this order: missing, weight, spec, extra.
RESULT_ORDER = (
    ReconResult.MISSING,
    ReconResult.WEIGHT_MISMATCH,
    ReconResult.SPEC_MISMATCH,
    ReconResult.EXTRA,
    ReconResult.MATCHED,
)

# The kinds of packing-list file accepted, and the folder they are kept in.
PACKING_LIST_FILE_TYPES = (FileType.XLSX, FileType.CSV)
PACKING_LIST_FOLDER = "packing-lists"
# How the list records where it came from.
PACKING_LIST_SOURCE_EXCEL = "excel"
PACKING_LIST_STATUS_CONFIRMED = "confirmed"
PACKING_LIST_STATUS_CANCELLED = "cancelled"
# Why an earlier list of the inward was set aside.
PACKING_LIST_REPLACED = "Replaced by a new upload"
# At most this many decisions in one save.
RECON_DECISIONS_MAX = 500
# Percentages are shown and stored with 2 decimals.
RECON_PERCENT_PLACES = 2

# Messages.
RECON_INWARD_NOT_FOUND = "Inward not found"
RECON_INWARD_CANCELLED = "This inward was cancelled"
RECON_NO_SUPPLIER = "Set the inward's supplier before checking its packing list"
RECON_NO_LIST = "Upload the supplier's packing list first"
RECON_EMPTY_LIST = "The file has no rolls in it"
RECON_LIST_EXISTS = "{supplier} already has packing list {supplierListNo}"
RECON_LINE_NOT_FOUND = "This difference is not in the current check"
RECON_DECISION_NOT_ALLOWED = "{decision} isn't possible for this line"
RECON_DECISION_LOCKED = "The roll was rejected and written off, so this can't change"
RECON_ROLL_NOT_AVAILABLE = "{rollNo} is {status} now, so it can't be rejected"
RECON_LINES_REPEATED = "The same line is listed more than once"
RECON_REJECT_REASON = "Rejected on the packing-list check of {inwardNo}"
RECON_CLAIM_NONE = "No difference is marked to claim from the supplier"
CLAIM_LETTERHEAD_MISSING = (
    "Fill in {fields} in Settings → Offer letterhead before making a claim sheet"
)

# Packing-list columns, read by the same rules as a delivery file. The roll
# number decides the mode: without it the list is compared per spec. A per
# spec line may say how many rolls it covers.
LIST_ROLL_NO_FIELD = "supplierRollNo"
LIST_ROLLS_FIELD = "rollCount"
LIST_FIELDS: tuple[InwardFieldRule, ...] = (
    InwardFieldRule(
        LIST_ROLL_NO_FIELD,
        "Roll no.",
        FieldKind.TEXT,
        (
            "roll no",
            "roll number",
            "roll",
            "roll #",
            "mill roll no",
            "roll code",
            "supplier roll no",
        ),
        maxLength=40,
    ),
    INWARD_FIELD_RULES[FILM_FIELD],
    INWARD_FIELD_RULES[TREATMENT_FIELD],
    INWARD_FIELD_RULES[MICRON_FIELD],
    INWARD_FIELD_RULES[WIDTH_FIELD],
    INWARD_FIELD_RULES[LENGTH_FIELD],
    INWARD_FIELD_RULES[MILL_WEIGHT_FIELD],
    InwardFieldRule(
        LIST_ROLLS_FIELD,
        "Rolls",
        FieldKind.NUMBER,
        ("rolls", "no of rolls", "roll count", "pcs", "nos"),
        maximum=Decimal(100000),
    ),
)
# How many row problems a refused file names before "and N more".
LIST_PROBLEMS_SHOWN = 3
LIST_ROW_PROBLEM = "Row {rowNo}, {column}: {problem}"
LIST_MORE_PROBLEMS = ("and {count} more problem", "and {count} more problems")

# Audit actions and summaries.
AUDIT_LIST_UPLOAD = "inward.packing_list"
AUDIT_RECON_DECIDE = "inward.reconcile"
LIST_UPLOADED = (
    "Uploaded packing list {listNo}: {count} difference",
    "Uploaded packing list {listNo}: {count} differences",
)
RECON_DECIDED = (
    "Decided {count} packing-list difference",
    "Decided {count} packing-list differences",
)

# The recon_waiting email: one per uploaded list with differences.
RECON_DIFFERENCES = ("{count} difference", "{count} differences")
RECON_EVENT_KEY_FORMAT = "recon_waiting:{inwardId}:{listId}"
SUBJECT_RECON_WAITING = "Packing list for {inwardNo} has {differences}"

# The claim sheet (a PDF for the supplier).
CLAIM_TEMPLATE = "claims/claim_sheet.html"
CLAIM_RESULT_LABELS = {
    ReconResult.MISSING: "Not received",
    ReconResult.WEIGHT_MISMATCH: "Weight short",
    ReconResult.SPEC_MISMATCH: "Different spec",
    ReconResult.EXTRA: "Not on the list",
    ReconResult.MATCHED: "Matched",
}
CLAIM_ROLL_COUNT = ("{count} roll", "{count} rolls")
CLAIM_FILE_NAME = "claim-{inwardNo}.pdf"
