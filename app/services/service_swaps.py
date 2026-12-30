# Swap review: an admin decides what really happened to a swap's held roll.
# confirm: it goes back to stock; both_went: it joins the dispatch; investigate:
# it becomes missing. The dispatch stops needing review once every swap on it
# is decided.

from abc import ABC, abstractmethod
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import ACTION_SWAP_RESOLVE, AuditEntity
from app.constants.const_dispatch import (
    DISPATCH_ALREADY_CANCELLED,
    DISPATCH_NOT_FOUND,
    SWAP_ACTIONS,
    SWAP_ALREADY_RESOLVED,
    SWAP_HELD_ROLL_MOVED,
    SWAP_MOVE_REASON,
    SWAP_NOT_FOUND,
    SWAP_RESOLVED_SUMMARIES,
    DispatchStatus,
    SwapResolution,
)
from app.constants.const_holds import HoldCloseReason, HoldItemRelease
from app.constants.const_rolls import ROLL_STATUS_LABELS, MovementType, RollStatus
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import ConflictError, ResourceNotFound, ValidationError
from app.models.model_dispatch import Dispatch, DispatchItem, DispatchSwap
from app.models.model_inwards import Roll
from app.pkg.utils.time import nowUtc
from app.repositories.repo_dispatch import DispatchRepositoryInf
from app.repositories.repo_dispatch_rolls import DispatchRollRepositoryInf
from app.repositories.repo_holds import HolderRow, HoldRepositoryInf
from app.repositories.repo_rolls import RollRepositoryInf
from app.repositories.repo_swaps import SwapRepositoryInf
from app.schemas.schema_dispatch import DispatchDetailOut, SwapResolveIn
from app.services.service_audit import AuditEntry, AuditServiceInf, changedFields
from app.services.service_dispatch_check import DispatchCandidates, DispatchChecker, DispatchScope
from app.services.service_dispatches import DispatchServiceInf
from app.services.service_hold_moves import HandOver, HoldRollMover
from app.services.service_hold_notices import HoldNoticesInf
from app.services.service_roll_state import RollMove, RollStateMachine
from app.services.service_roll_weights import saleKgOf


# A decision about one swap of a dispatch.
@dataclass(frozen=True)
class SwapDecision:
    dispatchId: int
    swapId: int
    body: SwapResolveIn


class SwapReviewServiceInf(ABC):
    @abstractmethod
    async def resolve(self, context: AuthContext, decision: SwapDecision) -> DispatchDetailOut: ...


@dataclass(frozen=True)
class SwapReviewServiceDependencies:
    session: AsyncSession
    dispatches: DispatchRepositoryInf
    dispatchRolls: DispatchRollRepositoryInf
    swaps: SwapRepositoryInf
    holds: HoldRepositoryInf
    rolls: RollRepositoryInf
    checker: DispatchChecker
    mover: HoldRollMover
    notices: HoldNoticesInf
    machine: RollStateMachine
    reads: DispatchServiceInf
    audit: AuditServiceInf


# The swap being decided, with its dispatch, its held roll (locked) and the
# hold that roll is in now (None: not held).
@dataclass(frozen=True)
class SwapCase:
    context: AuthContext
    dispatch: Dispatch
    swap: DispatchSwap
    roll: Roll
    holder: HolderRow | None


class SwapReviewService(SwapReviewServiceInf):
    def __init__(self, deps: SwapReviewServiceDependencies) -> None:
        self.session = deps.session
        self.dispatches = deps.dispatches
        self.dispatchRolls = deps.dispatchRolls
        self.swaps = deps.swaps
        self.holds = deps.holds
        self.rolls = deps.rolls
        self.checker = deps.checker
        self.mover = deps.mover
        self.notices = deps.notices
        self.machine = deps.machine
        self.reads = deps.reads
        self.audit = deps.audit

    # Lock order: the dispatch, the held roll's hold, then the roll. Raises
    # ResourceNotFound, ValidationError (already decided, cancelled dispatch,
    # a held roll that moved so the decision can't be made), RollsUnavailable
    # and ConflictError (the roll's hold changed in between).
    async def resolve(self, context: AuthContext, decision: SwapDecision) -> DispatchDetailOut:
        async with transaction(self.session):
            case = await self.openCase(context, decision)
            before = case.roll.status
            await self.applyResolution(case, decision.body.resolution)
            swap = case.swap
            swap.resolution = decision.body.resolution
            swap.resolutionNote = decision.body.note
            swap.resolvedBy = context.userId
            swap.resolvedAt = nowUtc()
            await self.session.flush()
            case.dispatch.needsReview = await self.swaps.openCount(case.dispatch.id) > 0
            await self.record(case, decision, before)
        return await self.reads.getDispatch(context, decision.dispatchId)

    async def openCase(self, context: AuthContext, decision: SwapDecision) -> SwapCase:
        dispatch = await self.dispatches.get(decision.dispatchId, forUpdate=True)
        if dispatch is None:
            raise ResourceNotFound(DISPATCH_NOT_FOUND)
        swap = await self.swaps.get(decision.swapId, forUpdate=True)
        if swap is None or swap.dispatchId != dispatch.id:
            raise ResourceNotFound(SWAP_NOT_FOUND)
        if swap.resolution is not None:
            raise ValidationError(SWAP_ALREADY_RESOLVED)
        if dispatch.status != DispatchStatus.COMPLETED:
            raise ValidationError(DISPATCH_ALREADY_CANCELLED)
        holder = (await self.holds.holders([swap.heldRollId])).get(swap.heldRollId)
        if holder is not None:
            await self.mover.lockHolds([holder.holdId])
        roll = (await self.rolls.lockMany([swap.heldRollId]))[0]
        locked = (await self.holds.holders([swap.heldRollId])).get(swap.heldRollId)
        if (locked.holdId if locked else None) != (holder.holdId if holder else None):
            raise ConflictError()
        return SwapCase(context, dispatch, swap, roll, holder)

    # confirm: a held roll is released (a roll no longer held stays as it
    # is); both_went: the roll joins the dispatch; investigate: it is missing.
    async def applyResolution(self, case: SwapCase, resolution: SwapResolution) -> None:
        if resolution == SwapResolution.CONFIRM:
            if case.holder is not None:
                await self.moveHeldRoll(case, MovementType.RELEASE, HoldItemRelease.SWAPPED)
            return
        move = (
            MovementType.DISPATCH
            if resolution == SwapResolution.BOTH_WENT
            else (MovementType.MARK_MISSING)
        )
        if not self.machine.allows(move, case.roll.status):
            raise ValidationError(
                SWAP_HELD_ROLL_MOVED.format(
                    rollNo=case.roll.rollNo,
                    status=ROLL_STATUS_LABELS[RollStatus(case.roll.status)].lower(),
                    action=SWAP_ACTIONS[resolution],
                )
            )
        if resolution == SwapResolution.BOTH_WENT:
            await self.addToDispatch(case)
            return
        await self.moveHeldRoll(case, MovementType.MARK_MISSING, HoldItemRelease.MISSING)

    # The roll goes out on this dispatch at its sale weight, if nothing
    # (another customer's hold, another truck) stops it.
    async def addToDispatch(self, case: SwapCase) -> None:
        roll, dispatch = case.roll, case.dispatch
        candidates = DispatchCandidates(
            rollIds=[roll.id],
            rolls=[roll],
            holders={roll.id: case.holder} if case.holder else {},
            loadsOf=await self.dispatchRolls.onLoads([roll.id], dispatch.loadId),
        )
        scope = DispatchScope(
            customerId=dispatch.customerId, canOverride=False, overrideReason=None
        )
        self.checker.ensureDispatchable(candidates, scope)
        holdId = case.holder.holdId if case.holder else None
        await self.dispatches.addItems(
            [
                DispatchItem(
                    dispatchId=dispatch.id,
                    rollId=roll.id,
                    weightKg=saleKgOf(roll),
                    fromHoldId=holdId,
                )
            ]
        )
        await self.moveHeldRoll(case, MovementType.DISPATCH, HoldItemRelease.DISPATCHED)

    # Move the held roll (naming its hold and this dispatch); a held roll
    # leaves its hold, and a hold left empty closes.
    async def moveHeldRoll(
        self, case: SwapCase, moveType: MovementType, itemReason: HoldItemRelease
    ) -> None:
        holdId = case.holder.holdId if case.holder else None
        move = RollMove(
            type=moveType,
            userId=case.context.userId,
            reason=SWAP_MOVE_REASON.format(dispatchNo=case.dispatch.dispatchNo),
            holdId=holdId,
            dispatchId=case.dispatch.id if moveType == MovementType.DISPATCH else None,
        )
        movement = self.machine.move(case.roll, move)
        case.roll.version += 1
        await self.rolls.addMovements([movement])
        if holdId is None:
            return
        now = nowUtc()
        closeReason = (
            HoldCloseReason.DISPATCHED
            if itemReason == HoldItemRelease.DISPATCHED
            else HoldCloseReason.RELEASED
        )
        handOver = HandOver(
            holdOf={case.roll.id: holdId}, at=now, itemReason=itemReason, closeReason=closeReason
        )
        for hold in await self.mover.handOver(handOver):
            await self.notices.settled(hold.id, now)

    async def record(self, case: SwapCase, decision: SwapDecision, before: str) -> None:
        resolution = decision.body.resolution
        summary = SWAP_RESOLVED_SUMMARIES[resolution].format(
            dispatchNo=case.dispatch.dispatchNo, heldRollNo=case.roll.rollNo
        )
        changes = changedFields(
            {"resolution": None, "heldRollStatus": before},
            {"resolution": resolution.value, "heldRollStatus": case.roll.status},
        )
        entry = AuditEntry(
            action=ACTION_SWAP_RESOLVE,
            entityType=AuditEntity.DISPATCH,
            entityId=case.dispatch.id,
            summary=summary,
            changes=changes,
            reason=decision.body.note,
        )
        await self.audit.record(case.context.actor(), entry)
