# Receiving stock: the delivery details, the draft an uploaded file is read
# into and its rows, Confirm, and the inwards it creates.

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import ConfigDict, Field, StringConstraints

from app.constants.const_inward import DraftStatus, FieldKind, InwardReconStatus
from app.constants.const_rolls import RollNumberMode, RollStatus, WeightBasis
from app.schemas.schema_common import (
    ApiModel,
    NamedRefOut,
    PatchModel,
    PersonOut,
    Reason,
    Version,
)

INVOICE_NO_MAX_LENGTH = 60
# The longest text a review-grid cell accepts (each column has its own, smaller rule).
CELL_MAX_LENGTH = 1000

InvoiceNo = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=INVOICE_NO_MAX_LENGTH),
]
CellText = Annotated[str, StringConstraints(max_length=CELL_MAX_LENGTH)]


# The delivery's details, sent with the file (as form fields) and changeable later.
class InwardDetailsIn(ApiModel):
    supplierId: Annotated[int, Field(gt=0)]
    supplierInvoiceNo: InvoiceNo
    supplierInvoiceDate: date
    receivedOn: date
    millWeightBasis: WeightBasis


# The same details sent as form fields beside the file (multipart). The file is
# a form field too, so other fields are ignored here instead of refused.
class InwardDetailsForm(InwardDetailsIn):
    model_config = ConfigDict(extra="ignore")


class InwardDetailsUpdateIn(PatchModel):
    supplierId: Annotated[int, Field(gt=0)] | None = None
    supplierInvoiceNo: InvoiceNo | None = None
    supplierInvoiceDate: date | None = None
    receivedOn: date | None = None
    millWeightBasis: WeightBasis | None = None


# An inward that matches something about a draft (the same file, the same invoice).
class InwardRefOut(ApiModel):
    id: int
    inwardNo: str
    receivedOn: date


class InwardDraftOut(ApiModel):
    id: int
    status: DraftStatus
    supplier: NamedRefOut
    supplierInvoiceNo: str
    supplierInvoiceDate: date
    receivedOn: date
    millWeightBasis: WeightBasis
    fileName: str
    fileBytes: int
    rowCount: int
    # rows Confirm is waiting for: a problem to fix (weighing included)
    problemRows: int
    # rows with a weight warning (Confirm asks to accept them)
    warningRows: int
    # rows with a problem or a warning or both: the "Needs attention" view
    attentionRows: int
    # rows still without a scale weight (a problem only when weighing on arrival is on)
    unweighedRows: int
    # sum of the mill weights that are valid numbers
    totalMillWeightKg: Decimal
    # how Confirm will number the rolls, and whether it needs every roll weighed
    rollNumberMode: RollNumberMode
    weighOnReceipt: bool
    # an inward already received from the same file, or with the same supplier invoice
    sameFile: InwardRefOut | None
    sameInvoice: InwardRefOut | None
    createdAt: datetime
    updatedAt: datetime


# A note against one value in the review grid.
class CellNoteOut(ApiModel):
    field: str
    message: str


class InwardDraftRowOut(ApiModel):
    rowNo: int
    rollNo: str | None
    film: str | None
    treatment: str | None
    micron: str | None
    widthMm: str | None
    lengthM: str | None
    millWeightKg: str | None
    coreWeightKg: str | None
    scaleWeightKg: str | None
    supplierRollNo: str | None
    locationCode: str | None
    remarks: str | None
    # values copied from the row above ("-" in the file)
    filled: list[str]
    problems: list[CellNoteOut]
    warnings: list[CellNoteOut]


# A fix typed into the review grid. Any value may be cleared (sent as null).
class InwardDraftRowUpdateIn(PatchModel):
    rollNo: CellText | None = None
    film: CellText | None = None
    treatment: CellText | None = None
    micron: CellText | None = None
    widthMm: CellText | None = None
    lengthM: CellText | None = None
    millWeightKg: CellText | None = None
    coreWeightKg: CellText | None = None
    scaleWeightKg: CellText | None = None
    supplierRollNo: CellText | None = None
    locationCode: CellText | None = None
    remarks: CellText | None = None

    @classmethod
    def clearableFields(cls) -> set[str]:
        return set(cls.model_fields)


# Which rows of a draft to list: all, or only those needing attention.
class DraftRowView(StrEnum):
    ALL = "all"
    ATTENTION = "attention"


# Confirm a draft. clientRequestId makes a retry return the same inward;
# acceptWarnings says the user has seen the weight warnings.
class InwardConfirmIn(ApiModel):
    draftId: Annotated[int, Field(gt=0)]
    clientRequestId: UUID
    acceptWarnings: bool = False


class InwardOut(ApiModel):
    id: int
    inwardNo: str
    supplier: NamedRefOut | None
    supplierInvoiceNo: str | None
    supplierInvoiceDate: date | None
    receivedOn: date
    source: str
    fileName: str | None
    status: str
    rollCount: int
    totalMillWeightKg: Decimal
    createdBy: PersonOut
    createdAt: datetime
    # sent back with an edit of the delivery details
    version: int
    cancelledAt: datetime | None
    cancelledBy: PersonOut | None
    cancelReason: str | None
    # the packing-list check: none (no list yet), open (differences to
    # decide) or clear
    reconStatus: InwardReconStatus


# What the caller may do with an inward now. touchedRolls counts the rolls
# that moved since they arrived (cancel needs none); None when cancel isn't
# open to the caller anyway (no permission, or the inward is cancelled).
class InwardActionsOut(ApiModel):
    edit: bool
    cancel: bool
    touchedRolls: int | None
    # open the packing-list check (a confirmed inward with a supplier)
    reconcile: bool


class InwardDetailOut(InwardOut):
    actions: InwardActionsOut


# A change to a received delivery's details: the same checks as Receive stock.
# version is the one the form was opened with.
class InwardEditIn(PatchModel):
    version: Version
    supplierId: Annotated[int, Field(gt=0)] | None = None
    supplierInvoiceNo: InvoiceNo | None = None
    supplierInvoiceDate: date | None = None
    receivedOn: date | None = None

    @classmethod
    def controlFields(cls) -> set[str]:
        return {"version"}


# Cancel an inward that was received by mistake (its rolls are removed).
class InwardCancelIn(ApiModel):
    reason: Reason


# What GET /inwards filters by: the inward or invoice number, and the supplier.
@dataclass(frozen=True)
class InwardFilters:
    search: str | None = None
    supplierId: int | None = None


class InwardRollOut(ApiModel):
    id: int
    rollNo: str
    rollNoSource: RollNumberMode
    millRollNo: str | None
    film: str
    treatment: str | None
    micron: Decimal
    widthMm: Decimal
    lengthM: Decimal | None
    millWeightKg: Decimal
    millWeightBasis: WeightBasis
    coreWeightKg: Decimal | None
    scaleWeightKg: Decimal | None
    supplierRollNo: str | None
    locationCode: str | None
    remarks: str | None
    status: RollStatus


# A column the delivery file may have.
class InwardColumnOut(ApiModel):
    key: str
    label: str
    # how values are read: numbers are shown right-aligned
    kind: FieldKind
    required: bool
    # other header names read as this column
    aliases: list[str]


# What the upload screen needs to know before a file is chosen.
class UploadRulesOut(ApiModel):
    maxUploadMb: int
    fileTypes: list[str]
    maxRows: int
    rollNumberMode: RollNumberMode
    rollNumberPrefix: str
    weighOnReceipt: bool
    # the business's time zone (IANA): "today" for the date fields, which
    # can't be in the future
    timezone: str
    columns: list[InwardColumnOut]


# A fixed row as saved, with the draft's new totals (other rows' notes may
# have changed too: a repeated roll number is flagged on both rows).
class DraftRowSavedOut(ApiModel):
    row: InwardDraftRowOut
    draft: InwardDraftOut
