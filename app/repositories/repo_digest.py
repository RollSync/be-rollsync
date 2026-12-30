# What the daily summary email reads beyond the Overview's figures:
# yesterday's dispatches and receiving, and what is still open (packing-list
# differences, stock counts).

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_counts import CountStatus
from app.constants.const_dispatch import DispatchStatus
from app.constants.const_inward import INWARD_STATUS_CONFIRMED, InwardReconStatus
from app.models.model_counts import StockCount
from app.models.model_dispatch import Dispatch, DispatchItem, DispatchSwap
from app.models.model_inwards import Inward, Roll
from app.models.model_masters import Customer, Supplier


# A completed dispatch of the day, and whether any roll on it was swapped.
@dataclass(frozen=True)
class DayDispatch:
    dispatchNo: str
    customer: str
    invoiceNo: str
    rolls: int
    kg: Decimal
    swaps: int


# A confirmed delivery received on the day, and where its packing-list check stands.
@dataclass(frozen=True)
class DayInward:
    inwardNo: str
    supplier: str | None
    invoiceNo: str | None
    rolls: int
    kg: Decimal
    reconStatus: str


# What is still open: inwards with differences to decide, and stock counts
# not yet approved or cancelled.
@dataclass(frozen=True)
class OpenWork:
    reconsOpen: int
    countsOpen: int


class DigestRepositoryInf(ABC):
    @abstractmethod
    async def dispatchesOn(self, day: date) -> list[DayDispatch]: ...

    @abstractmethod
    async def inwardsOn(self, day: date) -> list[DayInward]: ...

    @abstractmethod
    async def openWork(self) -> OpenWork: ...


class DigestRepository(DigestRepositoryInf):
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # Items still out on the day's completed dispatches, newest first.
    async def dispatchesOn(self, day: date) -> list[DayDispatch]:
        swaps = (
            select(func.count())
            .where(DispatchSwap.dispatchId == Dispatch.id)
            .correlate(Dispatch)
            .scalar_subquery()
        )
        statement = (
            select(
                Dispatch.dispatchNo,
                Customer.name,
                Dispatch.invoiceNo,
                func.count(DispatchItem.rollId),
                func.coalesce(func.sum(DispatchItem.weightKg), 0),
                swaps,
            )
            .join(Customer, Customer.id == Dispatch.customerId)
            .join(
                DispatchItem,
                (DispatchItem.dispatchId == Dispatch.id) & DispatchItem.isCancelled.is_(False),
            )
            .where(Dispatch.status == DispatchStatus.COMPLETED, Dispatch.dispatchDate == day)
            .group_by(Dispatch.id, Customer.name)
            .order_by(Dispatch.id.desc())
        )
        return [
            DayDispatch(number, customer, invoice, int(rolls), Decimal(kg), int(swapCount))
            for number, customer, invoice, rolls, kg, swapCount in await self.session.execute(
                statement
            )
        ]

    async def inwardsOn(self, day: date) -> list[DayInward]:
        statement = (
            select(
                Inward.inwardNo,
                Supplier.name,
                Inward.supplierInvoiceNo,
                func.count(Roll.id),
                func.coalesce(func.sum(Roll.millWeightKg), 0),
                Inward.reconStatus,
            )
            .join(Supplier, Supplier.id == Inward.supplierId, isouter=True)
            .join(Roll, Roll.inwardId == Inward.id, isouter=True)
            .where(Inward.status == INWARD_STATUS_CONFIRMED, Inward.receivedOn == day)
            .group_by(Inward.id, Supplier.name)
            .order_by(Inward.id)
        )
        return [
            DayInward(number, supplier, invoice, int(rolls), Decimal(kg), recon)
            for number, supplier, invoice, rolls, kg, recon in await self.session.execute(statement)
        ]

    async def openWork(self) -> OpenWork:
        recons = select(func.count()).where(
            Inward.status == INWARD_STATUS_CONFIRMED, Inward.reconStatus == InwardReconStatus.OPEN
        )
        counts = select(func.count()).where(
            StockCount.status.in_((CountStatus.OPEN, CountStatus.CLOSED))
        )
        return OpenWork(
            reconsOpen=int(await self.session.scalar(recons) or 0),
            countsOpen=int(await self.session.scalar(counts) or 0),
        )
