# Rolls: where each one is (status), the movements that change it
# (roll_movements.type, allowed moves in ROLL_TRANSITIONS; the migration's
# CHECK is the safety net), and how the roll list is filtered and sorted.

from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType


class RollStatus(StrEnum):
    AVAILABLE = "available"
    ON_HOLD = "on_hold"
    DISPATCHED = "dispatched"
    WRITTEN_OFF = "written_off"
    MISSING = "missing"


# How a status reads in a message ("Written off, not available").
ROLL_STATUS_LABELS = MappingProxyType(
    {
        RollStatus.AVAILABLE: "Available",
        RollStatus.ON_HOLD: "On hold",
        RollStatus.DISPATCHED: "Dispatched",
        RollStatus.WRITTEN_OFF: "Written off",
        RollStatus.MISSING: "Missing",
    }
)


class MovementType(StrEnum):
    INWARD = "inward"
    HOLD = "hold"
    RELEASE = "release"
    EXPIRE = "expire"
    DISPATCH = "dispatch"
    RETURN = "return"
    WRITE_OFF = "write_off"
    RESTORE = "restore"
    MARK_MISSING = "mark_missing"
    FOUND = "found"


# Who numbered a roll: the mill (its printed number) or RollSync ("RS 000123").
class RollNumberMode(StrEnum):
    MILL = "mill"
    OWN = "own"


# What a mill weight means: the film only (net) or the film and its core (gross).
class WeightBasis(StrEnum):
    NET = "net"
    GROSS = "gross"


# Where a scale weight was taken.
class WeighStage(StrEnum):
    RECEIPT = "receipt"
    PACKING = "packing"


# A status move: the statuses a roll may leave from, where it lands, and what
# to say when the roll is somewhere else.
@dataclass(frozen=True)
class Transition:
    fromStatuses: frozenset[RollStatus]
    toStatus: RollStatus
    refusal: str


ROLL_TRANSITIONS = MappingProxyType(
    {
        MovementType.HOLD: Transition(
            frozenset({RollStatus.AVAILABLE}),
            RollStatus.ON_HOLD,
            "Only an available roll can be held",
        ),
        MovementType.RELEASE: Transition(
            frozenset({RollStatus.ON_HOLD}),
            RollStatus.AVAILABLE,
            "Only a roll on hold can be released",
        ),
        MovementType.EXPIRE: Transition(
            frozenset({RollStatus.ON_HOLD}),
            RollStatus.AVAILABLE,
            "Only a roll on hold can be released",
        ),
        MovementType.DISPATCH: Transition(
            frozenset({RollStatus.AVAILABLE, RollStatus.ON_HOLD}),
            RollStatus.DISPATCHED,
            "Only an available roll or one on hold can be dispatched",
        ),
        MovementType.RETURN: Transition(
            frozenset({RollStatus.DISPATCHED}),
            RollStatus.AVAILABLE,
            "Only a dispatched roll can come back",
        ),
        MovementType.WRITE_OFF: Transition(
            frozenset({RollStatus.AVAILABLE, RollStatus.MISSING}),
            RollStatus.WRITTEN_OFF,
            "Only an available or missing roll can be written off",
        ),
        MovementType.RESTORE: Transition(
            frozenset({RollStatus.WRITTEN_OFF}),
            RollStatus.AVAILABLE,
            "Only a written-off roll can be restored",
        ),
        MovementType.MARK_MISSING: Transition(
            frozenset({RollStatus.AVAILABLE, RollStatus.ON_HOLD}),
            RollStatus.MISSING,
            "Only an available roll or one on hold can be marked missing",
        ),
        MovementType.FOUND: Transition(
            frozenset({RollStatus.MISSING}),
            RollStatus.AVAILABLE,
            "Only a missing roll can be marked found",
        ),
    }
)


# The Inventory tabs: stock we hold (available or on hold), or one status.
class RollTab(StrEnum):
    IN_STOCK = "in_stock"
    AVAILABLE = "available"
    ON_HOLD = "on_hold"
    DISPATCHED = "dispatched"
    WRITTEN_OFF = "written_off"
    MISSING = "missing"


ROLL_TAB_STATUSES = MappingProxyType(
    {
        RollTab.IN_STOCK: frozenset({RollStatus.AVAILABLE, RollStatus.ON_HOLD}),
        RollTab.AVAILABLE: frozenset({RollStatus.AVAILABLE}),
        RollTab.ON_HOLD: frozenset({RollStatus.ON_HOLD}),
        RollTab.DISPATCHED: frozenset({RollStatus.DISPATCHED}),
        RollTab.WRITTEN_OFF: frozenset({RollStatus.WRITTEN_OFF}),
        RollTab.MISSING: frozenset({RollStatus.MISSING}),
    }
)


# How the roll list can be sorted (each also by id, so pages never overlap).
class RollSort(StrEnum):
    RECEIVED_ON = "receivedOn"
    ROLL_NO = "rollNo"
    MILL_WEIGHT = "millWeightKg"
    MICRON = "micron"
    WIDTH = "widthMm"


class SortOrder(StrEnum):
    ASC = "asc"
    DESC = "desc"


# What a roll's history shows: its status moves, and field edits (audit log).
class RollEventKind(StrEnum):
    INWARD = "inward"
    HOLD = "hold"
    RELEASE = "release"
    EXPIRE = "expire"
    DISPATCH = "dispatch"
    RETURN = "return"
    WRITE_OFF = "write_off"
    RESTORE = "restore"
    MARK_MISSING = "mark_missing"
    FOUND = "found"
    EDIT = "edit"


# A roll's history shows at most this many entries (the audit log has the rest).
ROLL_HISTORY_LIMIT = 100
# A scanned or typed number matches at most this many rolls (mill numbers repeat
# across suppliers).
ROLL_LOOKUP_LIMIT = 10
# Values one list filter may take at once, and the longest search text.
ROLL_FILTER_MAX_VALUES = 50
ROLL_SEARCH_MAX_LENGTH = 60
# Each filter dropdown lists at most this many values.
ROLL_FILTER_OPTIONS_LIMIT = 500
# In a list filter, this value stands for "none" (no treatment, no location).
FILTER_NONE_VALUE = ""

ROLL_NOT_FOUND = "Roll not found"
ROLL_NUMBER_NOT_FOUND = "No roll has this number"
EXPORT_TOO_MANY_ROWS = (
    "{count} rolls match, more than a download can hold ({maxRows}). Narrow the filters"
)
