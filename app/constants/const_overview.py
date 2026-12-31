# The Overview screen and its "needs attention" list (design 02).

from enum import StrEnum


# What an attention item is about; the screen picks the button and the page
# it opens from this.
class AttentionKind(StrEnum):
    DISPATCH_REVIEW = "dispatch_review"
    COUNT_WAITING = "count_waiting"
    RECON_OPEN = "recon_open"
    LOW_STOCK = "low_stock"
    INTEGRITY = "integrity"


# Holds ending within this many hours are listed under "Holds expiring soon".
OVERVIEW_HOLDS_AHEAD_HOURS = 48
# At most this many holds and recent dispatches are listed; each has a "View
# all" link to its own screen.
OVERVIEW_LIST_LIMIT = 5
# "Recent dispatches" covers today and this many days before it.
OVERVIEW_RECENT_DAYS = 1
# The attention list shows at most this many items (the total says how many
# there are).
ATTENTION_MAX_ITEMS = 20

# Titles and details of attention items. Counts are (singular, plural) pairs
# used through pluralOf.
ATTENTION_DISPATCH_TITLE = "{dispatchNo} needs review: {swaps}"
ATTENTION_SWAPS = ("{count} swap", "{count} swaps")
ATTENTION_DISPATCH_DETAIL = "{customer} · {rolls} · loaded by {loadedBy}"
ATTENTION_ROLLS = ("{count} roll", "{count} rolls")
ATTENTION_COUNT_TITLE = "Stock count {countNo} waiting for approval"
ATTENTION_COUNT_DETAIL = "{scope} · closed {closedAt}"
ATTENTION_RECON_TITLE = "{inwardNo} packing list: {differences}"
ATTENTION_DIFFERENCES = ("{count} open difference", "{count} open differences")
# The parts of a packing-list item's detail (supplier, invoice, received on).
ATTENTION_DETAIL_SEPARATOR = " · "
ATTENTION_LOW_TITLE = "Low stock: {spec}"
ATTENTION_LOW_KG = "{kg} kg free, level {level} kg"
ATTENTION_LOW_ROLLS = "{rolls} free, level {level}"
ATTENTION_INTEGRITY_TITLE = "Integrity check: {rolls} to look at"
ATTENTION_INTEGRITY_DETAIL = "Found by the hourly check · {issues}"
# How an attention item shows a date and a time ("17 Dec", "1:15 pm").
ATTENTION_DATE_FORMAT = "%-d %b"
ATTENTION_TIME_FORMAT = "%-I:%M %p"
