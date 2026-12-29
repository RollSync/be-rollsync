# The price list. Retired prices are never listed; past ones only when asked.
# The best price for a roll comes from best_spec_price() in the database, for
# a whole page of specs in one query.

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import ColumnElement, bindparam, func, or_, select, text
from sqlalchemy.dialects.postgresql import ARRAY, NUMERIC, TEXT
from sqlalchemy.orm import aliased

from app.constants.const_prices import PRICE_FILTER_OPTIONS_LIMIT, PRICE_LIST_LIMIT, PriceKind
from app.models.model_masters import Customer
from app.models.model_offers import SpecPrice
from app.models.model_users import User
from app.repositories.base_repository import BaseRepository, containsPattern
from app.schemas.schema_prices import PriceFilters


# A price with the names it shows: its customer (None = everyone) and creator.
@dataclass(frozen=True)
class PriceRow:
    price: SpecPrice
    customerName: str | None
    createdByName: str


@dataclass(frozen=True)
class PriceCounts:
    general: int
    customer: int


# The spec a price is looked up for.
@dataclass(frozen=True)
class SpecKey:
    film: str
    treatment: str | None
    micron: Decimal
    widthMm: Decimal


# The price a spec gets: which row, its rate, and whether it is the customer's own.
@dataclass(frozen=True)
class BestPrice:
    priceId: int
    ratePerKg: Decimal
    forCustomer: bool
    film: str | None
    treatment: str | None
    micron: Decimal | None
    widthMm: Decimal | None


# The prices to pick for a customer on a day.
@dataclass(frozen=True)
class PriceLookup:
    customerId: int
    specs: Sequence[SpecKey]
    on: date


class PriceRepositoryInf(ABC):
    @abstractmethod
    async def get(self, rowId: int, forUpdate: bool = False) -> SpecPrice | None: ...

    @abstractmethod
    async def add(self, row: SpecPrice) -> SpecPrice: ...

    @abstractmethod
    async def reload(self, row: SpecPrice) -> SpecPrice: ...

    @abstractmethod
    async def row(self, priceId: int) -> PriceRow | None: ...

    @abstractmethod
    async def listRows(self, filters: PriceFilters, today: date) -> list[PriceRow]: ...

    @abstractmethod
    async def counts(self, filters: PriceFilters, today: date) -> PriceCounts: ...

    @abstractmethod
    async def films(self) -> list[str]: ...

    @abstractmethod
    async def customers(self) -> list[tuple[int, str]]: ...

    @abstractmethod
    async def clash(self, price: SpecPrice) -> SpecPrice | None: ...

    @abstractmethod
    async def best(self, lookup: PriceLookup) -> dict[SpecKey, BestPrice]: ...

    @abstractmethod
    async def customerHasPrices(self, customerId: int, today: date) -> bool: ...


class PriceRepository(BaseRepository[SpecPrice], PriceRepositoryInf):
    model = SpecPrice

    async def row(self, priceId: int) -> PriceRow | None:
        found = (await self.session.execute(rowSelect().where(SpecPrice.id == priceId))).first()
        return rowOf(found) if found else None

    # Customer prices first (by customer), then general ones; each by spec and
    # newest start. At most PRICE_LIST_LIMIT.
    async def listRows(self, filters: PriceFilters, today: date) -> list[PriceRow]:
        statement = (
            rowSelect()
            .where(*listConditions(filters, today), *kindConditions(filters.kind))
            .order_by(
                SpecPrice.customerId.is_(None),
                Customer.name,
                SpecPrice.film.nulls_last(),
                SpecPrice.treatment.nulls_first(),
                SpecPrice.micron.nulls_first(),
                SpecPrice.widthMm.nulls_first(),
                SpecPrice.validFrom.desc(),
                SpecPrice.id,
            )
            .limit(PRICE_LIST_LIMIT)
        )
        return [rowOf(found) for found in (await self.session.execute(statement)).all()]

    async def counts(self, filters: PriceFilters, today: date) -> PriceCounts:
        statement = (
            select(
                func.count().filter(SpecPrice.customerId.is_(None)),
                func.count().filter(SpecPrice.customerId.is_not(None)),
            )
            .select_from(SpecPrice)
            .outerjoin(Customer, Customer.id == SpecPrice.customerId)
            .where(*listConditions(filters, today))
        )
        general, customer = (await self.session.execute(statement)).one()
        return PriceCounts(general=general, customer=customer)

    # Films named by a live price, by name.
    async def films(self) -> list[str]:
        statement = (
            select(SpecPrice.film)
            .where(SpecPrice.retiredAt.is_(None), SpecPrice.film.is_not(None))
            .distinct()
            .order_by(SpecPrice.film)
            .limit(PRICE_FILTER_OPTIONS_LIMIT)
        )
        return [film for film in (await self.session.scalars(statement)).all() if film]

    # Customers with a live price of their own, by name.
    async def customers(self) -> list[tuple[int, str]]:
        statement = (
            select(Customer.id, Customer.name)
            .join(SpecPrice, SpecPrice.customerId == Customer.id)
            .where(SpecPrice.retiredAt.is_(None))
            .distinct()
            .order_by(Customer.name, Customer.id)
            .limit(PRICE_FILTER_OPTIONS_LIMIT)
        )
        return [(rowId, name) for rowId, name in (await self.session.execute(statement)).all()]

    # A live price for the same customer and spec whose dates overlap this
    # one's (the exclusion constraint's rule), other than itself.
    async def clash(self, price: SpecPrice) -> SpecPrice | None:
        statement = select(SpecPrice).where(
            SpecPrice.retiredAt.is_(None),
            SpecPrice.customerId.is_not_distinct_from(price.customerId),
            SpecPrice.film.is_not_distinct_from(price.film),
            SpecPrice.treatment.is_not_distinct_from(price.treatment),
            SpecPrice.micron.is_not_distinct_from(price.micron),
            SpecPrice.widthMm.is_not_distinct_from(price.widthMm),
            or_(SpecPrice.validTo.is_(None), SpecPrice.validTo >= price.validFrom),
        )
        if price.validTo is not None:
            statement = statement.where(SpecPrice.validFrom <= price.validTo)
        if price.id is not None:
            statement = statement.where(SpecPrice.id != price.id)
        return (await self.session.scalars(statement.order_by(SpecPrice.validFrom))).first()

    # The best live price of each spec for the customer on the day (specs
    # without one are left out), in one query.
    async def best(self, lookup: PriceLookup) -> dict[SpecKey, BestPrice]:
        specs = list(dict.fromkeys(lookup.specs))
        if not specs:
            return {}
        statement = BEST_PRICES.bindparams(
            bindparam("films", [spec.film for spec in specs], type_=ARRAY(TEXT)),
            bindparam("treatments", [spec.treatment for spec in specs], type_=ARRAY(TEXT)),
            bindparam("microns", [spec.micron for spec in specs], type_=ARRAY(NUMERIC)),
            bindparam("widths", [spec.widthMm for spec in specs], type_=ARRAY(NUMERIC)),
            customerId=lookup.customerId,
            on=lookup.on,
        )
        found: dict[SpecKey, BestPrice] = {}
        for row in (await self.session.execute(statement)).all():
            found[specs[row.ord - 1]] = BestPrice(
                priceId=row.id,
                ratePerKg=row.rate_per_kg,
                forCustomer=row.customer_id is not None,
                film=row.film,
                treatment=row.treatment,
                micron=row.micron,
                widthMm=row.width_mm,
            )
        return found

    # The customer has a live price of their own that hasn't ended.
    async def customerHasPrices(self, customerId: int, today: date) -> bool:
        statement = select(SpecPrice.id).where(
            SpecPrice.customerId == customerId,
            SpecPrice.retiredAt.is_(None),
            or_(SpecPrice.validTo.is_(None), SpecPrice.validTo >= today),
        )
        return (await self.session.scalar(statement.limit(1))) is not None


# One row per spec (by position), joined to the price best_spec_price() picks.
BEST_PRICES = text(
    "SELECT s.ord, p.id, p.rate_per_kg, p.customer_id, p.film, p.treatment, p.micron, p.width_mm "
    "FROM unnest(:films, :treatments, :microns, :widths) "
    "WITH ORDINALITY AS s(film, treatment, micron, width_mm, ord) "
    "CROSS JOIN LATERAL best_spec_price(:customerId, s.film, s.treatment, s.micron, "
    "s.width_mm, :on) p"
)


def rowSelect() -> Any:
    creator = aliased(User)
    return (
        select(SpecPrice, Customer.name, creator.fullName)
        .outerjoin(Customer, Customer.id == SpecPrice.customerId)
        .join(creator, creator.id == SpecPrice.createdBy)
    )


def rowOf(found: Any) -> PriceRow:
    price, customerName, createdByName = found
    return PriceRow(price=price, customerName=customerName, createdByName=createdByName)


# Every filter but the tab: live prices, past ones only when asked.
def listConditions(filters: PriceFilters, today: date) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = [SpecPrice.retiredAt.is_(None)]
    if not filters.showPast:
        conditions.append(or_(SpecPrice.validTo.is_(None), SpecPrice.validTo >= today))
    if filters.films:
        conditions.append(SpecPrice.film.in_(filters.films))
    if filters.customerIds:
        conditions.append(SpecPrice.customerId.in_(filters.customerIds))
    if filters.search:
        pattern = containsPattern(filters.search)
        conditions.append(
            or_(
                SpecPrice.film.ilike(pattern),
                SpecPrice.treatment.ilike(pattern),
                SpecPrice.notes.ilike(pattern),
                Customer.name.ilike(pattern),
            )
        )
    return conditions


def kindConditions(kind: PriceKind) -> list[ColumnElement[bool]]:
    if kind == PriceKind.GENERAL:
        return [SpecPrice.customerId.is_(None)]
    if kind == PriceKind.CUSTOMER:
        return [SpecPrice.customerId.is_not(None)]
    return []
