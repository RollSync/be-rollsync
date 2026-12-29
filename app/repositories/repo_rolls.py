# Rolls as the Inventory reads and changes them: the filtered list with a
# count per status, the filter dropdowns (each narrowed by the other filters),
# look-up by number, one roll with its delivery and status history, the number
# checks of an edit, and every matching row streamed for the master export.
# Inventory filters are built once here (rollConditions) and used by all of them.

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import aliased

from app.models.model_dispatch import Dispatch
from app.models.model_holds import Hold, HoldItem
from app.models.model_inwards import Inward, Roll, RollMovement
from app.models.model_masters import Customer, Supplier
from app.models.model_users import User
from app.repositories.base_repository import AnySelect, BaseRepository
from app.repositories.repo_inward_rolls import ReceivedLookup, receivedSelect
from app.repositories.repo_roll_filters import (
    FacetReader,
    filteredRolls,
    noneFor,
    openItemOf,
    orderOf,
    rollConditions,
    withChosen,
)
from app.schemas.schema_rolls import RollFilters, RollOrder, RollPageQuery


# The open hold a roll is in.
@dataclass(frozen=True)
class RollHoldRow:
    holdId: int
    holdNo: str
    customerId: int
    customerName: str
    expiresAt: datetime | None


# A roll with the delivery facts its list row shows, and its open hold.
@dataclass(frozen=True)
class RollRow:
    roll: Roll
    inwardNo: str
    receivedOn: date
    supplierId: int | None
    supplierName: str | None
    hold: RollHoldRow | None


# A roll with its delivery, its open hold and the people named beside it.
@dataclass(frozen=True)
class RollDetailRow:
    roll: Roll
    inward: Inward
    supplierName: str | None
    receivedByName: str
    weighedByName: str | None
    hold: RollHoldRow | None


# The rolls of one status under the filters, and their mill weight together.
@dataclass(frozen=True)
class StatusTotal:
    count: int
    kg: Decimal


# A status move, who made it, the hold it was about (hold, release, expire)
# and the dispatch (dispatch, return) with its customer.
@dataclass(frozen=True)
class MovementRow:
    movement: RollMovement
    userName: str | None
    holdNo: str | None
    customerName: str | None
    dispatchNo: str | None
    dispatchCustomerName: str | None


# The values each filter dropdown can offer.
@dataclass(frozen=True)
class FilterOptions:
    films: list[str]
    treatments: list[str | None]
    microns: list[Decimal]
    widths: list[Decimal]
    suppliers: list[tuple[int, str]]
    customers: list[tuple[int, str]]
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
    async def addMovements(self, movements: Sequence[RollMovement]) -> None: ...

    @abstractmethod
    async def statusTotals(self, filters: RollFilters) -> dict[str, StatusTotal]: ...

    @abstractmethod
    async def pageRows(self, query: RollPageQuery) -> list[RollRow]: ...

    @abstractmethod
    async def filterOptions(self, filters: RollFilters, limit: int) -> FilterOptions: ...

    @abstractmethod
    async def byNumber(self, number: str, limit: int) -> list[RollRow]: ...

    @abstractmethod
    async def lockMany(self, rollIds: Sequence[int]) -> list[Roll]: ...

    @abstractmethod
    async def heldIn(self, holdId: int) -> list[RollRow]: ...

    @abstractmethod
    async def rowsOf(self, rollIds: Sequence[int]) -> list[RollRow]: ...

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

    # Many moves in one write.
    async def addMovements(self, movements: Sequence[RollMovement]) -> None:
        self.session.add_all(movements)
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
            customers=await facet.customers(replace(filters, customerIds=()), filters.customerIds),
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

    # The rolls with these ids, locked in id order (so two requests locking
    # overlapping rolls wait instead of deadlocking); missing ids are left out.
    async def lockMany(self, rollIds: Sequence[int]) -> list[Roll]:
        statement = (
            select(Roll)
            .where(Roll.id.in_(rollIds))
            .order_by(Roll.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return list(await self.session.scalars(statement))

    # The rolls in this hold now, in roll-number order.
    async def heldIn(self, holdId: int) -> list[RollRow]:
        statement = rowSelect().where(HoldItem.holdId == holdId).order_by(Roll.rollNoKey, Roll.id)
        return [rowOf(found) for found in await self.session.execute(statement)]

    # The rolls with these ids (in no set order; missing ids are left out).
    async def rowsOf(self, rollIds: Sequence[int]) -> list[RollRow]:
        statement = rowSelect().where(Roll.id.in_(rollIds))
        return [rowOf(found) for found in await self.session.execute(statement)]

    async def detail(self, rollId: int) -> RollDetailRow | None:
        receiver = aliased(User)
        weigher = aliased(User)
        statement = withHold(
            select(Roll, Inward, Supplier.name, receiver.fullName, weigher.fullName)
            .join(Inward, Inward.id == Roll.inwardId)
            .outerjoin(Supplier, Supplier.id == Inward.supplierId)
            .join(receiver, receiver.id == Inward.createdBy)
            .outerjoin(weigher, weigher.id == Roll.scaleWeighedBy)
        )
        statement = statement.where(Roll.id == rollId).execution_options(populate_existing=True)
        found = (await self.session.execute(statement)).first()
        if found is None:
            return None
        roll, inward, supplierName, receivedByName, weighedByName = found[:5]
        return RollDetailRow(
            roll, inward, supplierName, receivedByName, weighedByName, holdOf(found[5:])
        )

    # Newest first.
    async def movements(self, rollId: int, limit: int) -> list[MovementRow]:
        buyer = aliased(Customer)
        statement = (
            select(
                RollMovement,
                User.fullName,
                Hold.holdNo,
                Customer.name,
                Dispatch.dispatchNo,
                buyer.name,
            )
            .outerjoin(User, User.id == RollMovement.userId)
            .outerjoin(Hold, Hold.id == RollMovement.holdId)
            .outerjoin(Customer, Customer.id == Hold.customerId)
            .outerjoin(Dispatch, Dispatch.id == RollMovement.dispatchId)
            .outerjoin(buyer, buyer.id == Dispatch.customerId)
            .where(RollMovement.rollId == rollId)
            .order_by(RollMovement.at.desc(), RollMovement.id.desc())
            .limit(limit)
        )
        rows = await self.session.execute(statement)
        return [MovementRow(*row) for row in rows]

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


def rowSelect() -> AnySelect:
    return withHold(
        select(Roll, Inward.inwardNo, Inward.receivedOn, Inward.supplierId, Supplier.name)
        .join(Inward, Inward.id == Roll.inwardId)
        .outerjoin(Supplier, Supplier.id == Inward.supplierId)
    )


def rowOf(found: Any) -> RollRow:
    roll, inwardNo, receivedOn, supplierId, supplierName = found[:5]
    return RollRow(roll, inwardNo, receivedOn, supplierId, supplierName, holdOf(found[5:]))


# Adds the roll's open hold (its five columns last; all None when not held).
def withHold(statement: AnySelect) -> AnySelect:
    return (
        statement.add_columns(Hold.id, Hold.holdNo, Hold.customerId, Customer.name, Hold.expiresAt)
        .outerjoin(HoldItem, openItemOf(Roll.id))
        .outerjoin(Hold, Hold.id == HoldItem.holdId)
        .outerjoin(Customer, Customer.id == Hold.customerId)
    )


def holdOf(columns: Any) -> RollHoldRow | None:
    holdId, holdNo, customerId, customerName, expiresAt = columns
    if holdId is None:
        return None
    return RollHoldRow(holdId, holdNo, customerId, customerName, expiresAt)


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
