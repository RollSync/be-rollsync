# Dispatch: the check the New dispatch screen runs on the chosen rolls, the
# request that dispatches them against an invoice, the history list with its
# totals, one dispatch with what the caller may do, and cancel and returns.

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, Field, StringConstraints

from app.constants.const_dispatch import (
    DISPATCH_MAX_ROLLS,
    INVOICE_NO_HINT,
    INVOICE_NO_PATTERN,
    DispatchProblem,
    DispatchStatus,
)
from app.constants.const_rolls import RollStatus, WeightBasis
from app.core.pagination import Page, PageParams
from app.schemas.schema_common import (
    ApiModel,
    Kilograms,
    NamedRefOut,
    PersonOut,
    Reason,
    ShortText,
    UniqueIds,
)

# 1 to DISPATCH_MAX_ROLLS roll ids, each once.
DispatchRollIds = Annotated[UniqueIds, Field(min_length=1, max_length=DISPATCH_MAX_ROLLS)]


def invoiceNumber(value: str) -> str:
    if not re.fullmatch(INVOICE_NO_PATTERN, value):
        raise ValueError(INVOICE_NO_HINT)
    return value


# The invoice number as printed: up to 16 letters, digits, / or -, kept in
# capitals (it is unique whatever the case).
InvoiceNo = Annotated[
    str, StringConstraints(strip_whitespace=True, to_upper=True), AfterValidator(invoiceNumber)
]
TransportText = Annotated[ShortText, StringConstraints(min_length=1, max_length=60)]
# Vehicle numbers are written in capitals (GJ01AB1234).
VehicleNo = Annotated[TransportText, StringConstraints(to_upper=True)]
UpperText = Annotated[ShortText, StringConstraints(to_upper=True)]


class DispatchCustomerOut(ApiModel):
    id: int
    name: str
    city: str | None


# The hold a roll is in now.
class DispatchHoldOut(ApiModel):
    id: int
    holdNo: str
    customer: NamedRefOut


# Why a roll can't go on this dispatch as it stands. held_for_other can be
# overridden by an admin with a reason; not_available can't.
class DispatchProblemOut(ApiModel):
    code: DispatchProblem
    message: str


# One chosen roll as the dispatch would take it. dispatchWeightKg is the
# suggested weight: the scale weight when the roll was weighed, otherwise what
# the scale should read (expectedKg).
class DispatchCheckRowOut(ApiModel):
    rollId: int
    rollNo: str
    film: str
    treatment: str | None
    micron: Decimal
    widthMm: Decimal
    status: RollStatus
    millWeightKg: Decimal
    millWeightBasis: WeightBasis
    expectedKg: Decimal
    scaleWeightKg: Decimal | None
    dispatchWeightKg: Decimal
    hold: DispatchHoldOut | None
    problem: DispatchProblemOut | None


# A roll this customer has on hold, of the same spec as a chosen roll, that
# isn't on the dispatch (the screen asks whether it was meant to go).
class DispatchLeftOnHoldOut(ApiModel):
    rollId: int
    rollNo: str
    holdId: int
    holdNo: str
    film: str
    treatment: str | None
    micron: Decimal
    widthMm: Decimal


class DispatchCheckIn(ApiModel):
    customerId: Annotated[int, Field(gt=0)]
    rollIds: DispatchRollIds


# The chosen rolls (in the order sent), this customer's same-spec held rolls
# left out, and the warning limit for weights (dispatch_variance_warn_pct).
# canOverride: the caller may dispatch a roll held for another customer.
class DispatchCheckOut(ApiModel):
    rows: list[DispatchCheckRowOut]
    leftOnHold: list[DispatchLeftOnHoldOut]
    limitPct: Decimal
    canOverride: bool


class DispatchItemIn(ApiModel):
    rollId: Annotated[int, Field(gt=0)]
    weightKg: Kilograms


# Dispatch rolls against an invoice. The invoice number is unique within its
# financial year; the date may be at most a day ahead. overrideReason is
# needed (from an admin) when a roll is held for another customer.
# clientRequestId makes a retry return the same dispatch.
class DispatchCreateIn(ApiModel):
    clientRequestId: UUID
    customerId: Annotated[int, Field(gt=0)]
    invoiceNo: InvoiceNo
    invoiceDate: date
    transporter: TransportText
    vehicleNo: VehicleNo
    lrNo: TransportText
    items: Annotated[list[DispatchItemIn], Field(min_length=1, max_length=DISPATCH_MAX_ROLLS)]
    overrideReason: Reason | None = None


# The pre-dispatch sheet of rolls not yet dispatched: the same rows, with the
# invoice fields as far as they are filled in.
class DispatchDraftSheetIn(ApiModel):
    customerId: Annotated[int, Field(gt=0)]
    invoiceNo: UpperText | None = None
    invoiceDate: date | None = None
    transporter: ShortText | None = None
    vehicleNo: UpperText | None = None
    lrNo: ShortText | None = None
    items: Annotated[list[DispatchItemIn], Field(min_length=1, max_length=DISPATCH_MAX_ROLLS)]


# What GET /dispatches filters by (dates are invoice dates).
@dataclass(frozen=True)
class DispatchFilters:
    # dispatch or invoice number
    search: str | None = None
    customerIds: tuple[int, ...] = ()
    status: DispatchStatus | None = None
    dateFrom: date | None = None
    dateTo: date | None = None


@dataclass(frozen=True)
class DispatchPageQuery:
    filters: DispatchFilters
    params: PageParams


# One row of the history list. rollCount and weightKg count the rolls not
# taken back (on a cancelled dispatch: the rolls the cancel brought back);
# returnedCount counts the rolls taken back on their own.
class DispatchListItemOut(ApiModel):
    id: int
    dispatchNo: str
    dispatchDate: date
    createdAt: datetime
    invoiceNo: str
    customer: DispatchCustomerOut
    rollCount: int
    weightKg: Decimal
    returnedCount: int
    transporter: str | None
    vehicleNo: str | None
    status: DispatchStatus
    cancelReason: str | None


# Completed dispatches matching the filters (cancelled ones not counted).
class DispatchSummaryOut(ApiModel):
    dispatches: int
    rolls: int
    weightKg: Decimal


class DispatchPageOut(Page[DispatchListItemOut]):
    summary: DispatchSummaryOut


class DispatchFilterOptionsOut(ApiModel):
    customers: list[NamedRefOut]


# Transporters used before, most used first, for the form's suggestions.
class TransportersOut(ApiModel):
    names: list[str]


class DispatchHoldRefOut(ApiModel):
    id: int
    holdNo: str


# One roll on a dispatch. returned: it came back (returnedAt, returnReason).
class DispatchRollOut(ApiModel):
    rollId: int
    rollNo: str
    film: str
    treatment: str | None
    micron: Decimal
    widthMm: Decimal
    millWeightKg: Decimal
    expectedKg: Decimal
    weightKg: Decimal
    fromHold: DispatchHoldRefOut | None
    returned: bool
    returnedAt: datetime | None
    returnReason: str | None


class DispatchActionsOut(ApiModel):
    cancel: bool
    returnRolls: bool


# One dispatch: its rolls in roll-number order, totals of the rolls still out,
# and what the caller may do.
class DispatchDetailOut(ApiModel):
    id: int
    dispatchNo: str
    customer: DispatchCustomerOut
    invoiceNo: str
    dispatchDate: date
    transporter: str | None
    vehicleNo: str | None
    lrNo: str | None
    status: DispatchStatus
    createdBy: PersonOut
    createdAt: datetime
    cancelledBy: PersonOut | None
    cancelledAt: datetime | None
    cancelReason: str | None
    rollCount: int
    weightKg: Decimal
    returnedCount: int
    rolls: list[DispatchRollOut]
    actions: DispatchActionsOut


class DispatchCancelIn(ApiModel):
    reason: Reason


# Take back some rolls (not all: that is a cancel). They become available.
class DispatchReturnIn(ApiModel):
    rollIds: DispatchRollIds
    reason: Reason
