# Uploading a delivery file into a new draft, in steps that each leave a clean
# state: the draft is recorded as 'reading' (one short transaction), its rows
# are read and checked a batch at a time (one transaction; reading runs on a
# worker thread), the original file is stored (no transaction held), and only
# then is it 'ready'. A file that can't be read removes its draft at once; a
# server stopped midway leaves a 'reading' draft the staleDrafts job removes.

import asyncio
from abc import ABC, abstractmethod
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from itertools import islice

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_files import FOLDER_INWARDS
from app.constants.const_inward import (
    FILE_MISSING_COLUMNS,
    FILE_NO_ROWS,
    FILE_REPEATED_COLUMN,
    INWARD_FIELDS,
    INWARD_FILE_TYPES,
    MAX_OPEN_DRAFTS_PER_USER,
    TOO_MANY_DRAFTS,
    DraftStatus,
)
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import ConflictError
from app.core.errors.http import ServiceUnavailable
from app.core.logs import AppLogger
from app.models.model_inwards import InwardDraft, InwardDraftRow
from app.pkg.excel.sheet_reader import SheetError
from app.pkg.excel.table_scanner import MissingColumns, RepeatedColumn
from app.repositories.repo_inward_drafts import DraftRowRepositoryInf, InwardDraftRepositoryInf
from app.schemas.schema_inwards import InwardDetailsIn, InwardDraftOut
from app.services.service_draft_review import DetailCheck, DraftReviewInf
from app.services.service_inward_drafts import InwardDraftServiceInf
from app.services.service_inward_reading import DeliveryFile, DeliveryReaderInf, ReadRow
from app.services.service_uploads import (
    CheckedUpload,
    UploadedFile,
    UploadKind,
    UploadServiceInf,
    fileProblem,
)

INWARD_UPLOAD = UploadKind(folder=FOLDER_INWARDS, fileTypes=INWARD_FILE_TYPES)
FIELD_LABELS = {rule.key: rule.label for rule in INWARD_FIELDS}


# A delivery file with its details, as uploaded.
@dataclass(frozen=True)
class DraftUpload:
    details: InwardDetailsIn
    file: UploadedFile


# An upload on its way into a draft: its details, the file, and what the checks found.
@dataclass(frozen=True)
class DraftIntake:
    details: InwardDetailsIn
    file: UploadedFile
    checked: CheckedUpload


@dataclass(frozen=True)
class InwardUploadServiceDependencies:
    session: AsyncSession
    drafts: InwardDraftRepositoryInf
    rows: DraftRowRepositoryInf
    review: DraftReviewInf
    uploads: UploadServiceInf
    reader: DeliveryReaderInf
    draftService: InwardDraftServiceInf
    # rows saved and held in memory at once (IMPORT_BATCH_ROWS)
    batchRows: int
    logger: AppLogger


class InwardUploadServiceInf(ABC):
    @abstractmethod
    async def createDraft(self, context: AuthContext, upload: DraftUpload) -> InwardDraftOut: ...


class InwardUploadService(InwardUploadServiceInf):
    def __init__(self, deps: InwardUploadServiceDependencies) -> None:
        self.session = deps.session
        self.drafts = deps.drafts
        self.rows = deps.rows
        self.review = deps.review
        self.uploads = deps.uploads
        self.reader = deps.reader
        self.draftService = deps.draftService
        self.batchRows = deps.batchRows
        self.logger = deps.logger

    # Read the file into a new draft and return it ready for review. Raises
    # ValidationError (details, file type or content), FileTooLarge,
    # ResourceNotFound (supplier), ConflictError (too many open drafts) and
    # ServiceUnavailable (file storage down).
    async def createDraft(self, context: AuthContext, upload: DraftUpload) -> InwardDraftOut:
        await self.review.checkDetails(DetailCheck.ofDetails(upload.details))
        await self.ensureRoomForDraft(context)
        checked = await self.uploads.check(upload.file, INWARD_UPLOAD)
        intake = DraftIntake(details=upload.details, file=upload.file, checked=checked)
        draft = await self.startDraft(context, intake)
        await self.fillDraft(draft, intake)
        await self.storeFile(draft, intake)
        async with transaction(self.session):
            await self.drafts.markReady(draft.id)
        self.logger.info("inward draft ready", draftId=draft.id, bytes=checked.sizeBytes)
        return await self.draftService.getDraft(context, draft.id)

    # Raises ConflictError when the user already has the most open drafts.
    async def ensureRoomForDraft(self, context: AuthContext) -> None:
        async with transaction(self.session):
            count = await self.drafts.countOpen(context.userId)
        if count >= MAX_OPEN_DRAFTS_PER_USER:
            raise ConflictError(TOO_MANY_DRAFTS.format(count=count))

    async def startDraft(self, context: AuthContext, intake: DraftIntake) -> InwardDraft:
        details, checked = intake.details, intake.checked
        draft = InwardDraft(
            status=DraftStatus.READING,
            supplierId=details.supplierId,
            supplierInvoiceNo=details.supplierInvoiceNo,
            supplierInvoiceDate=details.supplierInvoiceDate,
            receivedOn=details.receivedOn,
            millWeightBasis=details.millWeightBasis,
            sourceFileKey=checked.key,
            sourceFileName=checked.name,
            sourceFileBytes=checked.sizeBytes,
            sourceFileSha256=checked.sha256,
            createdBy=context.userId,
        )
        async with transaction(self.session):
            return await self.drafts.add(draft)

    # Read the rows in. A file that can't be read, or has no rolls, removes
    # the draft and raises ValidationError saying why.
    # The draft's id is kept first: a failed read rolls back, which expires
    # every loaded object.
    async def fillDraft(self, draft: InwardDraft, intake: DraftIntake) -> None:
        draftId = draft.id
        try:
            count = await self.readRows(draft, intake)
        except SheetError as err:
            await self.dropDraft(draftId)
            raise fileProblem(sheetMessage(err)) from err
        if count == 0:
            await self.dropDraft(draftId)
            raise fileProblem(FILE_NO_ROWS)

    # Save the rows a batch at a time (reading runs on a worker thread), then
    # check them all. Returns how many rows were read. The reader is closed
    # however this ends, while the file is still open.
    async def readRows(self, draft: InwardDraft, intake: DraftIntake) -> int:
        count = 0
        async with transaction(self.session):
            settings = await self.review.receivingSettings()
            delivery = DeliveryFile(intake.file.source, intake.checked.fileType, settings.mode)
            with closing(self.reader.rows(delivery)) as rows:
                while batch := await asyncio.to_thread(takeBatch, rows, self.batchRows):
                    await self.rows.addRows([draftRowOf(draft.id, read) for read in batch])
                    count += len(batch)
            if count:
                await self.review.recheckAll(draft)
        return count

    # Store the original. Storage being down removes the draft and is raised.
    async def storeFile(self, draft: InwardDraft, intake: DraftIntake) -> None:
        try:
            await self.uploads.store(intake.checked.key, intake.file.source)
        except ServiceUnavailable:
            await self.dropDraft(draft.id)
            raise

    async def dropDraft(self, draftId: int) -> None:
        async with transaction(self.session):
            await self.drafts.deleteDraft(draftId)


# Up to `size` rows from the reader (called on a worker thread).
def takeBatch(rows: Iterator[ReadRow], size: int) -> list[ReadRow]:
    return list(islice(rows, size))


def draftRowOf(draftId: int, read: ReadRow) -> InwardDraftRow:
    return InwardDraftRow(
        draftId=draftId,
        rowNo=read.rowNo,
        filled=sorted(read.filled),
        problems=[],
        warnings=[],
        **{rule.key: read.values.get(rule.key) for rule in INWARD_FIELDS},
    )


# The reader's message, with column names as the user sees them.
def sheetMessage(err: SheetError) -> str:
    if isinstance(err, MissingColumns):
        labels = ", ".join(FIELD_LABELS.get(key, key) for key in err.missing)
        return FILE_MISSING_COLUMNS.format(labels=labels)
    if isinstance(err, RepeatedColumn):
        return FILE_REPEATED_COLUMN.format(label=FIELD_LABELS.get(err.key, err.key))
    return err.message
