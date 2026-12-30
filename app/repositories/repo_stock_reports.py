# The figures behind the Reports screen: closing stock (live, from a
# month-end snapshot, or rebuilt from the movements with roll_status_as_of),
# and dispatches and inwards of a period. Every query groups in Postgres and
# returns one row per spec or party, never one per roll.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import DateTime, SQLColumnExpression, Table, exists, func, literal, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_dispatch import DispatchStatus
from app.constants.const_inward import INWARD_STATUS_CONFIRMED
from app.constants.const_reports import CLOSING_STATUSES, SNAPSHOT_STATUSES, PeriodGroup
from app.models.model_dispatch import Dispatch, DispatchItem
from app.models.model_inwards import Inward, Roll
from app.models.model_masters import Customer, Supplier
from app.models.model_stock import StockSnapshot
from app.repositories.base_repository import AnySelect, rowCount


# Which closing stock to read. at None = live stock; bySupplier adds the
# supplier the rolls came from to each row.
@dataclass(frozen=True)
class ClosingFetch:
    at: datetime | None
    films: tuple[str, ...]
    supplierIds: tuple[int, ...]
    bySupplier: bool


# One spec's closing stock (with its supplier when asked for).
@dataclass(frozen=True)
class ClosingRow:
    supplier: str | None
    film: str
    treatment: str | None
    micron: Decimal
    widthMm: Decimal
    rolls: int
    kg: Decimal


# Which period to sum and how to group it.
@dataclass(frozen=True)
class PeriodFetch:
    dateFrom: date
    dateTo: date
    group: PeriodGroup
    films: tuple[str, ...]


# One line of a period summary: the party (customer or supplier) when grouped
# by party; the film, and the full spec when grouped by spec.
@dataclass(frozen=True)
class PeriodRow:
    party: str | None
    film: str | None
    treatment: str | None
    micron: Decimal | None
    widthMm: Decimal | None
    documents: int
    rolls: int
    kg: Decimal


# A period's lines, and how many distinct dispatches or inwards they hold.
@dataclass(frozen=True)
class PeriodFigures:
    rows: list[PeriodRow]
    documents: int


# What a period summary counts: the document id, the weight column and the
# party's name.
@dataclass(frozen=True)
class PeriodSums:
    document: SQLColumnExpression[int]
    kg: SQLColumnExpression[Decimal]
    party: SQLColumnExpression[str]


class StockReportRepositoryInf(ABC):
    @abstractmethod
    async def closingRows(self, fetch: ClosingFetch) -> list[ClosingRow]: ...

    @abstractmethod
    async def hasSnapshot(self, periodEnd: datetime) -> bool: ...

    @abstractmethod
    async def snapshotRows(
        self, periodEnd: datetime, films: tuple[str, ...]
    ) -> list[ClosingRow]: ...

    @abstractmethod
    async def writeSnapshot(self, periodEnd: datetime) -> int: ...

    @abstractmethod
    async def dispatchFigures(self, fetch: PeriodFetch) -> PeriodFigures: ...

    @abstractmethod
    async def inwardFigures(self, fetch: PeriodFetch) -> PeriodFigures: ...


SPEC_COLUMNS = (Roll.film, Roll.treatment, Roll.micron, Roll.widthMm)


class StockReportRepository(StockReportRepositoryInf):
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # Live stock reads the rolls' status; a past moment reads each roll's
    # status then from its movements.
    async def closingRows(self, fetch: ClosingFetch) -> list[ClosingRow]:
        supplier = Supplier.name if fetch.bySupplier else None
        columns: list[Any] = [*SPEC_COLUMNS]
        if supplier is not None:
            columns.insert(0, supplier)
        statement: AnySelect = (
            select(*columns, func.count(), func.coalesce(func.sum(Roll.millWeightKg), 0))
            .select_from(Roll)
            .join(Inward, Inward.id == Roll.inwardId)
            .join(Supplier, Supplier.id == Inward.supplierId, isouter=True)
        )
        statement = withClosingStatus(statement, fetch.at)
        statement = withFilms(statement, fetch.films, Roll.film)
        if fetch.supplierIds:
            statement = statement.where(Inward.supplierId.in_(fetch.supplierIds))
        statement = statement.group_by(*columns).order_by(*columns)
        return [
            closingRowOf(row, fetch.bySupplier) for row in await self.session.execute(statement)
        ]

    async def hasSnapshot(self, periodEnd: datetime) -> bool:
        statement = select(exists().where(StockSnapshot.periodEnd == periodEnd))
        return bool(await self.session.scalar(statement))

    async def snapshotRows(self, periodEnd: datetime, films: tuple[str, ...]) -> list[ClosingRow]:
        spec = (
            StockSnapshot.film,
            StockSnapshot.treatment,
            StockSnapshot.micron,
            StockSnapshot.widthMm,
        )
        statement: AnySelect = (
            select(*spec, func.sum(StockSnapshot.rolls), func.sum(StockSnapshot.millKg))
            .where(
                StockSnapshot.periodEnd == periodEnd,
                StockSnapshot.status.in_(CLOSING_STATUSES),
            )
            .group_by(*spec)
            .order_by(*spec)
        )
        statement = withFilms(statement, films, StockSnapshot.film)
        return [closingRowOf(row, False) for row in await self.session.execute(statement)]

    # Stock at periodEnd by spec and status, from each roll's movements (so a
    # late run still records the moment). Returns the rows written; a
    # snapshot already there is kept.
    async def writeSnapshot(self, periodEnd: datetime) -> int:
        history = func.roll_status_as_of(periodEnd).table_valued("roll_id", "status").alias("h")
        spec = (Roll.film, Roll.treatment, Roll.micron, Roll.widthMm)
        rows = (
            select(
                literal(periodEnd, DateTime(timezone=True)),
                *spec,
                history.c.status,
                func.count(),
                func.sum(Roll.millWeightKg),
                func.sum(Roll.scaleWeightKg),
                func.count(Roll.scaleWeightKg),
            )
            .join(history, history.c.roll_id == Roll.id)
            .where(history.c.status.in_(SNAPSHOT_STATUSES))
            .group_by(*spec, history.c.status)
        )
        table = StockSnapshot.__table__.c
        statement = (
            insert(cast(Table, StockSnapshot.__table__))
            .from_select(
                [
                    table.period_end,
                    table.film,
                    table.treatment,
                    table.micron,
                    table.width_mm,
                    table.status,
                    table.rolls,
                    table.mill_kg,
                    table.scale_kg,
                    table.scale_rolls,
                ],
                rows,
            )
            .on_conflict_do_nothing()
        )
        return rowCount(await self.session.execute(statement))

    # Items still out on completed dispatches dated in the period (cancelled
    # items and rolls taken back are left out); kg is the dispatched weight.
    async def dispatchFigures(self, fetch: PeriodFetch) -> PeriodFigures:
        base = withFilms(
            select()
            .select_from(DispatchItem)
            .join(Dispatch, Dispatch.id == DispatchItem.dispatchId)
            .join(Customer, Customer.id == Dispatch.customerId)
            .join(Roll, Roll.id == DispatchItem.rollId)
            .where(
                Dispatch.status == DispatchStatus.COMPLETED,
                DispatchItem.isCancelled.is_(False),
                Dispatch.dispatchDate.between(fetch.dateFrom, fetch.dateTo),
            ),
            fetch.films,
            Roll.film,
        )
        sums = PeriodSums(document=Dispatch.id, kg=DispatchItem.weightKg, party=Customer.name)
        return await self.figures(base, sums, fetch.group)

    # Rolls of confirmed inwards received in the period (a cancelled inward's
    # rolls are gone); kg is the mill weight.
    async def inwardFigures(self, fetch: PeriodFetch) -> PeriodFigures:
        base = withFilms(
            select()
            .select_from(Roll)
            .join(Inward, Inward.id == Roll.inwardId)
            .join(Supplier, Supplier.id == Inward.supplierId, isouter=True)
            .where(
                Inward.status == INWARD_STATUS_CONFIRMED,
                Inward.receivedOn.between(fetch.dateFrom, fetch.dateTo),
            ),
            fetch.films,
            Roll.film,
        )
        sums = PeriodSums(document=Inward.id, kg=Roll.millWeightKg, party=Supplier.name)
        return await self.figures(base, sums, fetch.group)

    # The grouped lines, and the distinct documents over all of them.
    async def figures(self, base: AnySelect, sums: PeriodSums, group: PeriodGroup) -> PeriodFigures:
        columns = groupColumns(group, sums.party)
        lines = (
            base.add_columns(
                *columns,
                func.count(func.distinct(sums.document)),
                func.count(),
                func.coalesce(func.sum(sums.kg), 0),
            )
            .group_by(*columns)
            .order_by(*columns)
        )
        documents = base.add_columns(func.count(func.distinct(sums.document)))
        return PeriodFigures(
            rows=[periodRowOf(row, group) for row in await self.session.execute(lines)],
            documents=int(await self.session.scalar(documents) or 0),
        )


# Rolls in closing stock: by their status now, or by their last movement up
# to the moment (rolls received later have no movement then).
def withClosingStatus(statement: AnySelect, at: datetime | None) -> AnySelect:
    if at is None:
        return statement.where(Roll.status.in_(CLOSING_STATUSES))
    history = func.roll_status_as_of(at).table_valued("roll_id", "status").alias("history")
    return statement.join(history, history.c.roll_id == Roll.id).where(
        history.c.status.in_(CLOSING_STATUSES)
    )


def withFilms(
    statement: AnySelect, films: tuple[str, ...], column: SQLColumnExpression[str]
) -> AnySelect:
    return statement.where(column.in_(films)) if films else statement


# The columns a period summary groups by.
def groupColumns(group: PeriodGroup, party: SQLColumnExpression[str]) -> list[Any]:
    if group == PeriodGroup.PARTY:
        return [party]
    if group == PeriodGroup.FILM:
        return [Roll.film]
    return [*SPEC_COLUMNS]


def closingRowOf(row: Any, bySupplier: bool) -> ClosingRow:
    values = list(row)
    supplier = values.pop(0) if bySupplier else None
    film, treatment, micron, widthMm, rolls, kg = values
    return ClosingRow(supplier, film, treatment, micron, widthMm, int(rolls), Decimal(kg))


def periodRowOf(row: Any, group: PeriodGroup) -> PeriodRow:
    values = list(row)
    documents, rolls, kg = int(values[-3]), int(values[-2]), Decimal(values[-1])
    if group == PeriodGroup.PARTY:
        return PeriodRow(values[0], None, None, None, None, documents, rolls, kg)
    if group == PeriodGroup.FILM:
        return PeriodRow(None, values[0], None, None, None, documents, rolls, kg)
    film, treatment, micron, widthMm = values[:4]
    return PeriodRow(None, film, treatment, micron, widthMm, documents, rolls, kg)
