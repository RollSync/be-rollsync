# The price list: list (with tab counts), add, change and remove prices. A
# price may not overlap another live price for the same customer and spec
# pattern (the database refuses it; the error names the clashing price).

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import (
    ACTION_PRICE_CREATE,
    ACTION_PRICE_RETIRE,
    ACTION_PRICE_UPDATE,
    AuditEntity,
)
from app.constants.const_dates import DISPLAY_DATE_FORMAT
from app.constants.const_prices import (
    PRICE_ALL_CUSTOMERS,
    PRICE_ANY_SPEC,
    PRICE_CREATED_SUMMARY,
    PRICE_CUSTOMER_NOT_FOUND,
    PRICE_FIELD_NAMES,
    PRICE_FILM_NOT_FOUND,
    PRICE_NOT_FOUND,
    PRICE_OVERLAPS,
    PRICE_RETIRED,
    PRICE_RETIRED_SUMMARY,
    PRICE_TREATMENT_NOT_FOUND,
    PRICE_UPDATED_SUMMARY,
)
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import ConflictError, ResourceNotFound, ValidationError
from app.core.permissions import Permission
from app.models.model_masters import Customer, Film, Treatment
from app.models.model_offers import SpecPrice
from app.pkg.utils.time import nowUtc, todayIn
from app.repositories.repo_masters import NamedRepositoryInf, PartyRepositoryInf
from app.repositories.repo_prices import PriceRepositoryInf, PriceRow
from app.schemas.schema_common import NamedRefOut, PersonOut, sentFields
from app.schemas.schema_prices import (
    PriceCountsOut,
    PriceCreateIn,
    PriceFilterOptionsOut,
    PriceFilters,
    PriceListOut,
    PriceOut,
    PriceRetireIn,
    PriceUpdateIn,
)
from app.services.service_audit import AuditEntry, AuditServiceInf, changedFields
from app.services.service_date_order import ensureDateOrder
from app.services.service_spec_text import specText


@dataclass(frozen=True)
class PriceUpdate:
    priceId: int
    body: PriceUpdateIn


@dataclass(frozen=True)
class PriceRetire:
    priceId: int
    body: PriceRetireIn


class PriceServiceInf(ABC):
    @abstractmethod
    async def listPrices(self, context: AuthContext, filters: PriceFilters) -> PriceListOut: ...

    @abstractmethod
    async def filterOptions(self) -> PriceFilterOptionsOut: ...

    @abstractmethod
    async def createPrice(self, context: AuthContext, body: PriceCreateIn) -> PriceOut: ...

    @abstractmethod
    async def updatePrice(self, context: AuthContext, change: PriceUpdate) -> PriceOut: ...

    @abstractmethod
    async def retirePrice(self, context: AuthContext, change: PriceRetire) -> PriceOut: ...


@dataclass(frozen=True)
class PriceServiceDependencies:
    session: AsyncSession
    prices: PriceRepositoryInf
    customers: PartyRepositoryInf[Customer]
    films: NamedRepositoryInf[Film]
    treatments: NamedRepositoryInf[Treatment]
    audit: AuditServiceInf
    zone: ZoneInfo


# One price change to record.
@dataclass(frozen=True)
class PriceRecord:
    context: AuthContext
    price: SpecPrice
    action: str
    summary: str
    changes: dict[str, Any] | None = None
    reason: str | None = None


class PriceService(PriceServiceInf):
    def __init__(self, deps: PriceServiceDependencies) -> None:
        self.session = deps.session
        self.prices = deps.prices
        self.customers = deps.customers
        self.films = deps.films
        self.treatments = deps.treatments
        self.audit = deps.audit
        self.zone = deps.zone

    async def listPrices(self, context: AuthContext, filters: PriceFilters) -> PriceListOut:
        today = todayIn(self.zone)
        async with transaction(self.session):
            rows = await self.prices.listRows(filters, today)
            counts = await self.prices.counts(filters, today)
        return PriceListOut(
            items=[priceOut(row, today) for row in rows],
            counts=PriceCountsOut(
                all=counts.general + counts.customer,
                general=counts.general,
                customer=counts.customer,
            ),
            canManage=context.can(Permission.MANAGE_PRICES),
        )

    async def filterOptions(self) -> PriceFilterOptionsOut:
        async with transaction(self.session):
            films = await self.prices.films()
            customers = await self.prices.customers()
        return PriceFilterOptionsOut(
            films=films,
            customers=[NamedRefOut(id=rowId, name=name) for rowId, name in customers],
        )

    # Raises ValidationError (unknown customer, film or treatment; dates
    # reversed; an overlapping price, on field validFrom).
    async def createPrice(self, context: AuthContext, body: PriceCreateIn) -> PriceOut:
        async with transaction(self.session):
            customerName = await self.ensureKnown(body)
            price = SpecPrice(
                customerId=body.customerId,
                film=body.film or None,
                treatment=body.treatment or None,
                micron=body.micron,
                widthMm=body.widthMm,
                ratePerKg=body.ratePerKg,
                validFrom=body.validFrom,
                validTo=body.validTo,
                notes=body.notes or None,
                createdBy=context.userId,
            )
            await self.ensureFits(price)
            await self.prices.add(price)
            summary = PRICE_CREATED_SUMMARY.format(
                pattern=patternOf(price, customerName),
                rate=price.ratePerKg,
                start=price.validFrom.strftime(DISPLAY_DATE_FORMAT),
            )
            await self.record(PriceRecord(context, price, ACTION_PRICE_CREATE, summary))
        return await self.priceOf(price.id)

    # Change the sent fields; values equal to the current ones are ignored.
    # Raises ResourceNotFound, ConflictError and ValidationError.
    async def updatePrice(self, context: AuthContext, change: PriceUpdate) -> PriceOut:
        body = change.body
        async with transaction(self.session):
            price = await self.livePrice(change.priceId, body.version)
            sent = {
                key: value for key, value in sentFields(body).items() if key in PRICE_FIELD_NAMES
            }
            if sent.get("notes") == "":
                sent["notes"] = None
            updates = {key: value for key, value in sent.items() if value != getattr(price, key)}
            if updates:
                old = {key: getattr(price, key) for key in updates}
                for key, value in updates.items():
                    setattr(price, key, value)
                await self.ensureFits(price)
                price.version += 1
                summary = PRICE_UPDATED_SUMMARY.format(
                    pattern=patternOf(price, await self.customerName(price.customerId)),
                    fields=", ".join(PRICE_FIELD_NAMES[key] for key in updates),
                )
                changes = changedFields(old, updates)
                await self.record(
                    PriceRecord(context, price, ACTION_PRICE_UPDATE, summary, changes)
                )
        return await self.priceOf(price.id)

    # Raises ResourceNotFound, ConflictError and ValidationError (already removed).
    async def retirePrice(self, context: AuthContext, change: PriceRetire) -> PriceOut:
        body = change.body
        async with transaction(self.session):
            price = await self.livePrice(change.priceId, body.version)
            price.retiredAt = nowUtc()
            price.retiredBy = context.userId
            price.version += 1
            summary = PRICE_RETIRED_SUMMARY.format(
                pattern=patternOf(price, await self.customerName(price.customerId)),
                rate=price.ratePerKg,
                reason=body.reason,
            )
            record = PriceRecord(context, price, ACTION_PRICE_RETIRE, summary, reason=body.reason)
            await self.record(record)
        return await self.priceOf(price.id)

    # The price, locked, at the version the screen read and not removed.
    async def livePrice(self, priceId: int, version: int) -> SpecPrice:
        price = await self.prices.get(priceId, forUpdate=True)
        if price is None:
            raise ResourceNotFound(PRICE_NOT_FOUND)
        if price.retiredAt is not None:
            raise ValidationError(PRICE_RETIRED)
        ConflictError.ensureCurrent(price.version, version)
        return price

    # The customer's name (None for everyone). Raises ValidationError for a
    # customer, film or treatment that doesn't exist.
    async def ensureKnown(self, body: PriceCreateIn) -> str | None:
        if body.film and await self.films.getByName(body.film) is None:
            raise ValidationError.ofField("film", PRICE_FILM_NOT_FOUND)
        if body.treatment and await self.treatments.getByName(body.treatment) is None:
            raise ValidationError.ofField("treatment", PRICE_TREATMENT_NOT_FOUND)
        if body.customerId is None:
            return None
        customer = await self.customers.getById(body.customerId)
        if customer is None:
            raise ValidationError.ofField("customerId", PRICE_CUSTOMER_NOT_FOUND)
        return customer.name

    # Raises ValidationError when the dates are reversed or the price overlaps
    # another live price for the same customer and spec.
    async def ensureFits(self, price: SpecPrice) -> None:
        ensureDateOrder(price.validFrom, price.validTo, "validTo")
        clash = await self.prices.clash(price)
        if clash is not None:
            reason = PRICE_OVERLAPS.format(
                rate=clash.ratePerKg, start=clash.validFrom.strftime(DISPLAY_DATE_FORMAT)
            )
            raise ValidationError.ofField("validFrom", reason)

    async def customerName(self, customerId: int | None) -> str | None:
        if customerId is None:
            return None
        customer = await self.customers.getById(customerId)
        return customer.name if customer else None

    async def priceOf(self, priceId: int) -> PriceOut:
        async with transaction(self.session):
            row = await self.prices.row(priceId)
        if row is None:
            raise ResourceNotFound(PRICE_NOT_FOUND)
        return priceOut(row, todayIn(self.zone))

    async def record(self, record: PriceRecord) -> None:
        entry = AuditEntry(
            action=record.action,
            entityType=AuditEntity.PRICE,
            entityId=record.price.id,
            summary=record.summary,
            changes=record.changes,
            reason=record.reason,
        )
        await self.audit.record(record.context.actor(), entry)


def priceOut(row: PriceRow, today: date) -> PriceOut:
    price = row.price
    customer = None
    if price.customerId is not None:
        customer = NamedRefOut(id=price.customerId, name=row.customerName or "")
    return PriceOut(
        id=price.id,
        customer=customer,
        film=price.film,
        treatment=price.treatment,
        micron=price.micron,
        widthMm=price.widthMm,
        ratePerKg=price.ratePerKg,
        validFrom=price.validFrom,
        validTo=price.validTo,
        notes=price.notes,
        past=price.validTo is not None and price.validTo < today,
        upcoming=price.validFrom > today,
        createdBy=PersonOut(id=price.createdBy, fullName=row.createdByName),
        createdAt=price.createdAt,
        version=price.version,
    )


# "Prime Flexipack · BOPP · Gloss · 20 mic", "All customers · Any film".
def patternOf(price: SpecPrice, customerName: str | None) -> str:
    spec = specText(price.film, price.treatment, price.micron, price.widthMm) or PRICE_ANY_SPEC
    return f"{customerName or PRICE_ALL_CUSTOMERS} · {spec}"
