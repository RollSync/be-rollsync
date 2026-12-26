# Rolls as the Inventory reads and changes them: the filtered list with a
# count per status, the filter dropdowns (each narrowed by the other filters),
# look-up by number, one roll with its delivery and status history, the number
# checks of an edit, and every matching row streamed for the master export.
# Inventory filters are built once here (rollConditions) and used by all of them.

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import ColumnElement, and_, case, func, or_, select, union
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute, aliased

from app.constants.const_rolls import (
    FILTER_NONE_VALUE,
    ROLL_TAB_STATUSES,
    RollSort,
    SortOrder,
)
from app.models.model_inwards import Inward, Roll, RollMovement
from app.models.model_masters import Supplier
from app.models.model_users import User
from app.repositories.base_repository import AnySelect, BaseRepository, containsPattern
from app.repositories.repo_inward_rolls import ReceivedLookup, receivedSelect
from app.schemas.schema_rolls import RollFilters, RollOrder, RollPageQuery


# A roll with the delivery facts its list row shows.
@dataclass(frozen=True)
class RollRow:
    roll: Roll
    inwardNo: str
    receivedOn: date
    supplierId: int | None
    supplierName: str | None


# A roll with its delivery and the people named beside it.
@dataclass(frozen=True)
class RollDetailRow:
    roll: Roll
    inward: Inward
    supplierName: str | None
    receivedByName: str
    weighedByName: str | None


# The rolls of one status under the filters, and their mill weight together.
@dataclass(frozen=True)
class StatusTotal:
    count: int
    kg: Decimal


@dataclass(frozen=True)
class MovementRow:
    movement: RollMovement
    userName: str | None


# The values each filter dropdown can offer.
@dataclass(frozen=True)
class FilterOptions:
    films: list[str]
    treatments: list[str | None]
    microns: list[Decimal]
    widths: list[Decimal]
    suppliers: list[tuple[int, str]]
    locations: list[str | None]


# One row of the master export (columns named as in exportSelect).
@dataclass(frozen=True)
class ExportRow:
    rollNo: str
    millRollNo: str | None
    film: str
    treatment: str | None
    micron: Decimal
    widthMm: Decimal
    lengthM: Decimal | None
    millWeightKg: Decimal
    millWeightBasis: str
    coreWeightKg: Decimal | None
    scaleWeightKg: Decimal | None
    supplierRollNo: str | None
    locationCode: str | None
    remarks: str | None
    status: str
    supplier: str | None
    inwardNo: str
    receivedOn: date
    supplierInvoiceNo: str | None
    supplierInvoiceDate: date | None


# What the master export reads: the filters, the order, and the rows held in
# memory at once.
@dataclass(frozen=True)
class ExportQuery:
    filters: RollFilters
    order: RollOrder
    batchRows: int


class RollRepositoryInf(ABC):
    @abstractmethod
    async def get(self, rowId: int, forUpdate: bool = False) -> Roll | None: ...

    @abstractmethod
    async def reload(self, row: Roll) -> Roll: ...

    @abstractmethod
    async def addMovement(self, movement: RollMovement) -> None: ...

    @abstractmethod
    async def statusTotals(self, filters: RollFilters) -> dict[str, StatusTotal]: ...

    @abstractmethod
    async def pageRows(self, query: RollPageQuery) -> list[RollRow]: ...

    @abstractmethod
    async def filterOptions(self, filters: RollFilters, limit: int) -> FilterOptions: ...

    @abstractmethod
    async def byNumber(self, number: str, limit: int) -> list[RollRow]: ...

    @abstractmethod
    async def detail(self, rollId: int) -> RollDetailRow | None: ...

    @abstractmethod
    async def movements(self, rollId: int, limit: int) -> list[MovementRow]: ...

    @abstractmethod
    async def codeKey(self, number: str) -> str: ...

    @abstractmethod
    async def numberHolder(self, lookup: ReceivedLookup) -> str | None: ...

    @abstractmethod
    def exportRows(self, query: ExportQuery) -> AsyncIterator[Sequence[ExportRow]]: ...


class RollRepository(BaseRepository[Roll], RollRepositoryInf):
    model = Roll

    async def addMovement(self, movement: RollMovement) -> None:
        self.session.add(movement)
        await self.session.flush()

    # status -> rolls and their kg, under every filter but the tab.
    async def statusTotals(self, filters: RollFilters) -> dict[str, StatusTotal]:
        columns = select(Roll.status, func.count(), func.coalesce(func.sum(Roll.millWeightKg), 0))
        statement = filteredRolls(columns, filters, withTab=False)
        rows = await self.session.execute(statement.group_by(Roll.status))
        return {status: StatusTotal(count=count, kg=kg) for status, count, kg in rows}

    async def pageRows(self, query: RollPageQuery) -> list[RollRow]:
        statement = (
            rowSelect()
            .where(*rollConditions(query.filters, withTab=True))
            .order_by(*orderOf(query.order))
            .limit(query.params.limit)
            .offset(query.params.offset)
        )
        return [rowOf(found) for found in await self.session.execute(statement)]

    # Each dropdown leaves its own filter out, so choosing one film still
    # offers the other films alongside it.
    # Each list follows every filter but its own, and always holds the values
    # already chosen, so a chosen value stays named even when nothing matches.
    async def filterOptions(self, filters: RollFilters, limit: int) -> FilterOptions:
        facet = FacetReader(self.session, limit)
        return FilterOptions(
            films=withChosen(
                await facet.values(Roll.film, replace(filters, films=())), filters.films
            ),
            treatments=withChosen(
                await facet.values(Roll.treatment, replace(filters, treatments=())),
                noneFor(filters.treatments),
            ),
            microns=withChosen(
                await facet.values(Roll.micron, replace(filters, microns=())), filters.microns
            ),
            widths=withChosen(
                await facet.values(Roll.widthMm, replace(filters, widths=())), filters.widths
            ),
            suppliers=await facet.suppliers(replace(filters, supplierIds=()), filters.supplierIds),
            locations=withChosen(
                await facet.values(Roll.locationCode, replace(filters, locations=())),
                noneFor(filters.locations),
            ),
        )

    # Rolls whose roll number is this one (case and spaces ignored), then
    # rolls with it as their mill number, newest first.
    async def byNumber(self, number: str, limit: int) -> list[RollRow]:
        key = func.roll_code_key(number)
        ownNumber = Roll.rollNoKey == key
        millNumber = and_(Roll.millRollNo.is_not(None), func.roll_code_key(Roll.millRollNo) == key)
        statement = (
            rowSelect()
            .where(or_(ownNumber, millNumber))
            .order_by(case((ownNumber, 0), else_=1), Roll.id.desc())
            .limit(limit)
        )
        return [rowOf(found) for found in await self.session.execute(statement)]

    async def detail(self, rollId: int) -> RollDetailRow | None:
        receiver = aliased(User)
        weigher = aliased(User)
        statement = (
            select(Roll, Inward, Supplier.name, receiver.fullName, weigher.fullName)
            .join(Inward, Inward.id == Roll.inwardId)
            .outerjoin(Supplier, Supplier.id == Inward.supplierId)
            .join(receiver, receiver.id == Inward.createdBy)
            .outerjoin(weigher, weigher.id == Roll.scaleWeighedBy)
            .where(Roll.id == rollId)
            .execution_options(populate_existing=True)
        )
        found = (await self.session.execute(statement)).first()
        if found is None:
            return None
        roll, inward, supplierName, receivedByName, weighedByName = found
        return RollDetailRow(roll, inward, supplierName, receivedByName, weighedByName)

    # Newest first.
    async def movements(self, rollId: int, limit: int) -> list[MovementRow]:
        statement = (
            select(RollMovement, User.fullName)
            .outerjoin(User, User.id == RollMovement.userId)
            .where(RollMovement.rollId == rollId)
            .order_by(RollMovement.at.desc(), RollMovement.id.desc())
            .limit(limit)
        )
        rows = await self.session.execute(statement)
        return [MovementRow(movement, userName) for movement, userName in rows]

    # The number as the database compares roll numbers (roll_code_key).
    async def codeKey(self, number: str) -> str:
        return await self.session.scalar(select(func.roll_code_key(number))) or ""

    # The inward number of a roll already holding one of the lookup's numbers.
    async def numberHolder(self, lookup: ReceivedLookup) -> str | None:
        found = (await self.session.execute(receivedSelect(lookup).limit(1))).first()
        return found[1] if found else None

    # Every matching roll in the list's order, a batch at a time, read from a
    # server-side cursor so the whole result is never in memory.
    async def exportRows(self, query: ExportQuery) -> AsyncIterator[Sequence[ExportRow]]:
        statement = (
            exportSelect()
            .where(*rollConditions(query.filters, withTab=True))
            .order_by(*orderOf(query.order))
            .execution_options(yield_per=query.batchRows)
        )
        result = await self.session.stream(statement)
        async for batch in result.mappings().partitions(query.batchRows):
            yield [ExportRow(**row) for row in batch]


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
    return conditions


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


def rowSelect() -> AnySelect:
    return (
        select(Roll, Inward.inwardNo, Inward.receivedOn, Inward.supplierId, Supplier.name)
        .join(Inward, Inward.id == Roll.inwardId)
        .outerjoin(Supplier, Supplier.id == Inward.supplierId)
    )


def rowOf(found: Any) -> RollRow:
    roll, inwardNo, receivedOn, supplierId, supplierName = found
    return RollRow(roll, inwardNo, receivedOn, supplierId, supplierName)


# The master export's columns, named as ExportRow's fields.
def exportSelect() -> AnySelect:
    return (
        select(
            Roll.rollNo.label("rollNo"),
            Roll.millRollNo.label("millRollNo"),
            Roll.film.label("film"),
            Roll.treatment.label("treatment"),
            Roll.micron.label("micron"),
            Roll.widthMm.label("widthMm"),
            Roll.lengthM.label("lengthM"),
            Roll.millWeightKg.label("millWeightKg"),
            Roll.millWeightBasis.label("millWeightBasis"),
            Roll.coreWeightKg.label("coreWeightKg"),
            Roll.scaleWeightKg.label("scaleWeightKg"),
            Roll.supplierRollNo.label("supplierRollNo"),
            Roll.locationCode.label("locationCode"),
            Roll.remarks.label("remarks"),
            Roll.status.label("status"),
            Supplier.name.label("supplier"),
            Inward.inwardNo.label("inwardNo"),
            Inward.receivedOn.label("receivedOn"),
            Inward.supplierInvoiceNo.label("supplierInvoiceNo"),
            Inward.supplierInvoiceDate.label("supplierInvoiceDate"),
        )
        .select_from(Roll)
        .join(Inward, Inward.id == Roll.inwardId)
        .outerjoin(Supplier, Supplier.id == Inward.supplierId)
    )
