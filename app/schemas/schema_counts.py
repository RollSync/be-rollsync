# Stock checks: the scope a count covers, the list of counts, one count with
# its counters and what the caller may do, a scan and the counter's own tally,
# the variance with its fixes, and the requests that close, approve, recount
# or cancel a count.

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import Field, StringConstraints

from app.constants.const_counts import (
    COUNT_DECISIONS_MAX,
    COUNT_LOCATION_MAX_LENGTH,
    COUNT_RECOUNT_MAX,
    CountDecision,
    CountResult,
    CountResultFilter,
    CountScanKind,
    CountStatus,
)
from app.constants.const_rolls import RollStatus
from app.core.pagination import Page, PageParams
from app.schemas.schema_common import (
    ApiModel,
    NamedRefOut,
    PersonOut,
    Reason,
    ShortText,
    UniqueIds,
    Version,
)
from app.schemas.schema_loads import DeviceLabel, ScanCode

# A bay code as typed or picked (A-07); a scope location is a prefix (A).
LocationCode = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=COUNT_LOCATION_MAX_LENGTH),
]
Micron = Annotated[Decimal, Field(gt=0, max_digits=5, decimal_places=1)]
WidthMm = Annotated[Decimal, Field(gt=0, max_digits=6, decimal_places=1)]


# What a count covers: None = any; nothing set = the whole warehouse.
class CountScopeIn(ApiModel):
    location: LocationCode | None = None
    film: ShortText | None = None
    treatment: ShortText | None = None
    micron: Micron | None = None
    widthMm: WidthMm | None = None


# The scope, and how it reads ("Bay A · BOPP Gloss").
class CountScopeOut(ApiModel):
    location: str | None
    film: str | None
    treatment: str | None
    micron: Decimal | None
    widthMm: Decimal | None
    text: str


# The bays rolls in stock sit in, for the scope and the phone's bay picker.
class CountScopeOptionsOut(ApiModel):
    locations: list[str]
    # The longest bay code a scope or a scan may send.
    locationMaxLength: int


# Rolls in stock the scope covers now.
class CountExpectedOut(ApiModel):
    rolls: int


# Start a count. isBlind: counters see only their own tally. clientRequestId
# makes a retry return the same count.
class CountCreateIn(ApiModel):
    clientRequestId: UUID
    scope: CountScopeIn
    isBlind: bool = True
    notes: ShortText | None = None


class CountRefOut(ApiModel):
    id: int
    countNo: str


class CountCounterOut(ApiModel):
    user: PersonOut
    scanned: int


# Totals frozen at close: expected rolls, and each result.
class CountTotalsOut(ApiModel):
    expected: int
    matched: int
    wrongLocation: int
    missing: int
    leftDuringCount: int
    unexpected: int


class CountActionsOut(ApiModel):
    scan: bool
    close: bool
    approve: bool
    recount: bool
    cancel: bool


# One count. scanned: rolls counted, each once however often scanned (an
# unknown code once too); counters and myScans: each person's. expected (rolls
# in scope now) is shown to those who manage counts, or to all when it isn't
# blind, while the count is open. totals: once closed.
class CountDetailOut(ApiModel):
    id: int
    countNo: str
    status: CountStatus
    scope: CountScopeOut
    isBlind: bool
    recountOf: CountRefOut | None
    notes: str | None
    startedBy: PersonOut
    startedAt: datetime
    closedBy: PersonOut | None
    closedAt: datetime | None
    approvedBy: PersonOut | None
    approvedAt: datetime | None
    cancelledBy: PersonOut | None
    cancelledAt: datetime | None
    cancelReason: str | None
    scanned: int
    myScans: int
    counters: list[CountCounterOut]
    expected: int | None
    totals: CountTotalsOut | None
    actions: CountActionsOut
    version: int


# The open count for the phone's Count tab (None: no count is open).
class CountCurrentOut(ApiModel):
    count: CountDetailOut | None
    # The longest code a scan may send (the phone's scanner and type-a-number box).
    scanCodeMaxLength: int


# One count scan. location: the bay the counter was in.
class CountScanIn(ApiModel):
    clientScanId: UUID
    code: ScanCode
    location: LocationCode | None = None
    deviceLabel: DeviceLabel | None = None
    deviceScannedAt: datetime | None = None


# A scan as the counter sees it. note: where RollSync thinks the roll is, when
# that differs from the bay it was counted in.
class CountScanOut(ApiModel):
    id: int
    code: str
    rollId: int | None
    rollNo: str | None
    kind: CountScanKind
    message: str
    note: str | None
    location: str | None
    scannedAt: datetime


# A scan's answer and how many rolls the counter has counted in this count.
class CountScanResultOut(ApiModel):
    scan: CountScanOut
    myScans: int


# The counter's latest scans; total: all their scans, repeats included.
class MyCountScansOut(ApiModel):
    total: int
    scans: list[CountScanOut]


@dataclass(frozen=True)
class CountPageQuery:
    status: CountStatus | None
    params: PageParams


class CountListItemOut(ApiModel):
    id: int
    countNo: str
    status: CountStatus
    scope: CountScopeOut
    isBlind: bool
    recountOf: CountRefOut | None
    startedBy: PersonOut
    startedAt: datetime
    closedAt: datetime | None
    scanned: int
    differences: int | None


class CountPageOut(Page[CountListItemOut]):
    pass


@dataclass(frozen=True)
class CountResultQuery:
    countId: int
    result: CountResultFilter
    params: PageParams


class CountHoldOut(ApiModel):
    id: int
    holdNo: str
    customer: NamedRefOut


class CountDispatchOut(ApiModel):
    id: int
    dispatchNo: str
    at: datetime


# One row of the variance. rollId None: an unknown barcode (code). statusNow
# may differ from statusAtClose when the roll moved since. choices: the fixes
# it may take, suggested first (none for matched rolls or rolls that left).
class CountResultOut(ApiModel):
    id: int
    rollId: int | None
    rollNo: str | None
    code: str | None
    film: str | None
    treatment: str | None
    micron: Decimal | None
    widthMm: Decimal | None
    statusAtClose: RollStatus | None
    statusNow: RollStatus | None
    expectedLocation: str | None
    scannedLocation: str | None
    countedBy: PersonOut | None
    scannedAt: datetime | None
    result: CountResult
    hold: CountHoldOut | None
    dispatch: CountDispatchOut | None
    choices: list[CountDecision]
    decision: CountDecision | None
    note: str | None
    decidedBy: PersonOut | None
    decidedAt: datetime | None


class CountResultPageOut(Page[CountResultOut]):
    totals: CountTotalsOut


class CountDecisionIn(ApiModel):
    resultId: Annotated[int, Field(gt=0)]
    decision: CountDecision
    note: ShortText | None = None


# Approve the fixes. A difference not listed takes its suggested fix.
class CountApproveIn(ApiModel):
    version: Version
    decisions: Annotated[list[CountDecisionIn], Field(max_length=COUNT_DECISIONS_MAX)]


class CountCloseIn(ApiModel):
    version: Version


# Count these rows' rolls again, in a new count.
class CountRecountIn(ApiModel):
    resultIds: Annotated[UniqueIds, Field(min_length=1, max_length=COUNT_RECOUNT_MAX)]


class CountCancelIn(ApiModel):
    version: Version
    reason: Reason
