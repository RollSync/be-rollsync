# The Overview screen (design 02) and the "needs attention" list behind the
# bell: live figures, read on each visit, never cached.

from datetime import date, datetime
from decimal import Decimal

from app.constants.const_overview import AttentionKind
from app.schemas.schema_common import ApiModel


# Rolls and their mill weight (net kg as the mill gave it).
class StockFigureOut(ApiModel):
    rolls: int
    kg: Decimal


# Rolls on hold now, and how many active holds they are in.
class HeldFigureOut(StockFigureOut):
    holds: int


# Rolls dispatched since the first of this month (cancelled dispatches left out).
class DispatchedFigureOut(StockFigureOut):
    since: date


class OverviewCardsOut(ApiModel):
    # available + on hold: what is on the shelves and still ours to sell
    inStock: StockFigureOut
    available: StockFigureOut
    onHold: HeldFigureOut
    dispatchedThisMonth: DispatchedFigureOut


# A hold ending soonest first: active holds with an expiry, ending in the next
# OVERVIEW_HOLDS_AHEAD_HOURS.
class EndingHoldOut(ApiModel):
    id: int
    holdNo: str
    customer: str
    rolls: int
    kg: Decimal
    expiresAt: datetime


# A dispatch from today or yesterday, newest first.
class RecentDispatchOut(ApiModel):
    id: int
    dispatchNo: str
    customer: str
    rolls: int
    kg: Decimal
    dispatchedAt: datetime
    needsReview: bool


# Available stock of one film, largest first.
class FilmStockOut(ApiModel):
    film: str
    rolls: int
    kg: Decimal


class OverviewOut(ApiModel):
    # today in the business's time zone
    today: date
    cards: OverviewCardsOut
    holdsEndingSoon: list[EndingHoldOut]
    recentDispatches: list[RecentDispatchOut]
    availableByFilm: list[FilmStockOut]
    availableTotal: StockFigureOut


# One thing waiting on someone, open until it is fixed (it then drops off on
# its own). kind says which screen fixes it; targetId is the record to open
# there (a dispatch, a count, an inward or a low-stock level; none for the
# integrity check). title and detail are ready to show.
class AttentionItemOut(ApiModel):
    kind: AttentionKind
    targetId: int | None
    title: str
    detail: str
    since: datetime | None


# What needs attention for the caller's role, most urgent first. total counts
# every item, items shows the first ATTENTION_MAX_ITEMS.
class AttentionOut(ApiModel):
    items: list[AttentionItemOut]
    total: int
