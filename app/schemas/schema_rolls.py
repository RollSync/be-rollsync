# Rolls: the Inventory list (filters, counts per tab, filter dropdowns), roll
# details with history and what the caller may do, look-up by a scanned or
# typed number, edits, write-off and restore.

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app.constants.const_inward import FieldKind
from app.constants.const_roll_edits import ROLL_EDIT_FIELDS
from app.constants.const_rolls import (
    RollEventKind,
    RollNumberMode,
    RollSort,
    RollStatus,
    RollTab,
    SortOrder,
    WeightBasis,
)
from app.core.pagination import PageParams
from app.schemas.schema_common import (
    ApiModel,
    NamedRefOut,
    PatchModel,
    PersonOut,
    Reason,
    ShortText,
    Version,
)
from app.schemas.schema_inwards import CellText


# What GET /rolls (and the master export) filters by. A list filter matches
# any of its values; an empty list means any. FILTER_NONE_VALUE ("") in
# treatments or locations matches rolls without one.
@dataclass(frozen=True)
class RollFilters:
    tab: RollTab = RollTab.IN_STOCK
    search: str | None = None
    films: tuple[str, ...] = ()
    treatments: tuple[str, ...] = ()
    microns: tuple[Decimal, ...] = ()
    widths: tuple[Decimal, ...] = ()
    supplierIds: tuple[int, ...] = ()
    # rolls in an active hold for one of these customers
    customerIds: tuple[int, ...] = ()
    locations: tuple[str, ...] = ()
    receivedFrom: date | None = None
    receivedTo: date | None = None
    # leave out rolls on the truck of an active loading list (they are
    # spoken for even before the dispatch is written)
    offTrucks: bool = False


@dataclass(frozen=True)
class RollOrder:
    sort: RollSort = RollSort.RECEIVED_ON
    order: SortOrder = SortOrder.DESC


# One page of the list: the filters, the order and which page.
@dataclass(frozen=True)
class RollPageQuery:
    filters: RollFilters
    order: RollOrder
    params: PageParams


# The active hold a roll is in (expiresAt None = no expiry).
class RollHoldOut(ApiModel):
    id: int
    holdNo: str
    customer: NamedRefOut
    expiresAt: datetime | None


# One row of the Inventory list (and of a look-up).
class RollListItemOut(ApiModel):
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
    scaleWeightKg: Decimal | None
    locationCode: str | None
    status: RollStatus
    supplier: NamedRefOut | None
    inwardId: int
    inwardNo: str
    receivedOn: date
    hold: RollHoldOut | None


# Rolls per tab under the current filters (search included, tab ignored).
class RollCountsOut(ApiModel):
    inStock: int
    available: int
    onHold: int
    dispatched: int
    writtenOff: int
    missing: int


# A page of the list (total is the count of the chosen tab) with every tab's count.
class RollPageOut(ApiModel):
    items: list[RollListItemOut]
    total: int
    # the mill weight of every roll in the tab, not only this page
    totalKg: Decimal
    page: int
    pages: int
    counts: RollCountsOut


# The values each filter dropdown can offer, given the other filters (a
# treatment or location of None is offered as "none").
class RollFilterOptionsOut(ApiModel):
    films: list[str]
    treatments: list[str | None]
    microns: list[Decimal]
    widths: list[Decimal]
    suppliers: list[NamedRefOut]
    # customers with rolls on hold
    customers: list[NamedRefOut]
    locations: list[str | None]


# Rolls a scanned or typed number belongs to: its own roll number first, then
# rolls carrying it as their mill number (that can repeat across suppliers).
class RollMatchesOut(ApiModel):
    items: list[RollListItemOut]


# The delivery a roll came in.
class RollInwardOut(ApiModel):
    id: int
    inwardNo: str
    supplier: NamedRefOut | None
    supplierInvoiceNo: str | None
    supplierInvoiceDate: date | None
    receivedOn: date
    source: str
    fileName: str | None
    createdBy: PersonOut


# One field an edit changed: its key, label and kind (how its values read),
# and its value before and after.
class RollFieldChangeOut(ApiModel):
    field: str
    label: str
    kind: FieldKind
    old: Any
    new: Any


# One entry of a roll's history: a status move (with where it moved to) or an
# edit (with the fields changed, in form order).
# The hold a hold, release or expire event is about.
class RollEventHoldOut(ApiModel):
    id: int
    holdNo: str
    customerName: str


# The dispatch a dispatch or return event is about.
class RollEventDispatchOut(ApiModel):
    id: int
    dispatchNo: str
    customerName: str


class RollEventOut(ApiModel):
    at: datetime
    kind: RollEventKind
    toStatus: RollStatus | None
    reason: str | None
    summary: str | None
    changes: list[RollFieldChangeOut] | None
    by: PersonOut | None
    hold: RollEventHoldOut | None
    dispatch: RollEventDispatchOut | None


# A field the edit form shows: its label, how it is read (numbers right-aligned,
# film and treatment picked from their lists) and whether it can be emptied.
class RollEditFieldOut(ApiModel):
    key: str
    label: str
    kind: FieldKind
    required: bool


# What the caller may change in an edit (in form order), whether it needs a
# reason, and why some fields aren't offered (a roll on hold), if they aren't.
class RollEditRulesOut(ApiModel):
    fields: list[RollEditFieldOut]
    reasonRequired: bool
    note: str | None


# What the caller may do with this roll now (None / False: not allowed).
class RollActionsOut(ApiModel):
    edit: RollEditRulesOut | None
    writeOff: bool
    restore: bool
    # mark a missing roll found (back to available)
    found: bool
    # hold it for a customer (an available roll, for those who manage holds)
    hold: bool
    printLabel: bool


# The scale weight against what the mill's figures say the roll should weigh
# (the mill weight, plus the core when the mill gave the film only), by the
# rule receiving warns by. beyondLimit: further off than the warning limit.
class RollScaleCheckOut(ApiModel):
    expectedKg: Decimal
    # scale weight - expected; negative when the roll weighed less
    differenceKg: Decimal
    percent: Decimal
    limitPct: Decimal
    beyondLimit: bool


# The dispatch a dispatched roll went out on.
class RollDispatchOut(ApiModel):
    id: int
    dispatchNo: str
    invoiceNo: str
    dispatchDate: date
    customer: NamedRefOut


# The roll's last printed label: the number on it, when, and whether it still
# matches the roll (it doesn't after a renumber: print it again).
class RollLabelOut(ApiModel):
    rollNo: str
    printedAt: datetime
    outdated: bool


class RollDetailOut(ApiModel):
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
    scaleWeighedAt: datetime | None
    scaleWeighedBy: PersonOut | None
    # None until the roll is weighed
    scaleCheck: RollScaleCheckOut | None
    supplierRollNo: str | None
    locationCode: str | None
    remarks: str | None
    status: RollStatus
    version: int
    createdAt: datetime
    updatedAt: datetime
    inward: RollInwardOut
    hold: RollHoldOut | None
    dispatch: RollDispatchOut | None
    # None until a label is printed
    label: RollLabelOut | None
    # newest first
    history: list[RollEventOut]
    actions: RollActionsOut


# A roll edit. Values are typed as on the receiving screen and read by the
# same rules ("1,250.5 kg" is fine); fields left out stay as they are, and an
# optional one sent as null is cleared. version is the one the form was
# opened with; reason is needed for a dispatched or written-off roll.
class RollUpdateIn(PatchModel):
    version: Version
    reason: Reason | None = None
    rollNo: CellText | None = None
    millRollNo: CellText | None = None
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
        return {"reason", *ROLL_EDIT_FIELDS}

    @classmethod
    def controlFields(cls) -> set[str]:
        return {"version", "reason"}

    # The roll fields sent: key -> the text typed (None to clear).
    def fieldValues(self) -> dict[str, str | None]:
        return {key: getattr(self, key) for key in ROLL_EDIT_FIELDS if key in self.model_fields_set}


# Write a roll off: a reason from the write_off_reasons setting, and a note
# (required when the reason is "Other").
class RollWriteOffIn(ApiModel):
    version: Version
    reason: Reason
    note: ShortText | None = None


class RollRestoreIn(ApiModel):
    version: Version
    reason: Reason


class WriteOffReasonsOut(ApiModel):
    reasons: list[str]
    # the reasons that need a note
    noteRequiredFor: list[str]
