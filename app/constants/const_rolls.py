# Rolls: where each one is (status) and the movements that change it
# (roll_movements.type). The allowed moves are in the migration's CHECK.

from enum import StrEnum


class RollStatus(StrEnum):
    AVAILABLE = "available"
    ON_HOLD = "on_hold"
    DISPATCHED = "dispatched"
    WRITTEN_OFF = "written_off"
    MISSING = "missing"


class MovementType(StrEnum):
    INWARD = "inward"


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
