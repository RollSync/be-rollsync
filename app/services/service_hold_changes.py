# Holds, write side: create, add rolls, release and change. Rolls are locked
# in id order before their status changes, so two people holding the same
# rolls can't deadlock and only one can win.

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import (
    ACTION_HOLD_ADD_ROLLS,
    ACTION_HOLD_CREATE,
    ACTION_HOLD_RELEASE,
    ACTION_HOLD_UPDATE,
    AuditEntity,
)
from app.constants.const_holds import (
    HOLD_AUDITED_FIELDS,
    HOLD_CREATED_SUMMARY,
    HOLD_CUSTOMER,
    HOLD_EXPIRY_ADMIN_ONLY,
    HOLD_MAX_ROLLS,
    HOLD_NOT_FOUND,
    HOLD_RELEASED_SUMMARY,
    HOLD_ROLLS_ADDED_SUMMARY,
    HOLD_ROLLS_NOT_IN_HOLD,
    HOLD_TOO_MANY_ROLLS,
    HOLD_UPDATED_SUMMARY,
    HoldCloseReason,
)
from app.constants.const_rolls import MovementType
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import ConflictError, ResourceNotFound, ValidationError
from app.core.errors.http import Forbidden
from app.core.permissions import Permission
from app.models.model_holds import Hold
from app.models.model_masters import Customer
from app.pkg.utils.text import pluralOf
from app.pkg.utils.time import nowUtc
from app.repositories.repo_holds import HoldRepositoryInf
from app.repositories.repo_masters import PartyRepositoryInf
from app.schemas.schema_common import sentFields
from app.schemas.schema_holds import (
    HoldAddRollsIn,
    HoldCreateIn,
    HoldDetailOut,
    HoldReleaseIn,
    HoldUpdateIn,
)
from app.services.service_audit import AuditEntry, AuditServiceInf, changedFields
from app.services.service_customer_check import activeCustomer
from app.services.service_hold_expiry import HoldExpiryServiceInf
from app.services.service_hold_moves import HoldRollMover, RollsIn, RollsOut
from app.services.service_hold_notices import HoldNoticesInf
from app.services.service_hold_rules import ExpiryChoice, HoldClock, HoldPolicy, clockOf
from app.services.service_holds import HoldServiceInf
from app.services.service_offer_acceptance import OfferAcceptance, OfferAccepted, OfferHolding
from app.services.service_settings import SettingsServiceInf


@dataclass(frozen=True)
class HoldChangeServiceDependencies:
    session: AsyncSession
    holds: HoldRepositoryInf
    customers: PartyRepositoryInf[Customer]
    reads: HoldServiceInf
    mover: HoldRollMover
    expiry: HoldExpiryServiceInf
    notices: HoldNoticesInf
    audit: AuditServiceInf
    settings: SettingsServiceInf
    policy: HoldPolicy
    # holds made from an offer
    acceptance: OfferAcceptance
    zone: ZoneInfo


# One hold change to record: who, which hold, what happened.
@dataclass(frozen=True)
class HoldRecord:
    context: AuthContext
    hold: Hold
    action: str
    summary: str
    changes: dict[str, Any] | None = None
    reason: str | None = None


# What a change to a hold is checked against: the hold, who asks and when.
@dataclass(frozen=True)
class HoldEditScope:
    hold: Hold
    context: AuthContext
    clock: HoldClock


@dataclass(frozen=True)
class HoldUpdate:
    holdId: int
    body: HoldUpdateIn


@dataclass(frozen=True)
class HoldRollsAdd:
    holdId: int
    body: HoldAddRollsIn


@dataclass(frozen=True)
class HoldRelease:
    holdId: int
    body: HoldReleaseIn


class HoldChangeServiceInf(ABC):
    @abstractmethod
    async def createHold(self, context: AuthContext, body: HoldCreateIn) -> HoldDetailOut: ...

    @abstractmethod
    async def updateHold(self, context: AuthContext, change: HoldUpdate) -> HoldDetailOut: ...

    @abstractmethod
    async def addRolls(self, context: AuthContext, change: HoldRollsAdd) -> HoldDetailOut: ...

    @abstractmethod
    async def release(self, context: AuthContext, change: HoldRelease) -> HoldDetailOut: ...


class HoldChangeService(HoldChangeServiceInf):
    def __init__(self, deps: HoldChangeServiceDependencies) -> None:
        self.session = deps.session
        self.holds = deps.holds
        self.customers = deps.customers
        self.reads = deps.reads
        self.mover = deps.mover
        self.expiry = deps.expiry
        self.notices = deps.notices
        self.audit = deps.audit
        self.settings = deps.settings
        self.policy = deps.policy
        self.acceptance = deps.acceptance
        self.zone = deps.zone

    # Raises ValidationError (expiry, target date, customer, an offer that
    # can't be held from), RollsUnavailable (data.rolls: each roll that can't
    # be held, and why). A hold made from an offer marks it accepted. A retry
    # with the same clientRequestId returns the hold it made.
    async def createHold(self, context: AuthContext, body: HoldCreateIn) -> HoldDetailOut:
        async with transaction(self.session):
            existing = await self.holds.byClientRequest(body.clientRequestId)
            holdId = existing.id if existing else await self.newHold(context, body)
        return await self.reads.getHold(context, holdId)

    async def newHold(self, context: AuthContext, body: HoldCreateIn) -> int:
        clock = await clockOf(self.settings, self.zone)
        choice = ExpiryChoice(body.expiresAt, context.can(Permission.EXTEND_HOLDS))
        self.policy.ensureExpiry(choice, clock)
        self.policy.ensureTarget(body.targetDispatchDate, clock)
        customer = await activeCustomer(self.customers, body.customerId, HOLD_CUSTOMER)
        offer = (
            await self.acceptance.lockOffer(OfferHolding(body.offerId, customer.id, body.rollIds))
            if body.offerId is not None
            else None
        )
        await self.expireHoldsOf(body.rollIds, clock.now)
        hold = await self.holds.add(
            Hold(
                customerId=customer.id,
                offerId=body.offerId,
                expiresAt=body.expiresAt,
                targetDispatchDate=body.targetDispatchDate,
                notes=body.notes or None,
                clientRequestId=body.clientRequestId,
                createdBy=context.userId,
            )
        )
        await self.mover.holdRolls(RollsIn(hold, body.rollIds, context.userId))
        if offer is not None:
            await self.acceptance.accept(OfferAccepted(offer, hold, context, clock.now))
        summary = pluralOf(
            len(body.rollIds), HOLD_CREATED_SUMMARY, customer=customer.name, holdNo=hold.holdNo
        )
        await self.record(HoldRecord(context, hold, ACTION_HOLD_CREATE, summary))
        return hold.id

    # Raises ResourceNotFound, ConflictError, ValidationError (closed or due
    # hold, too many rolls) and RollsUnavailable.
    async def addRolls(self, context: AuthContext, change: HoldRollsAdd) -> HoldDetailOut:
        body = change.body
        async with transaction(self.session):
            hold = await self.openHold(change.holdId, body.version)
            held = await self.holds.openRollIds(hold.id)
            if len(held) + len(body.rollIds) > HOLD_MAX_ROLLS:
                reason = HOLD_TOO_MANY_ROLLS.format(maxRolls=HOLD_MAX_ROLLS)
                raise ValidationError.ofField("rollIds", reason)
            now = nowUtc()
            await self.expireHoldsOf(body.rollIds, now)
            await self.mover.holdRolls(RollsIn(hold, body.rollIds, context.userId))
            hold.version += 1
            summary = pluralOf(
                len(body.rollIds),
                HOLD_ROLLS_ADDED_SUMMARY,
                holdNo=hold.holdNo,
                customer=await self.nameOf(hold),
            )
            changes = changedFields({"rolls": len(held)}, {"rolls": len(held) + len(body.rollIds)})
            await self.record(HoldRecord(context, hold, ACTION_HOLD_ADD_ROLLS, summary, changes))
        return await self.reads.getHold(context, hold.id)

    # Release the sent rolls, or all; the hold closes when none are left.
    # Raises ResourceNotFound, ConflictError and ValidationError (closed or due
    # hold, rolls not in it).
    async def release(self, context: AuthContext, change: HoldRelease) -> HoldDetailOut:
        body = change.body
        async with transaction(self.session):
            hold = await self.openHold(change.holdId, body.version)
            held = await self.holds.openRollIds(hold.id)
            chosen = held if body.rollIds is None else body.rollIds
            strangers = set(chosen) - set(held)
            if strangers:
                reason = pluralOf(len(strangers), HOLD_ROLLS_NOT_IN_HOLD)
                raise ValidationError.ofField("rollIds", reason)
            before = {"status": hold.status, "rolls": len(held)}
            now = nowUtc()
            await self.mover.releaseRolls(
                RollsOut(hold, chosen, MovementType.RELEASE, context.userId, body.reason, now)
            )
            if len(chosen) == len(held):
                self.mover.closeHold(hold, HoldCloseReason.RELEASED, now)
                await self.notices.settled(hold.id, now)
            else:
                hold.version += 1
            summary = pluralOf(
                len(chosen),
                HOLD_RELEASED_SUMMARY,
                holdNo=hold.holdNo,
                customer=await self.nameOf(hold),
                reason=body.reason,
            )
            after = {"status": hold.status, "rolls": len(held) - len(chosen)}
            record = HoldRecord(
                context,
                hold,
                ACTION_HOLD_RELEASE,
                summary,
                changes=changedFields(before, after),
                reason=body.reason,
            )
            await self.record(record)
        return await self.reads.getHold(context, hold.id)

    # Change the sent fields; values equal to the current ones are ignored, so
    # nothing is saved when nothing differs. A new expiry needs EXTEND_HOLDS.
    # Raises ResourceNotFound, ConflictError, Forbidden and ValidationError.
    async def updateHold(self, context: AuthContext, change: HoldUpdate) -> HoldDetailOut:
        async with transaction(self.session):
            hold = await self.openHold(change.holdId, change.body.version)
            clock = await clockOf(self.settings, self.zone)
            updates = self.updatesOf(change.body, HoldEditScope(hold, context, clock))
            if updates:
                old = {key: getattr(hold, key) for key in updates}
                for key, value in updates.items():
                    setattr(hold, key, value)
                if "expiresAt" in updates:
                    hold.expiryChangedBy = context.userId
                    hold.expiryChangedAt = clock.now
                    await self.notices.settled(hold.id, clock.now)
                hold.version += 1
                summary = HOLD_UPDATED_SUMMARY.format(
                    holdNo=hold.holdNo,
                    customer=await self.nameOf(hold),
                    fields=", ".join(HOLD_AUDITED_FIELDS[key] for key in updates),
                )
                changes = changedFields(old, updates)
                await self.record(HoldRecord(context, hold, ACTION_HOLD_UPDATE, summary, changes))
        return await self.reads.getHold(context, change.holdId)

    # The sent values that differ from the hold's, checked. Raises Forbidden
    # (expiry without EXTEND_HOLDS) and ValidationError.
    def updatesOf(self, body: HoldUpdateIn, scope: HoldEditScope) -> dict[str, Any]:
        sent = {key: value for key, value in sentFields(body).items() if key in HOLD_AUDITED_FIELDS}
        if sent.get("notes") == "":
            sent["notes"] = None
        updates = {key: value for key, value in sent.items() if value != getattr(scope.hold, key)}
        if "expiresAt" in updates:
            if not scope.context.can(Permission.EXTEND_HOLDS):
                raise Forbidden(HOLD_EXPIRY_ADMIN_ONLY)
            self.policy.ensureExpiry(ExpiryChoice(body.expiresAt, extends=True), scope.clock)
        if "targetDispatchDate" in updates:
            self.policy.ensureTarget(body.targetDispatchDate, scope.clock)
        return updates

    # The hold, locked, at the version the screen read, and still open.
    # Raises ResourceNotFound, ConflictError and ValidationError.
    async def openHold(self, holdId: int, version: int) -> Hold:
        hold = await self.holds.get(holdId, forUpdate=True)
        if hold is None:
            raise ResourceNotFound(HOLD_NOT_FOUND)
        ConflictError.ensureCurrent(hold.version, version)
        self.policy.ensureOpen(hold, nowUtc())
        return hold

    # End the due holds these rolls are still in, so they can be held again.
    async def expireHoldsOf(self, rollIds: Sequence[int], now: datetime) -> None:
        due = await self.holds.dueHoldingIds(rollIds, now)
        if due:
            await self.expiry.expireHolds(due, now)

    async def nameOf(self, hold: Hold) -> str:
        customer = await self.customers.getById(hold.customerId)
        return customer.name if customer else ""

    async def record(self, record: HoldRecord) -> None:
        entry = AuditEntry(
            action=record.action,
            entityType=AuditEntity.HOLD,
            entityId=record.hold.id,
            summary=record.summary,
            changes=record.changes,
            reason=record.reason,
        )
        await self.audit.record(record.context.actor(), entry)
