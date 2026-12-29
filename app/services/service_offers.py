# Offers, read side: the rules the New offer form follows, the available rolls
# with the price each would get, the Offers list and one offer with what the
# caller may do.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_offers import (
    OFFER_CANCELLABLE_STATUSES,
    OFFER_CUSTOMER,
    OFFER_LIVE_STATUSES,
    OFFER_MAX_ROLLS,
    OFFER_NOT_FOUND,
    OFFER_SPEC_MORE,
    OfferChannel,
    OfferStatus,
)
from app.constants.const_rolls import RollStatus
from app.constants.const_settings import (
    SETTING_OFFER_GST_PCT,
    SETTING_OFFER_TERMS,
    SETTING_OFFER_VALIDITY_DAYS,
)
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import ResourceNotFound
from app.core.pagination import Page, PageParams, PageResult
from app.core.permissions import Permission
from app.models.model_masters import Customer
from app.models.model_offers import Offer, OfferItem
from app.pkg.utils.time import startOfDay, todayIn
from app.repositories.repo_masters import PartyRepositoryInf
from app.repositories.repo_offers import OfferListQuery, OfferRepositoryInf, OfferRow
from app.repositories.repo_prices import PriceRepositoryInf
from app.repositories.repo_rolls import RollRepositoryInf, RollRow
from app.schemas.schema_common import NamedRefOut, PersonOut
from app.schemas.schema_offers import (
    OfferActionsOut,
    OfferCandidateOut,
    OfferCandidatePageOut,
    OfferCustomerOut,
    OfferDetailOut,
    OfferFilterOptionsOut,
    OfferHoldOut,
    OfferLineHoldOut,
    OfferLineOut,
    OfferListItemOut,
    OfferPageOut,
    OfferPageQuery,
    OfferRulesOut,
    OfferTotalsOut,
)
from app.schemas.schema_rolls import RollFilters, RollOrder, RollPageQuery
from app.services.service_customer_check import activeCustomer
from app.services.service_date_order import ensureDateOrder
from app.services.service_letterhead import LetterheadServiceInf
from app.services.service_offer_lines import OfferLinePricer, sourceOf, totalsOf
from app.services.service_roll_history import personOf
from app.services.service_roll_weights import saleKgOf
from app.services.service_rolls import RollServiceInf
from app.services.service_settings import SettingsServiceInf
from app.services.service_spec_text import specKeyOf, specText


# A page of available rolls matching filters, priced for one customer.
@dataclass(frozen=True)
class CandidateQuery:
    customerId: int
    filters: RollFilters
    params: PageParams


class OfferServiceInf(ABC):
    @abstractmethod
    async def rules(self, context: AuthContext) -> OfferRulesOut: ...

    @abstractmethod
    async def candidates(self, query: CandidateQuery) -> OfferCandidatePageOut: ...

    @abstractmethod
    async def listOffers(self, query: OfferPageQuery) -> OfferPageOut: ...

    @abstractmethod
    async def filterOptions(self) -> OfferFilterOptionsOut: ...

    @abstractmethod
    async def getOffer(self, context: AuthContext, offerId: int) -> OfferDetailOut: ...


@dataclass(frozen=True)
class OfferServiceDependencies:
    session: AsyncSession
    offers: OfferRepositoryInf
    rolls: RollRepositoryInf
    # pages of available rolls, as Inventory lists them
    rollPages: RollServiceInf
    customers: PartyRepositoryInf[Customer]
    pricer: OfferLinePricer
    prices: PriceRepositoryInf
    settings: SettingsServiceInf
    letterhead: LetterheadServiceInf
    zone: ZoneInfo


# One offer as its details show it: the row, its lines, and each line's roll now.
@dataclass(frozen=True)
class OfferParts:
    row: OfferRow
    items: list[OfferItem]
    rolls: dict[int, RollRow]


class OfferService(OfferServiceInf):
    def __init__(self, deps: OfferServiceDependencies) -> None:
        self.session = deps.session
        self.offers = deps.offers
        self.rolls = deps.rolls
        self.rollPages = deps.rollPages
        self.customers = deps.customers
        self.pricer = deps.pricer
        self.prices = deps.prices
        self.settings = deps.settings
        self.letterhead = deps.letterhead
        self.zone = deps.zone

    async def rules(self, context: AuthContext) -> OfferRulesOut:
        async with transaction(self.session):
            days = await self.settings.getInt(SETTING_OFFER_VALIDITY_DAYS)
            gstPct = await self.settings.getNumber(SETTING_OFFER_GST_PCT)
            terms = await self.settings.getText(SETTING_OFFER_TERMS)
        return OfferRulesOut(
            validityDays=days,
            defaultValidUntil=todayIn(self.zone) + timedelta(days=days),
            gstPct=gstPct,
            defaultTerms=terms,
            maxRolls=OFFER_MAX_ROLLS,
            letterhead=await self.letterhead.state(),
            canManage=context.can(Permission.MANAGE_OFFERS),
        )

    # Raises ValidationError (customer, filters that can't match).
    async def candidates(self, query: CandidateQuery) -> OfferCandidatePageOut:
        today = todayIn(self.zone)
        async with transaction(self.session):
            customer = await activeCustomer(self.customers, query.customerId, OFFER_CUSTOMER)
            page = await self.rollPages.rowPage(
                RollPageQuery(filters=query.filters, order=RollOrder(), params=query.params)
            )
            rolls = [row.roll for row in page.rows]
            best = await self.pricer.bestPrices(customer.id, rolls, today)
            ownPrices = await self.prices.customerHasPrices(customer.id, today)
        items = []
        for row in page.rows:
            roll = row.roll
            price = best.get(specKeyOf(roll))
            items.append(
                OfferCandidateOut(
                    rollId=roll.id,
                    rollNo=roll.rollNo,
                    film=roll.film,
                    treatment=roll.treatment,
                    micron=roll.micron,
                    widthMm=roll.widthMm,
                    weightKg=saleKgOf(roll),
                    locationCode=roll.locationCode,
                    ratePerKg=price.ratePerKg if price else None,
                    priceId=price.priceId if price else None,
                    source=sourceOf(price) if price else None,
                )
            )
        result = Page[OfferCandidateOut].build(
            PageResult(items=items, total=page.tab.count), query.params
        )
        return OfferCandidatePageOut(**result.model_dump(), customerHasPrices=ownPrices)

    # Raises ValidationError when the issued dates are the wrong way round.
    async def listOffers(self, query: OfferPageQuery) -> OfferPageOut:
        filters = query.filters
        ensureDateOrder(filters.issuedFrom, filters.issuedTo, "issuedTo")
        listQuery = OfferListQuery(
            filters=filters,
            params=query.params,
            issuedFrom=startOfDay(filters.issuedFrom, self.zone) if filters.issuedFrom else None,
            issuedBefore=startOfDay(filters.issuedTo + timedelta(days=1), self.zone)
            if filters.issuedTo
            else None,
        )
        async with transaction(self.session):
            result = await self.offers.pageRows(listQuery)
        page = Page[OfferListItemOut].build(
            PageResult(items=[listItemOf(row) for row in result.items], total=result.total),
            query.params,
        )
        return OfferPageOut(**page.model_dump())

    async def filterOptions(self) -> OfferFilterOptionsOut:
        async with transaction(self.session):
            customers = await self.offers.customers()
            creators = await self.offers.creators()
        return OfferFilterOptionsOut(
            customers=[NamedRefOut(id=rowId, name=name) for rowId, name in customers],
            creators=[PersonOut(id=rowId, fullName=name) for rowId, name in creators],
        )

    # Raises ResourceNotFound.
    async def getOffer(self, context: AuthContext, offerId: int) -> OfferDetailOut:
        async with transaction(self.session):
            row = await self.offers.row(offerId)
            if row is None:
                raise ResourceNotFound(OFFER_NOT_FOUND)
            items = await self.offers.items(offerId)
            rolls = await self.rolls.rowsOf([item.rollId for item in items])
        parts = OfferParts(row=row, items=items, rolls={found.roll.id: found for found in rolls})
        return detailOf(parts, actionsOf(parts, context))


def actionsOf(parts: OfferParts, context: AuthContext) -> OfferActionsOut:
    offer = parts.row.offer
    status = OfferStatus(offer.status)
    manage = context.can(Permission.MANAGE_OFFERS)
    draft = status == OfferStatus.DRAFT
    live = status in OFFER_LIVE_STATUSES
    anyAvailable = any(isAvailable(parts.rolls.get(item.rollId)) for item in parts.items)
    return OfferActionsOut(
        edit=manage and draft,
        issue=manage and draft,
        send=manage and live,
        cancel=manage and status in OFFER_CANCELLABLE_STATUSES,
        hold=live and anyAvailable and context.can(Permission.MANAGE_HOLDS),
        download=offer.pdfKey is not None,
        image=offer.imageKey is not None,
    )


def isAvailable(row: RollRow | None) -> bool:
    return row is not None and row.roll.status == RollStatus.AVAILABLE


def lineOf(item: OfferItem, row: RollRow | None) -> OfferLineOut:
    hold = row.hold if row else None
    return OfferLineOut(
        rollId=item.rollId,
        lineNo=item.lineNo,
        rollNo=item.rollNo,
        film=item.film,
        treatment=item.treatment,
        micron=item.micron,
        widthMm=item.widthMm,
        weightKg=item.weightKg,
        ratePerKg=item.ratePerKg,
        amount=item.amount,
        priceId=item.priceId,
        listRate=item.listRate,
        available=isAvailable(row),
        heldFor=OfferLineHoldOut(holdNo=hold.holdNo, customerName=hold.customerName)
        if hold
        else None,
    )


def totalsOut(offer: Offer, items: list[OfferItem]) -> OfferTotalsOut:
    totals = totalsOf(items, offer.gstPct)
    return OfferTotalsOut(
        rolls=totals.rolls,
        kg=totals.kg,
        subtotal=totals.subtotal,
        gstPct=totals.gstPct,
        gstAmount=totals.gstAmount,
        grandTotal=totals.grandTotal,
    )


def holdOf(row: OfferRow) -> OfferHoldOut | None:
    if row.holdId is None or row.holdNo is None:
        return None
    return OfferHoldOut(id=row.holdId, holdNo=row.holdNo)


def channelOf(offer: Offer) -> OfferChannel | None:
    return OfferChannel(offer.sentVia) if offer.sentVia else None


def specSummaryOf(row: OfferRow) -> str:
    spec = specText(row.firstFilm, row.firstTreatment, row.firstMicron, None)
    more = row.specCount - 1
    return OFFER_SPEC_MORE.format(spec=spec, more=more) if more > 0 else spec


def listItemOf(row: OfferRow) -> OfferListItemOut:
    offer = row.offer
    return OfferListItemOut(
        id=offer.id,
        offerNo=offer.offerNo,
        offerDate=offer.offerDate,
        customer=NamedRefOut(id=offer.customerId, name=row.customerName),
        specSummary=specSummaryOf(row),
        rollCount=offer.totalRolls,
        totalKg=offer.totalKg,
        subtotal=offer.subtotal,
        validUntil=offer.validUntil,
        status=OfferStatus(offer.status),
        issuedAt=offer.issuedAt,
        sentAt=offer.sentAt,
        sentVia=channelOf(offer),
        hold=holdOf(row),
        createdBy=PersonOut(id=offer.createdBy, fullName=row.createdByName),
    )


def detailOf(parts: OfferParts, actions: OfferActionsOut) -> OfferDetailOut:
    row = parts.row
    offer = row.offer
    return OfferDetailOut(
        id=offer.id,
        offerNo=offer.offerNo,
        offerDate=offer.offerDate,
        customer=OfferCustomerOut(
            id=offer.customerId,
            name=row.customerName,
            city=row.customerCity,
            gstin=row.customerGstin,
            email=row.customerEmail,
        ),
        status=OfferStatus(offer.status),
        validUntil=offer.validUntil,
        terms=offer.terms,
        notes=offer.notes,
        lines=[lineOf(item, parts.rolls.get(item.rollId)) for item in parts.items],
        totals=totalsOut(offer, parts.items),
        createdBy=PersonOut(id=offer.createdBy, fullName=row.createdByName),
        createdAt=offer.createdAt,
        updatedAt=offer.updatedAt,
        issuedBy=personOf(offer.issuedBy, row.issuedByName),
        issuedAt=offer.issuedAt,
        sentAt=offer.sentAt,
        sentVia=channelOf(offer),
        sentTo=offer.sentTo,
        acceptedAt=offer.acceptedAt,
        cancelledBy=personOf(offer.cancelledBy, row.cancelledByName),
        cancelledAt=offer.cancelledAt,
        cancelReason=offer.cancelReason,
        hold=holdOf(row),
        version=offer.version,
        actions=actions,
    )
