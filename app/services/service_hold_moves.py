# Moving rolls into and out of a hold: the rolls are locked in id order, each
# moves through RollStateMachine (so its status changes only there), gets its
# movement row naming the hold, and its version bumps (an open edit form is
# then stale). Used by hold changes, the expiry job and dispatch (whose rolls
# leave their holds as dispatched).

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime

from app.constants.const_dispatch import ROLL_ON_LOAD
from app.constants.const_holds import (
    HOLD_ROLLS_REFUSED,
    ROLL_ALREADY_IN_HOLD,
    ROLL_HELD_FOR,
    ROLL_NOT_AVAILABLE,
    ROLL_NOT_FOUND_FOR_HOLD,
    HoldCloseReason,
    HoldItemRelease,
    HoldStatus,
)
from app.constants.const_rolls import ROLL_STATUS_LABELS, MovementType, RollStatus
from app.core.errors.domain import RollsUnavailable
from app.models.model_holds import Hold
from app.models.model_inwards import Roll
from app.pkg.utils.text import pluralOf
from app.repositories.repo_dispatch_rolls import DispatchRollRepositoryInf
from app.repositories.repo_holds import HolderRow, HoldRepositoryInf, ItemRelease
from app.repositories.repo_rolls import RollRepositoryInf
from app.services.service_roll_state import RollMove, RollStateMachine


@dataclass(frozen=True)
class HoldMoverDependencies:
    holds: HoldRepositoryInf
    rolls: RollRepositoryInf
    dispatchRolls: DispatchRollRepositoryInf
    machine: RollStateMachine


# Rolls to put in a hold, by whom.
@dataclass(frozen=True)
class RollsIn:
    hold: Hold
    rollIds: Sequence[int]
    userId: int


# Rolls to take out of a hold: released by a person (with their reason) or
# expired by the system (userId None).
@dataclass(frozen=True)
class RollsOut:
    hold: Hold
    rollIds: Sequence[int]
    move: MovementType
    userId: int | None
    reason: str
    at: datetime


# Rolls leaving their holds because something else moved them (dispatched,
# replaced by a confirmed swap, marked missing): roll id -> hold id, and how a
# hold left empty closes.
@dataclass(frozen=True)
class HandOver:
    holdOf: Mapping[int, int]
    at: datetime
    itemReason: HoldItemRelease = HoldItemRelease.DISPATCHED
    closeReason: HoldCloseReason = HoldCloseReason.DISPATCHED


# Why one roll can't be held.
@dataclass(frozen=True)
class RollRefusal:
    rollId: int
    rollNo: str | None
    reason: str


class HoldRollMover:
    def __init__(self, deps: HoldMoverDependencies) -> None:
        self.holds = deps.holds
        self.rolls = deps.rolls
        self.dispatchRolls = deps.dispatchRolls
        self.machine = deps.machine

    # Raises RollsUnavailable naming every roll that can't be held, before
    # anything changes.
    async def holdRolls(self, request: RollsIn) -> list[Roll]:
        rolls = await self.rolls.lockMany(request.rollIds)
        await self.ensureHoldable(request, rolls)
        move = RollMove(
            type=MovementType.HOLD, userId=request.userId, reason=None, holdId=request.hold.id
        )
        await self.moveAll(rolls, move)
        await self.holds.addItems(request.hold.id, [roll.id for roll in rolls])
        return rolls

    async def releaseRolls(self, request: RollsOut) -> list[Roll]:
        rolls = await self.rolls.lockMany(request.rollIds)
        move = RollMove(
            type=request.move, userId=request.userId, reason=request.reason, holdId=request.hold.id
        )
        await self.moveAll(rolls, move)
        itemReason = (
            HoldItemRelease.EXPIRED
            if request.move == MovementType.EXPIRE
            else HoldItemRelease.RELEASED
        )
        release = ItemRelease(
            holdId=request.hold.id,
            rollIds=tuple(roll.id for roll in rolls),
            reason=itemReason,
            at=request.at,
        )
        await self.holds.releaseItems(release)
        return rolls

    # The holds, locked in id order (holds are locked before their rolls).
    async def lockHolds(self, holdIds: Iterable[int]) -> list[Hold]:
        locked = [await self.holds.get(holdId, forUpdate=True) for holdId in sorted(set(holdIds))]
        return [hold for hold in locked if hold is not None]

    # Close each roll's hold item (the hand-over's reason); a hold left with no
    # rolls closes. The rolls' status is the caller's to move, and their holds
    # must already be locked. Returns the holds that closed.
    async def handOver(self, request: HandOver) -> list[Hold]:
        byHold: dict[int, list[int]] = {}
        for rollId, holdId in request.holdOf.items():
            byHold.setdefault(holdId, []).append(rollId)
        closed = []
        for hold in await self.lockHolds(byHold):
            release = ItemRelease(
                holdId=hold.id,
                rollIds=tuple(sorted(byHold[hold.id])),
                reason=request.itemReason,
                at=request.at,
            )
            await self.holds.releaseItems(release)
            if await self.holds.openRollIds(hold.id):
                hold.version += 1
            else:
                self.closeHold(hold, request.closeReason, request.at)
                closed.append(hold)
        return closed

    # Close the hold (no rolls left in it).
    def closeHold(self, hold: Hold, reason: HoldCloseReason, at: datetime) -> None:
        hold.status = HoldStatus.CLOSED
        hold.closedAt = at
        hold.closeReason = reason
        hold.version += 1

    async def moveAll(self, rolls: Sequence[Roll], move: RollMove) -> None:
        movements = [self.machine.move(roll, move) for roll in rolls]
        for roll in rolls:
            roll.version += 1
        await self.rolls.addMovements(movements)

    async def ensureHoldable(self, request: RollsIn, rolls: Sequence[Roll]) -> None:
        found = {roll.id: roll for roll in rolls}
        refusals = [
            RollRefusal(rollId, None, ROLL_NOT_FOUND_FOR_HOLD)
            for rollId in request.rollIds
            if rollId not in found
        ]
        busy = [roll for roll in rolls if roll.status != RollStatus.AVAILABLE]
        holders = await self.holds.holders([roll.id for roll in busy]) if busy else {}
        refusals.extend(
            RollRefusal(roll.id, roll.rollNo, refusalOf(roll, holders.get(roll.id), request.hold))
            for roll in busy
        )
        refusals.extend(
            await loadedRefusalsOf(self.dispatchRolls, [roll for roll in rolls if roll not in busy])
        )
        if refusals:
            raise RollsUnavailable(
                pluralOf(len(refusals), HOLD_ROLLS_REFUSED),
                data={"rolls": [asdict(refusal) for refusal in refusals]},
            )


# A refusal for each of these rolls that is on an active loading list's truck
# (it is going out on that list).
async def loadedRefusalsOf(
    dispatchRolls: DispatchRollRepositoryInf, rolls: Sequence[Roll]
) -> list[RollRefusal]:
    loadsOf = await dispatchRolls.onLoads([roll.id for roll in rolls], None) if rolls else {}
    return [
        RollRefusal(roll.id, roll.rollNo, ROLL_ON_LOAD.format(loadNo=loadsOf[roll.id]))
        for roll in rolls
        if roll.id in loadsOf
    ]


def refusalOf(roll: Roll, holder: HolderRow | None, hold: Hold) -> str:
    if holder is not None and holder.holdId == hold.id:
        return ROLL_ALREADY_IN_HOLD
    return unavailableOf(roll, holder)


# Why a roll that isn't available can't be used: whose hold it is in, or its status.
def unavailableOf(roll: Roll, holder: HolderRow | None) -> str:
    if holder is None:
        return ROLL_NOT_AVAILABLE.format(status=ROLL_STATUS_LABELS[RollStatus(roll.status)])
    return ROLL_HELD_FOR.format(customer=holder.customerName, holdNo=holder.holdNo)
