# Building the rows a packing-list upload saves: the list, its lines and the
# comparison's lines, and a received roll as the matching reads it.

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.constants.const_reconciliation import (
    PACKING_LIST_SOURCE_EXCEL,
    PACKING_LIST_STATUS_CONFIRMED,
    ReconMode,
)
from app.constants.const_rolls import RollNumberMode, WeightBasis
from app.core.auth import AuthContext
from app.models.model_inwards import Roll
from app.models.model_reconciliation import InwardReconLine, PackingList, PackingListLine
from app.repositories.repo_reconciliation import InwardFacts
from app.schemas.schema_reconciliation import PackingListUploadIn
from app.services.service_recon_matching import ListLine, ReceivedRoll, ReconFinding, isPerRoll
from app.services.service_uploads import CheckedUpload, UploadedFile


# A packing list as uploaded: the inward, the form fields and the file.
@dataclass(frozen=True)
class ListUpload:
    inwardId: int
    fields: PackingListUploadIn
    file: UploadedFile


# A read list on its way in: what was sent, the checked file and its lines.
@dataclass(frozen=True)
class ListIntake:
    upload: ListUpload
    checked: CheckedUpload
    lines: list[ListLine]


# A new list to save: who uploads it, the inward, what was read, and when.
@dataclass(frozen=True)
class ListSave:
    context: AuthContext
    facts: InwardFacts
    intake: ListIntake
    at: datetime


# Where comparison lines go: the inward, and each list line's id by number.
@dataclass(frozen=True)
class LineTarget:
    inwardId: int
    lineIds: dict[int, int]


def newList(save: ListSave) -> PackingList:
    context, facts, intake, at = save.context, save.facts, save.intake, save.at
    fields = intake.upload.fields
    return PackingList(
        supplierId=facts.inward.supplierId,
        supplierListNo=fields.supplierListNo,
        supplierInvoiceNo=facts.inward.supplierInvoiceNo,
        inwardId=facts.inward.id,
        mode=(ReconMode.PER_ROLL if isPerRoll(intake.lines) else ReconMode.PER_SPEC).value,
        source=PACKING_LIST_SOURCE_EXCEL,
        sourceFileKey=intake.checked.key,
        sourceFileName=intake.checked.name,
        weightBasis=fields.weightBasis.value,
        status=PACKING_LIST_STATUS_CONFIRMED,
        createdBy=context.userId,
        confirmedBy=context.userId,
        confirmedAt=at,
    )


def listLineOf(packingList: PackingList, line: ListLine) -> PackingListLine:
    return PackingListLine(
        packingListId=packingList.id,
        lineNo=line.lineNo,
        supplierRollNo=line.supplierRollNo,
        film=line.film,
        treatment=line.treatment,
        micron=line.micron,
        widthMm=line.widthMm,
        lengthM=line.lengthM,
        rollCount=line.rolls,
        weightKg=line.weightKg,
        weightBasis=packingList.weightBasis,
    )


def reconLineOf(finding: ReconFinding, target: LineTarget) -> InwardReconLine:
    lineId = target.lineIds.get(finding.lineNo) if finding.lineNo is not None else None
    values: dict[str, Any] = {
        "inwardId": target.inwardId,
        "level": finding.level.value,
        "result": finding.result.value,
        "packingListLineId": lineId,
        "rollId": finding.rollId,
        "film": finding.film,
        "treatment": finding.treatment,
        "micron": finding.micron,
        "widthMm": finding.widthMm,
        "expectedRolls": finding.expectedRolls,
        "receivedRolls": finding.receivedRolls,
        "expectedKg": finding.expectedKg,
        "receivedKg": finding.receivedKg,
        "receivedWeightSource": finding.weightSource,
        "tolerancePct": finding.tolerancePct,
        "specDiff": finding.specDiff,
        "weightCompared": finding.weightCompared,
    }
    return InwardReconLine(**values)


# The number the supplier knows a roll by: the mill's roll number (kept apart
# when RollSync numbered the roll). The batch number is shared by many rolls,
# so it never identifies one.
def receivedOf(roll: Roll) -> ReceivedRoll:
    return ReceivedRoll(
        id=roll.id,
        supplierNo=roll.millRollNo if roll.rollNoSource == RollNumberMode.OWN else roll.rollNo,
        film=roll.film,
        treatment=roll.treatment,
        micron=roll.micron,
        widthMm=roll.widthMm,
        millKg=roll.millWeightKg,
        millBasis=WeightBasis(roll.millWeightBasis),
        coreKg=roll.coreWeightKg,
        scaleKg=roll.scaleWeightKg,
    )


def lineIdsOf(lines: Sequence[PackingListLine]) -> dict[int, int]:
    return {line.lineNo: line.id for line in lines}
