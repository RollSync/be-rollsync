# Loading lists, write side: start a list, fill in its invoice details, plan
# extra rolls onto it, finish loading and abandon it (by hand, or the idle job
# for lists nobody touched for load_abandon_hours). Nothing here changes
# stock: only Finalize does.

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import (
    ACTION_LOAD_ABANDON,
    ACTION_LOAD_FINISH,
    ACTION_LOAD_OPEN,
    ACTION_LOAD_PLAN,
    ACTION_LOAD_UPDATE,
    AuditEntity,
)
from app.constants.const_dispatch import DISPATCH_CUSTOMER, ROLL_ON_LOAD
from app.constants.const_holds import ROLL_NOT_FOUND_FOR_HOLD, HoldStatus
from app.constants.const_loads import (
    ACTIVE_LOAD_STATUSES,
    LOAD_ABANDON_BATCH,
    LOAD_ABANDONED_SUMMARY,
    LOAD_FINISHED_SUMMARY,
    LOAD_HOLD_BUSY,
    LOAD_HOLD_EMPTY,
    LOAD_HOLD_NOT_ACTIVE,
    LOAD_HOLD_NOT_FOUND,
    LOAD_IDLE_REASON,
    LOAD_NOT_ACTIVE,
    LOAD_NOT_FOUND,
    LOAD_NOT_OPEN,
    LOAD_OPENED_SUMMARY,
    LOAD_PLAN_ADDED_SUMMARY,
    LOAD_PLAN_IN_HOLD,
    LOAD_PLAN_LOADED,
    LOAD_PLAN_NOT_ON_LIST,
    LOAD_PLAN_ON_LIST,
    LOAD_PLAN_REFUSED,
    LOAD_PLAN_REMOVED_SUMMARY,
    LOAD_UPDATED_SUMMARY,
    LoadStatus,
)
from app.constants.const_rolls import RollStatus
from app.constants.const_settings import SETTING_LOAD_ABANDON_HOURS
from app.core.auth import SYSTEM_ACTOR, Actor, AuthContext
from app.core.database import transaction
from app.core.errors.domain import (
    ConflictError,
    ResourceNotFound,
    RollsUnavailable,
    ValidationError,
)
from app.models.model_inwards import Roll
from app.models.model_loads import DispatchLoad
from app.models.model_masters import Customer
from app.pkg.utils.text import pluralOf
from app.pkg.utils.time import nowUtc
from app.repositories.repo_dispatch_rolls import DispatchRollRepositoryInf
from app.repositories.repo_holds import HoldRepositoryInf
from app.repositories.repo_load_scans import LoadScanRepositoryInf
from app.repositories.repo_loads import LoadPlan, LoadRepositoryInf, PlanRemoval
from app.repositories.repo_masters import PartyRepositoryInf
from app.repositories.repo_rolls import RollRepositoryInf
from app.schemas.schema_common import sentFields
from app.schemas.schema_loads import (
    LoadAbandonIn,
    LoadCreateIn,
    LoadDetailOut,
    LoadEditIn,
    LoadFinishIn,
    LoadPlanIn,
)
from app.services.service_audit import AuditEntry, AuditServiceInf, changedFields
from app.services.service_customer_check import activeCustomer
from app.services.service_dispatch_writer import InvoiceDate, ensureInvoiceDate
from app.services.service_hold_moves import HoldRollMover, RollRefusal, unavailableOf
from app.services.service_loads import LoadChange, LoadServiceInf
from app.services.service_settings import SettingsServiceInf


# A roll the office planned onto a list.
@dataclass(frozen=True)
class PlannedRoll:
    loadId: int
    rollId: int


class LoadChangeServiceInf(ABC):
    @abstractmethod
    async def createLoad(self, context: AuthContext, body: LoadCreateIn) -> LoadDetailOut: ...

    @abstractmethod
    async def editLoad(
        self, context: AuthContext, change: LoadChange[LoadEditIn]
    ) -> LoadDetailOut: ...

    @abstractmethod
    async def addPlanned(
        self, context: AuthContext, change: LoadChange[LoadPlanIn]
    ) -> LoadDetailOut: ...

    @abstractmethod
    async def removePlanned(self, context: AuthContext, planned: PlannedRoll) -> LoadDetailOut: ...

    @abstractmethod
    async def finish(
        self, context: AuthContext, change: LoadChange[LoadFinishIn]
    ) -> LoadDetailOut: ...

    @abstractmethod
    async def abandon(
        self, context: AuthContext, change: LoadChange[LoadAbandonIn]
    ) -> LoadDetailOut: ...

    @abstractmethod
    async def abandonIdle(self, now: datetime) -> int: ...


@dataclass(frozen=True)
class LoadChangeServiceDependencies:
    session: AsyncSession
    loads: LoadRepositoryInf
    scans: LoadScanRepositoryInf
    holds: HoldRepositoryInf
    rolls: RollRepositoryInf
    customers: PartyRepositoryInf[Customer]
    dispatchRolls: DispatchRollRepositoryInf
    mover: HoldRollMover
    reads: LoadServiceInf
    settings: SettingsServiceInf
    audit: AuditServiceInf
    zone: ZoneInfo


# One audit line about a list.
@dataclass(frozen=True)
class LoadRecord:
    actor: Actor
    load: DispatchLoad
    action: str
    summary: str
    reason: str | None = None
    changes: dict[str, Any] | None = None


# A list to abandon, by whom (None: the idle job) and why.
@dataclass(frozen=True)
class LoadAbandonment:
    load: DispatchLoad
    userId: int | None
    reason: str
    actor: Actor


class LoadChangeService(LoadChangeServiceInf):
    def __init__(self, deps: LoadChangeServiceDependencies) -> None:
        self.session = deps.session
        self.loads = deps.loads
        self.scans = deps.scans
        self.holds = deps.holds
        self.rolls = deps.rolls
        self.customers = deps.customers
        self.dispatchRolls = deps.dispatchRolls
        self.mover = deps.mover
        self.reads = deps.reads
        self.settings = deps.settings
        self.audit = deps.audit
        self.zone = deps.zone

    # Raises ValidationError (a hold that isn't active, has no rolls or is
    # already being loaded; an inactive customer). A retry with the same
    # clientRequestId returns the list it made.
    async def createLoad(self, context: AuthContext, body: LoadCreateIn) -> LoadDetailOut:
        async with transaction(self.session):
            existing = await self.loads.byClientRequest(body.clientRequestId)
            loadId = existing.id if existing else await self.newLoad(context, body)
        return await self.reads.getLoad(context, loadId)

    async def newLoad(self, context: AuthContext, body: LoadCreateIn) -> int:
        customerId = body.customerId
        if body.holdId is not None:
            customerId = await self.loadableHold(body.holdId)
        if customerId is None:
            raise ValidationError.ofField("customerId", DISPATCH_CUSTOMER.notFound)
        customer = await activeCustomer(self.customers, customerId, DISPATCH_CUSTOMER)
        load = await self.loads.add(
            DispatchLoad(
                customerId=customer.id,
                holdId=body.holdId,
                openedBy=context.userId,
                clientRequestId=body.clientRequestId,
            )
        )
        summary = LOAD_OPENED_SUMMARY.format(loadNo=load.loadNo, customer=customer.name)
        await self.record(LoadRecord(context.actor(), load, ACTION_LOAD_OPEN, summary))
        return load.id

    # The hold's customer. The hold is locked, so two lists can't start from
    # it at once. Raises ValidationError (field holdId).
    async def loadableHold(self, holdId: int) -> int:
        holds = await self.mover.lockHolds([holdId])
        if not holds:
            raise ValidationError.ofField("holdId", LOAD_HOLD_NOT_FOUND)
        hold = holds[0]
        if hold.status != HoldStatus.ACTIVE:
            raise ValidationError.ofField("holdId", LOAD_HOLD_NOT_ACTIVE)
        if not await self.holds.openRollIds(hold.id):
            raise ValidationError.ofField("holdId", LOAD_HOLD_EMPTY)
        busy = await self.loads.activeForHold(hold.id)
        if busy is not None:
            message = LOAD_HOLD_BUSY.format(holdNo=hold.holdNo, loadNo=busy.loadNo)
            raise ValidationError.ofField("holdId", message)
        return hold.customerId

    # Raises ResourceNotFound, ConflictError and ValidationError (the list is
    # finalized or abandoned).
    async def editLoad(self, context: AuthContext, change: LoadChange[LoadEditIn]) -> LoadDetailOut:
        async with transaction(self.session):
            load = await self.activeLoad(change.loadId, change.body.version)
            if change.body.dispatchDate is not None:
                date = InvoiceDate("dispatchDate", change.body.dispatchDate, self.zone)
                ensureInvoiceDate(date)
            fields = {
                key: value for key, value in sentFields(change.body).items() if key != "version"
            }
            before = {key: getattr(load, key) for key in fields}
            for key, value in fields.items():
                setattr(load, key, value)
            changes = changedFields(before, fields)
            if changes:
                load.version += 1
                load.lastActivityAt = nowUtc()
                summary = LOAD_UPDATED_SUMMARY.format(loadNo=load.loadNo)
                record = LoadRecord(
                    context.actor(), load, ACTION_LOAD_UPDATE, summary, None, changes
                )
                await self.record(record)
        return await self.reads.getLoad(context, change.loadId)

    # Raises ResourceNotFound, ValidationError (the list isn't open) and
    # RollsUnavailable naming each roll that can't be added and why.
    async def addPlanned(
        self, context: AuthContext, change: LoadChange[LoadPlanIn]
    ) -> LoadDetailOut:
        rollIds = change.body.rollIds
        async with transaction(self.session):
            load = await self.openLoad(change.loadId)
            rolls = await self.rolls.lockMany(rollIds)
            await self.ensurePlannable(load, rollIds, rolls)
            await self.loads.plan(LoadPlan(loadId=load.id, rollIds=rollIds, userId=context.userId))
            load.lastActivityAt = nowUtc()
            summary = pluralOf(len(rollIds), LOAD_PLAN_ADDED_SUMMARY, loadNo=load.loadNo)
            await self.record(LoadRecord(context.actor(), load, ACTION_LOAD_PLAN, summary))
        return await self.reads.getLoad(context, change.loadId)

    # Each roll exists, is available (not held), and isn't on the hold, the
    # list or another active list already.
    async def ensurePlannable(
        self, load: DispatchLoad, rollIds: list[int], rolls: list[Roll]
    ) -> None:
        found = {roll.id for roll in rolls}
        held = set(await self.holds.openRollIds(load.holdId)) if load.holdId else set()
        planned = set(await self.loads.plannedIds(load.id))
        others = await self.dispatchRolls.onLoads(rollIds, load.id)
        holders = await self.holds.holders(rollIds)
        refusals = [
            RollRefusal(rollId, None, ROLL_NOT_FOUND_FOR_HOLD)
            for rollId in rollIds
            if rollId not in found
        ]
        for roll in rolls:
            reason = None
            if roll.id in held:
                reason = LOAD_PLAN_IN_HOLD
            elif roll.id in planned:
                reason = LOAD_PLAN_ON_LIST
            elif roll.status != RollStatus.AVAILABLE:
                reason = unavailableOf(roll, holders.get(roll.id))
            elif roll.id in others:
                reason = ROLL_ON_LOAD.format(loadNo=others[roll.id])
            if reason is not None:
                refusals.append(RollRefusal(roll.id, roll.rollNo, reason))
        if refusals:
            raise RollsUnavailable(
                pluralOf(len(refusals), LOAD_PLAN_REFUSED),
                data={"rolls": [asdict(refusal) for refusal in refusals]},
            )

    # Raises ResourceNotFound and ValidationError (the list isn't open, the
    # roll isn't planned on it or is on the truck already).
    async def removePlanned(self, context: AuthContext, planned: PlannedRoll) -> LoadDetailOut:
        async with transaction(self.session):
            load = await self.openLoad(planned.loadId)
            truck = await self.scans.onTruck(load.id)
            if any(scan.rollId == planned.rollId for scan in truck):
                raise ValidationError(LOAD_PLAN_LOADED)
            now = nowUtc()
            removal = PlanRemoval(loadId=load.id, rollId=planned.rollId, at=now)
            if not await self.loads.unplan(removal):
                raise ValidationError(LOAD_PLAN_NOT_ON_LIST)
            load.lastActivityAt = now
            roll = await self.rolls.get(planned.rollId)
            summary = LOAD_PLAN_REMOVED_SUMMARY.format(
                rollNo=roll.rollNo if roll else planned.rollId, loadNo=load.loadNo
            )
            await self.record(LoadRecord(context.actor(), load, ACTION_LOAD_PLAN, summary))
        return await self.reads.getLoad(context, planned.loadId)

    # The phone is done: no more scans; the office finalizes the list.
    # Raises ResourceNotFound, ConflictError and ValidationError.
    async def finish(self, context: AuthContext, change: LoadChange[LoadFinishIn]) -> LoadDetailOut:
        async with transaction(self.session):
            load = await self.activeLoad(change.loadId, change.body.version)
            if load.status != LoadStatus.OPEN:
                raise ValidationError(LOAD_NOT_OPEN.format(status=load.status))
            now = nowUtc()
            load.status = LoadStatus.LOADED
            load.loadedAt = now
            load.loadedBy = context.userId
            load.lastActivityAt = now
            load.version += 1
            summary = LOAD_FINISHED_SUMMARY.format(loadNo=load.loadNo)
            await self.record(LoadRecord(context.actor(), load, ACTION_LOAD_FINISH, summary))
        return await self.reads.getLoad(context, change.loadId)

    # Rolls stay as they are (held rolls stay on hold). Raises
    # ResourceNotFound, ConflictError and ValidationError.
    async def abandon(
        self, context: AuthContext, change: LoadChange[LoadAbandonIn]
    ) -> LoadDetailOut:
        async with transaction(self.session):
            load = await self.activeLoad(change.loadId, change.body.version)
            abandonment = LoadAbandonment(load, context.userId, change.body.reason, context.actor())
            await self.abandonLoad(abandonment)
        return await self.reads.getLoad(context, change.loadId)

    # Open lists idle for load_abandon_hours, a batch per run (lists locked
    # elsewhere wait for the next run). Returns how many were abandoned.
    async def abandonIdle(self, now: datetime) -> int:
        async with transaction(self.session):
            hours = await self.settings.getInt(SETTING_LOAD_ABANDON_HOURS)
            loadIds = await self.loads.idleIds(now - timedelta(hours=hours), LOAD_ABANDON_BATCH)
            reason = LOAD_IDLE_REASON.format(hours=hours)
            for loadId in loadIds:
                load = await self.loads.get(loadId)
                if load is not None:
                    await self.abandonLoad(LoadAbandonment(load, None, reason, SYSTEM_ACTOR))
        return len(loadIds)

    async def abandonLoad(self, abandonment: LoadAbandonment) -> None:
        load = abandonment.load
        expected = await self.reads.expectedNow(load)
        load.status = LoadStatus.ABANDONED
        load.expectedRolls = expected
        load.abandonedAt = nowUtc()
        load.abandonedBy = abandonment.userId
        load.abandonReason = abandonment.reason
        load.version += 1
        summary = LOAD_ABANDONED_SUMMARY.format(loadNo=load.loadNo, reason=abandonment.reason)
        record = LoadRecord(
            abandonment.actor, load, ACTION_LOAD_ABANDON, summary, abandonment.reason
        )
        await self.record(record)

    # The list, locked, open. Raises ResourceNotFound and ValidationError.
    async def openLoad(self, loadId: int) -> DispatchLoad:
        load = await self.loads.get(loadId, forUpdate=True)
        if load is None:
            raise ResourceNotFound(LOAD_NOT_FOUND)
        if load.status != LoadStatus.OPEN:
            raise ValidationError(LOAD_NOT_OPEN.format(status=load.status))
        return load

    # The list, locked, at the version the screen read, open or loaded.
    # Raises ResourceNotFound, ConflictError and ValidationError.
    async def activeLoad(self, loadId: int, version: int) -> DispatchLoad:
        load = await self.loads.get(loadId, forUpdate=True)
        if load is None:
            raise ResourceNotFound(LOAD_NOT_FOUND)
        if load.status not in ACTIVE_LOAD_STATUSES:
            raise ValidationError(LOAD_NOT_ACTIVE.format(status=load.status))
        ConflictError.ensureCurrent(load.version, version)
        return load

    async def record(self, record: LoadRecord) -> None:
        entry = AuditEntry(
            action=record.action,
            entityType=AuditEntity.LOAD,
            entityId=record.load.id,
            summary=record.summary,
            changes=record.changes,
            reason=record.reason,
        )
        await self.audit.record(record.actor, entry)
