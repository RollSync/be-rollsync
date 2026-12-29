# Offers and their lines: one offer with the names its screens show, a page
# of the Offers list, the lines, the dropdown options and the live offers the
# expiry job ends.

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, delete, exists, func, or_, select, true, tuple_
from sqlalchemy.orm import aliased

from app.constants.const_offers import (
    OFFER_FILTER_OPTIONS_LIMIT,
    OFFER_LIVE_STATUSES,
)
from app.core.pagination import PageParams, PageResult
from app.models.model_holds import Hold
from app.models.model_masters import Customer
from app.models.model_offers import Offer, OfferItem
from app.models.model_users import User
from app.repositories.base_repository import BaseRepository, containsPattern
from app.schemas.schema_offers import OfferFilters


# The Offers list's filters, its issued dates as times (the service turns IST
# days into them), and the page.
@dataclass(frozen=True)
class OfferListQuery:
    filters: OfferFilters
    params: PageParams
    issuedFrom: datetime | None = None
    issuedBefore: datetime | None = None


# An offer with the names its screens show, the spec of its first line and
# how many specs it has, and the latest hold made from it.
@dataclass(frozen=True)
class OfferRow:
    offer: Offer
    customerName: str
    customerCity: str | None
    customerGstin: str | None
    customerEmail: str | None
    createdByName: str
    issuedByName: str | None
    cancelledByName: str | None
    holdId: int | None
    holdNo: str | None
    firstFilm: str | None
    firstTreatment: str | None
    firstMicron: Decimal | None
    specCount: int


class OfferRepositoryInf(ABC):
    @abstractmethod
    async def get(self, rowId: int, forUpdate: bool = False) -> Offer | None: ...

    @abstractmethod
    async def add(self, row: Offer) -> Offer: ...

    @abstractmethod
    async def reload(self, row: Offer) -> Offer: ...

    @abstractmethod
    async def byClientRequest(self, clientRequestId: UUID) -> Offer | None: ...

    @abstractmethod
    async def row(self, offerId: int) -> OfferRow | None: ...

    @abstractmethod
    async def pageRows(self, query: OfferListQuery) -> PageResult[OfferRow]: ...

    @abstractmethod
    async def items(self, offerId: int) -> list[OfferItem]: ...

    @abstractmethod
    async def replaceItems(self, offerId: int, items: Sequence[OfferItem]) -> None: ...

    @abstractmethod
    async def customers(self) -> list[tuple[int, str]]: ...

    @abstractmethod
    async def creators(self) -> list[tuple[int, str]]: ...

    @abstractmethod
    async def dueForExpiry(self, today: date, limit: int) -> list[Offer]: ...


class OfferRepository(BaseRepository[Offer], OfferRepositoryInf):
    model = Offer

    async def byClientRequest(self, clientRequestId: UUID) -> Offer | None:
        statement = select(Offer).where(Offer.clientRequestId == clientRequestId)
        return (await self.session.scalars(statement)).first()

    async def row(self, offerId: int) -> OfferRow | None:
        found = (await self.session.execute(rowSelect().where(Offer.id == offerId))).first()
        return OfferRow(*found) if found else None

    # Newest first.
    async def pageRows(self, query: OfferListQuery) -> PageResult[OfferRow]:
        conditions = listConditions(query)
        total = await self.session.scalar(
            select(func.count()).select_from(Offer).join(Customer).where(*conditions)
        )
        statement = (
            rowSelect()
            .where(*conditions)
            .order_by(Offer.createdAt.desc(), Offer.id.desc())
            .limit(query.params.limit)
            .offset(query.params.offset)
        )
        rows = [OfferRow(*found) for found in await self.session.execute(statement)]
        return PageResult(items=rows, total=total or 0)

    # In line order.
    async def items(self, offerId: int) -> list[OfferItem]:
        statement = select(OfferItem).where(OfferItem.offerId == offerId)
        return list((await self.session.scalars(statement.order_by(OfferItem.lineNo))).all())

    # A draft's lines, all replaced.
    async def replaceItems(self, offerId: int, items: Sequence[OfferItem]) -> None:
        await self.session.execute(delete(OfferItem).where(OfferItem.offerId == offerId))
        self.session.add_all(items)
        await self.session.flush()

    async def customers(self) -> list[tuple[int, str]]:
        statement = (
            select(Customer.id, Customer.name)
            .where(exists(select(Offer.id).where(Offer.customerId == Customer.id)))
            .order_by(Customer.name, Customer.id)
            .limit(OFFER_FILTER_OPTIONS_LIMIT)
        )
        return [(rowId, name) for rowId, name in await self.session.execute(statement)]

    async def creators(self) -> list[tuple[int, str]]:
        statement = (
            select(User.id, User.fullName)
            .where(exists(select(Offer.id).where(Offer.createdBy == User.id)))
            .order_by(User.fullName, User.id)
            .limit(OFFER_FILTER_OPTIONS_LIMIT)
        )
        return [(rowId, name) for rowId, name in await self.session.execute(statement)]

    # Live offers whose last valid day is before today, locked; offers another
    # run holds are skipped.
    async def dueForExpiry(self, today: date, limit: int) -> list[Offer]:
        statement = (
            select(Offer)
            .where(Offer.status.in_(OFFER_LIVE_STATUSES), Offer.validUntil < today)
            .order_by(Offer.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return list((await self.session.scalars(statement)).all())


def rowSelect() -> Any:
    creator = aliased(User)
    issuer = aliased(User)
    canceller = aliased(User)
    first = (
        select(OfferItem.film, OfferItem.treatment, OfferItem.micron)
        .where(OfferItem.offerId == Offer.id)
        .order_by(OfferItem.lineNo)
        .limit(1)
        .lateral()
    )
    specs = (
        select(
            func.count(func.distinct(tuple_(OfferItem.film, OfferItem.treatment, OfferItem.micron)))
        )
        .where(OfferItem.offerId == Offer.id)
        .scalar_subquery()
    )
    hold = (
        select(Hold.id.label("holdId"), Hold.holdNo.label("holdNo"))
        .where(Hold.offerId == Offer.id)
        .order_by(Hold.id.desc())
        .limit(1)
        .lateral()
    )
    return (
        select(
            Offer,
            Customer.name,
            Customer.city,
            Customer.gstin,
            Customer.email,
            creator.fullName,
            issuer.fullName,
            canceller.fullName,
            hold.c.holdId,
            hold.c.holdNo,
            first.c.film,
            first.c.treatment,
            first.c.micron,
            specs,
        )
        .join(Customer, Customer.id == Offer.customerId)
        .join(creator, creator.id == Offer.createdBy)
        .outerjoin(issuer, issuer.id == Offer.issuedBy)
        .outerjoin(canceller, canceller.id == Offer.cancelledBy)
        .outerjoin(first, true())
        .outerjoin(hold, true())
    )


def listConditions(query: OfferListQuery) -> list[ColumnElement[bool]]:
    filters = query.filters
    conditions: list[ColumnElement[bool]] = []
    if filters.search:
        pattern = containsPattern(filters.search)
        conditions.append(or_(Offer.offerNo.ilike(pattern), Customer.name.ilike(pattern)))
    if filters.statuses:
        conditions.append(Offer.status.in_(filters.statuses))
    if filters.customerIds:
        conditions.append(Offer.customerId.in_(filters.customerIds))
    if filters.createdByIds:
        conditions.append(Offer.createdBy.in_(filters.createdByIds))
    if query.issuedFrom is not None:
        conditions.append(Offer.issuedAt >= query.issuedFrom)
    if query.issuedBefore is not None:
        conditions.append(Offer.issuedAt < query.issuedBefore)
    return conditions
