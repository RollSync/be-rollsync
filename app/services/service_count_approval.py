# Approving a closed stock check: each difference gets its fix (the one sent,
# or the suggested one), and every fix is made in one transaction through
# RollStateMachine with the count named on the movement. A missing roll's hold
# is released first. Rolls that moved since the count closed must take
# "no change".

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import ACTION_COUNT_APPROVE, ACTION_ROLL_LOCATE, AuditEntity
from app.constants.const_counts import (
    COUNT_APPROVED_SUMMARY,
    COUNT_DECISION_LABELS,
    COUNT_DECISION_NOT_ALLOWED,
    COUNT_LOCATED_SUMMARY,
    COUNT_MOVE_REASON,
    COUNT_MOVED_MORE,
    COUNT_MOVED_NAMED,
    COUNT_NOT_CLOSED,
    COUNT_NOT_FOUND,
    COUNT_RESULT_LABELS,
    COUNT_RESULT_UNKNOWN,
    COUNT_ROLL_MOVED,
    CountDecision,
    CountResult,
    CountStatus,
)
from app.constants.const_holds import HoldCloseReason, HoldItemRelease
from app.constants.const_rolls import MovementType, RollStatus
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import ConflictError, ResourceNotFound, ValidationError
from app.models.model_counts import StockCount, StockCountResult
from app.models.model_inwards import Roll
from app.pkg.utils.text import pluralOf
from app.pkg.utils.time import nowUtc
from app.repositories.repo_count_results import CountResultRepositoryInf
from app.repositories.repo_counts import CountRepositoryInf
from app.repositories.repo_holds import HoldRepositoryInf
from app.repositories.repo_rolls import RollRepositoryInf
from app.schemas.schema_counts import CountApproveIn, CountDetailOut
from app.services.service_audit import AuditEntry, AuditServiceInf, changedFields
from app.services.service_count_views import choicesOf
from app.services.service_counts import CountChange, CountServiceInf
from app.services.service_hold_moves import HandOver, HoldRollMover
from app.services.service_hold_notices import HoldNoticesInf
from app.services.service_roll_state import RollMove, RollStateMachine

# The moves each fix makes, in order (a roll on hold is released first where
# the fix needs an available roll).
FIX_MOVES = {
    CountDecision.MARK_MISSING: (MovementType.MARK_MISSING,),
    CountDecision.WRITE_OFF: (MovementType.WRITE_OFF,),
}


class CountApprovalServiceInf(ABC):
    @abstractmethod
    async def approve(
        self, context: AuthContext, change: CountChange[CountApproveIn]
    ) -> CountDetailOut: ...


@dataclass(frozen=True)
class CountApprovalServiceDependencies:
    session: AsyncSession
    counts: CountRepositoryInf
    variance: CountResultRepositoryInf
    holds: HoldRepositoryInf
    rolls: RollRepositoryInf
    mover: HoldRollMover
    notices: HoldNoticesInf
    machine: RollStateMachine
    reads: CountServiceInf
    audit: AuditServiceInf


# A row and the fix it takes.
@dataclass(frozen=True)
class Fix:
    row: StockCountResult
    decision: CountDecision
    note: str | None


# An approval in progress: who, the count, and each changing roll (locked)
# with the hold it is in (roll id -> hold id).
@dataclass(frozen=True)
class Approval:
    context: AuthContext
    count: StockCount
    rolls: dict[int, Roll]
    holdOf: dict[int, int]


class CountApprovalService(CountApprovalServiceInf):
    def __init__(self, deps: CountApprovalServiceDependencies) -> None:
        self.session = deps.session
        self.counts = deps.counts
        self.variance = deps.variance
        self.holds = deps.holds
        self.rolls = deps.rolls
        self.mover = deps.mover
        self.notices = deps.notices
        self.machine = deps.machine
        self.reads = deps.reads
        self.audit = deps.audit

    # Lock order: the count, the holds of rolls that change, then the rolls.
    # Raises ResourceNotFound, ConflictError and ValidationError (the count
    # isn't closed, rows not in it, a fix that doesn't fit its row, rolls that
    # moved since the count closed without "no change").
    async def approve(
        self, context: AuthContext, change: CountChange[CountApproveIn]
    ) -> CountDetailOut:
        async with transaction(self.session):
            count = await self.counts.get(change.countId, forUpdate=True)
            if count is None:
                raise ResourceNotFound(COUNT_NOT_FOUND)
            if count.status != CountStatus.CLOSED:
                raise ValidationError(COUNT_NOT_CLOSED)
            ConflictError.ensureCurrent(count.version, change.body.version)
            fixes = await self.fixesOf(await self.variance.toDecide(count.id), change.body)
            changing = [fix for fix in fixes if fix.decision != CountDecision.NO_CHANGE]
            approval = await self.lockRolls(context, count, changing)
            for fix in changing:
                await self.apply(approval, fix)
            for fix in fixes:
                fix.row.decision = fix.decision
                fix.row.decidedBy = context.userId
                fix.row.decidedAt = func.now()
                fix.row.note = fix.note
            count.status = CountStatus.APPROVED
            count.approvedAt = func.now()
            count.approvedBy = context.userId
            count.version += 1
            await self.record(approval, len(changing))
        return await self.reads.getCount(context, change.countId)

    # Each row to decide with the fix sent for it, else the suggested one.
    # Raises ValidationError (rows not in the count, a fix that doesn't fit).
    async def fixesOf(self, rows: Sequence[StockCountResult], body: CountApproveIn) -> list[Fix]:
        byId = {row.id: row for row in rows}
        strangers = [item for item in body.decisions if item.resultId not in byId]
        if strangers:
            reason = pluralOf(len(strangers), COUNT_RESULT_UNKNOWN)
            raise ValidationError.ofField("decisions", reason)
        chosen = {item.resultId: item for item in body.decisions}
        fixes = []
        for row in rows:
            item = chosen.get(row.id)
            choices = choicesOf(row)
            decision = item.decision if item else choices[0]
            if decision not in choices:
                raise ValidationError.ofField("decisions", await self.misfitOf(row, decision))
            fixes.append(Fix(row=row, decision=decision, note=item.note if item else None))
        return fixes

    # "R-000123: Restore to available doesn't fit unexpected".
    async def misfitOf(self, row: StockCountResult, decision: CountDecision) -> str:
        roll = await self.rolls.get(row.rollId) if row.rollId is not None else None
        return COUNT_DECISION_NOT_ALLOWED.format(
            rollNo=roll.rollNo if roll else row.codeKey,
            decision=COUNT_DECISION_LABELS[decision],
            result=COUNT_RESULT_LABELS[CountResult(row.result)].lower(),
        )

    # The rolls that change, locked after their holds; each must still be as
    # it was when the count closed.
    async def lockRolls(
        self, context: AuthContext, count: StockCount, changing: Sequence[Fix]
    ) -> Approval:
        rollIds = sorted({fix.row.rollId for fix in changing if fix.row.rollId is not None})
        holders = await self.holds.holders(rollIds) if rollIds else {}
        await self.mover.lockHolds(holder.holdId for holder in holders.values())
        rolls = {roll.id: roll for roll in await self.rolls.lockMany(rollIds)} if rollIds else {}
        moved = [
            rolls[fix.row.rollId].rollNo
            for fix in changing
            if fix.row.rollId in rolls and rolls[fix.row.rollId].status != fix.row.statusAtClose
        ]
        if moved:
            named = ", ".join(moved[:COUNT_MOVED_NAMED])
            if len(moved) > COUNT_MOVED_NAMED:
                named = COUNT_MOVED_MORE.format(rolls=named, more=len(moved) - COUNT_MOVED_NAMED)
            raise ValidationError(pluralOf(len(moved), COUNT_ROLL_MOVED, rolls=named))
        holdOf = {rollId: holder.holdId for rollId, holder in holders.items()}
        return Approval(context=context, count=count, rolls=rolls, holdOf=holdOf)

    async def apply(self, approval: Approval, fix: Fix) -> None:
        roll = approval.rolls[fix.row.rollId] if fix.row.rollId is not None else None
        if roll is None:
            return
        if fix.decision == CountDecision.UPDATE_LOCATION:
            await self.locate(approval, roll, fix.row.scannedLocation)
            return
        moves: tuple[MovementType, ...] = FIX_MOVES.get(fix.decision) or (restoreMoveOf(roll),)
        holdId = approval.holdOf.get(roll.id)
        if holdId is not None and fix.decision == CountDecision.WRITE_OFF:
            moves = (MovementType.RELEASE, *moves)
        movements = [self.machine.move(roll, self.moveOf(approval, mt, holdId)) for mt in moves]
        roll.version += 1
        await self.rolls.addMovements(movements)
        if holdId is not None:
            handOver = HandOver(
                holdOf={roll.id: holdId},
                at=nowUtc(),
                itemReason=HoldItemRelease.MISSING,
                closeReason=HoldCloseReason.RELEASED,
            )
            for hold in await self.mover.handOver(handOver):
                await self.notices.settled(hold.id, handOver.at)

    def moveOf(self, approval: Approval, moveType: MovementType, holdId: int | None) -> RollMove:
        return RollMove(
            type=moveType,
            userId=approval.context.userId,
            reason=COUNT_MOVE_REASON.format(countNo=approval.count.countNo),
            holdId=holdId,
            countId=approval.count.id,
        )

    # The roll's bay becomes the one it was counted in (its history shows it).
    async def locate(self, approval: Approval, roll: Roll, location: str | None) -> None:
        before = roll.locationCode
        roll.locationCode = location
        roll.version += 1
        summary = COUNT_LOCATED_SUMMARY.format(
            rollNo=roll.rollNo, location=location, countNo=approval.count.countNo
        )
        entry = AuditEntry(
            action=ACTION_ROLL_LOCATE,
            entityType=AuditEntity.ROLL,
            entityId=roll.id,
            summary=summary,
            changes=changedFields({"locationCode": before}, {"locationCode": location}),
            reason=COUNT_MOVE_REASON.format(countNo=approval.count.countNo),
        )
        await self.audit.record(approval.context.actor(), entry)

    async def record(self, approval: Approval, changed: int) -> None:
        count = approval.count
        entry = AuditEntry(
            action=ACTION_COUNT_APPROVE,
            entityType=AuditEntity.COUNT,
            entityId=count.id,
            summary=COUNT_APPROVED_SUMMARY.format(countNo=count.countNo, changed=changed),
        )
        await self.audit.record(approval.context.actor(), entry)


# Restoring a written-off roll is a restore; a missing one is found.
def restoreMoveOf(roll: Roll) -> MovementType:
    return MovementType.FOUND if roll.status == RollStatus.MISSING else MovementType.RESTORE
