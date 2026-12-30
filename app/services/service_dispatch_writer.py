# Writing a dispatch, the one way rolls go out: check the invoice, expire the
# rolls' due holds, lock their holds then the rolls (id order), check they can
# go (DispatchChecker), add the dispatch and its items, move every roll
# through RollStateMachine, hand their holds over (a hold left empty closes)
# and record it. A desktop dispatch and a loading list's Finalize both use it.

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from app.constants.const_audit import ACTION_DISPATCH_CREATE, AuditEntity
from app.constants.const_dispatch import (
    DISPATCH_CREATED_SUMMARY,
    DISPATCH_DATE_TOO_LATE,
    DISPATCH_INVOICE_USED,
    DISPATCH_OVERRIDE_REASON,
    INVOICE_MAX_DAYS_AHEAD,
)
from app.constants.const_rolls import MovementType
from app.core.auth import AuthContext
from app.core.errors.domain import ConflictError, ValidationError
from app.core.permissions import Permission
from app.models.model_dispatch import Dispatch, DispatchItem
from app.models.model_inwards import Roll
from app.models.model_masters import Customer
from app.pkg.utils.text import pluralOf
from app.pkg.utils.time import nowUtc, todayIn
from app.repositories.repo_dispatch import DispatchRepositoryInf
from app.repositories.repo_dispatch_rolls import DispatchRollRepositoryInf
from app.repositories.repo_holds import HoldRepositoryInf
from app.repositories.repo_rolls import RollRepositoryInf
from app.schemas.schema_common import REPEATED_IDS
from app.schemas.schema_dispatch import DispatchItemIn
from app.services.service_audit import AuditEntry, AuditServiceInf
from app.services.service_dispatch_check import DispatchCandidates, DispatchChecker, DispatchScope
from app.services.service_hold_expiry import HoldExpiryServiceInf
from app.services.service_hold_moves import HandOver, HoldRollMover
from app.services.service_hold_notices import HoldNoticesInf, OverrideUsed
from app.services.service_roll_state import RollMove, RollStateMachine


@dataclass(frozen=True)
class DispatchWriterDependencies:
    dispatches: DispatchRepositoryInf
    dispatchRolls: DispatchRollRepositoryInf
    holds: HoldRepositoryInf
    rolls: RollRepositoryInf
    checker: DispatchChecker
    mover: HoldRollMover
    expiry: HoldExpiryServiceInf
    notices: HoldNoticesInf
    machine: RollStateMachine
    audit: AuditServiceInf
    zone: ZoneInfo


# The invoice and transport of a dispatch, and where it came from: a retry
# key (desktop) or the loading list it finalizes.
@dataclass(frozen=True)
class DispatchHeader:
    customer: Customer
    invoiceNo: str
    invoiceDate: date
    transporter: str
    vehicleNo: str
    lrNo: str
    clientRequestId: UUID | None = None
    loadId: int | None = None


# A dispatch to write: who, the header, the rolls with their weights, and the
# admin's reason for rolls held for another customer (None = none).
@dataclass(frozen=True)
class DispatchWrite:
    context: AuthContext
    header: DispatchHeader
    items: Sequence[DispatchItemIn]
    overrideReason: str | None = None


# Rolls being dispatched, locked, with the hold each one leaves (roll id -> hold id).
@dataclass(frozen=True)
class LockedRolls:
    rolls: list[Roll]
    holdOf: dict[int, int]
    overridden: frozenset[int]


# A dispatch just added, what was asked for, and its locked rolls.
@dataclass(frozen=True)
class NewDispatch:
    request: DispatchWrite
    dispatch: Dispatch
    locked: LockedRolls


class DispatchWriter:
    def __init__(self, deps: DispatchWriterDependencies) -> None:
        self.dispatches = deps.dispatches
        self.dispatchRolls = deps.dispatchRolls
        self.holds = deps.holds
        self.rolls = deps.rolls
        self.checker = deps.checker
        self.mover = deps.mover
        self.expiry = deps.expiry
        self.notices = deps.notices
        self.machine = deps.machine
        self.audit = deps.audit
        self.zone = deps.zone

    # Raises ValidationError when the date is too far ahead, a roll is listed
    # twice or the invoice number is already used this financial year.
    async def ensureInvoice(self, header: DispatchHeader, items: Sequence[DispatchItemIn]) -> None:
        ensureInvoiceDate(InvoiceDate("invoiceDate", header.invoiceDate, self.zone))
        if len({item.rollId for item in items}) < len(items):
            raise ValidationError.ofField("items", REPEATED_IDS)
        holder = await self.dispatches.invoiceHolder(header.invoiceNo, header.invoiceDate)
        if holder is not None:
            reason = DISPATCH_INVOICE_USED.format(invoiceNo=header.invoiceNo, dispatchNo=holder)
            raise ValidationError.ofField("invoiceNo", reason)

    # Write the dispatch inside the caller's transaction and return it.
    # Raises ValidationError (invoice, override without a reason),
    # RollsUnavailable and ConflictError (a roll was held in between).
    async def write(self, request: DispatchWrite) -> Dispatch:
        header = request.header
        await self.ensureInvoice(header, request.items)
        locked = await self.lockRolls(request)
        dispatch = await self.dispatches.add(dispatchOf(request))
        await self.dispatches.addItems(
            [
                DispatchItem(
                    dispatchId=dispatch.id,
                    rollId=item.rollId,
                    weightKg=item.weightKg,
                    fromHoldId=locked.holdOf.get(item.rollId),
                )
                for item in request.items
            ]
        )
        made = NewDispatch(request, dispatch, locked)
        await self.moveRolls(made)
        await self.record(made)
        return dispatch

    # Expire the rolls' due holds, lock the holds then the rolls, and check
    # they can go. Raises ConflictError when a roll was held in between.
    async def lockRolls(self, request: DispatchWrite) -> LockedRolls:
        rollIds = [item.rollId for item in request.items]
        now = nowUtc()
        due = await self.holds.dueHoldingIds(rollIds, now)
        if due:
            await self.expiry.expireHolds(due, now)
        holders = await self.holds.holders(rollIds)
        await self.mover.lockHolds(holder.holdId for holder in holders.values())
        rolls = await self.rolls.lockMany(rollIds)
        if (await self.holds.holders(rollIds)).keys() != holders.keys():
            raise ConflictError()
        scope = DispatchScope(
            customerId=request.header.customer.id,
            canOverride=request.context.can(Permission.OVERRIDE_HOLDS),
            overrideReason=request.overrideReason,
        )
        candidates = DispatchCandidates(
            rollIds=rollIds,
            rolls=rolls,
            holders=holders,
            loadsOf=await self.dispatchRolls.onLoads(rollIds, request.header.loadId),
        )
        overridden = self.checker.ensureDispatchable(candidates, scope)
        holdOf = {rollId: holder.holdId for rollId, holder in holders.items()}
        return LockedRolls(rolls=rolls, holdOf=holdOf, overridden=overridden)

    # Each roll moves to dispatched (an overridden one says why), and its
    # hold item closes; a hold left empty closes and stops warning.
    async def moveRolls(self, made: NewDispatch) -> None:
        request, dispatch, locked = made.request, made.dispatch, made.locked
        reason = DISPATCH_OVERRIDE_REASON.format(
            customer=request.header.customer.name,
            dispatchNo=dispatch.dispatchNo,
            reason=request.overrideReason,
        )
        movements = [
            self.machine.move(
                roll,
                RollMove(
                    type=MovementType.DISPATCH,
                    userId=request.context.userId,
                    reason=reason if roll.id in locked.overridden else None,
                    holdId=locked.holdOf.get(roll.id),
                    dispatchId=dispatch.id,
                ),
            )
            for roll in locked.rolls
        ]
        bumpVersions(locked.rolls)
        await self.rolls.addMovements(movements)
        now = nowUtc()
        for hold in await self.mover.handOver(HandOver(holdOf=locked.holdOf, at=now)):
            await self.notices.settled(hold.id, now)

    # The override reason is kept only when a roll needed it.
    async def record(self, made: NewDispatch) -> None:
        request, dispatch, locked = made.request, made.dispatch, made.locked
        summary = pluralOf(
            len(locked.rolls),
            DISPATCH_CREATED_SUMMARY,
            customer=request.header.customer.name,
            dispatchNo=dispatch.dispatchNo,
            invoiceNo=dispatch.invoiceNo,
        )
        entry = AuditEntry(
            action=ACTION_DISPATCH_CREATE,
            entityType=AuditEntity.DISPATCH,
            entityId=dispatch.id,
            summary=summary,
            reason=request.overrideReason if locked.overridden else None,
        )
        await self.audit.record(request.context.actor(), entry)
        if locked.overridden and request.overrideReason:
            await self.notices.overrideUsed(
                OverrideUsed(
                    userId=request.context.userId,
                    by=request.context.fullName,
                    dispatchId=dispatch.id,
                    dispatchNo=dispatch.dispatchNo,
                    customer=request.header.customer.name,
                    rolls=len(locked.overridden),
                    reason=request.overrideReason,
                )
            )


def dispatchOf(request: DispatchWrite) -> Dispatch:
    header = request.header
    return Dispatch(
        customerId=header.customer.id,
        invoiceNo=header.invoiceNo,
        dispatchDate=header.invoiceDate,
        transporter=header.transporter,
        vehicleNo=header.vehicleNo,
        lrNo=header.lrNo,
        clientRequestId=header.clientRequestId,
        loadId=header.loadId,
        createdBy=request.context.userId,
    )


# A moved roll's version bumps, so an open edit form is stale.
def bumpVersions(rolls: Sequence[Roll]) -> None:
    for roll in rolls:
        roll.version += 1


# An invoice date to check, and the field a refusal names.
@dataclass(frozen=True)
class InvoiceDate:
    field: str
    value: date
    zone: ZoneInfo


# Raises ValidationError when the date is more than INVOICE_MAX_DAYS_AHEAD
# days from today.
def ensureInvoiceDate(invoice: InvoiceDate) -> None:
    latest = todayIn(invoice.zone) + timedelta(days=INVOICE_MAX_DAYS_AHEAD)
    if invoice.value > latest:
        raise ValidationError.ofField(invoice.field, DISPATCH_DATE_TOO_LATE)
