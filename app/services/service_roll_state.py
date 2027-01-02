# What may happen to a roll. RollStateMachine is the only code that changes a
# roll's status: it checks the move against ROLL_TRANSITIONS and returns the
# roll_movements row recording it. RollEditPolicy decides which fields a caller
# may edit in the roll's status, and whether they must say why. Roll details
# show the same answers (actions), so the screen never guesses the rules.

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from app.constants.const_inward import INWARD_FIELD_RULES, ROLL_NO_FIELD, InwardFieldRule
from app.constants.const_roll_edits import (
    CLOSED_STATUSES,
    FIELD_LOCKED_ON_HOLD,
    LABEL_PRINTED_NUMBER_LOCKED,
    MILL_ROLL_NO_FIELD,
    MILL_ROLL_NO_LABEL,
    NO_MILL_NUMBER,
    OWN_NUMBER_FIXED,
    ROLL_EDIT_FIELDS,
    SPEC_LOCKED_FIELDS,
    SPEC_LOCKED_NOTE,
    SPEC_LOCKED_STATUSES,
)
from app.constants.const_rolls import ROLL_TRANSITIONS, MovementType, RollNumberMode, RollStatus
from app.core.auth import AuthContext
from app.core.errors.domain import ValidationError
from app.core.permissions import Permission
from app.models.model_inwards import Roll, RollMovement


# A status move of one roll: its type, who made it (None = the system), why,
# the hold it is about (hold, release, expire, or the hold a dispatched roll
# left), the dispatch (dispatch, return) and the stock check whose approval
# made it.
@dataclass(frozen=True)
class RollMove:
    type: MovementType
    userId: int | None
    reason: str | None
    holdId: int | None = None
    dispatchId: int | None = None
    countId: int | None = None


# The fields a caller may change in a roll now, whether a reason is needed,
# why each other field can't be changed (field -> message), and the note the
# form shows when a hold locks the spec.
@dataclass(frozen=True)
class EditRules:
    fields: tuple[str, ...]
    reasonRequired: bool
    locked: Mapping[str, str]
    note: str | None = None


class RollStateMachine:
    def allows(self, moveType: MovementType, status: str) -> bool:
        return RollStatus(status) in ROLL_TRANSITIONS[moveType].fromStatuses

    # Move the roll to the status the move lands on and return its movement
    # row (not yet saved). Raises ValidationError when the roll's status
    # doesn't allow the move.
    def move(self, roll: Roll, move: RollMove) -> RollMovement:
        transition = ROLL_TRANSITIONS[move.type]
        if not self.allows(move.type, roll.status):
            raise ValidationError(transition.refusal, data={"status": roll.status})
        movement = RollMovement(
            rollId=roll.id,
            type=move.type.value,
            fromStatus=roll.status,
            toStatus=transition.toStatus.value,
            userId=move.userId,
            reason=move.reason,
            holdId=move.holdId,
            dispatchId=move.dispatchId,
            countId=move.countId,
        )
        roll.status = transition.toStatus.value
        return movement


class RollEditPolicy:
    def __init__(self, machine: RollStateMachine) -> None:
        self.machine = machine

    # What the caller may edit in this roll, or None when they may edit nothing:
    # rolls in stock need EDIT_ROLLS, dispatched or written-off ones
    # EDIT_CLOSED_ROLLS and a reason. A roll's own number is edited as its roll
    # no. (mill-numbered) or its mill no. (RollSync-numbered); a roll on hold
    # keeps its spec and number, and once its label is printed only an admin
    # may change the number on it (the barcode would stop finding the roll).
    def editRules(self, roll: Roll, context: AuthContext) -> EditRules | None:
        closed = roll.status in CLOSED_STATUSES
        if not context.can(Permission.EDIT_CLOSED_ROLLS if closed else Permission.EDIT_ROLLS):
            return None
        locked = dict([self.unusedNumberField(roll)])
        specLocked = roll.status in SPEC_LOCKED_STATUSES
        if specLocked:
            for field in SPEC_LOCKED_FIELDS:
                locked.setdefault(field, FIELD_LOCKED_ON_HOLD)
        labelLocked = labelCarriesNumber(roll) and not context.can(
            Permission.RENUMBER_LABELLED_ROLLS
        )
        if labelLocked:
            locked.setdefault(ROLL_NO_FIELD, LABEL_PRINTED_NUMBER_LOCKED)
        fields = tuple(field for field in ROLL_EDIT_FIELDS if field not in locked)
        note = SPEC_LOCKED_NOTE if specLocked else None
        return EditRules(
            fields=fields,
            reasonRequired=closed,
            locked=MappingProxyType(locked),
            note=note or (LABEL_PRINTED_NUMBER_LOCKED if labelLocked else None),
        )

    # The moves the caller may make on this roll now.
    def allowedMoves(self, roll: Roll, context: AuthContext) -> frozenset[MovementType]:
        return frozenset(
            moveType
            for moveType, permission in MOVE_PERMISSIONS.items()
            if context.can(permission) and self.machine.allows(moveType, roll.status)
        )

    # The number field this roll doesn't use, and why.
    def unusedNumberField(self, roll: Roll) -> tuple[str, str]:
        if roll.rollNoSource == RollNumberMode.OWN:
            return ROLL_NO_FIELD, OWN_NUMBER_FIXED
        return MILL_ROLL_NO_FIELD, NO_MILL_NUMBER


# The printed label shows the roll's current number (so changing the number
# would leave a barcode that finds nothing).
def labelCarriesNumber(roll: Roll) -> bool:
    return roll.labelRollNo is not None and roll.labelRollNo == roll.rollNo


# Who may make each move by hand (restoring undoes a write-off and marking a
# missing roll found undoes a loss, so both need the same). Expiry is the
# system's alone; rolls are marked missing by a count or a swap decision.
MOVE_PERMISSIONS = MappingProxyType(
    {
        MovementType.HOLD: Permission.MANAGE_HOLDS,
        MovementType.RELEASE: Permission.MANAGE_HOLDS,
        MovementType.WRITE_OFF: Permission.WRITE_OFF,
        MovementType.RESTORE: Permission.WRITE_OFF,
        MovementType.FOUND: Permission.WRITE_OFF,
    }
)


# The column rule a field is read by: a mill no. is read as a roll number.
def ruleOf(key: str) -> InwardFieldRule:
    return INWARD_FIELD_RULES[ROLL_NO_FIELD if key == MILL_ROLL_NO_FIELD else key]


def labelOf(key: str) -> str:
    return MILL_ROLL_NO_LABEL if key == MILL_ROLL_NO_FIELD else INWARD_FIELD_RULES[key].label
