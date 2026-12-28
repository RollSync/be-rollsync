# A roll's history as roll details show it: its status moves and its edits
# (from the audit log), each with who made it.

from app.constants.const_roll_edits import ROLL_EDIT_FIELDS
from app.constants.const_rolls import RollEventKind
from app.repositories.repo_rolls import MovementRow
from app.schemas.schema_audit import AuditOut, FieldChangeOut
from app.schemas.schema_common import PersonOut
from app.schemas.schema_rolls import RollEventHoldOut, RollEventOut, RollFieldChangeOut
from app.services.service_roll_state import labelOf, ruleOf


def personOf(userId: int | None, fullName: str | None) -> PersonOut | None:
    if userId is None:
        return None
    return PersonOut(id=userId, fullName=fullName or "")


def eventOfMovement(row: MovementRow) -> RollEventOut:
    movement = row.movement
    return RollEventOut(
        at=movement.at,
        kind=RollEventKind(movement.type),
        toStatus=movement.toStatus,
        reason=movement.reason,
        summary=None,
        changes=None,
        by=personOf(movement.userId, row.userName),
        hold=eventHoldOf(row),
    )


def eventHoldOf(row: MovementRow) -> RollEventHoldOut | None:
    holdId = row.movement.holdId
    if holdId is None or row.holdNo is None:
        return None
    return RollEventHoldOut(id=holdId, holdNo=row.holdNo, customerName=row.customerName or "")


def eventOfEdit(entry: AuditOut) -> RollEventOut:
    return RollEventOut(
        at=entry.at,
        kind=RollEventKind.EDIT,
        toStatus=None,
        reason=entry.reason,
        summary=entry.summary,
        changes=changesOf(entry.changes or {}),
        by=entry.user,
        hold=None,
    )


# The recorded changes in form order, each with its label.
def changesOf(changes: dict[str, FieldChangeOut]) -> list[RollFieldChangeOut]:
    return [
        RollFieldChangeOut(
            field=key,
            label=labelOf(key),
            kind=ruleOf(key).kind,
            old=change.old,
            new=change.new,
        )
        for key in ROLL_EDIT_FIELDS
        if (change := changes.get(key)) is not None
    ]
