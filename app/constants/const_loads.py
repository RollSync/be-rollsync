# Loading lists (scan to dispatch): statuses, what each scan answer means and
# says, swap reasons, limits, and the messages of the API.

from enum import StrEnum
from types import MappingProxyType


class LoadStatus(StrEnum):
    OPEN = "open"
    LOADED = "loaded"
    FINALIZED = "finalized"
    ABANDONED = "abandoned"


# Open and loaded lists lock their rolls; the others are history.
ACTIVE_LOAD_STATUSES = frozenset({LoadStatus.OPEN, LoadStatus.LOADED})


# The tabs of the loading-list screen.
class LoadTab(StrEnum):
    ACTIVE = "active"
    FINALIZED = "finalized"
    ABANDONED = "abandoned"


LOAD_TAB_STATUSES = MappingProxyType(
    {
        LoadTab.ACTIVE: tuple(ACTIVE_LOAD_STATUSES),
        LoadTab.FINALIZED: (LoadStatus.FINALIZED,),
        LoadTab.ABANDONED: (LoadStatus.ABANDONED,),
    }
)


# The colour of a scan answer: green = on the truck, amber = look again, red = not loaded.
class ScanResult(StrEnum):
    GREEN = "green"
    AMBER = "amber"
    RED = "red"


# Why a scan got its answer (dispatch_load_scans.reason).
class ScanReason(StrEnum):
    IN_HOLD = "in_hold"
    ON_LIST = "on_list"
    SWAP = "swap"
    REPEAT = "repeat"
    UNKNOWN = "unknown"
    DISPATCHED = "dispatched"
    WRITTEN_OFF = "written_off"
    MISSING = "missing"
    OTHER_SPEC = "other_spec"
    OTHER_LOAD = "other_load"
    OTHER_CUSTOMER_HOLD = "other_customer_hold"


# Why a different roll went in place of a held one.
class SwapReason(StrEnum):
    NOT_REACHABLE = "not_reachable"
    DAMAGED = "damaged"
    OTHER = "other"


SWAP_REASON_LABELS = MappingProxyType(
    {
        SwapReason.NOT_REACHABLE: "Held roll not reachable",
        SwapReason.DAMAGED: "Damaged",
        SwapReason.OTHER: "Other",
    }
)

# What a scan says on the phone, by reason ({...} filled in at scan time).
SCAN_MESSAGES = MappingProxyType(
    {
        ScanReason.IN_HOLD: "Loaded",
        ScanReason.ON_LIST: "Loaded",
        ScanReason.SWAP: "Swap for {heldRollNo} · admin will review",
        ScanReason.REPEAT: "Already loaded · not added again",
        ScanReason.UNKNOWN: "Not in RollSync",
        ScanReason.DISPATCHED: "Already dispatched",
        ScanReason.WRITTEN_OFF: "Written off, not available",
        ScanReason.MISSING: "Marked missing, not available",
        ScanReason.OTHER_SPEC: "Not on this hold or list",
        ScanReason.OTHER_LOAD: "On loading list {loadNo}",
        ScanReason.OTHER_CUSTOMER_HOLD: "Held for {customer} ({holdNo})",
    }
)

# Characters of a scanned or typed code.
SCAN_CODE_MAX_LENGTH = 64
# "Imran's phone", "Scanner 2".
DEVICE_LABEL_MAX_LENGTH = 60
# Rolls the office may add to one list besides the hold's own (the dispatch limit).
LOAD_PLAN_MAX_ROLLS = 500
LOAD_SEARCH_MAX_LENGTH = 60
# Active holds offered to start a list from.
READY_HOLDS_LIMIT = 200

LOAD_NOT_FOUND = "Loading list not found"
LOAD_HOLD_NOT_FOUND = "Hold not found"
LOAD_HOLD_NOT_ACTIVE = "This hold is no longer active"
LOAD_HOLD_EMPTY = "This hold has no rolls left to load"
LOAD_HOLD_BUSY = "{holdNo} is already being loaded on {loadNo}"
LOAD_SOURCE_NEEDED = "Choose a hold or a customer"
LOAD_SOURCE_ONE = "Choose a hold or a customer, not both"
LOAD_NOT_OPEN = "This loading list is {status}, so it can't be scanned or changed"
LOAD_NOT_ACTIVE = "This loading list is already {status}"
LOAD_NOTHING_LOADED = "Nothing has been loaded on this list yet"
LOAD_SCAN_NOT_FOUND = "Scan not found on this list"
LOAD_SCAN_NOT_ON_TRUCK = "Only a roll on the truck can be taken off"
LOAD_SWAP_HELD_ROLL = "Choose the held roll this one replaces"
LOAD_SWAP_NOTE_NEEDED = "Add a note for the reason Other"
LOAD_SWAP_PAIR = "Send the held roll and the reason of a swap together"
LOAD_PLAN_IN_HOLD = "Already on the hold"
LOAD_PLAN_ON_LIST = "Already on the list"
LOAD_PLAN_REFUSED = (
    "1 roll can't be added to the list",
    "{count} rolls can't be added to the list",
)
LOAD_PLAN_NOT_ON_LIST = "This roll isn't on the list"
LOAD_PLAN_LOADED = "This roll is already on the truck: take it off first"
# What SWAP_CHECK_REQUIRED says (the phone then shows the swap sheet).
SWAP_CHECK_MESSAGE = "{rollNo} isn't on this hold. Same spec as {heldRollNo} (held)"

# Audit and job wording.
LOAD_OPENED_SUMMARY = "Opened {loadNo} for {customer}"
LOAD_FINISHED_SUMMARY = "Finished loading {loadNo}"
LOAD_FINALIZED_SUMMARY = "Finalized {loadNo} as {dispatchNo}"
LOAD_ABANDONED_SUMMARY = "Abandoned {loadNo}: {reason}"
LOAD_UPDATED_SUMMARY = "Changed the invoice details of {loadNo}"
LOAD_PLAN_ADDED_SUMMARY = (
    "Added 1 roll to {loadNo}",
    "Added {count} rolls to {loadNo}",
)
LOAD_PLAN_REMOVED_SUMMARY = "Took {rollNo} off the plan of {loadNo}"
LOAD_SCAN_REMOVED_SUMMARY = "Took {rollNo} off the truck on {loadNo}: {reason}"
LOAD_IDLE_REASON = "No scans or changes for {hours} hours"
# Lists the idle job abandons per run (the rest wait for the next run).
LOAD_ABANDON_BATCH = 100
