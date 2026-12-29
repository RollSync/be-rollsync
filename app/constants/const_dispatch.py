# Dispatch: rolls sent out to a customer against an invoice. Statuses, limits,
# the invoice number rule, and what the API says when a dispatch can't be made,
# cancelled or partly returned.

from enum import StrEnum
from types import MappingProxyType

from app.constants.const_customers import CustomerMessages


class DispatchStatus(StrEnum):
    COMPLETED = "completed"
    CANCELLED = "cancelled"


# Why a roll can't go on this dispatch, as the check reports it.
class DispatchProblem(StrEnum):
    HELD_FOR_OTHER = "held_for_other"
    NOT_AVAILABLE = "not_available"


# What an admin decided about a swap: the held roll goes back to stock
# (confirm), was on the truck too and joins the dispatch (both_went), or is
# missing until found or written off (investigate).
class SwapResolution(StrEnum):
    CONFIRM = "confirm"
    BOTH_WENT = "both_went"
    INVESTIGATE = "investigate"


# Where a swap was made (dispatch_swaps.source): only loading lists make them today.
SWAP_SOURCE_SCAN = "scan"

# Rolls on one dispatch.
DISPATCH_MAX_ROLLS = 500
# GST rule 46(b): up to 16 letters, digits, "/" or "-" (the table checks it too).
INVOICE_NO_PATTERN = r"^[A-Za-z0-9/-]{1,16}$"
INVOICE_NO_HINT = "Up to 16 characters: letters, numbers, / or -"
# An invoice may be dated at most this many days ahead.
INVOICE_MAX_DAYS_AHEAD = 1
# Past transporters suggested on the form.
TRANSPORTER_SUGGESTIONS = 20
DISPATCH_SEARCH_MAX_LENGTH = 60
DISPATCH_FILTER_OPTIONS_LIMIT = 500

DISPATCH_NOT_FOUND = "Dispatch not found"
DISPATCH_CUSTOMER = CustomerMessages(
    notFound="Customer not found",
    inactive="This customer is inactive, so rolls can't be dispatched to them",
)
DISPATCH_INVOICE_USED = "Invoice {invoiceNo} is already on {dispatchNo} this financial year"
DISPATCH_DATE_TOO_LATE = "The invoice date can be at most 1 day ahead"
DISPATCH_NEEDS_SCAN = "Dispatches are made by scanning a loading list (see Settings)"
DISPATCH_OVERRIDE_REASON_REQUIRED = "Say why these rolls go to another customer"
DISPATCH_ALREADY_CANCELLED = "This dispatch is already cancelled"
DISPATCH_RETURN_ALL = "To take back every roll, cancel the dispatch instead"
DISPATCH_REVIEW_FIRST = "Decide the swaps on this dispatch first"
SWAP_NOT_FOUND = "Swap not found on this dispatch"
SWAP_ALREADY_RESOLVED = "This swap is already decided"
SWAP_HELD_ROLL_MOVED = "{rollNo} is {status} now, so it can't be {action}"
SWAP_ACTIONS = MappingProxyType(
    {
        SwapResolution.BOTH_WENT: "added to this dispatch",
        SwapResolution.INVESTIGATE: "marked missing",
    }
)
ROLL_ON_LOAD = "On loading list {loadNo}"
# (one, several)
DISPATCH_ROLLS_NOT_ON_IT = (
    "1 of these rolls isn't on this dispatch",
    "{count} of these rolls aren't on this dispatch",
)
DISPATCH_ROLLS_REFUSED = (
    "1 roll can't be dispatched",
    "{count} rolls can't be dispatched",
)
ROLL_HELD_FOR_OTHER = "On hold for {customer} ({holdNo})"
ROLL_NOT_DISPATCHABLE = "{status}, not available"
ROLL_NOT_FOUND_FOR_DISPATCH = "Roll not found"
DISPATCH_ROLLS_NOT_FOUND = (
    "1 of these rolls doesn't exist",
    "{count} of these rolls don't exist",
)

# Audit and history wording.
DISPATCH_CREATED_SUMMARY = (
    "Dispatched 1 roll to {customer} on {dispatchNo} (invoice {invoiceNo})",
    "Dispatched {count} rolls to {customer} on {dispatchNo} (invoice {invoiceNo})",
)
DISPATCH_CANCELLED_SUMMARY = "Cancelled {dispatchNo} for {customer}: {reason}"
DISPATCH_RETURNED_SUMMARY = (
    "Took back 1 roll from {dispatchNo}: {reason}",
    "Took back {count} rolls from {dispatchNo}: {reason}",
)
DISPATCH_OVERRIDE_REASON = "Dispatched to {customer} on {dispatchNo}: {reason}"
SWAP_RESOLVED_SUMMARIES = MappingProxyType(
    {
        SwapResolution.CONFIRM: "Confirmed the swap on {dispatchNo}: {heldRollNo} back in stock",
        SwapResolution.BOTH_WENT: "Both rolls went on {dispatchNo}: {heldRollNo} added",
        SwapResolution.INVESTIGATE: "Swap on {dispatchNo}: {heldRollNo} marked missing",
    }
)
# The movement reason of the held roll.
SWAP_MOVE_REASON = "Swap on {dispatchNo}"

# Dispatch sheets: their title, columns (header, width) and file names.
DISPATCH_SHEET_TITLE = "Dispatch"
DISPATCH_STATUS_LABELS = MappingProxyType(
    {DispatchStatus.COMPLETED: "Completed", DispatchStatus.CANCELLED: "Cancelled"}
)
DISPATCH_DRAFT_COLUMNS = (
    ("Roll no.", 16),
    ("Film", 18),
    ("Treatment", 14),
    ("Micron", 9),
    ("Width (mm)", 11),
    ("Location", 12),
    ("Mill weight (kg)", 15),
    ("Expected on scale (kg)", 20),
    ("Dispatch weight (kg)", 18),
    ("Hold", 12),
)
DISPATCH_SHEET_COLUMNS = (
    ("Roll no.", 16),
    ("Film", 18),
    ("Treatment", 14),
    ("Micron", 9),
    ("Width (mm)", 11),
    ("Mill weight (kg)", 15),
    ("Expected on scale (kg)", 20),
    ("Dispatch weight (kg)", 18),
    ("From hold", 12),
    ("Returned", 10),
)
DISPATCH_EXPORT_COLUMNS = (
    ("Dispatch no.", 13),
    ("Invoice date", 12),
    ("Invoice no.", 16),
    ("Customer", 24),
    ("Transporter", 20),
    ("Vehicle no.", 14),
    ("LR no.", 14),
    ("Status", 11),
    ("Roll no.", 16),
    ("Film", 18),
    ("Treatment", 14),
    ("Micron", 9),
    ("Width (mm)", 11),
    ("Dispatch weight (kg)", 18),
    ("Returned", 10),
)
DISPATCH_SHEET_FILE_NAME = "rollsync-{dispatchNo}.xlsx"
DISPATCH_DRAFT_FILE_NAME = "rollsync-pre-dispatch-{day}.xlsx"
DISPATCH_EXPORT_FILE_NAME = "rollsync-dispatches-{day}.xlsx"
