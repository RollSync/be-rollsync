# The Inventory filters as SQL, built once and used by the list, the counts,
# the filter dropdowns and the master export: the conditions, the list order
# and the dropdown values (each narrowed by every filter but its own).

from collections.abc import Iterable
from typing import Any

from sqlalchemy import ColumnElement, and_, exists, func, or_, select, union
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.constants.const_rolls import (
    FILTER_NONE_VALUE,
    ROLL_TAB_STATUSES,
    RollSort,
    SortOrder,
)
from app.models.model_holds import Hold, HoldItem
from app.models.model_inwards import Inward, Roll
from app.models.model_loads import DispatchLoadScan
from app.models.model_masters import Customer, Supplier
from app.repositories.base_repository import AnySelect, containsPattern
from app.schemas.schema_rolls import RollFilters, RollOrder


# Reads the distinct values of one column among the filtered rolls.
class FacetReader:
    def __init__(self, session: AsyncSession, limit: int) -> None:
        self.session = session
        self.limit = limit

    async def values[T](self, column: InstrumentedAttribute[T], filters: RollFilters) -> list[T]:
        statement = filteredRolls(select(column).distinct(), filters, withTab=True)
        rows = await self.session.scalars(statement.order_by(column).limit(self.limit))
        return list(rows)

    # The suppliers of matching rolls, plus the chosen ones (by name, then id).
    async def suppliers(
        self, filters: RollFilters, chosen: tuple[int, ...]
    ) -> list[tuple[int, str]]:
        matching = (
            select(Supplier.id, Supplier.name)
            .select_from(Roll)
            .join(Inward, Inward.id == Roll.inwardId)
            .join(Supplier, Supplier.id == Inward.supplierId)
            .where(*rollConditions(filters, withTab=True))
        )
        statement = union(
            matching, select(Supplier.id, Supplier.name).where(Supplier.id.in_(chosen))
        )
        ordered = select(statement.subquery()).order_by("name", "id").limit(self.limit)
        return [(supplierId, name) for supplierId, name in await self.session.execute(ordered)]

    # The customers matching rolls are held for, plus the chosen ones.
    async def customers(
        self, filters: RollFilters, chosen: tuple[int, ...]
    ) -> list[tuple[int, str]]:
        matching = (
            select(Customer.id, Customer.name)
            .select_from(Roll)
            .join(Inward, Inward.id == Roll.inwardId)
            .join(HoldItem, openItemOf(Roll.id))
            .join(Hold, Hold.id == HoldItem.holdId)
            .join(Customer, Customer.id == Hold.customerId)
            .where(*rollConditions(filters, withTab=True))
        )
        statement = union(
            matching, select(Customer.id, Customer.name).where(Customer.id.in_(chosen))
        )
        ordered = select(statement.subquery()).order_by("name", "id").limit(self.limit)
        return [(customerId, name) for customerId, name in await self.session.execute(ordered)]


# The facet's values with the chosen ones added, in order (no value last).
def withChosen[T](values: list[T], chosen: Iterable[T]) -> list[T]:
    merged = list(dict.fromkeys([*values, *chosen]))
    return sorted(merged, key=lambda value: (value is None, value))


# Chosen texts with FILTER_NONE_VALUE read as no value.
def noneFor(texts: tuple[str, ...]) -> list[str | None]:
    return [None if text == FILTER_NONE_VALUE else text for text in texts]


# The statement over rolls matching the filters; inwards are joined only when
# a filter needs them (supplier, received dates), so counts stay on rolls alone.
def filteredRolls(statement: AnySelect, filters: RollFilters, withTab: bool) -> AnySelect:
    statement = statement.select_from(Roll)
    if needsInward(filters):
        statement = statement.join(Inward, Inward.id == Roll.inwardId)
    return statement.where(*rollConditions(filters, withTab=withTab))


def needsInward(filters: RollFilters) -> bool:
    return (
        bool(filters.supplierIds)
        or filters.receivedFrom is not None
        or filters.receivedTo is not None
    )


# The conditions of the filters; withTab adds the tab's statuses. Search
# matches anywhere in the roll number, ignoring case and spaces.
def rollConditions(filters: RollFilters, withTab: bool) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    if withTab:
        conditions.append(Roll.status.in_(sorted(ROLL_TAB_STATUSES[filters.tab])))
    if filters.search:
        conditions.append(Roll.rollNoKey.like(func.roll_code_key(containsPattern(filters.search))))
    pairs: list[tuple[Any, tuple[Any, ...]]] = [
        (Roll.film, filters.films),
        (Roll.micron, filters.microns),
        (Roll.widthMm, filters.widths),
        (Inward.supplierId, filters.supplierIds),
    ]
    conditions.extend(column.in_(values) for column, values in pairs if values)
    for column, texts in (
        (Roll.treatment, filters.treatments),
        (Roll.locationCode, filters.locations),
    ):
        if texts:
            conditions.append(anyOrNone(column, texts))
    if filters.receivedFrom is not None:
        conditions.append(Inward.receivedOn >= filters.receivedFrom)
    if filters.receivedTo is not None:
        conditions.append(Inward.receivedOn <= filters.receivedTo)
    if filters.customerIds:
        conditions.append(heldFor(filters.customerIds))
    if filters.offTrucks:
        conditions.append(~onTruck(Roll.id))
    return conditions


# The roll is on the truck of an active loading list.
def onTruck(rollId: Any) -> ColumnElement[bool]:
    return exists(
        select(DispatchLoadScan.id).where(
            DispatchLoadScan.rollId == rollId,
            DispatchLoadScan.onLoad.is_(True),
            DispatchLoadScan.loadActive.is_(True),
            DispatchLoadScan.removedAt.is_(None),
        )
    )


# The roll's open hold item (a roll is in at most one open hold).
def openItemOf(rollId: Any) -> ColumnElement[bool]:
    return and_(HoldItem.rollId == rollId, HoldItem.releasedAt.is_(None))


# The roll is in an open hold for one of these customers.
def heldFor(customerIds: tuple[int, ...]) -> ColumnElement[bool]:
    return exists(
        select(HoldItem.rollId)
        .join(Hold, Hold.id == HoldItem.holdId)
        .where(openItemOf(Roll.id), Hold.customerId.in_(customerIds))
    )


# The column is one of the texts, or empty when FILTER_NONE_VALUE is among them.
def anyOrNone(
    column: InstrumentedAttribute[str | None], texts: tuple[str, ...]
) -> ColumnElement[bool]:
    named = [text for text in texts if text != FILTER_NONE_VALUE]
    parts: list[ColumnElement[bool]] = [column.in_(named)] if named else []
    if FILTER_NONE_VALUE in texts:
        parts.append(column.is_(None))
    return or_(*parts)


SORT_COLUMNS: dict[RollSort, Any] = {
    RollSort.RECEIVED_ON: Inward.receivedOn,
    RollSort.ROLL_NO: Roll.rollNoKey,
    RollSort.MILL_WEIGHT: Roll.millWeightKg,
    RollSort.MICRON: Roll.micron,
    RollSort.WIDTH: Roll.widthMm,
}


# The sort column, then the roll id the same way, so equal values keep a fixed order.
def orderOf(order: RollOrder) -> list[Any]:
    columns = [SORT_COLUMNS[order.sort], Roll.id]
    if order.order == SortOrder.DESC:
        return [column.desc() for column in columns]
    return [column.asc() for column in columns]
