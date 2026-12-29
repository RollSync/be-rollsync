# Dispatches, write side: check the chosen rolls, dispatch them against an
# invoice, cancel a dispatch and take rolls back. Lock order: holds, then
# rolls (in id order), as everywhere else.

from abc import ABC, abstractmethod
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import (
    ACTION_DISPATCH_CANCEL,
    ACTION_DISPATCH_CREATE,
    ACTION_DISPATCH_RETURN,
    AuditEntity,
)
from app.constants.const_dispatch import (
    DISPATCH_ALREADY_CANCELLED,
    DISPATCH_CANCELLED_SUMMARY,
    DISPATCH_CREATED_SUMMARY,
    DISPATCH_CUSTOMER,
    DISPATCH_DATE_TOO_LATE,
    DISPATCH_INVOICE_USED,
    DISPATCH_NEEDS_SCAN,
    DISPATCH_NOT_FOUND,
    DISPATCH_OVERRIDE_REASON,
    DISPATCH_RETURN_ALL,
    DISPATCH_RETURNED_SUMMARY,
    DISPATCH_ROLLS_NOT_ON_IT,
    INVOICE_MAX_DAYS_AHEAD,
    DispatchStatus,
)
from app.constants.const_rolls import MovementType
from app.constants.const_settings import SETTING_DISPATCH_REQUIRES_SCAN
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import ConflictError, ResourceNotFound, ValidationError
from app.core.permissions import Permission
from app.models.model_dispatch import Dispatch, DispatchItem
from app.models.model_inwards import Roll
from app.models.model_masters import Customer
from app.pkg.utils.text import pluralOf
from app.pkg.utils.time import nowUtc, todayIn
from app.repositories.repo_dispatch import DispatchRepositoryInf
from app.repositories.repo_holds import HoldRepositoryInf
from app.repositories.repo_masters import PartyRepositoryInf
from app.repositories.repo_rolls import RollRepositoryInf
from app.schemas.schema_common import REPEATED_IDS
from app.schemas.schema_dispatch import (
    DispatchCancelIn,
    DispatchCheckIn,
    DispatchCheckOut,
    DispatchCreateIn,
    DispatchDetailOut,
    DispatchReturnIn,
)
from app.services.service_audit import AuditEntry, AuditServiceInf, changedFields
from app.services.service_customer_check import activeCustomer
from app.services.service_dispatch_check import DispatchCandidates, DispatchChecker, DispatchScope
from app.services.service_dispatches import DispatchServiceInf
from app.services.service_hold_expiry import HoldExpiryServiceInf
from app.services.service_hold_moves import HandOver, HoldRollMover
from app.services.service_hold_notices import HoldNoticesInf
from app.services.service_roll_state import RollMove, RollStateMachine
from app.services.service_settings import SettingsServiceInf


@dataclass(frozen=True)
class DispatchCancel:
    dispatchId: int
    body: DispatchCancelIn


@dataclass(frozen=True)
class DispatchReturn:
    dispatchId: int
    body: DispatchReturnIn


class DispatchChangeServiceInf(ABC):
    @abstractmethod
    async def check(self, context: AuthContext, body: DispatchCheckIn) -> DispatchCheckOut: ...

    @abstractmethod
    async def createDispatch(
        self, context: AuthContext, body: DispatchCreateIn
    ) -> DispatchDetailOut: ...

    @abstractmethod
    async def cancel(self, context: AuthContext, change: DispatchCancel) -> DispatchDetailOut: ...

    @abstractmethod
    async def returnRolls(
        self, context: AuthContext, change: DispatchReturn
    ) -> DispatchDetailOut: ...


@dataclass(frozen=True)
class DispatchChangeServiceDependencies:
    session: AsyncSession
    dispatches: DispatchRepositoryInf
    holds: HoldRepositoryInf
    rolls: RollRepositoryInf
    customers: PartyRepositoryInf[Customer]
    checker: DispatchChecker
    mover: HoldRollMover
    reads: DispatchServiceInf
    expiry: HoldExpiryServiceInf
    notices: HoldNoticesInf
    machine: RollStateMachine
    settings: SettingsServiceInf
    audit: AuditServiceInf
    zone: ZoneInfo


# One dispatch change to record.
@dataclass(frozen=True)
class DispatchRecord:
    context: AuthContext
    dispatch: Dispatch
    action: str
    summary: str
    reason: str | None = None
    changes: dict[str, Any] | None = None


# Rolls coming back from a dispatch: the move, who, why and when.
@dataclass(frozen=True)
class RollsBack:
    dispatch: Dispatch
    items: Sequence[DispatchItem]
    context: AuthContext
    reason: str
    # taken back on their own (a return), not with the whole dispatch
    takenBack: bool


class DispatchChangeService(DispatchChangeServiceInf):
    def __init__(self, deps: DispatchChangeServiceDependencies) -> None:
        self.session = deps.session
        self.dispatches = deps.dispatches
        self.holds = deps.holds
        self.rolls = deps.rolls
        self.customers = deps.customers
        self.checker = deps.checker
        self.mover = deps.mover
        self.reads = deps.reads
        self.expiry = deps.expiry
        self.notices = deps.notices
        self.machine = deps.machine
        self.settings = deps.settings
        self.audit = deps.audit
        self.zone = deps.zone

    # Raises ValidationError (customer, rolls that don't exist).
    async def check(self, context: AuthContext, body: DispatchCheckIn) -> DispatchCheckOut:
        async with transaction(self.session):
            await activeCustomer(self.customers, body.customerId, DISPATCH_CUSTOMER)
            return await self.checker.check(context, body)

    # Raises ValidationError (customer, invoice number used this financial
    # year, date too far ahead, a roll listed twice, an override without a
    # reason, dispatches made by scanning only) and RollsUnavailable. A retry
    # with the same clientRequestId returns the dispatch it made.
    async def createDispatch(
        self, context: AuthContext, body: DispatchCreateIn
    ) -> DispatchDetailOut:
        async with transaction(self.session):
            existing = await self.dispatches.byClientRequest(body.clientRequestId)
            dispatchId = existing.id if existing else await self.newDispatch(context, body)
        return await self.reads.getDispatch(context, dispatchId)

    async def newDispatch(self, context: AuthContext, body: DispatchCreateIn) -> int:
        await self.ensureAllowed(body)
        customer = await activeCustomer(self.customers, body.customerId, DISPATCH_CUSTOMER)
        rollIds = [item.rollId for item in body.items]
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
            customerId=customer.id,
            canOverride=context.can(Permission.OVERRIDE_HOLDS),
            overrideReason=body.overrideReason,
        )
        overridden = self.checker.ensureDispatchable(
            DispatchCandidates(rollIds=rollIds, rolls=rolls, holders=holders), scope
        )
        dispatch = await self.dispatches.add(
            Dispatch(
                customerId=customer.id,
                invoiceNo=body.invoiceNo,
                dispatchDate=body.invoiceDate,
                transporter=body.transporter,
                vehicleNo=body.vehicleNo,
                lrNo=body.lrNo,
                clientRequestId=body.clientRequestId,
                createdBy=context.userId,
            )
        )
        holdOf = {rollId: holder.holdId for rollId, holder in holders.items()}
        await self.dispatches.addItems(
            [
                DispatchItem(
                    dispatchId=dispatch.id,
                    rollId=item.rollId,
                    weightKg=item.weightKg,
                    fromHoldId=holdOf.get(item.rollId),
                )
                for item in body.items
            ]
        )
        overrideReason = DISPATCH_OVERRIDE_REASON.format(
            customer=customer.name, dispatchNo=dispatch.dispatchNo, reason=body.overrideReason
        )
        movements = [
            self.machine.move(
                roll,
                RollMove(
                    type=MovementType.DISPATCH,
                    userId=context.userId,
                    reason=overrideReason if roll.id in overridden else None,
                    holdId=holdOf.get(roll.id),
                    dispatchId=dispatch.id,
                ),
            )
            for roll in rolls
        ]
        bumpVersions(rolls)
        await self.rolls.addMovements(movements)
        for hold in await self.mover.handOver(HandOver(holdOf=holdOf, at=now)):
            await self.notices.settled(hold.id, now)
        summary = pluralOf(
            len(rolls),
            DISPATCH_CREATED_SUMMARY,
            customer=customer.name,
            dispatchNo=dispatch.dispatchNo,
            invoiceNo=dispatch.invoiceNo,
        )
        reason = body.overrideReason if overridden else None
        await self.record(
            DispatchRecord(context, dispatch, ACTION_DISPATCH_CREATE, summary, reason)
        )
        return dispatch.id

    # Every roll still out comes back (available). Raises ResourceNotFound and
    # ValidationError (already cancelled).
    async def cancel(self, context: AuthContext, change: DispatchCancel) -> DispatchDetailOut:
        async with transaction(self.session):
            dispatch = await self.liveDispatch(change.dispatchId)
            items = await self.dispatches.liveItems(dispatch.id)
            before = outState(dispatch.status, items)
            await self.bringBack(
                RollsBack(dispatch, items, context, change.body.reason, takenBack=False)
            )
            dispatch.status = DispatchStatus.CANCELLED
            dispatch.cancelledAt = nowUtc()
            dispatch.cancelledBy = context.userId
            dispatch.cancelReason = change.body.reason
            summary = DISPATCH_CANCELLED_SUMMARY.format(
                dispatchNo=dispatch.dispatchNo,
                customer=await self.nameOf(dispatch),
                reason=change.body.reason,
            )
            changes = changedFields(before, outState(dispatch.status, []))
            record = DispatchRecord(
                context, dispatch, ACTION_DISPATCH_CANCEL, summary, change.body.reason, changes
            )
            await self.record(record)
        return await self.reads.getDispatch(context, dispatch.id)

    # Some rolls come back (available); every roll is a cancel instead.
    # Raises ResourceNotFound and ValidationError (cancelled dispatch, rolls
    # not out on it, every roll).
    async def returnRolls(self, context: AuthContext, change: DispatchReturn) -> DispatchDetailOut:
        body = change.body
        async with transaction(self.session):
            dispatch = await self.liveDispatch(change.dispatchId)
            items = {item.rollId: item for item in await self.dispatches.liveItems(dispatch.id)}
            strangers = set(body.rollIds) - items.keys()
            if strangers:
                reason = pluralOf(len(strangers), DISPATCH_ROLLS_NOT_ON_IT)
                raise ValidationError.ofField("rollIds", reason)
            if len(body.rollIds) == len(items):
                raise ValidationError.ofField("rollIds", DISPATCH_RETURN_ALL)
            chosen = [items[rollId] for rollId in sorted(body.rollIds)]
            await self.bringBack(RollsBack(dispatch, chosen, context, body.reason, takenBack=True))
            summary = pluralOf(
                len(chosen),
                DISPATCH_RETURNED_SUMMARY,
                dispatchNo=dispatch.dispatchNo,
                reason=body.reason,
            )
            kept = [item for rollId, item in items.items() if rollId not in body.rollIds]
            changes = changedFields(
                outState(dispatch.status, items.values()), outState(dispatch.status, kept)
            )
            await self.record(
                DispatchRecord(
                    context, dispatch, ACTION_DISPATCH_RETURN, summary, body.reason, changes
                )
            )
        return await self.reads.getDispatch(context, dispatch.id)

    # Raises ValidationError when dispatches are made by scanning only, the
    # date is too far ahead, a roll is listed twice or the invoice number is
    # already used this financial year.
    async def ensureAllowed(self, body: DispatchCreateIn) -> None:
        if await self.settings.getBool(SETTING_DISPATCH_REQUIRES_SCAN):
            raise ValidationError(DISPATCH_NEEDS_SCAN)
        latest = todayIn(self.zone) + timedelta(days=INVOICE_MAX_DAYS_AHEAD)
        if body.invoiceDate > latest:
            raise ValidationError.ofField("invoiceDate", DISPATCH_DATE_TOO_LATE)
        if len({item.rollId for item in body.items}) < len(body.items):
            raise ValidationError.ofField("items", REPEATED_IDS)
        holder = await self.dispatches.invoiceHolder(body.invoiceNo, body.invoiceDate)
        if holder is not None:
            reason = DISPATCH_INVOICE_USED.format(invoiceNo=body.invoiceNo, dispatchNo=holder)
            raise ValidationError.ofField("invoiceNo", reason)

    # The dispatch, locked, not cancelled. Raises ResourceNotFound and ValidationError.
    async def liveDispatch(self, dispatchId: int) -> Dispatch:
        dispatch = await self.dispatches.get(dispatchId, forUpdate=True)
        if dispatch is None:
            raise ResourceNotFound(DISPATCH_NOT_FOUND)
        if dispatch.status != DispatchStatus.COMPLETED:
            raise ValidationError(DISPATCH_ALREADY_CANCELLED)
        return dispatch

    # The rolls move back to available (a return movement each) and their
    # items are marked cancelled; rolls taken back on their own also get when.
    async def bringBack(self, back: RollsBack) -> None:
        rolls = await self.rolls.lockMany([item.rollId for item in back.items])
        move = RollMove(
            type=MovementType.RETURN,
            userId=back.context.userId,
            reason=back.reason,
            dispatchId=back.dispatch.id,
        )
        movements = [self.machine.move(roll, move) for roll in rolls]
        bumpVersions(rolls)
        await self.rolls.addMovements(movements)
        returnedAt = nowUtc() if back.takenBack else None
        for item in back.items:
            item.isCancelled = True
            item.returnedAt = returnedAt

    async def nameOf(self, dispatch: Dispatch) -> str:
        customer = await self.customers.getById(dispatch.customerId)
        return customer.name if customer else ""

    async def record(self, record: DispatchRecord) -> None:
        entry = AuditEntry(
            action=record.action,
            entityType=AuditEntity.DISPATCH,
            entityId=record.dispatch.id,
            summary=record.summary,
            changes=record.changes,
            reason=record.reason,
        )
        await self.audit.record(record.context.actor(), entry)


# What the audit log compares when rolls come back: the status and what is
# still out.
def outState(status: str, items: Iterable[DispatchItem]) -> dict[str, Any]:
    out = list(items)
    weights = (item.weightKg for item in out)
    return {"status": status, "rollsOut": len(out), "kgOut": sum(weights, Decimal(0))}


# A moved roll's version bumps, so an open edit form is stale.
def bumpVersions(rolls: Sequence[Roll]) -> None:
    for roll in rolls:
        roll.version += 1
