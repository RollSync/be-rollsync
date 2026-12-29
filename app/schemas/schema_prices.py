# The price list: rupees per kg before GST for a spec pattern (blank = any),
# for every customer or one, over a date range. The list with its tab counts,
# and the requests that add, change and remove a price.

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from pydantic import Field

from app.constants.const_prices import PriceKind
from app.schemas.schema_common import (
    ApiModel,
    NamedRefOut,
    PatchModel,
    PersonOut,
    Reason,
    RupeesPerKg,
    ShortText,
    Version,
)

Micron = Annotated[Decimal, Field(gt=0, lt=1000, max_digits=5, decimal_places=1)]
WidthMm = Annotated[Decimal, Field(gt=0, max_digits=6, decimal_places=1)]


# What GET /prices filters by. showPast adds prices that ended before today.
@dataclass(frozen=True)
class PriceFilters:
    kind: PriceKind = PriceKind.ALL
    # film, treatment, customer or notes
    search: str | None = None
    films: tuple[str, ...] = ()
    customerIds: tuple[int, ...] = ()
    showPast: bool = False


# One price. past: it ended before today. upcoming: it starts after today.
class PriceOut(ApiModel):
    id: int
    customer: NamedRefOut | None
    film: str | None
    treatment: str | None
    micron: Decimal | None
    widthMm: Decimal | None
    ratePerKg: Decimal
    validFrom: date
    validTo: date | None
    notes: str | None
    past: bool
    upcoming: bool
    createdBy: PersonOut
    createdAt: datetime
    version: int


# Prices per tab under the other filters.
class PriceCountsOut(ApiModel):
    all: int
    general: int
    customer: int


# The matching prices, customer prices first (by customer), then general ones,
# each by spec and start date. canManage: the caller may add and change prices.
class PriceListOut(ApiModel):
    items: list[PriceOut]
    counts: PriceCountsOut
    canManage: bool


class PriceFilterOptionsOut(ApiModel):
    films: list[str]
    customers: list[NamedRefOut]


# A new price. Leave a spec field out for "any"; customerId out for everyone.
# validTo out = until replaced.
class PriceCreateIn(ApiModel):
    customerId: Annotated[int, Field(gt=0)] | None = None
    film: ShortText | None = None
    treatment: ShortText | None = None
    micron: Micron | None = None
    widthMm: WidthMm | None = None
    ratePerKg: RupeesPerKg
    validFrom: date
    validTo: date | None = None
    notes: ShortText | None = None


# Change a price's rate, dates or notes (its customer and spec stay: add a new
# price for another). validTo and notes can be cleared with null.
class PriceUpdateIn(PatchModel):
    version: Version
    ratePerKg: RupeesPerKg | None = None
    validFrom: date | None = None
    validTo: date | None = None
    notes: ShortText | None = None

    @classmethod
    def clearableFields(cls) -> set[str]:
        return {"validTo", "notes"}

    @classmethod
    def controlFields(cls) -> set[str]:
        return {"version"}


class PriceRetireIn(ApiModel):
    version: Version
    reason: Reason
