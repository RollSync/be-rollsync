# Whether rolls can go on a dispatch for a customer: an available roll can, so
# can one on hold for that customer; one held for another customer only with
# an admin's override and reason; one on the truck of another active loading
# list, or anything else, can't. The New dispatch screen's check, the
# dispatch itself and a loading list's Finalize use the same rule.

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass

from app.constants.const_dispatch import (
    DISPATCH_OVERRIDE_REASON_REQUIRED,
    DISPATCH_ROLLS_NOT_FOUND,
    DISPATCH_ROLLS_REFUSED,
    ROLL_HELD_FOR_OTHER,
    ROLL_NOT_DISPATCHABLE,
    ROLL_NOT_FOUND_FOR_DISPATCH,
    ROLL_ON_LOAD,
    DispatchProblem,
)
from app.constants.const_reports import ROLL_STATUS_LABELS
from app.constants.const_rolls import RollStatus, WeightBasis
from app.constants.const_settings import SETTING_DISPATCH_VARIANCE_WARN_PCT
from app.core.auth import AuthContext
from app.core.errors.domain import RollsUnavailable, ValidationError
from app.core.permissions import Permission
from app.models.model_inwards import Roll
from app.pkg.utils.text import pluralOf
from app.repositories.repo_dispatch_rolls import DispatchRollRepositoryInf, LeftOnHoldRow
from app.repositories.repo_holds import HolderRow
from app.repositories.repo_rolls import RollRepositoryInf, RollRow
from app.schemas.schema_common import NamedRefOut
from app.schemas.schema_dispatch import (
    DispatchCheckIn,
    DispatchCheckOut,
    DispatchCheckRowOut,
    DispatchHoldOut,
    DispatchLeftOnHoldOut,
    DispatchProblemOut,
)
from app.services.service_roll_weights import expectedKgOf, saleKgOf
from app.services.service_settings import SettingsServiceInf


@dataclass(frozen=True)
class DispatchCheckerDependencies:
    rolls: RollRepositoryInf
    dispatchRolls: DispatchRollRepositoryInf
    settings: SettingsServiceInf


# The open hold a roll is in, as the rule reads it.
@dataclass(frozen=True)
class Holding:
    customerId: int
    customerName: str
    holdNo: str


# Who is dispatching to whom, and the override they gave (None = none).
@dataclass(frozen=True)
class DispatchScope:
    customerId: int
    canOverride: bool
    overrideReason: str | None


# The locked rolls of a dispatch, the open holds they are in, and the other
# active loading lists they are on the truck of (roll id -> list number).
@dataclass(frozen=True)
class DispatchCandidates:
    rollIds: Sequence[int]
    rolls: Sequence[Roll]
    holders: Mapping[int, HolderRow]
    loadsOf: Mapping[int, str]


# Where a roll is, as the rule reads it.
@dataclass(frozen=True)
class RollPlace:
    status: str
    holding: Holding | None
    loadNo: str | None


class DispatchChecker:
    def __init__(self, deps: DispatchCheckerDependencies) -> None:
        self.rolls = deps.rolls
        self.dispatchRolls = deps.dispatchRolls
        self.settings = deps.settings

    # The chosen rolls as the dispatch would take them, in the order sent.
    # Runs inside the caller's transaction. Raises ValidationError for rolls
    # that don't exist.
    async def check(self, context: AuthContext, body: DispatchCheckIn) -> DispatchCheckOut:
        rows = {row.roll.id: row for row in await self.rolls.rowsOf(body.rollIds)}
        missing = len(body.rollIds) - len(rows)
        if missing:
            raise ValidationError.ofField("rollIds", pluralOf(missing, DISPATCH_ROLLS_NOT_FOUND))
        left = await self.dispatchRolls.leftOnHold(body.customerId, body.rollIds)
        loadsOf = await self.dispatchRolls.onLoads(body.rollIds, None)
        return DispatchCheckOut(
            rows=[
                checkRowOf(rows[rollId], body.customerId, loadsOf.get(rollId))
                for rollId in body.rollIds
            ],
            leftOnHold=[leftOut(row) for row in left],
            limitPct=await self.settings.getNumber(SETTING_DISPATCH_VARIANCE_WARN_PCT),
            canOverride=context.can(Permission.OVERRIDE_HOLDS),
        )

    # The ids of the rolls going to this customer over another customer's hold
    # (allowed by the override). Raises ValidationError (an admin's override
    # without a reason) and RollsUnavailable naming every roll that can't go.
    def ensureDispatchable(
        self, candidates: DispatchCandidates, scope: DispatchScope
    ) -> frozenset[int]:
        found = {roll.id: roll for roll in candidates.rolls}
        refusals = [
            {"rollId": rollId, "rollNo": None, "reason": ROLL_NOT_FOUND_FOR_DISPATCH}
            for rollId in candidates.rollIds
            if rollId not in found
        ]
        overridden = set()
        for roll in candidates.rolls:
            holder = candidates.holders.get(roll.id)
            holding = (
                Holding(holder.customerId, holder.customerName, holder.holdNo) if holder else None
            )
            place = RollPlace(roll.status, holding, candidates.loadsOf.get(roll.id))
            problem = problemOf(place, scope.customerId)
            if problem is None:
                continue
            if problem.code == DispatchProblem.HELD_FOR_OTHER and scope.canOverride:
                if not scope.overrideReason:
                    raise ValidationError.ofField(
                        "overrideReason", DISPATCH_OVERRIDE_REASON_REQUIRED
                    )
                overridden.add(roll.id)
                continue
            refusals.append({"rollId": roll.id, "rollNo": roll.rollNo, "reason": problem.message})
        if refusals:
            raise RollsUnavailable(
                pluralOf(len(refusals), DISPATCH_ROLLS_REFUSED), data={"rolls": refusals}
            )
        return frozenset(overridden)


# Why the roll can't go to this customer as it stands, or None when it can.
def problemOf(place: RollPlace, customerId: int) -> DispatchProblemOut | None:
    status, holding = place.status, place.holding
    if place.loadNo is not None:
        message = ROLL_ON_LOAD.format(loadNo=place.loadNo)
        return DispatchProblemOut(code=DispatchProblem.NOT_AVAILABLE, message=message)
    if status == RollStatus.AVAILABLE:
        return None
    if status == RollStatus.ON_HOLD and holding is not None:
        if holding.customerId == customerId:
            return None
        message = ROLL_HELD_FOR_OTHER.format(customer=holding.customerName, holdNo=holding.holdNo)
        return DispatchProblemOut(code=DispatchProblem.HELD_FOR_OTHER, message=message)
    label = ROLL_STATUS_LABELS[RollStatus(status)]
    return DispatchProblemOut(
        code=DispatchProblem.NOT_AVAILABLE, message=ROLL_NOT_DISPATCHABLE.format(status=label)
    )


def checkRowOf(row: RollRow, customerId: int, loadNo: str | None) -> DispatchCheckRowOut:
    roll, hold = row.roll, row.hold
    holding = Holding(hold.customerId, hold.customerName, hold.holdNo) if hold else None
    expected = expectedKgOf(roll)
    return DispatchCheckRowOut(
        rollId=roll.id,
        rollNo=roll.rollNo,
        film=roll.film,
        treatment=roll.treatment,
        micron=roll.micron,
        widthMm=roll.widthMm,
        status=RollStatus(roll.status),
        millWeightKg=roll.millWeightKg,
        millWeightBasis=WeightBasis(roll.millWeightBasis),
        expectedKg=expected,
        scaleWeightKg=roll.scaleWeightKg,
        dispatchWeightKg=saleKgOf(roll),
        hold=DispatchHoldOut(
            id=hold.holdId,
            holdNo=hold.holdNo,
            customer=NamedRefOut(id=hold.customerId, name=hold.customerName),
        )
        if hold
        else None,
        problem=problemOf(RollPlace(roll.status, holding, loadNo), customerId),
    )


def leftOut(row: LeftOnHoldRow) -> DispatchLeftOnHoldOut:
    return DispatchLeftOnHoldOut(**asdict(row))
