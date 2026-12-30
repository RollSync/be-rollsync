# Dispatches: the history list (filters, totals of completed dispatches), one
# dispatch with its rolls and returns, the invoice-number check and past
# transporters.

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, and_, exists, func, or_, select, true
from sqlalchemy.orm import aliased

from app.constants.const_dispatch import (
    DISPATCH_FILTER_OPTIONS_LIMIT,
    TRANSPORTER_SUGGESTIONS,
    DispatchStatus,
)
from app.constants.const_rolls import MovementType
from app.core.pagination import PageResult
from app.models.model_dispatch import Dispatch, DispatchItem
from app.models.model_holds import Hold
from app.models.model_inwards import Roll, RollMovement
from app.models.model_masters import Customer
from app.models.model_users import User
from app.repositories.base_repository import BaseRepository, containsPattern
from app.schemas.schema_dispatch import DispatchFilters, DispatchPageQuery


# A dispatch with the names it shows and its rolls counted: rollCount and
# weightKg are the rolls still out (every roll, for a cancelled dispatch).
@dataclass(frozen=True)
class DispatchRow:
    dispatch: Dispatch
    customerName: str
    customerCity: str | None
    createdByName: str
    cancelledByName: str | None
    rollCount: int
    weightKg: Decimal
    returnedCount: int


@dataclass(frozen=True)
class DispatchSummary:
    dispatches: int
    rolls: int
    weightKg: Decimal


# A roll on a dispatch: the roll, its item, the hold it came from, and when
# and why it came back (None while it is out).
@dataclass(frozen=True)
class DispatchItemRow:
    item: DispatchItem
    roll: Roll
    holdNo: str | None
    returnReason: str | None


class DispatchRepositoryInf(ABC):
    @abstractmethod
    async def get(self, rowId: int, forUpdate: bool = False) -> Dispatch | None: ...

    @abstractmethod
    async def add(self, row: Dispatch) -> Dispatch: ...

    @abstractmethod
    async def addItems(self, items: Sequence[DispatchItem]) -> None: ...

    @abstractmethod
    async def byClientRequest(self, clientRequestId: UUID) -> Dispatch | None: ...

    @abstractmethod
    async def invoiceHolder(self, invoiceNo: str, invoiceDate: date) -> str | None: ...

    @abstractmethod
    async def liveItems(self, dispatchId: int) -> list[DispatchItem]: ...

    @abstractmethod
    async def row(self, dispatchId: int) -> DispatchRow | None: ...

    @abstractmethod
    async def itemRows(self, dispatchId: int) -> list[DispatchItemRow]: ...

    @abstractmethod
    async def pageRows(self, query: DispatchPageQuery) -> PageResult[DispatchRow]: ...

    @abstractmethod
    async def summary(self, filters: DispatchFilters) -> DispatchSummary: ...

    @abstractmethod
    async def customers(self) -> list[tuple[int, str]]: ...

    @abstractmethod
    async def transporters(self, search: str | None) -> list[str]: ...


class DispatchRepository(BaseRepository[Dispatch], DispatchRepositoryInf):
    model = Dispatch

    async def addItems(self, items: Sequence[DispatchItem]) -> None:
        self.session.add_all(items)
        await self.session.flush()

    async def byClientRequest(self, clientRequestId: UUID) -> Dispatch | None:
        statement = select(Dispatch).where(Dispatch.clientRequestId == clientRequestId)
        return (await self.session.scalars(statement)).first()

    # The number of the completed dispatch with this invoice number (case and
    # outer spaces ignored) in the date's financial year, if any.
    async def invoiceHolder(self, invoiceNo: str, invoiceDate: date) -> str | None:
        statement = select(Dispatch.dispatchNo).where(
            Dispatch.status == DispatchStatus.COMPLETED,
            func.lower(func.btrim(Dispatch.invoiceNo)) == invoiceNo.strip().lower(),
            Dispatch.financialYear == func.fin_year(invoiceDate),
        )
        return await self.session.scalar(statement.limit(1))

    # The rolls still out on the dispatch, locked, in roll id order.
    async def liveItems(self, dispatchId: int) -> list[DispatchItem]:
        statement = (
            select(DispatchItem)
            .where(DispatchItem.dispatchId == dispatchId, DispatchItem.isCancelled.is_(False))
            .order_by(DispatchItem.rollId)
            .with_for_update()
        )
        return list(await self.session.scalars(statement))

    async def row(self, dispatchId: int) -> DispatchRow | None:
        statement = rowSelect().where(Dispatch.id == dispatchId)
        found = (
            await self.session.execute(statement.execution_options(populate_existing=True))
        ).first()
        return rowOf(found) if found else None

    # In roll-number order, with the reason each roll taken back was given.
    async def itemRows(self, dispatchId: int) -> list[DispatchItemRow]:
        returned = (
            select(RollMovement.reason)
            .where(
                RollMovement.dispatchId == dispatchId,
                RollMovement.rollId == DispatchItem.rollId,
                RollMovement.type == MovementType.RETURN,
            )
            .order_by(RollMovement.at.desc())
            .limit(1)
            .lateral()
        )
        statement = (
            select(DispatchItem, Roll, Hold.holdNo, returned.c.reason)
            .join(Roll, Roll.id == DispatchItem.rollId)
            .outerjoin(Hold, Hold.id == DispatchItem.fromHoldId)
            .outerjoin(returned, true())
            .where(DispatchItem.dispatchId == dispatchId)
            .order_by(Roll.rollNoKey, Roll.id)
            .execution_options(populate_existing=True)
        )
        return [DispatchItemRow(*found) for found in await self.session.execute(statement)]

    # Newest first.
    async def pageRows(self, query: DispatchPageQuery) -> PageResult[DispatchRow]:
        conditions = listConditions(query.filters)
        total = await self.session.scalar(
            select(func.count()).select_from(Dispatch).join(Customer).where(*conditions)
        )
        statement = (
            rowSelect()
            .where(*conditions)
            .order_by(Dispatch.dispatchDate.desc(), Dispatch.id.desc())
            .limit(query.params.limit)
            .offset(query.params.offset)
        )
        rows = [rowOf(found) for found in await self.session.execute(statement)]
        return PageResult(items=rows, total=total or 0)

    # Completed dispatches matching the filters, and their rolls still out.
    async def summary(self, filters: DispatchFilters) -> DispatchSummary:
        statement = (
            select(
                func.count(func.distinct(Dispatch.id)),
                func.count(DispatchItem.rollId),
                func.coalesce(func.sum(DispatchItem.weightKg), 0),
            )
            .select_from(Dispatch)
            .join(Customer, Customer.id == Dispatch.customerId)
            .outerjoin(
                DispatchItem,
                and_(DispatchItem.dispatchId == Dispatch.id, DispatchItem.isCancelled.is_(False)),
            )
            .where(*listConditions(filters), Dispatch.status == DispatchStatus.COMPLETED)
        )
        dispatches, rolls, weightKg = (await self.session.execute(statement)).one()
        return DispatchSummary(dispatches=dispatches, rolls=rolls, weightKg=weightKg)

    # Customers with a dispatch, by name.
    async def customers(self) -> list[tuple[int, str]]:
        statement = (
            select(Customer.id, Customer.name)
            .where(exists(select(Dispatch.id).where(Dispatch.customerId == Customer.id)))
            .order_by(Customer.name, Customer.id)
            .limit(DISPATCH_FILTER_OPTIONS_LIMIT)
        )
        return [(rowId, name) for rowId, name in await self.session.execute(statement)]

    # Transporters used before (matching the search), most used first.
    async def transporters(self, search: str | None) -> list[str]:
        name = func.btrim(Dispatch.transporter)
        statement = select(name).where(Dispatch.transporter.is_not(None), name != "")
        if search:
            statement = statement.where(Dispatch.transporter.ilike(containsPattern(search)))
        statement = (
            statement.group_by(name)
            .order_by(func.count().desc(), name)
            .limit(TRANSPORTER_SUGGESTIONS)
        )
        return [found for found in (await self.session.scalars(statement)).all() if found]


# Per dispatch: the rolls not taken back (still out, or back with the
# cancel), their kg, and the rolls taken back.
def itemTotals() -> Any:
    kept = DispatchItem.returnedAt.is_(None)
    return (
        select(
            DispatchItem.dispatchId.label("dispatchId"),
            func.count().filter(kept).label("keptCount"),
            func.coalesce(func.sum(DispatchItem.weightKg).filter(kept), 0).label("keptKg"),
            func.count().filter(DispatchItem.returnedAt.is_not(None)).label("returnedCount"),
        )
        .group_by(DispatchItem.dispatchId)
        .subquery()
    )


def rowSelect() -> Any:
    creator = aliased(User)
    canceller = aliased(User)
    totals = itemTotals()
    return (
        select(
            Dispatch,
            Customer.name,
            Customer.city,
            creator.fullName,
            canceller.fullName,
            totals.c.keptCount,
            totals.c.keptKg,
            totals.c.returnedCount,
        )
        .join(Customer, Customer.id == Dispatch.customerId)
        .join(creator, creator.id == Dispatch.createdBy)
        .outerjoin(canceller, canceller.id == Dispatch.cancelledBy)
        .join(totals, totals.c.dispatchId == Dispatch.id)
    )


def rowOf(found: Any) -> DispatchRow:
    return DispatchRow(*found)


def listConditions(filters: DispatchFilters) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    if filters.search:
        pattern = containsPattern(filters.search)
        conditions.append(
            or_(Dispatch.dispatchNo.ilike(pattern), Dispatch.invoiceNo.ilike(pattern))
        )
    if filters.customerIds:
        conditions.append(Dispatch.customerId.in_(filters.customerIds))
    if filters.status is not None:
        conditions.append(Dispatch.status == filters.status)
    if filters.needsReview:
        conditions.append(Dispatch.needsReview.is_(True))
    if filters.dateFrom is not None:
        conditions.append(Dispatch.dispatchDate >= filters.dateFrom)
    if filters.dateTo is not None:
        conditions.append(Dispatch.dispatchDate <= filters.dateTo)
    return conditions
