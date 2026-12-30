# Dispatches, write side: check the chosen rolls, dispatch them against an
# invoice (through DispatchWriter), cancel a dispatch and take rolls back. A
# dispatch with a swap waiting for an admin can't be cancelled. Lock order:
# holds, then rolls (in id order), as everywhere else.

from abc import ABC, abstractmethod
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import (
    ACTION_DISPATCH_CANCEL,
    ACTION_DISPATCH_RETURN,
    AuditEntity,
)
from app.constants.const_dispatch import (
    DISPATCH_ALREADY_CANCELLED,
    DISPATCH_CANCELLED_SUMMARY,
    DISPATCH_CUSTOMER,
    DISPATCH_NEEDS_SCAN,
    DISPATCH_NOT_FOUND,
    DISPATCH_RETURN_ALL,
    DISPATCH_RETURNED_SUMMARY,
    DISPATCH_REVIEW_FIRST,
    DISPATCH_ROLLS_NOT_ON_IT,
    DispatchStatus,
)
from app.constants.const_rolls import MovementType
from app.constants.const_settings import SETTING_DISPATCH_REQUIRES_SCAN
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import ResourceNotFound, ValidationError
from app.models.model_dispatch import Dispatch, DispatchItem
from app.models.model_masters import Customer
from app.pkg.utils.text import pluralOf
from app.pkg.utils.time import nowUtc
from app.repositories.repo_dispatch import DispatchRepositoryInf
from app.repositories.repo_masters import PartyRepositoryInf
from app.repositories.repo_rolls import RollRepositoryInf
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
from app.services.service_dispatch_check import DispatchChecker
from app.services.service_dispatch_writer import (
    DispatchHeader,
    DispatchWrite,
    DispatchWriter,
    bumpVersions,
)
from app.services.service_dispatches import DispatchServiceInf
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
    rolls: RollRepositoryInf
    customers: PartyRepositoryInf[Customer]
    checker: DispatchChecker
    writer: DispatchWriter
    reads: DispatchServiceInf
    machine: RollStateMachine
    settings: SettingsServiceInf
    audit: AuditServiceInf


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
        self.rolls = deps.rolls
        self.customers = deps.customers
        self.checker = deps.checker
        self.writer = deps.writer
        self.reads = deps.reads
        self.machine = deps.machine
        self.settings = deps.settings
        self.audit = deps.audit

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
        if await self.settings.getBool(SETTING_DISPATCH_REQUIRES_SCAN):
            raise ValidationError(DISPATCH_NEEDS_SCAN)
        customer = await activeCustomer(self.customers, body.customerId, DISPATCH_CUSTOMER)
        header = DispatchHeader(
            customer=customer,
            invoiceNo=body.invoiceNo,
            invoiceDate=body.invoiceDate,
            transporter=body.transporter,
            vehicleNo=body.vehicleNo,
            lrNo=body.lrNo,
            clientRequestId=body.clientRequestId,
        )
        write = DispatchWrite(context, header, body.items, body.overrideReason)
        return (await self.writer.write(write)).id

    # Every roll still out comes back (available). Raises ResourceNotFound and
    # ValidationError (already cancelled, or a swap waits for an admin).
    async def cancel(self, context: AuthContext, change: DispatchCancel) -> DispatchDetailOut:
        async with transaction(self.session):
            dispatch = await self.liveDispatch(change.dispatchId)
            if dispatch.needsReview:
                raise ValidationError(DISPATCH_REVIEW_FIRST)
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
