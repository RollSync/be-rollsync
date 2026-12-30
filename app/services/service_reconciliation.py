# The packing-list check of an inward (design 30). An upload reads the
# supplier's list, stores the file, and compares it with the rolls received
# in one transaction (a new upload replaces the earlier list and its
# decisions). An admin then decides each difference: accept, claim from the
# supplier, or reject (the roll is written off). The check never changes
# stock otherwise. Lock order: the inward, its comparison lines, then rolls.

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import AuditEntity
from app.constants.const_inward import INWARD_STATUS_CONFIRMED, InwardReconStatus
from app.constants.const_reconciliation import (
    AUDIT_LIST_UPLOAD,
    AUDIT_RECON_DECIDE,
    LIST_UPLOADED,
    PACKING_LIST_FILE_TYPES,
    PACKING_LIST_FOLDER,
    PACKING_LIST_REPLACED,
    PACKING_LIST_STATUS_CANCELLED,
    RECON_DECIDED,
    RECON_DECISION_LOCKED,
    RECON_DECISION_NOT_ALLOWED,
    RECON_INWARD_CANCELLED,
    RECON_INWARD_NOT_FOUND,
    RECON_LINE_NOT_FOUND,
    RECON_LINES_REPEATED,
    RECON_LIST_EXISTS,
    RECON_NO_LIST,
    RECON_NO_SUPPLIER,
    RECON_REJECT_REASON,
    RECON_ROLL_NOT_AVAILABLE,
    ReconDecision,
    ReconResult,
)
from app.constants.const_reports import ROLL_STATUS_LABELS
from app.constants.const_roll_edits import ROLL_WRITTEN_OFF_SUMMARY
from app.constants.const_rolls import MovementType, RollStatus
from app.constants.const_settings import SETTING_PACKING_WEIGHT_TOLERANCE_PCT
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import ConflictError, ResourceNotFound, ValidationError
from app.core.response.factory import FileDownload, FileStream
from app.models.model_reconciliation import InwardReconLine
from app.pkg.utils.text import pluralOf
from app.pkg.utils.time import nowUtc
from app.repositories.repo_reconciliation import (
    InwardFacts,
    ListNumber,
    ReconRepositoryInf,
)
from app.schemas.schema_masters import FilmOut, TreatmentOut
from app.schemas.schema_reconciliation import (
    PackingListUploadIn,
    ReconciliationOut,
    ReconDecisionIn,
    ReconDecisionsIn,
)
from app.services.service_audit import AuditEntry, AuditServiceInf
from app.services.service_claim_sheet import ClaimDocument, ClaimSheetMakerInf
from app.services.service_masters import NamedServiceInf
from app.services.service_packing_list_reading import ListFile, PackingListReader
from app.services.service_recon_matching import MatchInput, ReconFinding, matchLines
from app.services.service_recon_rows import (
    LineTarget,
    ListIntake,
    ListSave,
    ListUpload,
    lineIdsOf,
    listLineOf,
    newList,
    receivedOf,
    reconLineOf,
)
from app.services.service_recon_views import ReconSnapshot, ReconView, decisionsOf
from app.services.service_review_notices import ReconWaitingNotice, ReviewNoticesInf
from app.services.service_roll_edits import MoveRequest, RollEditServiceInf
from app.services.service_roll_fields import loadCatalogs
from app.services.service_roll_state import RollMove
from app.services.service_settings import SettingsServiceInf
from app.services.service_uploads import StoredDownload, UploadKind, UploadServiceInf

PACKING_LIST_UPLOAD = UploadKind(folder=PACKING_LIST_FOLDER, fileTypes=PACKING_LIST_FILE_TYPES)
DECISIONS_FIELD = "decisions"


# Decisions on one inward's differences.
@dataclass(frozen=True)
class ReconDecisions:
    inwardId: int
    body: ReconDecisionsIn


@dataclass(frozen=True)
class DecisionStep:
    facts: InwardFacts
    line: InwardReconLine
    sent: ReconDecisionIn
    at: datetime


# A roll sent back, and the inward whose check sent it.
@dataclass(frozen=True)
class RejectedRoll:
    rollId: int
    inwardNo: str


@dataclass(frozen=True)
class ReconciliationServiceDependencies:
    session: AsyncSession
    recon: ReconRepositoryInf
    uploads: UploadServiceInf
    reader: PackingListReader
    films: NamedServiceInf[FilmOut]
    treatments: NamedServiceInf[TreatmentOut]
    rollEdits: RollEditServiceInf
    settings: SettingsServiceInf
    notices: ReviewNoticesInf
    audit: AuditServiceInf
    claims: ClaimSheetMakerInf
    view: ReconView


class ReconciliationServiceInf(ABC):
    @abstractmethod
    async def getReconciliation(self, context: AuthContext, inwardId: int) -> ReconciliationOut: ...

    @abstractmethod
    async def uploadList(self, context: AuthContext, upload: ListUpload) -> ReconciliationOut: ...

    @abstractmethod
    async def listFile(self, inwardId: int) -> FileStream: ...

    @abstractmethod
    async def decide(
        self, context: AuthContext, decisions: ReconDecisions
    ) -> ReconciliationOut: ...

    @abstractmethod
    async def claimSheet(self, inwardId: int) -> FileDownload: ...


class ReconciliationService(ReconciliationServiceInf):
    def __init__(self, deps: ReconciliationServiceDependencies) -> None:
        self.session = deps.session
        self.recon = deps.recon
        self.uploads = deps.uploads
        self.reader = deps.reader
        self.films = deps.films
        self.treatments = deps.treatments
        self.rollEdits = deps.rollEdits
        self.settings = deps.settings
        self.notices = deps.notices
        self.audit = deps.audit
        self.claims = deps.claims
        self.view = deps.view

    # Raises ResourceNotFound for an unknown inward.
    async def getReconciliation(self, context: AuthContext, inwardId: int) -> ReconciliationOut:
        async with transaction(self.session):
            snapshot = await self.snapshot(inwardId)
        return self.view.out(snapshot, context)

    # Raises ResourceNotFound, ValidationError (a cancelled inward, a file
    # that can't be read or has values to fix) and ConflictError (the
    # supplier's list number is on another inward).
    async def uploadList(self, context: AuthContext, upload: ListUpload) -> ReconciliationOut:
        async with transaction(self.session):
            await self.usableInward(upload.inwardId, forUpdate=False)
        checked = await self.uploads.check(upload.file, PACKING_LIST_UPLOAD)
        catalogs = await loadCatalogs(self.films, self.treatments)
        listFile = ListFile(upload.file.source, checked.fileType, catalogs)
        lines = await asyncio.to_thread(self.reader.lines, listFile)
        await self.uploads.store(checked.key, upload.file.source)
        saved = False
        try:
            async with transaction(self.session):
                await self.saveList(context, ListIntake(upload, checked, lines))
            saved = True
        finally:
            if not saved:
                await self.uploads.remove(checked.key)
        return await self.getReconciliation(context, upload.inwardId)

    # Raises ResourceNotFound when the inward has no list (or its file is gone).
    async def listFile(self, inwardId: int) -> FileStream:
        async with transaction(self.session):
            current = await self.recon.currentList(inwardId)
        packingList = current.packingList if current else None
        if packingList is None or packingList.sourceFileKey is None:
            raise ResourceNotFound(RECON_NO_LIST)
        name = packingList.sourceFileName or packingList.sourceFileKey.rsplit("/", 1)[-1]
        return await self.uploads.open(StoredDownload(key=packingList.sourceFileKey, fileName=name))

    # Raises ResourceNotFound (an unknown inward, or a line not in the
    # current check) and ValidationError (a decision the line doesn't allow,
    # a rejected roll's decision changed, or a roll no longer available).
    async def decide(self, context: AuthContext, decisions: ReconDecisions) -> ReconciliationOut:
        wanted = {item.lineId: item for item in decisions.body.decisions}
        if len(wanted) != len(decisions.body.decisions):
            raise ValidationError.ofField(DECISIONS_FIELD, RECON_LINES_REPEATED)
        async with transaction(self.session):
            facts = await self.usableInward(decisions.inwardId, forUpdate=True)
            lines = await self.recon.lockLines(facts.inward.id, sorted(wanted))
            if len(lines) != len(wanted):
                raise ResourceNotFound(RECON_LINE_NOT_FOUND)
            at = nowUtc()
            changed = 0
            for line in lines:
                step = DecisionStep(facts, line, wanted[line.id], at)
                changed += await self.applyDecision(context, step)
            await self.recon.flush()
            await self.markStatus(facts)
            await self.recordDecisions(context, facts, changed)
        return await self.getReconciliation(context, decisions.inwardId)

    # Raises ResourceNotFound when there is no list, ValidationError when no
    # difference is decided "claim" or the letterhead isn't filled in.
    async def claimSheet(self, inwardId: int) -> FileDownload:
        async with transaction(self.session):
            snapshot = await self.snapshot(inwardId)
        if snapshot.listFacts is None:
            raise ResourceNotFound(RECON_NO_LIST)
        return await self.claims.claimSheet(ClaimDocument(snapshot=snapshot))

    async def snapshot(self, inwardId: int) -> ReconSnapshot:
        facts = await self.recon.inward(inwardId)
        if facts is None:
            raise ResourceNotFound(RECON_INWARD_NOT_FOUND)
        listFacts = await self.recon.currentList(inwardId)
        rows = await self.recon.currentRows(inwardId) if listFacts is not None else []
        return ReconSnapshot(facts=facts, listFacts=listFacts, rows=rows)

    # A confirmed inward with a supplier. Raises ResourceNotFound or ValidationError.
    async def usableInward(self, inwardId: int, forUpdate: bool) -> InwardFacts:
        facts = await self.recon.inward(inwardId, forUpdate=forUpdate)
        if facts is None:
            raise ResourceNotFound(RECON_INWARD_NOT_FOUND)
        if facts.inward.status != INWARD_STATUS_CONFIRMED:
            raise ValidationError(RECON_INWARD_CANCELLED)
        if facts.inward.supplierId is None:
            raise ValidationError(RECON_NO_SUPPLIER)
        return facts

    # Set aside the earlier list and its comparison, save the new list and
    # its lines, compare it with the rolls, and tell admins of differences.
    async def saveList(self, context: AuthContext, intake: ListIntake) -> None:
        facts = await self.usableInward(intake.upload.inwardId, forUpdate=True)
        await self.ensureListNumberFree(facts, intake.upload.fields)
        at = nowUtc()
        await self.replaceCurrent(context, facts.inward.id, at)
        packingList = await self.recon.addList(newList(ListSave(context, facts, intake, at)))
        listLines = [listLineOf(packingList, line) for line in intake.lines]
        await self.recon.addListLines(listLines)
        findings = await self.findingsFor(facts, intake)
        target = LineTarget(inwardId=facts.inward.id, lineIds=lineIdsOf(listLines))
        await self.recon.addReconLines([reconLineOf(finding, target) for finding in findings])
        differences = sum(1 for finding in findings if finding.result != ReconResult.MATCHED)
        facts.inward.reconStatus = (
            InwardReconStatus.OPEN if differences else InwardReconStatus.CLEAR
        )
        if differences:
            await self.notices.reconWaiting(
                ReconWaitingNotice(
                    inwardId=facts.inward.id,
                    inwardNo=facts.inward.inwardNo,
                    listId=packingList.id,
                    supplier=facts.supplier or "",
                    differences=differences,
                )
            )
        entry = AuditEntry(
            action=AUDIT_LIST_UPLOAD,
            entityType=AuditEntity.INWARD,
            entityId=facts.inward.id,
            summary=pluralOf(differences, LIST_UPLOADED, listNo=packingList.listNo),
        )
        await self.audit.record(context.actor(), entry)

    async def ensureListNumberFree(self, facts: InwardFacts, fields: PackingListUploadIn) -> None:
        if fields.supplierListNo is None or facts.inward.supplierId is None:
            return
        number = ListNumber(
            supplierId=facts.inward.supplierId,
            supplierListNo=fields.supplierListNo,
            inwardId=facts.inward.id,
        )
        if await self.recon.listNumberTaken(number):
            raise ConflictError(
                RECON_LIST_EXISTS.format(
                    supplier=facts.supplier or "", supplierListNo=fields.supplierListNo
                )
            )

    async def replaceCurrent(self, context: AuthContext, inwardId: int, at: datetime) -> None:
        current = await self.recon.currentList(inwardId)
        if current is not None:
            current.packingList.status = PACKING_LIST_STATUS_CANCELLED
            current.packingList.cancelledBy = context.userId
            current.packingList.cancelledAt = at
            current.packingList.cancelReason = PACKING_LIST_REPLACED
            await self.recon.flush()
        await self.recon.supersede(inwardId, at)

    async def findingsFor(self, facts: InwardFacts, intake: ListIntake) -> list[ReconFinding]:
        rolls = await self.recon.receivedRolls(facts.inward.id)
        return matchLines(
            MatchInput(
                lines=intake.lines,
                basis=intake.upload.fields.weightBasis,
                rolls=[receivedOf(roll) for roll in rolls],
                tolerances=await self.recon.tolerances(),
                defaultTolerance=await self.settings.getNumber(
                    SETTING_PACKING_WEIGHT_TOLERANCE_PCT
                ),
            )
        )

    # Save one decision; a reject writes the roll off. Returns 1 when the
    # line changed, 0 when it already had this decision and note.
    async def applyDecision(self, context: AuthContext, step: DecisionStep) -> int:
        line, sent = step.line, step.sent
        if line.decision == ReconDecision.REJECT:
            if sent.decision != ReconDecision.REJECT:
                raise ValidationError.ofField(DECISIONS_FIELD, RECON_DECISION_LOCKED)
            return 0
        if sent.decision not in decisionsOf(line):
            message = RECON_DECISION_NOT_ALLOWED.format(decision=sent.decision.value.capitalize())
            raise ValidationError.ofField(DECISIONS_FIELD, message)
        if line.decision == sent.decision and line.note == sent.note:
            return 0
        if sent.decision == ReconDecision.REJECT and line.rollId is not None:
            await self.rejectRoll(context, RejectedRoll(line.rollId, step.facts.inward.inwardNo))
        line.decision = sent.decision.value
        line.decidedBy = context.userId
        line.decidedAt = step.at
        line.note = sent.note
        return 1

    # The roll goes back to the supplier: written off, if it is still
    # available. Raises ValidationError otherwise.
    async def rejectRoll(self, context: AuthContext, rejected: RejectedRoll) -> None:
        roll = await self.rollEdits.lockedRoll(rejected.rollId)
        if roll.status != RollStatus.AVAILABLE:
            status = ROLL_STATUS_LABELS[RollStatus(roll.status)].lower()
            raise ValidationError.ofField(
                DECISIONS_FIELD, RECON_ROLL_NOT_AVAILABLE.format(rollNo=roll.rollNo, status=status)
            )
        reason = RECON_REJECT_REASON.format(inwardNo=rejected.inwardNo)
        move = RollMove(type=MovementType.WRITE_OFF, userId=context.userId, reason=reason)
        summary = ROLL_WRITTEN_OFF_SUMMARY.format(rollNo=roll.rollNo, reason=reason)
        await self.rollEdits.moveRoll(MoveRequest(context, roll, move, summary))

    # Open while a difference is undecided, clear once every one is.
    async def markStatus(self, facts: InwardFacts) -> None:
        rows = await self.recon.currentRows(facts.inward.id)
        undecided = any(
            row.line.result != ReconResult.MATCHED and row.line.decision is None for row in rows
        )
        facts.inward.reconStatus = inwardStatusOf(undecided)

    async def recordDecisions(self, context: AuthContext, facts: InwardFacts, changed: int) -> None:
        if not changed:
            return
        entry = AuditEntry(
            action=AUDIT_RECON_DECIDE,
            entityType=AuditEntity.INWARD,
            entityId=facts.inward.id,
            summary=pluralOf(changed, RECON_DECIDED),
        )
        await self.audit.record(context.actor(), entry)


# Open while any line still waits on a decision, else clear.
def inwardStatusOf(waiting: int | bool) -> InwardReconStatus:
    return InwardReconStatus.OPEN if waiting else InwardReconStatus.CLEAR
