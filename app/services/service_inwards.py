# Inwards: Confirm turns a reviewed draft into an inward, its rolls and their
# first movement in one transaction, re-checking every row inside it first;
# the inward list, detail and rolls; and the rules the upload screen shows.
# Confirm is safe to retry: the same clientRequestId returns the same inward.

from abc import ABC, abstractmethod
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import ACTION_INWARD_CREATE, AuditEntity
from app.constants.const_inward import (
    CONFIRM_HAS_PROBLEMS,
    CONFIRM_HAS_WARNINGS,
    CONFIRM_NO_ROWS,
    DRAFT_NOT_FOUND,
    INWARD_CREATED_SUMMARY,
    INWARD_FIELDS,
    INWARD_FILE_TYPES,
    INWARD_NOT_FOUND,
    INWARD_SOURCE_EXCEL,
    INWARD_STATUS_CONFIRMED,
    REQUEST_ID_USED,
    DraftStatus,
)
from app.constants.const_rolls import WeightBasis
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import ConflictError, ResourceNotFound, ValidationError
from app.core.pagination import Page, PageParams, PageResult
from app.core.permissions import Permission
from app.models.model_inwards import Inward, InwardDraft
from app.pkg.utils.text import pluralOf
from app.pkg.utils.time import nowUtc
from app.repositories.repo_inward_drafts import (
    DraftCounts,
    DraftRowRepositoryInf,
    InwardDraftRepositoryInf,
)
from app.repositories.repo_inward_rolls import InwardRollRepositoryInf, RollsFromDraft
from app.repositories.repo_inwards import InwardRepositoryInf, InwardView
from app.schemas.schema_common import NamedRefOut, PersonOut
from app.schemas.schema_inwards import (
    InwardActionsOut,
    InwardColumnOut,
    InwardConfirmIn,
    InwardDetailOut,
    InwardFilters,
    InwardOut,
    InwardRollOut,
    UploadRulesOut,
)
from app.services.service_audit import AuditEntry, AuditServiceInf
from app.services.service_draft_review import DraftReviewInf


# The upload limits from config (MAX_UPLOAD_MB, IMPORT_MAX_ROWS).
@dataclass(frozen=True)
class ImportLimits:
    maxUploadMb: int
    maxRows: int


@dataclass(frozen=True)
class InwardListRequest:
    filters: InwardFilters
    params: PageParams


@dataclass(frozen=True)
class InwardRollsRequest:
    inwardId: int
    params: PageParams


# Who confirms what.
@dataclass(frozen=True)
class ConfirmRequest:
    context: AuthContext
    body: InwardConfirmIn


# How a Confirm ended: the new (or repeated) inward, or why it couldn't run.
@dataclass(frozen=True)
class ConfirmOutcome:
    inwardId: int | None = None
    refusal: ValidationError | None = None


@dataclass(frozen=True)
class InwardServiceDependencies:
    session: AsyncSession
    inwards: InwardRepositoryInf
    rolls: InwardRollRepositoryInf
    drafts: InwardDraftRepositoryInf
    rows: DraftRowRepositoryInf
    review: DraftReviewInf
    audit: AuditServiceInf
    limits: ImportLimits
    # the business's IANA time zone (TIMEZONE)
    timezone: str


class InwardServiceInf(ABC):
    @abstractmethod
    async def uploadRules(self) -> UploadRulesOut: ...

    @abstractmethod
    async def confirm(self, context: AuthContext, body: InwardConfirmIn) -> InwardDetailOut: ...

    @abstractmethod
    async def listInwards(self, request: InwardListRequest) -> Page[InwardOut]: ...

    @abstractmethod
    async def getInward(self, context: AuthContext, inwardId: int) -> InwardDetailOut: ...

    @abstractmethod
    async def listRolls(self, request: InwardRollsRequest) -> Page[InwardRollOut]: ...


class InwardService(InwardServiceInf):
    def __init__(self, deps: InwardServiceDependencies) -> None:
        self.session = deps.session
        self.inwards = deps.inwards
        self.rolls = deps.rolls
        self.drafts = deps.drafts
        self.rows = deps.rows
        self.review = deps.review
        self.audit = deps.audit
        self.limits = deps.limits
        self.timezone = deps.timezone

    async def uploadRules(self) -> UploadRulesOut:
        async with transaction(self.session):
            settings = await self.review.receivingSettings()
        return UploadRulesOut(
            maxUploadMb=self.limits.maxUploadMb,
            fileTypes=[fileType.value for fileType in INWARD_FILE_TYPES],
            maxRows=self.limits.maxRows,
            rollNumberMode=settings.mode,
            rollNumberPrefix=settings.prefix,
            weighOnReceipt=settings.weighOnReceipt,
            timezone=self.timezone,
            columns=[
                InwardColumnOut(
                    key=rule.key,
                    label=rule.label,
                    kind=rule.kind,
                    required=rule.isRequired(settings.mode),
                    aliases=list(rule.aliases),
                )
                for rule in INWARD_FIELDS
            ],
        )

    # Receive the draft. The re-check is saved even when Confirm is refused,
    # so the grid shows what stopped it. Raises ValidationError (no rows, rows
    # with problems, warnings not accepted, supplier inactive),
    # ResourceNotFound (draft) and ConflictError (request id used by someone
    # else, or a roll number taken by a Confirm running at the same moment).
    async def confirm(self, context: AuthContext, body: InwardConfirmIn) -> InwardDetailOut:
        request = ConfirmRequest(context=context, body=body)
        async with transaction(self.session):
            repeat = await self.repeatOf(request)
        if repeat is not None:
            return await self.getInward(context, repeat)
        outcome = await self.confirmDraft(request)
        if outcome.refusal is not None:
            raise outcome.refusal
        if outcome.inwardId is None:
            raise ResourceNotFound(DRAFT_NOT_FOUND)
        return await self.getInward(context, outcome.inwardId)

    # Lock the draft (a retry that lost the race finds it gone and returns
    # the inward the first attempt made), re-check it, then receive it.
    async def confirmDraft(self, request: ConfirmRequest) -> ConfirmOutcome:
        async with transaction(self.session):
            draft = await self.drafts.getDraft(request.body.draftId, forUpdate=True)
            if draft is None:
                return ConfirmOutcome(inwardId=await self.repeatOf(request))
            if draft.createdBy != request.context.userId or draft.status != DraftStatus.READY:
                raise ResourceNotFound(DRAFT_NOT_FOUND)
            await self.review.recheckAll(draft)
            counts = await self.rows.counts(draft.id)
            refusal = refusalOf(counts, request.body.acceptWarnings)
            if refusal is not None:
                return ConfirmOutcome(refusal=refusal)
            inward = await self.receive(request, draft)
            return ConfirmOutcome(inwardId=inward.id)

    # The inward this request already made, if any. Raises ConflictError when
    # someone else's inward used the id.
    async def repeatOf(self, request: ConfirmRequest) -> int | None:
        inward = await self.inwards.byClientRequest(request.body.clientRequestId)
        if inward is None:
            return None
        if inward.createdBy != request.context.userId:
            raise ConflictError(REQUEST_ID_USED)
        return inward.id

    # Create the inward, its rolls and their movements, record it, and delete
    # the draft (the stored file now belongs to the inward).
    # Raises ValidationError when the supplier is no longer active.
    async def receive(self, request: ConfirmRequest, draft: InwardDraft) -> Inward:
        context = request.context
        settings = await self.review.receivingSettings()
        supplier = await self.review.activeSupplier(draft.supplierId)
        inward = await self.inwards.add(inwardOf(request, draft))
        source = RollsFromDraft(
            draftId=draft.id,
            inwardId=inward.id,
            mode=settings.mode,
            prefix=settings.prefix,
            basis=WeightBasis(draft.millWeightBasis),
            weighedBy=context.userId,
            weighedAt=nowUtc(),
        )
        rollCount = await self.rolls.addRollsFromDraft(source)
        await self.rolls.addInwardMovements(inward.id, context.userId)
        inward = await self.inwards.reload(inward)
        summary = pluralOf(
            rollCount, INWARD_CREATED_SUMMARY, inwardNo=inward.inwardNo, supplier=supplier.name
        )
        entry = AuditEntry(
            action=ACTION_INWARD_CREATE,
            entityType=AuditEntity.INWARD,
            entityId=inward.id,
            summary=summary,
        )
        await self.audit.record(context.actor(), entry)
        await self.drafts.deleteDraft(draft.id)
        return inward

    async def listInwards(self, request: InwardListRequest) -> Page[InwardOut]:
        async with transaction(self.session):
            result = await self.inwards.pageViews(request.filters, request.params)
        items = [inwardOut(view) for view in result.items]
        return Page[InwardOut].build(PageResult(items=items, total=result.total), request.params)

    # The inward and what the caller may do with it. Raises ResourceNotFound.
    async def getInward(self, context: AuthContext, inwardId: int) -> InwardDetailOut:
        async with transaction(self.session):
            view = await self.inwards.view(inwardId)
            if view is None:
                raise ResourceNotFound(INWARD_NOT_FOUND)
            actions = await self.actionsOf(view, context)
        return InwardDetailOut(**inwardOut(view).model_dump(), actions=actions)

    # A confirmed inward can be edited by RECEIVE_STOCK, cancelled by
    # CANCEL_INWARD while none of its rolls has moved, and checked against
    # its supplier's packing list by RECONCILE.
    async def actionsOf(self, view: InwardView, context: AuthContext) -> InwardActionsOut:
        confirmed = view.inward.status == INWARD_STATUS_CONFIRMED
        mayCancel = confirmed and context.can(Permission.CANCEL_INWARD)
        touched = await self.rolls.touchedRollCount(view.inward.id) if mayCancel else None
        return InwardActionsOut(
            edit=confirmed and context.can(Permission.RECEIVE_STOCK),
            cancel=touched == 0,
            touchedRolls=touched,
            reconcile=confirmed
            and view.inward.supplierId is not None
            and context.can(Permission.RECONCILE),
        )

    async def listRolls(self, request: InwardRollsRequest) -> Page[InwardRollOut]:
        async with transaction(self.session):
            if await self.inwards.view(request.inwardId) is None:
                raise ResourceNotFound(INWARD_NOT_FOUND)
            result = await self.rolls.pageRolls(request.inwardId, request.params)
        items = [InwardRollOut.model_validate(roll) for roll in result.items]
        return Page[InwardRollOut].build(
            PageResult(items=items, total=result.total), request.params
        )


# Why Confirm can't run yet, or None when it can.
def refusalOf(counts: DraftCounts, acceptWarnings: bool) -> ValidationError | None:
    data = {"problemRows": counts.problemRows, "warningRows": counts.warningRows}
    if counts.rowCount == 0:
        return ValidationError(CONFIRM_NO_ROWS, data=data)
    if counts.problemRows:
        return ValidationError(pluralOf(counts.problemRows, CONFIRM_HAS_PROBLEMS), data=data)
    if counts.warningRows and not acceptWarnings:
        return ValidationError(pluralOf(counts.warningRows, CONFIRM_HAS_WARNINGS), data=data)
    return None


def inwardOf(request: ConfirmRequest, draft: InwardDraft) -> Inward:
    return Inward(
        supplierId=draft.supplierId,
        supplierInvoiceNo=draft.supplierInvoiceNo,
        supplierInvoiceDate=draft.supplierInvoiceDate,
        receivedOn=draft.receivedOn,
        source=INWARD_SOURCE_EXCEL,
        sourceFileKey=draft.sourceFileKey,
        sourceFileName=draft.sourceFileName,
        sourceFileSha256=draft.sourceFileSha256,
        clientRequestId=request.body.clientRequestId,
        createdBy=request.context.userId,
    )


def inwardOut(view: InwardView) -> InwardOut:
    inward = view.inward
    supplier = (
        NamedRefOut(id=inward.supplierId, name=view.supplierName)
        if inward.supplierId is not None and view.supplierName is not None
        else None
    )
    return InwardOut(
        id=inward.id,
        inwardNo=inward.inwardNo,
        supplier=supplier,
        supplierInvoiceNo=inward.supplierInvoiceNo,
        supplierInvoiceDate=inward.supplierInvoiceDate,
        receivedOn=inward.receivedOn,
        source=inward.source,
        fileName=inward.sourceFileName,
        status=inward.status,
        rollCount=view.rollCount,
        totalMillWeightKg=view.totalMillWeightKg,
        createdBy=PersonOut(id=inward.createdBy, fullName=view.createdByName),
        createdAt=inward.createdAt,
        version=inward.version,
        cancelledAt=inward.cancelledAt,
        cancelledBy=PersonOut(id=inward.cancelledBy, fullName=view.cancelledByName or "")
        if inward.cancelledBy is not None
        else None,
        cancelReason=inward.cancelReason,
        reconStatus=inward.reconStatus,
    )
