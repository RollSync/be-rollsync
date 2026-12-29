# Dispatches as rolls see them: the live dispatch a roll went out on, the
# customer's held rolls of the same spec left off a dispatch, the active
# loading lists rolls are on the truck of, and every roll of the history list
# streamed for the export.

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, exists, select
from sqlalchemy.orm import aliased

from app.constants.const_holds import HoldStatus
from app.models.model_dispatch import Dispatch, DispatchItem
from app.models.model_holds import Hold, HoldItem
from app.models.model_inwards import Roll
from app.models.model_loads import DispatchLoad, DispatchLoadScan
from app.models.model_masters import Customer
from app.repositories.base_repository import BaseRepository
from app.repositories.repo_dispatch import listConditions
from app.schemas.schema_dispatch import DispatchFilters


# The live dispatch a roll went out on.
@dataclass(frozen=True)
class RollDispatchRow:
    dispatchId: int
    dispatchNo: str
    invoiceNo: str
    dispatchDate: date
    customerId: int
    customerName: str


# A roll the customer has on hold, of a spec on the dispatch, not on it.
@dataclass(frozen=True)
class LeftOnHoldRow:
    rollId: int
    rollNo: str
    holdId: int
    holdNo: str
    film: str
    treatment: str | None
    micron: Decimal
    widthMm: Decimal


# One roll of the export (columns named as in exportSelect).
@dataclass(frozen=True)
class DispatchExportRow:
    dispatchNo: str
    dispatchDate: date
    invoiceNo: str
    customer: str
    transporter: str | None
    vehicleNo: str | None
    lrNo: str | None
    status: str
    rollNo: str
    film: str
    treatment: str | None
    micron: Decimal
    widthMm: Decimal
    weightKg: Decimal
    returned: bool


# What the export reads: the filters and the rows held in memory at once.
@dataclass(frozen=True)
class DispatchExportQuery:
    filters: DispatchFilters
    batchRows: int


class DispatchRollRepositoryInf(ABC):
    @abstractmethod
    async def liveDispatchOf(self, rollId: int) -> RollDispatchRow | None: ...

    @abstractmethod
    async def leftOnHold(self, customerId: int, rollIds: Sequence[int]) -> list[LeftOnHoldRow]: ...

    @abstractmethod
    async def onLoads(self, rollIds: Sequence[int], exceptLoadId: int | None) -> dict[int, str]: ...

    @abstractmethod
    def exportRows(
        self, query: DispatchExportQuery
    ) -> AsyncIterator[Sequence[DispatchExportRow]]: ...


class DispatchRollRepository(BaseRepository[Roll], DispatchRollRepositoryInf):
    model = Roll

    async def liveDispatchOf(self, rollId: int) -> RollDispatchRow | None:
        statement = (
            select(
                Dispatch.id,
                Dispatch.dispatchNo,
                Dispatch.invoiceNo,
                Dispatch.dispatchDate,
                Customer.id,
                Customer.name,
            )
            .join(DispatchItem, DispatchItem.dispatchId == Dispatch.id)
            .join(Customer, Customer.id == Dispatch.customerId)
            .where(DispatchItem.rollId == rollId, DispatchItem.isCancelled.is_(False))
        )
        found = (await self.session.execute(statement)).first()
        return RollDispatchRow(*found) if found else None

    # The customer's rolls in active holds, not among rollIds, whose spec is
    # that of one of rollIds; by hold, then roll number.
    async def leftOnHold(self, customerId: int, rollIds: Sequence[int]) -> list[LeftOnHoldRow]:
        chosen = aliased(Roll)
        sameSpec = exists(
            select(chosen.id).where(
                chosen.id.in_(rollIds),
                chosen.film == Roll.film,
                chosen.treatment.is_not_distinct_from(Roll.treatment),
                chosen.micron == Roll.micron,
                chosen.widthMm == Roll.widthMm,
            )
        )
        statement = (
            select(
                Roll.id,
                Roll.rollNo,
                Hold.id,
                Hold.holdNo,
                Roll.film,
                Roll.treatment,
                Roll.micron,
                Roll.widthMm,
            )
            .join(HoldItem, and_(HoldItem.rollId == Roll.id, HoldItem.releasedAt.is_(None)))
            .join(Hold, Hold.id == HoldItem.holdId)
            .where(
                Hold.customerId == customerId,
                Hold.status == HoldStatus.ACTIVE,
                Roll.id.not_in(rollIds),
                sameSpec,
            )
            .order_by(Hold.id, Roll.rollNoKey, Roll.id)
        )
        return [LeftOnHoldRow(*found) for found in await self.session.execute(statement)]

    # The active loading lists (other than exceptLoadId) these rolls are on the
    # truck of: roll id -> list number.
    async def onLoads(self, rollIds: Sequence[int], exceptLoadId: int | None) -> dict[int, str]:
        statement = (
            select(DispatchLoadScan.rollId, DispatchLoad.loadNo)
            .join(DispatchLoad, DispatchLoad.id == DispatchLoadScan.loadId)
            .where(
                DispatchLoadScan.rollId.in_(rollIds),
                DispatchLoadScan.onLoad.is_(True),
                DispatchLoadScan.loadActive.is_(True),
                DispatchLoadScan.removedAt.is_(None),
            )
        )
        if exceptLoadId is not None:
            statement = statement.where(DispatchLoadScan.loadId != exceptLoadId)
        return {
            rollId: loadNo for rollId, loadNo in await self.session.execute(statement) if rollId
        }

    # Every roll of every matching dispatch, newest dispatch first, a batch at
    # a time from a server-side cursor.
    async def exportRows(
        self, query: DispatchExportQuery
    ) -> AsyncIterator[Sequence[DispatchExportRow]]:
        statement = (
            exportSelect()
            .where(*listConditions(query.filters))
            .order_by(Dispatch.dispatchDate.desc(), Dispatch.id.desc(), Roll.rollNoKey)
            .execution_options(yield_per=query.batchRows)
        )
        result = await self.session.stream(statement)
        async for batch in result.mappings().partitions(query.batchRows):
            yield [DispatchExportRow(**found) for found in batch]


# The export's columns, named as DispatchExportRow's fields.
def exportSelect() -> Any:
    return (
        select(
            Dispatch.dispatchNo.label("dispatchNo"),
            Dispatch.dispatchDate.label("dispatchDate"),
            Dispatch.invoiceNo.label("invoiceNo"),
            Customer.name.label("customer"),
            Dispatch.transporter.label("transporter"),
            Dispatch.vehicleNo.label("vehicleNo"),
            Dispatch.lrNo.label("lrNo"),
            Dispatch.status.label("status"),
            Roll.rollNo.label("rollNo"),
            Roll.film.label("film"),
            Roll.treatment.label("treatment"),
            Roll.micron.label("micron"),
            Roll.widthMm.label("widthMm"),
            DispatchItem.weightKg.label("weightKg"),
            DispatchItem.returnedAt.is_not(None).label("returned"),
        )
        .select_from(Dispatch)
        .join(Customer, Customer.id == Dispatch.customerId)
        .join(DispatchItem, DispatchItem.dispatchId == Dispatch.id)
        .join(Roll, Roll.id == DispatchItem.rollId)
    )
