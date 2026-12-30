# Offers: what the New offer form follows (validity, GST, terms, letterhead
# readiness), the available rolls with the price each would get, the Offers
# list, one offer with its lines and what the caller may do, the requests that
# draft, issue, send and cancel an offer, and the stock sheet.

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import Field, StringConstraints

from app.constants.const_offers import OFFER_MAX_ROLLS, OfferChannel, OfferStatus
from app.core.pagination import Page, PageParams
from app.schemas.schema_common import (
    ApiModel,
    Email,
    NamedRefOut,
    PersonOut,
    Reason,
    RupeesPerKg,
    ShortText,
    Version,
)

Terms = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


# Whether offers can be issued: the letterhead fields still empty (labels),
# whether a logo is uploaded, and the largest logo accepted.
class LetterheadStateOut(ApiModel):
    ready: bool
    missing: list[str]
    hasLogo: bool
    logoMaxBytes: int


# What the New offer form follows, worked out now from Settings.
class OfferRulesOut(ApiModel):
    validityDays: int
    defaultValidUntil: date
    gstPct: Decimal
    defaultTerms: str
    maxRolls: int
    letterhead: LetterheadStateOut
    canManage: bool


# An available roll the New offer screen can add, with the price it would get
# for this customer today: the best price-list match (a customer price before a
# general one, a more exact spec first), or none. source says where it came
# from ("Price list · BOPP Gloss").
class OfferCandidateOut(ApiModel):
    rollId: int
    rollNo: str
    film: str
    treatment: str | None
    micron: Decimal
    widthMm: Decimal
    weightKg: Decimal
    locationCode: str | None
    ratePerKg: Decimal | None
    priceId: int | None
    source: str | None


# A page of available rolls matching the Inventory filters. customerHasPrices:
# the customer has prices of their own (otherwise the screen notes that the
# general price list applies).
class OfferCandidatePageOut(Page[OfferCandidateOut]):
    customerHasPrices: bool


# What GET /offers filters by (issued dates are in IST).
@dataclass(frozen=True)
class OfferFilters:
    # offer number or customer name
    search: str | None = None
    statuses: tuple[OfferStatus, ...] = ()
    customerIds: tuple[int, ...] = ()
    createdByIds: tuple[int, ...] = ()
    issuedFrom: date | None = None
    issuedTo: date | None = None


@dataclass(frozen=True)
class OfferPageQuery:
    filters: OfferFilters
    params: PageParams


class OfferHoldOut(ApiModel):
    id: int
    holdNo: str


# One row of the Offers list. specSummary: the films and microns offered
# ("BOPP · Gloss · 20 mic · +1 more").
class OfferListItemOut(ApiModel):
    id: int
    offerNo: str
    offerDate: date
    customer: NamedRefOut
    specSummary: str
    rollCount: int
    totalKg: Decimal
    subtotal: Decimal
    validUntil: date
    status: OfferStatus
    issuedAt: datetime | None
    sentAt: datetime | None
    sentVia: OfferChannel | None
    hold: OfferHoldOut | None
    createdBy: PersonOut


class OfferPageOut(Page[OfferListItemOut]):
    pass


class OfferFilterOptionsOut(ApiModel):
    customers: list[NamedRefOut]
    creators: list[PersonOut]


# Who an offer is for (email: where Send goes by default).
class OfferCustomerOut(ApiModel):
    id: int
    name: str
    city: str | None
    gstin: str | None
    email: str | None


# Where a line's held roll is now, when it is no longer available.
class OfferLineHoldOut(ApiModel):
    holdNo: str
    customerName: str


# One offered roll. listRate: the price list's rate when the line was priced
# (differs from ratePerKg when it was typed); available: the roll can still
# be held from the offer.
class OfferLineOut(ApiModel):
    rollId: int
    lineNo: int
    rollNo: str
    film: str
    treatment: str | None
    micron: Decimal
    widthMm: Decimal
    weightKg: Decimal
    ratePerKg: Decimal
    amount: Decimal
    priceId: int | None
    listRate: Decimal | None
    available: bool
    heldFor: OfferLineHoldOut | None


class OfferTotalsOut(ApiModel):
    rolls: int
    kg: Decimal
    subtotal: Decimal
    gstPct: Decimal
    gstAmount: Decimal
    grandTotal: Decimal


class OfferActionsOut(ApiModel):
    edit: bool
    issue: bool
    send: bool
    cancel: bool
    # make a hold from the offer's still-available rolls
    hold: bool
    # the issued PDF and image
    download: bool
    image: bool


class OfferDetailOut(ApiModel):
    id: int
    offerNo: str
    offerDate: date
    customer: OfferCustomerOut
    status: OfferStatus
    validUntil: date
    terms: str
    notes: str | None
    lines: list[OfferLineOut]
    totals: OfferTotalsOut
    createdBy: PersonOut
    createdAt: datetime
    updatedAt: datetime
    issuedBy: PersonOut | None
    issuedAt: datetime | None
    sentAt: datetime | None
    sentVia: OfferChannel | None
    sentTo: str | None
    acceptedAt: datetime | None
    cancelledBy: PersonOut | None
    cancelledAt: datetime | None
    cancelReason: str | None
    hold: OfferHoldOut | None
    version: int
    actions: OfferActionsOut


class OfferLineIn(ApiModel):
    rollId: Annotated[int, Field(gt=0)]
    ratePerKg: RupeesPerKg


OfferLines = Annotated[list[OfferLineIn], Field(min_length=1, max_length=OFFER_MAX_ROLLS)]


# A new draft. Each line's rate is the one the form shows: the price list's
# (recorded as such) or one typed by the user (the list rate is kept beside
# it). clientRequestId makes a retry return the same draft.
class OfferCreateIn(ApiModel):
    clientRequestId: UUID
    customerId: Annotated[int, Field(gt=0)]
    validUntil: date
    terms: Terms
    notes: ShortText | None = None
    lines: OfferLines


# Replace a draft's customer, validity, terms, notes and lines.
class OfferUpdateIn(ApiModel):
    version: Version
    customerId: Annotated[int, Field(gt=0)]
    validUntil: date
    terms: Terms
    notes: ShortText | None = None
    lines: OfferLines


class OfferIssueIn(ApiModel):
    version: Version


# Email the issued PDF (and image) to the customer, or to the address given;
# or record that the image was shared on WhatsApp (to is then not used).
class OfferSendIn(ApiModel):
    version: Version
    channel: OfferChannel = OfferChannel.EMAIL
    to: Email | None = None


class OfferCancelIn(ApiModel):
    version: Version
    reason: Reason


# One spec line of the stock sheet: available rolls of that spec, in total.
class StockSheetRowOut(ApiModel):
    film: str
    treatment: str | None
    micron: Decimal
    widthMm: Decimal
    rolls: int
    totalKg: Decimal


# Available rolls matching the Inventory filters, one line per spec (rolls on
# hold are never offered), with the totals; text is the summary ready to paste
# into WhatsApp.
class StockSheetOut(ApiModel):
    rows: list[StockSheetRowOut]
    specs: int
    rolls: int
    totalKg: Decimal
    text: str
