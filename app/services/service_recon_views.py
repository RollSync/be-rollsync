# How a packing-list check reads on the screen: its lines with the decisions
# each allows, the tiles, the claim, and what the caller may do. Pure
# functions over the stored rows.

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from app.constants.const_reconciliation import (
    DECISIONS_BY_RESULT,
    PACKING_LIST_FILE_TYPES,
    RESULT_ORDER,
    ReconDecision,
    ReconLevel,
    ReconMode,
    ReconResult,
    ReconStatus,
)
from app.constants.const_rolls import WeightBasis
from app.core.auth import AuthContext
from app.core.permissions import Permission
from app.models.model_reconciliation import InwardReconLine
from app.repositories.repo_reconciliation import InwardFacts, ListFacts, ReconRow
from app.schemas.schema_common import PersonOut
from app.schemas.schema_reconciliation import (
    PackingListOut,
    ReconActionsOut,
    ReconciliationOut,
    ReconClaimOut,
    ReconLineOut,
    ReconTotalsOut,
)
from app.services.service_spec_text import specText

ZERO = Decimal(0)


# What one inward's check holds now: the inward, its current list and the
# comparison's lines.
@dataclass(frozen=True)
class ReconSnapshot:
    facts: InwardFacts
    listFacts: ListFacts | None
    rows: Sequence[ReconRow]


# Builds the screen's answer; maxUploadMb: the largest file the upload takes.
class ReconView:
    def __init__(self, maxUploadMb: int) -> None:
        self.maxUploadMb = maxUploadMb

    def out(self, snapshot: ReconSnapshot, context: AuthContext) -> ReconciliationOut:
        inward = snapshot.facts.inward
        listed = snapshot.listFacts is not None
        lines = sorted((lineOut(row) for row in snapshot.rows), key=orderOf)
        differences = [line for line in lines if line.result != ReconResult.MATCHED]
        claims = [row.line for row in snapshot.rows if row.line.decision == ReconDecision.CLAIM]
        return ReconciliationOut(
            inwardId=inward.id,
            inwardNo=inward.inwardNo,
            supplier=snapshot.facts.supplier or "",
            invoiceNo=inward.supplierInvoiceNo,
            packingList=listOut(snapshot.listFacts) if snapshot.listFacts is not None else None,
            status=statusOf(differences) if listed else None,
            totals=totalsOf(snapshot.rows) if listed else None,
            differences=differences,
            matched=[line for line in lines if line.result == ReconResult.MATCHED],
            claim=claimOf(claims) if listed else None,
            actions=actionsOf(context, bool(claims)),
            fileTypes=[fileType.value for fileType in PACKING_LIST_FILE_TYPES],
            maxUploadMb=self.maxUploadMb,
        )


def listOut(facts: ListFacts) -> PackingListOut:
    packingList = facts.packingList
    return PackingListOut(
        id=packingList.id,
        listNo=packingList.listNo,
        supplierListNo=packingList.supplierListNo,
        mode=ReconMode(packingList.mode),
        weightBasis=WeightBasis(packingList.weightBasis),
        fileName=packingList.sourceFileName,
        lines=facts.lines,
        uploadedBy=PersonOut(id=packingList.createdBy, fullName=facts.uploadedBy),
        uploadedAt=packingList.createdAt,
    )


def lineOut(row: ReconRow) -> ReconLineOut:
    line = row.line
    return ReconLineOut(
        id=line.id,
        level=ReconLevel(line.level),
        result=ReconResult(line.result),
        supplierRollNo=row.supplierRollNo,
        rollId=line.rollId,
        rollNo=row.rollNo,
        spec=specText(line.film, line.treatment, line.micron, line.widthMm),
        listedRolls=line.expectedRolls,
        receivedRolls=line.receivedRolls,
        listedKg=line.expectedKg,
        receivedKg=line.receivedKg,
        differenceKg=line.weightDiffKg,
        differencePct=line.weightDiffPct,
        tolerancePct=line.tolerancePct,
        specDiff=line.specDiff,
        weightCompared=line.weightCompared,
        decision=ReconDecision(line.decision) if line.decision else None,
        decisions=list(decisionsOf(line)),
        decidedBy=(
            PersonOut(id=line.decidedBy, fullName=row.decidedBy)
            if line.decidedBy is not None and row.decidedBy is not None
            else None
        ),
        decidedAt=line.decidedAt,
        note=line.note,
    )


# The decisions a line allows: by its result; sending back needs a roll, so
# a spec total can't be rejected; once a roll was rejected (written off) the
# decision stays.
def decisionsOf(line: InwardReconLine) -> tuple[ReconDecision, ...]:
    if line.decision == ReconDecision.REJECT:
        return ()
    allowed = DECISIONS_BY_RESULT[ReconResult(line.result)]
    if line.level == ReconLevel.SPEC:
        return tuple(decision for decision in allowed if decision != ReconDecision.REJECT)
    return allowed


def orderOf(line: ReconLineOut) -> int:
    return RESULT_ORDER.index(line.result)


def statusOf(differences: Sequence[ReconLineOut]) -> ReconStatus:
    if any(line.decision is None for line in differences):
        return ReconStatus.OPEN
    return ReconStatus.DECIDED


# Listed and received: per roll each line is one roll; per spec each line
# carries its counts.
def totalsOf(rows: Sequence[ReconRow]) -> ReconTotalsOut:
    lines = [row.line for row in rows]

    def counted(result: ReconResult) -> int:
        return sum(1 for line in lines if line.result == result)

    return ReconTotalsOut(
        listedRolls=sum(line.expectedRolls or 0 for line in lines),
        listedKg=sum((line.expectedKg or ZERO for line in lines), ZERO),
        receivedRolls=sum(line.receivedRolls or 0 for line in lines),
        receivedKg=sum((line.receivedKg or ZERO for line in lines), ZERO),
        matched=counted(ReconResult.MATCHED),
        missing=counted(ReconResult.MISSING),
        weightMismatch=counted(ReconResult.WEIGHT_MISMATCH),
        extra=counted(ReconResult.EXTRA),
        specMismatch=counted(ReconResult.SPEC_MISMATCH),
    )


# What is claimed: each claimed line's shortfall (a missing roll's whole
# weight); rolls not received are counted apart from kg short.
def claimOf(claims: Sequence[InwardReconLine]) -> ReconClaimOut:
    missingRolls = 0
    shortKg = ZERO
    missingKg = ZERO
    for line in claims:
        short = max((line.expectedKg or ZERO) - (line.receivedKg or ZERO), ZERO)
        notReceived = max((line.expectedRolls or 0) - (line.receivedRolls or 0), 0)
        missingRolls += notReceived
        if notReceived and line.level == ReconLevel.ROLL:
            missingKg += short
        else:
            shortKg += short
    return ReconClaimOut(
        kg=missingKg + shortKg, missingRolls=missingRolls, shortKg=shortKg, lines=len(claims)
    )


def actionsOf(context: AuthContext, hasClaims: bool) -> ReconActionsOut:
    reconciles = context.can(Permission.RECONCILE)
    return ReconActionsOut(
        upload=reconciles,
        decide=context.can(Permission.DECIDE_RECONCILIATION),
        claimSheet=reconciles and hasClaims,
    )
