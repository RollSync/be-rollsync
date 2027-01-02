# The packing-list check of an inward (design 30): the supplier's list is
# uploaded (Excel or CSV), compared with the rolls received, and an admin
# decides each difference. Rolls are matched on the supplier's roll number;
# a list without roll numbers is compared per spec on rolls and kg.

from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import ConfigDict, Field, StringConstraints

from app.constants.const_reconciliation import (
    RECON_DECISIONS_MAX,
    ReconDecision,
    ReconLevel,
    ReconMode,
    ReconResult,
    ReconStatus,
)
from app.constants.const_rolls import WeightBasis
from app.schemas.schema_common import ApiModel, PersonOut, ShortText

ListNo = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


# The fields sent with the file. supplierListNo: the number printed on the
# supplier's list; weightBasis: whether its weights are net or gross (the
# received rolls are put on the same basis before comparing).
class PackingListUploadIn(ApiModel):
    supplierListNo: ListNo | None = None
    weightBasis: WeightBasis = WeightBasis.NET


# The same fields sent beside the file (multipart). The file is a form field
# too, so other fields are ignored here instead of refused.
class PackingListUploadForm(PackingListUploadIn):
    model_config = ConfigDict(extra="ignore")


# The uploaded list: who sent it in and the file it came from.
class PackingListOut(ApiModel):
    id: int
    listNo: str
    supplierListNo: str | None
    mode: ReconMode
    weightBasis: WeightBasis
    fileName: str | None
    lines: int
    uploadedBy: PersonOut
    uploadedAt: datetime


# One line of the comparison. For a roll line: the supplier's roll number,
# the roll received (None when missing) and the spec the list gave. For a
# spec line: the spec and the roll counts. Weights are on the list's basis;
# differenceKg and differencePct are received minus listed. specDiff names
# each spec field that differs: {"micron": ["20", "25"]} (list, received).
# weightCompared is False when the weights couldn't be compared (net against
# gross with no core weight): such a line isn't flagged for weight.
class ReconLineOut(ApiModel):
    id: int
    level: ReconLevel
    result: ReconResult
    supplierRollNo: str | None
    rollId: int | None
    rollNo: str | None
    spec: str
    listedRolls: int | None
    receivedRolls: int | None
    listedKg: Decimal | None
    receivedKg: Decimal | None
    differenceKg: Decimal | None
    differencePct: Decimal | None
    tolerancePct: Decimal | None
    specDiff: dict[str, list[str | None]] | None
    weightCompared: bool
    decision: ReconDecision | None
    decisions: list[ReconDecision]
    decidedBy: PersonOut | None
    decidedAt: datetime | None
    note: str | None


# The tiles: what the list had, what came, and how each roll came out.
class ReconTotalsOut(ApiModel):
    listedRolls: int
    listedKg: Decimal
    receivedRolls: int
    receivedKg: Decimal
    matched: int
    missing: int
    weightMismatch: int
    extra: int
    specMismatch: int


# What the supplier is asked for: the kg of every difference decided "claim"
# (a missing roll's whole weight, a short roll's shortfall).
class ReconClaimOut(ApiModel):
    kg: Decimal
    missingRolls: int
    shortKg: Decimal
    lines: int


# What the caller may do now.
class ReconActionsOut(ApiModel):
    upload: bool
    decide: bool
    claimSheet: bool


# The packing-list check of one inward. packingList is None until a list is
# uploaded (then everything else is empty). status: open while a difference
# is undecided. differences: every line that isn't a match; matched: the
# matches.
class ReconciliationOut(ApiModel):
    inwardId: int
    inwardNo: str
    supplier: str
    invoiceNo: str | None
    packingList: PackingListOut | None
    status: ReconStatus | None
    totals: ReconTotalsOut | None
    differences: list[ReconLineOut]
    matched: list[ReconLineOut]
    claim: ReconClaimOut | None
    actions: ReconActionsOut
    fileTypes: list[str]
    maxUploadMb: int


class ReconDecisionIn(ApiModel):
    lineId: Annotated[int, Field(gt=0)]
    decision: ReconDecision
    note: ShortText | None = None


# Save decisions for some or all differences at once (all or nothing). A
# decision already saved can be changed until the roll it rejects is written
# off.
class ReconDecisionsIn(ApiModel):
    decisions: Annotated[list[ReconDecisionIn], Field(min_length=1, max_length=RECON_DECISIONS_MAX)]
