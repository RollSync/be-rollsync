# Stock checks: statuses, what each scan and each result means, the fixes an
# admin may approve for each result, limits, and the messages of the API.

from enum import StrEnum
from types import MappingProxyType


class CountStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"
    APPROVED = "approved"
    CANCELLED = "cancelled"


# What one count scan was, as the phone shows it.
class CountScanKind(StrEnum):
    COUNTED = "counted"
    REPEAT = "repeat"
    UNKNOWN = "unknown"


# What a roll turned out to be when the count closed (stock_count_results.result).
class CountResult(StrEnum):
    MATCHED = "matched"
    MISSING = "missing"
    UNEXPECTED = "unexpected"
    WRONG_LOCATION = "wrong_location"
    LEFT_DURING_COUNT = "left_during_count"


# The fix an admin approves for a result (stock_count_results.decision).
class CountDecision(StrEnum):
    MARK_MISSING = "mark_missing"
    WRITE_OFF = "write_off"
    RESTORE = "restore"
    UPDATE_LOCATION = "update_location"
    NO_CHANGE = "no_change"


# The fixes each result may take (the table checks the same), the first one
# suggested. Matched rolls and rolls that left during the count take none.
COUNT_DECISION_CHOICES = MappingProxyType(
    {
        CountResult.MISSING: (
            CountDecision.MARK_MISSING,
            CountDecision.WRITE_OFF,
            CountDecision.NO_CHANGE,
        ),
        CountResult.WRONG_LOCATION: (CountDecision.UPDATE_LOCATION, CountDecision.NO_CHANGE),
        CountResult.UNEXPECTED: (CountDecision.RESTORE, CountDecision.NO_CHANGE),
        CountResult.MATCHED: (),
        CountResult.LEFT_DURING_COUNT: (),
    }
)

# Statuses an unexpected roll can be restored from (written off: restore; missing: found).
COUNT_RESTORABLE_STATUSES = frozenset({"written_off", "missing"})


# What GET /stock-counts/{id}/results lists: every difference (not matched), or one result.
class CountResultFilter(StrEnum):
    DIFFERENCES = "differences"
    MATCHED = "matched"
    MISSING = "missing"
    WRONG_LOCATION = "wrong_location"
    LEFT_DURING_COUNT = "left_during_count"
    UNEXPECTED = "unexpected"


COUNT_SCAN_MESSAGES = MappingProxyType(
    {
        CountScanKind.COUNTED: "Counted",
        CountScanKind.REPEAT: "Already counted · not added again",
        CountScanKind.UNKNOWN: "Not in RollSync · counted for the admin",
    }
)
COUNT_ELSEWHERE_NOTE = "System says {location}. Still counted here."
COUNT_STATUS_NOTE = "System says {status}. Still counted."

# "Bay A · BOPP Gloss · 20 mic", or the whole warehouse.
COUNT_SCOPE_ALL = "Whole warehouse"
COUNT_SCOPE_LOCATION = "Bay {location}"
COUNT_SCOPE_RECOUNT = "Recount of {countNo}"
COUNT_SCOPE_SEPARATOR = " · "

# The advisory lock starting a count takes, so two people can't open two counts.
COUNT_START_LOCK_KEY = 820_001

# Characters of a bay code typed or picked while counting.
COUNT_LOCATION_MAX_LENGTH = 30
# Characters of a film or treatment name in a scope query.
COUNT_SCOPE_TEXT_MAX_LENGTH = 120
# A counter's recent scans shown on the phone.
COUNT_RECENT_SCANS = 20
COUNT_RECENT_SCANS_MAX = 200
# Result rows that can be decided in one approval, and recounted at once.
COUNT_DECISIONS_MAX = 5000
COUNT_RECOUNT_MAX = 500

COUNT_NOT_FOUND = "Stock check not found"
COUNT_ALREADY_OPEN = "{countNo} is still open: close or cancel it first"
COUNT_NOT_OPEN = "This count is {status}, so it can't be scanned or closed"
COUNT_NOT_CLOSED = "Only a closed count can be approved or recounted"
COUNT_NOT_CANCELLABLE = "This count is already {status}"
COUNT_NOTHING_SCANNED = "Nothing has been scanned in this count yet"
COUNT_RESULT_UNKNOWN = (
    "1 of these rows isn't in this count",
    "{count} of these rows aren't in this count",
)
COUNT_DECISION_NOT_ALLOWED = "{rollNo}: {decision} doesn't fit {result}"
COUNT_ROLL_MOVED = (
    "1 roll changed since the count closed: {rolls}. Choose No change for it",
    "{count} rolls changed since the count closed: {rolls}. Choose No change for them",
)
COUNT_RECOUNT_NOTHING = "Choose rolls that are in RollSync to recount"
COUNT_FILM_NOT_FOUND = "Film not found"
COUNT_TREATMENT_NOT_FOUND = "Treatment not found"

# Audit, movement and email wording.
COUNT_STARTED_SUMMARY = "Started {countNo}: {scope}"
COUNT_CLOSED_SUMMARY = "Closed {countNo}: {scanned} scanned, {differences} differences"
COUNT_APPROVED_SUMMARY = "Approved {countNo}: {changed} rolls changed"
COUNT_CANCELLED_SUMMARY = "Cancelled {countNo}: {reason}"
COUNT_MOVE_REASON = "Stock check {countNo}"
COUNT_LOCATED_SUMMARY = "Moved {rollNo} to {location} after stock check {countNo}"
# Roll numbers named in COUNT_ROLL_MOVED before "and N more".
COUNT_MOVED_NAMED = 10
COUNT_MOVED_MORE = "{rolls} and {more} more"
COUNT_DECISION_LABELS = MappingProxyType(
    {
        CountDecision.MARK_MISSING: "Mark missing",
        CountDecision.WRITE_OFF: "Write off",
        CountDecision.RESTORE: "Restore to available",
        CountDecision.UPDATE_LOCATION: "Update location",
        CountDecision.NO_CHANGE: "No change",
    }
)
COUNT_RESULT_LABELS = MappingProxyType(
    {
        CountResult.MATCHED: "Matched",
        CountResult.MISSING: "Missing",
        CountResult.UNEXPECTED: "Unexpected",
        CountResult.WRONG_LOCATION: "Wrong location",
        CountResult.LEFT_DURING_COUNT: "Left during count",
    }
)

# The differences workbook.
COUNT_SHEET_TITLE = "Differences"
COUNT_SHEET_COLUMNS = (
    ("Roll no.", 16),
    ("Film", 18),
    ("Treatment", 14),
    ("Micron", 9),
    ("Width (mm)", 11),
    ("Status at close", 15),
    ("Location in RollSync", 20),
    ("Found in count", 16),
    ("Counted by", 18),
    ("Result", 16),
    ("Decision", 18),
)
COUNT_SHEET_FILE_NAME = "rollsync-{countNo}.xlsx"
