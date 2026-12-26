# Drafts of inwards received from a file, once uploaded (service_inward_upload
# makes them): the review screen's draft and rows, fixing and removing rows,
# changing the delivery details, discarding, and removing drafts left behind.
# Only the person who uploaded a draft sees it.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_inward import (
    DRAFT_NOT_FOUND,
    DRAFT_ROW_NOT_FOUND,
    DRAFT_STALE_READING_MINUTES,
    INWARD_FIELDS,
    STALE_DRAFTS_PER_RUN,
    DraftStatus,
)
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import ResourceNotFound
from app.core.logs import AppLogger
from app.core.pagination import Page, PageParams, PageResult
from app.models.model_inwards import InwardDraft, InwardDraftRow
from app.pkg.utils.time import nowUtc
from app.repositories.repo_inward_drafts import (
    DraftRowRepositoryInf,
    DraftRowsQuery,
    InwardDraftRepositoryInf,
    StaleDrafts,
)
from app.repositories.repo_inwards import InwardRepositoryInf
from app.schemas.schema_common import NamedRefOut
from app.schemas.schema_inwards import (
    CellNoteOut,
    DraftRowSavedOut,
    DraftRowView,
    InwardDetailsIn,
    InwardDetailsUpdateIn,
    InwardDraftOut,
    InwardDraftRowOut,
    InwardDraftRowUpdateIn,
    InwardRefOut,
)
from app.services.service_draft_review import DetailCheck, DraftReviewInf
from app.services.service_uploads import (
    UploadServiceInf,
)


# A row just changed, and the roll number key it had before.
@dataclass(frozen=True)
class RowFix:
    row: InwardDraftRow
    oldKey: str | None


@dataclass(frozen=True)
class DraftDetailsChange:
    draftId: int
    body: InwardDetailsUpdateIn


@dataclass(frozen=True)
class DraftRowsRequest:
    draftId: int
    view: DraftRowView
    params: PageParams


@dataclass(frozen=True)
class DraftRowRef:
    draftId: int
    rowNo: int


@dataclass(frozen=True)
class DraftRowChange:
    ref: DraftRowRef
    body: InwardDraftRowUpdateIn


@dataclass(frozen=True)
class InwardDraftServiceDependencies:
    session: AsyncSession
    drafts: InwardDraftRepositoryInf
    rows: DraftRowRepositoryInf
    inwards: InwardRepositoryInf
    review: DraftReviewInf
    uploads: UploadServiceInf
    retentionHours: int
    logger: AppLogger


class InwardDraftServiceInf(ABC):
    @abstractmethod
    async def listDrafts(
        self, context: AuthContext, params: PageParams
    ) -> Page[InwardDraftOut]: ...

    @abstractmethod
    async def getDraft(self, context: AuthContext, draftId: int) -> InwardDraftOut: ...

    @abstractmethod
    async def updateDetails(
        self, context: AuthContext, change: DraftDetailsChange
    ) -> InwardDraftOut: ...

    @abstractmethod
    async def listRows(
        self, context: AuthContext, request: DraftRowsRequest
    ) -> Page[InwardDraftRowOut]: ...

    @abstractmethod
    async def updateRow(self, context: AuthContext, change: DraftRowChange) -> DraftRowSavedOut: ...

    @abstractmethod
    async def deleteRow(self, context: AuthContext, ref: DraftRowRef) -> InwardDraftOut: ...

    @abstractmethod
    async def discardDraft(self, context: AuthContext, draftId: int) -> None: ...

    @abstractmethod
    async def removeStaleDrafts(self) -> int: ...


class InwardDraftService(InwardDraftServiceInf):
    def __init__(self, deps: InwardDraftServiceDependencies) -> None:
        self.session = deps.session
        self.drafts = deps.drafts
        self.rows = deps.rows
        self.inwards = deps.inwards
        self.review = deps.review
        self.uploads = deps.uploads
        self.retentionHours = deps.retentionHours
        self.logger = deps.logger

    async def listDrafts(self, context: AuthContext, params: PageParams) -> Page[InwardDraftOut]:
        async with transaction(self.session):
            result = await self.drafts.pageReady(context.userId, params)
            items = [await self.draftOut(item.draft.id) for item in result.items]
        return Page[InwardDraftOut].build(PageResult(items=items, total=result.total), params)

    async def getDraft(self, context: AuthContext, draftId: int) -> InwardDraftOut:
        async with transaction(self.session):
            await self.ownDraft(context, draftId)
            return await self.draftOut(draftId)

    # Change the delivery details and re-check every row (the supplier decides
    # the duplicate check, the weight basis the weight warnings).
    async def updateDetails(
        self, context: AuthContext, change: DraftDetailsChange
    ) -> InwardDraftOut:
        sent = change.body.model_dump(exclude_unset=True)
        async with transaction(self.session):
            draft = await self.ownDraft(context, change.draftId, forUpdate=True)
            merged = InwardDetailsIn.model_validate(detailsOf(draft) | sent)
            await self.review.checkDetails(DetailCheck.ofDetails(merged))
            for field, value in sent.items():
                setattr(draft, field, value)
            await self.drafts.reload(draft)
            await self.review.recheckAll(draft)
            return await self.draftOut(draft.id)

    async def listRows(
        self, context: AuthContext, request: DraftRowsRequest
    ) -> Page[InwardDraftRowOut]:
        query = DraftRowsQuery(
            draftId=request.draftId,
            attentionOnly=request.view == DraftRowView.ATTENTION,
            params=request.params,
        )
        async with transaction(self.session):
            await self.ownDraft(context, request.draftId)
            result = await self.rows.pageRows(query)
        items = [rowOut(row) for row in result.items]
        return Page[InwardDraftRowOut].build(
            PageResult(items=items, total=result.total), request.params
        )

    # Save a fix: the sent values replace the row's (no longer "copied from
    # above"), then the row and every row sharing its old or new roll number
    # are re-checked.
    async def updateRow(self, context: AuthContext, change: DraftRowChange) -> DraftRowSavedOut:
        async with transaction(self.session):
            draft = await self.ownDraft(context, change.ref.draftId, forUpdate=True)
            row = await self.ownRow(change.ref)
            oldKey = row.rollNoKey
            sent = change.body.model_dump(exclude_unset=True)
            for field, value in sent.items():
                setattr(row, field, value)
            row.filled = [field for field in row.filled if field not in sent]
            row = await self.rows.reload(row)
            await self.recheckAround(draft, RowFix(row=row, oldKey=oldKey))
            await self.drafts.touch(draft.id)
            return DraftRowSavedOut(row=rowOut(row), draft=await self.draftOut(draft.id))

    # Remove a row that isn't a roll (a note line, a blank line with a total).
    async def deleteRow(self, context: AuthContext, ref: DraftRowRef) -> InwardDraftOut:
        async with transaction(self.session):
            draft = await self.ownDraft(context, ref.draftId, forUpdate=True)
            row = await self.ownRow(ref)
            key = row.rollNoKey
            await self.rows.deleteRow(row)
            if key:
                await self.review.recheckRows(draft, await self.rows.rowsWithKeys(draft.id, {key}))
            await self.drafts.touch(draft.id)
            return await self.draftOut(draft.id)

    # Delete the draft, then its stored file.
    async def discardDraft(self, context: AuthContext, draftId: int) -> None:
        async with transaction(self.session):
            draft = await self.ownDraft(context, draftId, forUpdate=True)
            await self.drafts.deleteDraft(draft.id)
        await self.uploads.remove(draft.sourceFileKey)
        self.logger.info("inward draft discarded", draftId=draftId)

    # Remove drafts cut off while reading and drafts left unconfirmed past the
    # retention. Each is locked and checked again before it goes, so a draft
    # being confirmed right now is never touched. Returns how many went.
    async def removeStaleDrafts(self) -> int:
        stale = self.staleCutoffs()
        async with transaction(self.session):
            candidates = await self.drafts.staleDrafts(stale)
        removed = 0
        for candidate in candidates:
            if await self.removeIfStale(candidate.id, stale):
                await self.uploads.remove(candidate.sourceFileKey)
                removed += 1
        return removed

    async def removeIfStale(self, draftId: int, stale: StaleDrafts) -> bool:
        async with transaction(self.session):
            draft = await self.drafts.getDraft(draftId, forUpdate=True)
            if draft is None or not isStale(draft, stale):
                return False
            return await self.drafts.deleteDraft(draft.id) > 0

    def staleCutoffs(self) -> StaleDrafts:
        now = nowUtc()
        return StaleDrafts(
            readingBefore=now - timedelta(minutes=DRAFT_STALE_READING_MINUTES),
            readyBefore=now - timedelta(hours=self.retentionHours),
            limit=STALE_DRAFTS_PER_RUN,
        )

    async def recheckAround(self, draft: InwardDraft, fix: RowFix) -> None:
        keys = {key for key in (fix.oldKey, fix.row.rollNoKey) if key}
        sharing = await self.rows.rowsWithKeys(draft.id, keys) if keys else []
        others = [other for other in sharing if other.rowNo != fix.row.rowNo]
        await self.review.recheckRows(draft, [fix.row, *others])

    # The caller's ready draft. Raises ResourceNotFound for a missing draft,
    # someone else's, or one still being read.
    async def ownDraft(
        self, context: AuthContext, draftId: int, forUpdate: bool = False
    ) -> InwardDraft:
        draft = await self.drafts.getDraft(draftId, forUpdate)
        if draft is None or draft.createdBy != context.userId or draft.status != DraftStatus.READY:
            raise ResourceNotFound(DRAFT_NOT_FOUND)
        return draft

    async def ownRow(self, ref: DraftRowRef) -> InwardDraftRow:
        row = await self.rows.getRow(ref.draftId, ref.rowNo)
        if row is None:
            raise ResourceNotFound(DRAFT_ROW_NOT_FOUND)
        return row

    # The draft as the review screen shows it, with its totals and the inwards
    # it may repeat.
    async def draftOut(self, draftId: int) -> InwardDraftOut:
        async with transaction(self.session):
            found = await self.drafts.draftWithSupplier(draftId)
            if found is None:
                raise ResourceNotFound(DRAFT_NOT_FOUND)
            draft = found.draft
            counts = await self.rows.counts(draft.id)
            settings = await self.review.receivingSettings()
            sameFile = await self.inwards.latestWithFile(draft.sourceFileSha256)
            sameInvoice = await self.inwards.latestWithInvoice(
                draft.supplierId, draft.supplierInvoiceNo
            )
        return InwardDraftOut(
            id=draft.id,
            status=DraftStatus(draft.status),
            supplier=NamedRefOut(id=draft.supplierId, name=found.supplierName),
            supplierInvoiceNo=draft.supplierInvoiceNo,
            supplierInvoiceDate=draft.supplierInvoiceDate,
            receivedOn=draft.receivedOn,
            millWeightBasis=draft.millWeightBasis,
            fileName=draft.sourceFileName,
            fileBytes=draft.sourceFileBytes,
            rowCount=counts.rowCount,
            problemRows=counts.problemRows,
            warningRows=counts.warningRows,
            attentionRows=counts.attentionRows,
            unweighedRows=counts.unweighedRows,
            totalMillWeightKg=counts.totalMillWeightKg,
            rollNumberMode=settings.mode,
            weighOnReceipt=settings.weighOnReceipt,
            sameFile=InwardRefOut.model_validate(sameFile) if sameFile else None,
            sameInvoice=InwardRefOut.model_validate(sameInvoice) if sameInvoice else None,
            createdAt=draft.createdAt,
            updatedAt=draft.updatedAt,
        )


def rowOut(row: InwardDraftRow) -> InwardDraftRowOut:
    values = {rule.key: getattr(row, rule.key) for rule in INWARD_FIELDS}
    return InwardDraftRowOut(
        rowNo=row.rowNo,
        filled=list(row.filled),
        problems=[CellNoteOut.model_validate(note) for note in row.problems],
        warnings=[CellNoteOut.model_validate(note) for note in row.warnings],
        **values,
    )


def detailsOf(draft: InwardDraft) -> dict[str, object]:
    return {field: getattr(draft, field) for field in InwardDetailsIn.model_fields}


def isStale(draft: InwardDraft, stale: StaleDrafts) -> bool:
    if draft.status == DraftStatus.READING:
        return draft.updatedAt < stale.readingBefore
    return draft.updatedAt < stale.readyBefore
