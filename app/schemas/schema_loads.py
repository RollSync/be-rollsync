# Loading lists: the holds a list can start from, the list of lists, one list
# with its tally (what is still to load and every scan), a scan and its answer,
# the swap check the phone shows, and the requests that finish, finalize or
# abandon a list.

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from app.constants.const_loads import (
    DEVICE_LABEL_MAX_LENGTH,
    LOAD_PLAN_MAX_ROLLS,
    LOAD_SOURCE_NEEDED,
    LOAD_SOURCE_ONE,
    LOAD_SWAP_NOTE_NEEDED,
    LOAD_SWAP_PAIR,
    SCAN_CODE_MAX_LENGTH,
    LoadStatus,
    LoadTab,
    ScanReason,
    ScanResult,
    SwapReason,
)
from app.core.pagination import Page, PageParams
from app.schemas.schema_common import (
    ApiModel,
    NamedRefOut,
    PatchModel,
    PersonOut,
    Reason,
    ShortText,
    UniqueIds,
    Version,
)
from app.schemas.schema_dispatch import (
    DispatchCustomerOut,
    InvoiceNo,
    TransportText,
    VehicleNo,
)

# What a scanner or camera read, or what was typed.
ScanCode = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=SCAN_CODE_MAX_LENGTH)
]
DeviceLabel = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=DEVICE_LABEL_MAX_LENGTH)
]


# The hold a list loads, and when it ends.
class LoadHoldOut(ApiModel):
    id: int
    holdNo: str
    expiresAt: datetime | None


# An active hold with rolls left and no list loading it yet (weightKg: the
# mill weight of its rolls, as the Holds screen totals it).
class ReadyHoldOut(ApiModel):
    id: int
    holdNo: str
    customer: NamedRefOut
    rollCount: int
    weightKg: Decimal
    expiresAt: datetime | None


class ReadyHoldsOut(ApiModel):
    holds: list[ReadyHoldOut]


# Start a list: from a hold (its customer is the list's), or for a customer
# with no hold (the office then adds the rolls). clientRequestId makes a
# retry return the same list.
class LoadCreateIn(ApiModel):
    clientRequestId: UUID
    holdId: Annotated[int, Field(gt=0)] | None = None
    customerId: Annotated[int, Field(gt=0)] | None = None

    @model_validator(mode="after")
    def checkSource(self) -> "LoadCreateIn":
        if self.holdId is None and self.customerId is None:
            raise ValueError(LOAD_SOURCE_NEEDED)
        if self.holdId is not None and self.customerId is not None:
            raise ValueError(LOAD_SOURCE_ONE)
        return self


# The invoice details, filled in before, during or after loading. null clears one.
class LoadEditIn(PatchModel):
    version: Version
    invoiceNo: InvoiceNo | None = None
    dispatchDate: date | None = None
    transporter: TransportText | None = None
    vehicleNo: VehicleNo | None = None
    lrNo: TransportText | None = None
    notes: ShortText | None = None

    @classmethod
    def clearableFields(cls) -> set[str]:
        return {"invoiceNo", "dispatchDate", "transporter", "vehicleNo", "lrNo", "notes"}

    @classmethod
    def controlFields(cls) -> set[str]:
        return {"version"}


# Available rolls the office adds to the list besides the hold's own.
class LoadPlanIn(ApiModel):
    rollIds: Annotated[UniqueIds, Field(min_length=1, max_length=LOAD_PLAN_MAX_ROLLS)]


# One scan. A same-spec roll in place of a held one first answers
# SWAP_CHECK_REQUIRED; the phone then sends it again with swapForRollId and a
# swapReason (a note for "other"). A retry with the same clientScanId gets the
# first answer back.
class LoadScanIn(ApiModel):
    clientScanId: UUID
    code: ScanCode
    deviceLabel: DeviceLabel | None = None
    deviceScannedAt: datetime | None = None
    swapForRollId: Annotated[int, Field(gt=0)] | None = None
    swapReason: SwapReason | None = None
    swapNote: ShortText | None = None

    @model_validator(mode="after")
    def checkSwap(self) -> "LoadScanIn":
        if (self.swapForRollId is None) != (self.swapReason is None):
            raise ValueError(LOAD_SWAP_PAIR)
        if self.swapReason == SwapReason.OTHER and not self.swapNote:
            raise ValueError(LOAD_SWAP_NOTE_NEEDED)
        return self


class LoadScanRemoveIn(ApiModel):
    reason: Reason


class LoadFinishIn(ApiModel):
    version: Version


# Turn the list into a dispatch: the rolls on the truck go out against this
# invoice (the same rules as a desktop dispatch).
class LoadFinalizeIn(ApiModel):
    version: Version
    invoiceNo: InvoiceNo
    invoiceDate: date
    transporter: TransportText
    vehicleNo: VehicleNo
    lrNo: TransportText


class LoadAbandonIn(ApiModel):
    version: Version
    reason: Reason


class RollRefOut(ApiModel):
    rollId: int
    rollNo: str


# A roll to load (or one the phone shows in the swap sheet). weightKg is what
# it goes out as: the scale weight when weighed, else the expected weight.
# planned: the office added it (not from the hold).
class LoadRollOut(ApiModel):
    rollId: int
    rollNo: str
    film: str
    treatment: str | None
    micron: Decimal
    widthMm: Decimal
    weightKg: Decimal
    locationCode: str | None
    planned: bool


# One scan and the answer it got. onLoad: it put the roll on the truck. spec:
# the roll's spec as it reads ("BOPP · Corona · 20 mic · 1,000 mm"), None for
# an unknown code.
class LoadScanOut(ApiModel):
    id: int
    code: str
    rollId: int | None
    rollNo: str | None
    spec: str | None
    result: ScanResult
    reason: ScanReason
    message: str
    onLoad: bool
    weightKg: Decimal | None
    swapFor: RollRefOut | None
    swapReason: SwapReason | None
    swapNote: str | None
    scannedBy: PersonOut
    scannedAt: datetime
    removedBy: PersonOut | None
    removedAt: datetime | None
    removedReason: str | None


# expected = matched + swaps + still to load (kept as it was when the list
# closed); loaded = matched + swaps.
class LoadTallyOut(ApiModel):
    expected: int
    loaded: int
    matched: int
    swaps: int
    left: int
    weightKg: Decimal


class LoadActionsOut(ApiModel):
    scan: bool
    plan: bool
    edit: bool
    finish: bool
    finalize: bool
    abandon: bool


class LoadDispatchOut(ApiModel):
    id: int
    dispatchNo: str


# One list. toLoad: rolls expected and not on the truck yet (only while the
# list is active), by location. scans: newest first, repeats and reds too.
class LoadDetailOut(ApiModel):
    id: int
    loadNo: str
    status: LoadStatus
    customer: DispatchCustomerOut
    hold: LoadHoldOut | None
    invoiceNo: str | None
    dispatchDate: date | None
    transporter: str | None
    vehicleNo: str | None
    lrNo: str | None
    notes: str | None
    openedBy: PersonOut
    openedAt: datetime
    lastActivityAt: datetime
    loadedBy: PersonOut | None
    loadedAt: datetime | None
    finalizedBy: PersonOut | None
    finalizedAt: datetime | None
    # None with abandonedAt set: abandoned by the idle job
    abandonedBy: PersonOut | None
    abandonedAt: datetime | None
    abandonReason: str | None
    dispatch: LoadDispatchOut | None
    tally: LoadTallyOut
    toLoad: list[LoadRollOut]
    scans: list[LoadScanOut]
    actions: LoadActionsOut
    version: int
    # The longest code a scan may send (the phone's scanner and type-a-number box).
    scanCodeMaxLength: int


# A scan's answer and the list as it now stands.
class LoadScanResultOut(ApiModel):
    scan: LoadScanOut
    load: LoadDetailOut


# SWAP_CHECK_REQUIRED data: the scanned roll is the same spec as a held roll
# not loaded yet. The phone asks why and sends the scan again.
class SwapCheckOut(ApiModel):
    scanned: LoadRollOut
    held: LoadRollOut
    spec: str


@dataclass(frozen=True)
class LoadFilters:
    tab: LoadTab = LoadTab.ACTIVE
    # list, hold or customer
    search: str | None = None


@dataclass(frozen=True)
class LoadPageQuery:
    filters: LoadFilters
    params: PageParams


class LoadListItemOut(ApiModel):
    id: int
    loadNo: str
    status: LoadStatus
    customer: NamedRefOut
    hold: LoadHoldOut | None
    loaded: int
    swaps: int
    openedBy: PersonOut
    openedAt: datetime
    lastActivityAt: datetime
    dispatch: LoadDispatchOut | None


class LoadTabCountsOut(ApiModel):
    active: int
    finalized: int
    abandoned: int


class LoadPageOut(Page[LoadListItemOut]):
    counts: LoadTabCountsOut
    # The longest search the list takes.
    searchMaxLength: int
