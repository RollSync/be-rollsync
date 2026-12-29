# Holds: rolls reserved for a customer. The rules the New hold form follows,
# the Holds list (tabs, filters, totals), one hold with its rolls and what the
# caller may do, and the requests that create and change holds.

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import AwareDatetime, Field

from app.constants.const_holds import (
    HOLD_MAX_ROLLS,
    HoldCloseReason,
    HoldSort,
    HoldStatus,
    HoldTab,
)
from app.constants.const_rolls import MovementType, SortOrder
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
from app.schemas.schema_rolls import RollListItemOut

# 1 to HOLD_MAX_ROLLS roll ids, each once.
RollIds = Annotated[UniqueIds, Field(min_length=1, max_length=HOLD_MAX_ROLLS)]


# What the caller may choose on the New hold form, worked out by the server
# now: the default expiry (now + defaultDays), the latest the caller may
# choose (None = any, for admins) and whether "no expiry" is allowed.
class HoldRulesOut(ApiModel):
    defaultDays: int
    defaultExpiresAt: datetime
    latestExpiresAt: datetime | None
    noExpiryAllowed: bool
    canCreate: bool
    canChangeExpiry: bool
    maxRolls: int


class HoldCustomerOut(ApiModel):
    id: int
    name: str
    city: str | None


# What GET /holds filters by.
@dataclass(frozen=True)
class HoldFilters:
    tab: HoldTab = HoldTab.ACTIVE
    # hold number or customer name
    search: str | None = None
    customerIds: tuple[int, ...] = ()
    createdByIds: tuple[int, ...] = ()
    targetFrom: date | None = None
    targetTo: date | None = None


@dataclass(frozen=True)
class HoldOrder:
    sort: HoldSort = HoldSort.EXPIRES_AT
    order: SortOrder = SortOrder.ASC


@dataclass(frozen=True)
class HoldPageQuery:
    filters: HoldFilters
    order: HoldOrder
    params: PageParams


# One row of the Holds list. rollCount and totalKg: the rolls held now (for
# a closed hold, the rolls it held when it closed).
class HoldListItemOut(ApiModel):
    id: int
    holdNo: str
    customer: HoldCustomerOut
    status: HoldStatus
    rollCount: int
    totalKg: Decimal
    createdBy: PersonOut
    createdAt: datetime
    # None = no expiry
    expiresAt: datetime | None
    # an admin changed the expiry after the hold was made
    expiryChanged: bool
    targetDispatchDate: date | None
    closedAt: datetime | None
    closeReason: HoldCloseReason | None


# Active holds and those ending today, under every filter but the tab.
class HoldCountsOut(ApiModel):
    active: int
    endingToday: int


# A page of the list, with the counts per tab and the rolls (and kg) still
# held by the holds of this tab that match the filters.
class HoldPageOut(Page[HoldListItemOut]):
    counts: HoldCountsOut
    rollsOnHold: int
    kgOnHold: Decimal


# The values the Customer and Created by dropdowns can offer on this tab.
class HoldFilterOptionsOut(ApiModel):
    customers: list[NamedRefOut]
    creators: list[PersonOut]


# The dispatch a roll left a hold on: its number, who bought the roll (another
# customer when an admin overrode the hold) and the weight it went at.
class HoldRollDispatchOut(ApiModel):
    id: int
    dispatchNo: str
    customerName: str
    weightKg: Decimal


# A roll that left the hold: released by hand (with who and why), expired, or
# dispatched (with the dispatch).
class HoldReleasedRollOut(ApiModel):
    rollId: int
    rollNo: str
    at: datetime
    kind: MovementType
    by: PersonOut | None
    reason: str | None
    dispatch: HoldRollDispatchOut | None


# The offer a hold was made from.
class HoldOfferOut(ApiModel):
    id: int
    offerNo: str


class HoldActionsOut(ApiModel):
    addRolls: bool
    release: bool
    # notes and target dispatch date
    edit: bool
    changeExpiry: bool


# One hold: its rolls now (in roll-number order), the rolls that left it
# (newest first), totals and what the caller may do.
class HoldDetailOut(ApiModel):
    id: int
    holdNo: str
    customer: HoldCustomerOut
    status: HoldStatus
    expiresAt: datetime | None
    expiryChangedBy: PersonOut | None
    expiryChangedAt: datetime | None
    targetDispatchDate: date | None
    notes: str | None
    createdBy: PersonOut
    createdAt: datetime
    closedAt: datetime | None
    closeReason: HoldCloseReason | None
    offer: HoldOfferOut | None
    version: int
    rollCount: int
    totalKg: Decimal
    rolls: list[RollListItemOut]
    released: list[HoldReleasedRollOut]
    actions: HoldActionsOut


# Hold rolls for a customer. clientRequestId makes a retry return the same
# hold. expiresAt None = no expiry (admins only). offerId: the issued offer
# the customer accepted (the rolls must be on it); the offer becomes accepted.
class HoldCreateIn(ApiModel):
    clientRequestId: UUID
    customerId: int
    offerId: Annotated[int, Field(gt=0)] | None = None
    rollIds: RollIds
    expiresAt: AwareDatetime | None
    targetDispatchDate: date | None = None
    notes: ShortText | None = None


# Change a hold. expiresAt (null = no expiry) needs an admin; notes and the
# target dispatch date can be cleared with null.
class HoldUpdateIn(PatchModel):
    version: Version
    expiresAt: AwareDatetime | None = None
    targetDispatchDate: date | None = None
    notes: ShortText | None = None

    @classmethod
    def clearableFields(cls) -> set[str]:
        return {"expiresAt", "targetDispatchDate", "notes"}

    @classmethod
    def controlFields(cls) -> set[str]:
        return {"version"}


class HoldAddRollsIn(ApiModel):
    version: Version
    rollIds: RollIds


# Release some rolls, or every roll (rollIds null); the hold closes when none
# are left.
class HoldReleaseIn(ApiModel):
    version: Version
    rollIds: RollIds | None = None
    reason: Reason
