# Holds: rolls reserved for a customer until an expiry (or none, set by an
# admin). The list's tabs and sort, the limits of one hold, and what the API
# says when a hold or a roll in it can't be changed.

from enum import StrEnum
from types import MappingProxyType

from app.constants.const_customers import CustomerMessages


class HoldStatus(StrEnum):
    ACTIVE = "active"
    CLOSED = "closed"


# Why a hold closed: every roll released by hand, or the hold expired.
class HoldCloseReason(StrEnum):
    RELEASED = "released"
    EXPIRED = "expired"
    DISPATCHED = "dispatched"


# Why a roll left a hold (hold_items.release_reason).
class HoldItemRelease(StrEnum):
    RELEASED = "released"
    EXPIRED = "expired"
    DISPATCHED = "dispatched"
    # an admin confirmed a swap: another roll went in its place
    SWAPPED = "swapped"
    # marked missing (a swap decision or a stock count)
    MISSING = "missing"


# The Holds tabs: every active hold, active holds ending before midnight
# (business time zone), and closed holds.
class HoldTab(StrEnum):
    ACTIVE = "active"
    ENDING_TODAY = "ending_today"
    CLOSED = "closed"


class HoldSort(StrEnum):
    EXPIRES_AT = "expiresAt"
    CREATED_AT = "createdAt"


# Rolls one hold (or one request) may hold at once, and the longest search.
HOLD_MAX_ROLLS = 500
HOLD_SEARCH_MAX_LENGTH = 60
# The latest expiry a staff member may set is now + hold_default_days; this
# much more is allowed for the time between reading the rules and saving.
HOLD_EXPIRY_GRACE_MINUTES = 5
# Rolls that left a hold listed on its details, newest first (a full hold
# released at once fits).
HOLD_RELEASES_LIMIT = HOLD_MAX_ROLLS
# Holds the expiry job ends per transaction, and holds it warns about per run.
HOLD_EXPIRE_BATCH = 50
HOLD_WARN_BATCH = 200
# Each holds filter dropdown lists at most this many values.
HOLD_FILTER_OPTIONS_LIMIT = 500
# The hold numbers' prefix (the database makes "H-000123").
HOLD_NO_PREFIX = "H-"

HOLD_NOT_FOUND = "Hold not found"
HOLD_CLOSED = "This hold is closed"
HOLD_EXPIRED = "This hold has expired and is being released"
HOLD_TARGET_IN_PAST = "Choose today or a later date"
HOLD_CUSTOMER = CustomerMessages(
    notFound="Customer not found",
    inactive="This customer is inactive, so rolls can't be held for them",
)
HOLD_EXPIRY_IN_PAST = "Choose a time in the future"
HOLD_EXPIRY_TOO_LATE = "Only an admin can hold for longer than {days} days"
HOLD_EXPIRY_REQUIRED = "Only an admin can hold without an expiry"
HOLD_EXPIRY_ADMIN_ONLY = "Only an admin can change when a hold ends"
# Messages by count are (one, several): see pkg/utils/text.pluralOf.
HOLD_ROLLS_REFUSED = ("1 of these rolls can't be held", "{count} of these rolls can't be held")
HOLD_ROLLS_NOT_IN_HOLD = (
    "1 of these rolls isn't in this hold",
    "{count} of these rolls aren't in this hold",
)
HOLD_TOO_MANY_ROLLS = "A hold can have at most {maxRolls} rolls"
# Why one roll can't be held (data.rolls[].reason).
ROLL_NOT_FOUND_FOR_HOLD = "Roll not found"
ROLL_HELD_FOR = "On hold for {customer} ({holdNo})"
ROLL_ALREADY_IN_HOLD = "Already in this hold"
ROLL_NOT_AVAILABLE = "{status}, not available"

# The audit and history summaries.
HOLD_CREATED_SUMMARY = (
    "Held 1 roll for {customer} ({holdNo})",
    "Held {count} rolls for {customer} ({holdNo})",
)
HOLD_ROLLS_ADDED_SUMMARY = (
    "Added 1 roll to {holdNo} for {customer}",
    "Added {count} rolls to {holdNo} for {customer}",
)
HOLD_RELEASED_SUMMARY = (
    "Released 1 roll from {holdNo} for {customer}: {reason}",
    "Released {count} rolls from {holdNo} for {customer}: {reason}",
)
HOLD_UPDATED_SUMMARY = "Changed {holdNo} for {customer}: {fields}"
HOLD_EXPIRED_SUMMARY = (
    "{holdNo} for {customer} expired; 1 roll went back to stock",
    "{holdNo} for {customer} expired; {count} rolls went back to stock",
)
# The reason recorded on each roll's movement when a hold expires.
HOLD_EXPIRED_REASON = "The hold expired"
# The hold fields whose old and new values go into an audit entry, with the
# names its summary uses.
HOLD_AUDITED_FIELDS = MappingProxyType(
    {"expiresAt": "expiry", "targetDispatchDate": "target dispatch date", "notes": "notes"}
)
