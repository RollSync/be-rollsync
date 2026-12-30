# The roll state machine (which status moves are allowed) and the edit policy
# (what each role may change in a roll, by its status and numbering).

import pytest

from app.constants.const_auth import MfaMode
from app.constants.const_roll_edits import SPEC_LOCKED_NOTE
from app.constants.const_rolls import ROLL_TRANSITIONS, MovementType, RollNumberMode, RollStatus
from app.core.auth import AuthContext, SessionStage
from app.core.errors.domain import ValidationError
from app.core.permissions import Role
from app.models.model_inwards import Roll
from app.services.service_roll_state import (
    MOVE_PERMISSIONS,
    RollEditPolicy,
    RollMove,
    RollStateMachine,
)

MACHINE = RollStateMachine()
POLICY = RollEditPolicy(MACHINE)
SPEC = {"rollNo", "millRollNo", "film", "treatment", "micron", "widthMm"}


def rollIn(status: RollStatus, source: RollNumberMode = RollNumberMode.MILL) -> Roll:
    return Roll(id=7, status=status.value, rollNoSource=source.value)


def contextFor(role: Role) -> AuthContext:
    return AuthContext(
        sessionId=1,
        userId=3,
        email="a@example.com",
        fullName="A",
        role=role,
        stage=SessionStage.FULL,
        mfaEnabled=False,
        mfaVerifiedAt=None,
        ip=None,
        mfaMode=MfaMode.ADMINS,
    )


@pytest.mark.parametrize(
    ("moveType", "fromStatus", "toStatus"),
    [
        (MovementType.WRITE_OFF, RollStatus.AVAILABLE, RollStatus.WRITTEN_OFF),
        (MovementType.WRITE_OFF, RollStatus.MISSING, RollStatus.WRITTEN_OFF),
        (MovementType.RESTORE, RollStatus.WRITTEN_OFF, RollStatus.AVAILABLE),
    ],
)
def testAnAllowedMoveChangesTheStatusAndIsRecorded(
    moveType: MovementType, fromStatus: RollStatus, toStatus: RollStatus
) -> None:
    roll = rollIn(fromStatus)
    movement = MACHINE.move(roll, RollMove(type=moveType, userId=3, reason="Torn"))
    assert roll.status == toStatus.value
    assert (movement.rollId, movement.type, movement.fromStatus, movement.toStatus) == (
        7,
        moveType.value,
        fromStatus.value,
        toStatus.value,
    )
    assert (movement.userId, movement.reason) == (3, "Torn")


@pytest.mark.parametrize(
    ("moveType", "status"),
    [
        (MovementType.WRITE_OFF, RollStatus.ON_HOLD),
        (MovementType.WRITE_OFF, RollStatus.DISPATCHED),
        (MovementType.WRITE_OFF, RollStatus.WRITTEN_OFF),
        (MovementType.RESTORE, RollStatus.AVAILABLE),
        (MovementType.RESTORE, RollStatus.DISPATCHED),
    ],
)
def testAMoveTheStatusDoesNotAllowIsRefusedAndChangesNothing(
    moveType: MovementType, status: RollStatus
) -> None:
    roll = rollIn(status)
    with pytest.raises(ValidationError) as caught:
        MACHINE.move(roll, RollMove(type=moveType, userId=3, reason=None))
    assert caught.value.data == {"status": status.value}
    assert roll.status == status.value


def testEveryMoveMadeByHandHasATransition() -> None:
    assert set(MOVE_PERMISSIONS) <= set(ROLL_TRANSITIONS)


def testStaffEditARollInStockByItsOwnNumberField() -> None:
    mill = POLICY.editRules(rollIn(RollStatus.AVAILABLE), contextFor(Role.STAFF))
    assert mill is not None
    assert "rollNo" in mill.fields and "millRollNo" not in mill.fields
    assert set(mill.locked) == {"millRollNo"}
    assert mill.reasonRequired is False
    own = POLICY.editRules(rollIn(RollStatus.AVAILABLE, RollNumberMode.OWN), contextFor(Role.STAFF))
    assert own is not None
    assert "millRollNo" in own.fields and "rollNo" not in own.fields


def testARollOnHoldKeepsItsSpec() -> None:
    rules = POLICY.editRules(rollIn(RollStatus.ON_HOLD), contextFor(Role.STAFF))
    assert rules is not None
    assert SPEC.isdisjoint(rules.fields)
    assert {"locationCode", "scaleWeightKg", "remarks"} <= set(rules.fields)
    assert set(rules.locked) == SPEC
    assert rules.note == SPEC_LOCKED_NOTE
    available = POLICY.editRules(rollIn(RollStatus.AVAILABLE), contextFor(Role.STAFF))
    assert available is not None
    assert available.note is None


@pytest.mark.parametrize("status", [RollStatus.DISPATCHED, RollStatus.WRITTEN_OFF])
def testClosedRollsAreForAdminsWithAReason(status: RollStatus) -> None:
    assert POLICY.editRules(rollIn(status), contextFor(Role.STAFF)) is None
    rules = POLICY.editRules(rollIn(status), contextFor(Role.ADMIN))
    assert rules is not None
    assert rules.reasonRequired is True
    assert "film" in rules.fields


def testViewersEditNothingAndMoveNothing() -> None:
    viewer = contextFor(Role.VIEWER)
    assert POLICY.editRules(rollIn(RollStatus.AVAILABLE), viewer) is None
    assert POLICY.allowedMoves(rollIn(RollStatus.AVAILABLE), viewer) == frozenset()


def testMovesFollowBothPermissionAndStatus() -> None:
    admin, staff = contextFor(Role.ADMIN), contextFor(Role.STAFF)
    available, onHold = rollIn(RollStatus.AVAILABLE), rollIn(RollStatus.ON_HOLD)
    assert POLICY.allowedMoves(available, admin) == {MovementType.WRITE_OFF, MovementType.HOLD}
    assert POLICY.allowedMoves(rollIn(RollStatus.WRITTEN_OFF), admin) == {MovementType.RESTORE}
    assert POLICY.allowedMoves(onHold, admin) == {MovementType.RELEASE}
    assert POLICY.allowedMoves(available, staff) == {MovementType.HOLD}
    assert POLICY.allowedMoves(onHold, staff) == {MovementType.RELEASE}
