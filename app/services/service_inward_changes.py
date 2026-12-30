# Changing a received delivery, one transaction per action with the inward
# locked: its details (supplier, invoice no. and date, received date) with the
# same checks as Receive stock and a version check, and cancelling it (admin,
# with a reason) while none of its rolls has moved since it arrived, which
# removes its rolls. Both return the inward as it now is.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import ACTION_INWARD_CANCEL, ACTION_INWARD_EDIT, AuditEntity
from app.constants.const_inward import (
    INWARD_CANCELLED_SUMMARY,
    INWARD_DETAIL_LABELS,
    INWARD_EDITED_SUMMARY,
    INWARD_HAS_PACKING_LIST,
    INWARD_IS_CANCELLED,
    INWARD_NOT_FOUND,
    INWARD_NUMBER_CLASH,
    INWARD_ROLLS_MOVED,
    INWARD_STATUS_CANCELLED,
    InwardReconStatus,
)
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import ConflictError, ResourceNotFound, ValidationError
from app.models.model_inwards import Inward
from app.pkg.utils.text import pluralOf
from app.pkg.utils.time import nowUtc
from app.repositories.repo_inward_rolls import InwardRollRepositoryInf, ReceivedLookup
from app.repositories.repo_inwards import InwardRepositoryInf
from app.schemas.schema_common import sentFields
from app.schemas.schema_inwards import InwardCancelIn, InwardDetailOut, InwardEditIn
from app.services.service_audit import AuditEntry, AuditServiceInf, changedFields
from app.services.service_draft_review import (
    DATE_FIELDS,
    SUPPLIER_FIELD,
    DetailCheck,
    DraftReviewInf,
)
from app.services.service_inwards import InwardServiceInf


@dataclass(frozen=True)
class InwardChangeServiceDependencies:
    session: AsyncSession
    inwards: InwardRepositoryInf
    rolls: InwardRollRepositoryInf
    review: DraftReviewInf
    reads: InwardServiceInf
    audit: AuditServiceInf


@dataclass(frozen=True)
class InwardEdit:
    inwardId: int
    body: InwardEditIn


@dataclass(frozen=True)
class InwardCancel:
    inwardId: int
    body: InwardCancelIn


class InwardChangeServiceInf(ABC):
    @abstractmethod
    async def editDetails(self, context: AuthContext, edit: InwardEdit) -> InwardDetailOut: ...

    @abstractmethod
    async def cancel(self, context: AuthContext, request: InwardCancel) -> InwardDetailOut: ...


class InwardChangeService(InwardChangeServiceInf):
    def __init__(self, deps: InwardChangeServiceDependencies) -> None:
        self.session = deps.session
        self.inwards = deps.inwards
        self.rolls = deps.rolls
        self.review = deps.review
        self.reads = deps.reads
        self.audit = deps.audit

    # Change the sent details; values equal to the current ones are ignored.
    # A new supplier must be active and must not already have rolls with this
    # delivery's numbers; dates can't be in the future. Raises
    # ResourceNotFound, ConflictError (stale version) and ValidationError.
    async def editDetails(self, context: AuthContext, edit: InwardEdit) -> InwardDetailOut:
        async with transaction(self.session):
            inward = await self.openInward(edit.inwardId)
            ConflictError.ensureCurrent(inward.version, edit.body.version)
            sent = sentFields(edit.body)
            updates = {
                key: value
                for key, value in sent.items()
                if key in INWARD_DETAIL_LABELS and getattr(inward, key) != value
            }
            if updates:
                await self.checkUpdates(inward, updates)
                await self.saveEdit(context, InwardUpdate(inward=inward, updates=updates))
        return await self.reads.getInward(context, edit.inwardId)

    # Remove the inward's rolls and mark it cancelled. Raises ResourceNotFound
    # and ValidationError (already cancelled, or rolls have moved; data.touchedRolls).
    async def cancel(self, context: AuthContext, request: InwardCancel) -> InwardDetailOut:
        async with transaction(self.session):
            inward = await self.openInward(request.inwardId)
            await self.rolls.lockRolls(inward.id)
            touched = await self.rolls.touchedRollCount(inward.id)
            if touched:
                message = pluralOf(touched, INWARD_ROLLS_MOVED)
                raise ValidationError(message, data={"touchedRolls": touched})
            removed = await self.rolls.deleteRolls(inward.id)
            inward.status = INWARD_STATUS_CANCELLED
            inward.cancelledBy = context.userId
            inward.cancelledAt = nowUtc()
            inward.cancelReason = request.body.reason
            inward.version += 1
            await self.inwards.reload(inward)
            summary = pluralOf(
                removed,
                INWARD_CANCELLED_SUMMARY,
                inwardNo=inward.inwardNo,
                reason=request.body.reason,
            )
            entry = AuditEntry(
                action=ACTION_INWARD_CANCEL,
                entityType=AuditEntity.INWARD,
                entityId=inward.id,
                summary=summary,
                reason=request.body.reason,
            )
            await self.audit.record(context.actor(), entry)
        return await self.reads.getInward(context, request.inwardId)

    # The inward, locked, and still confirmed. Raises ResourceNotFound and
    # ValidationError (cancelled).
    async def openInward(self, inwardId: int) -> Inward:
        inward = await self.inwards.get(inwardId, forUpdate=True)
        if inward is None:
            raise ResourceNotFound(INWARD_NOT_FOUND)
        if inward.status == INWARD_STATUS_CANCELLED:
            raise ValidationError(INWARD_IS_CANCELLED)
        return inward

    # Raises ResourceNotFound and ValidationError (supplier inactive or
    # already holding these roll numbers, a date in the future, or a new
    # supplier once the supplier's packing list was checked against it).
    async def checkUpdates(self, inward: Inward, updates: dict[str, Any]) -> None:
        supplierId = updates.get(SUPPLIER_FIELD)
        dates = {key: updates[key] for key in DATE_FIELDS if key in updates}
        await self.review.checkDetails(DetailCheck(supplierId=supplierId, dates=dates))
        if supplierId is None or supplierId == inward.supplierId:
            return
        if inward.reconStatus != InwardReconStatus.NONE:
            raise ValidationError.ofField(SUPPLIER_FIELD, INWARD_HAS_PACKING_LIST)
        await self.ensureNumbersFree(inward, supplierId)

    # The delivery's roll numbers, checked against the new supplier's other
    # rolls by the receiving rules. Raises ValidationError naming an inward.
    async def ensureNumbersFree(self, inward: Inward, supplierId: int) -> None:
        numbers = await self.rolls.inwardNumbers(inward.id)
        if numbers is None:
            return
        lookup = ReceivedLookup(
            supplierId=supplierId, mode=numbers.mode, keys=numbers.keys, excludeInwardId=inward.id
        )
        found = await self.rolls.receivedRollNumbers(lookup)
        if found:
            reason = INWARD_NUMBER_CLASH.format(inwardNo=next(iter(found.values())))
            raise ValidationError.ofField(SUPPLIER_FIELD, reason)

    async def saveEdit(self, context: AuthContext, update: "InwardUpdate") -> None:
        inward = update.inward
        old = {key: getattr(inward, key) for key in update.updates}
        for key, value in update.updates.items():
            setattr(inward, key, value)
        inward.version += 1
        await self.inwards.reload(inward)
        fields = ", ".join(INWARD_DETAIL_LABELS[key] for key in update.updates)
        entry = AuditEntry(
            action=ACTION_INWARD_EDIT,
            entityType=AuditEntity.INWARD,
            entityId=inward.id,
            summary=INWARD_EDITED_SUMMARY.format(inwardNo=inward.inwardNo, fields=fields),
            changes=changedFields(old, update.updates),
        )
        await self.audit.record(context.actor(), entry)


# The inward being edited and its new values.
@dataclass(frozen=True)
class InwardUpdate:
    inward: Inward
    updates: dict[str, Any]
