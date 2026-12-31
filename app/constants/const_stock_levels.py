# Low-stock levels and their hourly check (design 35).

from enum import StrEnum


# Whether free stock is under a level's minimum right now.
class LevelState(StrEnum):
    LOW = "low"
    OK = "ok"


LEVEL_NEEDS_MINIMUM = "Give a minimum in kg, in rolls, or both"
LEVEL_EXISTS = "There is already a level for this spec"
LEVEL_NOT_FOUND = "Low-stock level not found"
# Field errors: a film or treatment that isn't in the master lists (or is no
# longer used).
LEVEL_UNKNOWN_FILM = "Not in the film list"
LEVEL_UNKNOWN_TREATMENT = "Not in the treatment list"

# Audit actions and summaries ({spec} reads "BOPP · 20 mic").
AUDIT_LEVEL_CREATE = "stock_level.create"
AUDIT_LEVEL_UPDATE = "stock_level.update"
AUDIT_LEVEL_DELETE = "stock_level.delete"
LEVEL_CREATED = "Added a low-stock level for {spec}"
LEVEL_UPDATED = "Changed the low-stock level for {spec}"
LEVEL_DELETED = "Removed the low-stock level for {spec}"

# Alert subject of a level: one open low-stock alert per level.
LEVEL_SUBJECT_PREFIX = "level:"
LEVEL_SUBJECT_KEY_FORMAT = LEVEL_SUBJECT_PREFIX + "{levelId}"
LOW_STOCK_EVENT_KEY_FORMAT = "low_stock:{alertId}"
SUBJECT_LOW_STOCK = "Low stock: {spec}"
