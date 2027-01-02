# The daily summary email (design 34): sent once a day at digest_time, to
# each user who has it on (admins by default).

from datetime import timedelta

# The job looks every few minutes; a digest not sent within the window after
# digest_time (the worker was down) waits for tomorrow.
DIGEST_INTERVAL_MINUTES = 5
DIGEST_WINDOW = timedelta(hours=1)
DIGEST_EVENT_KEY_FORMAT = "digest:{day}"
DIGEST_LIST_LIMIT = 10

SUBJECT_DIGEST = "RollSync daily summary · {day}"
DIGEST_SHORT_DAY_FORMAT = "%a %-d %b"
DIGEST_LONG_DAY_FORMAT = "%A, %-d %B %Y"
DIGEST_CLOCK_FORMAT = "%-I:%M %p"

DIGEST_GREETING = "Good morning, {name}."
DIGEST_HOLDS_ENDING = ("{count} hold ends today", "{count} holds end today")
DIGEST_NO_HOLDS_ENDING = "No holds end today"
DIGEST_LOW_SPECS = ("{count} spec is low on stock", "{count} specs are low on stock")
DIGEST_NO_LOW_SPECS = "nothing is low on stock"
DIGEST_HEADLINE = "{holds} and {low}."
DIGEST_ACTIVE_HOLDS = ("{count} active hold", "{count} active holds")
DIGEST_ROLLS = ("{count} roll", "{count} rolls")
DIGEST_SWAPS = ("{count} swap", "{count} swaps")
DIGEST_NO_SWAPS = "no swaps"
DIGEST_RECONS_OPEN = (
    "{count} inward has packing-list differences to decide.",
    "{count} inwards have packing-list differences to decide.",
)
DIGEST_NO_RECONS = "No open packing-list differences."
DIGEST_COUNTS_OPEN = ("{count} stock check is open.", "{count} stock checks are open.")
DIGEST_NO_COUNTS = "No stock checks open."
DIGEST_KG_FREE = "{kg} kg free"
DIGEST_ROLLS_FREE = "{rolls} free"
DIGEST_LEVEL_KG = "level {kg} kg"
DIGEST_LEVEL_ROLLS = "level {rolls}"
# Where each delivery's packing-list check stands (inwards.recon_status).
DIGEST_RECON_LABELS = {
    "none": "No packing list yet",
    "open": "Packing-list differences",
    "clear": "Packing list matched",
}
