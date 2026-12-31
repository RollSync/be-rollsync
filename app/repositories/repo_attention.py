# What is waiting on someone, read live from where it lives: dispatches with
# swaps to decide, closed counts waiting for approval, inwards with open
# packing-list differences, and the open integrity alert. Low stock comes
# from the low-stock levels.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.constants.const_counts import CountStatus
from app.constants.const_dispatch import DispatchStatus
from app.constants.const_inward import INWARD_STATUS_CONFIRMED
from app.constants.const_notify import ALERT_OPEN, KIND_INTEGRITY
from app.constants.const_reconciliation import ReconResult
from app.models.model_counts import StockCount
from app.models.model_dispatch import Dispatch, DispatchItem, DispatchSwap
from app.models.model_inwards import Inward
from app.models.model_masters import Customer, Supplier
from app.models.model_notify import Alert
from app.models.model_reconciliation import InwardReconLine
from app.models.model_users import User


@dataclass(frozen=True)
class ReviewWaiting:
    dispatchId: int
    dispatchNo: str
    customer: str
    rolls: int
    swaps: int
    loadedBy: str
    since: datetime


@dataclass(frozen=True)
class CountWaiting:
    count: StockCount
    recountOfNo: str | None


@dataclass(frozen=True)
class ReconWaiting:
    inwardId: int
    inwardNo: str
    supplier: str | None
    invoiceNo: str | None
    receivedOn: date
    differences: int
    since: datetime


class AttentionRepositoryInf(ABC):
    @abstractmethod
    async def reviewsWaiting(self) -> list[ReviewWaiting]: ...

    @abstractmethod
    async def countsWaiting(self) -> list[CountWaiting]: ...

    @abstractmethod
    async def reconsWaiting(self) -> list[ReconWaiting]: ...

    @abstractmethod
    async def integrityAlert(self) -> Alert | None: ...


class AttentionRepository(AttentionRepositoryInf):
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # Completed dispatches still marked for review, oldest first, with their
    # undecided swaps and the rolls still on them.
    async def reviewsWaiting(self) -> list[ReviewWaiting]:
        swaps = (
            select(func.count())
            .where(DispatchSwap.dispatchId == Dispatch.id, DispatchSwap.resolution.is_(None))
            .scalar_subquery()
        )
        rolls = (
            select(func.count())
            .where(DispatchItem.dispatchId == Dispatch.id, DispatchItem.isCancelled.is_(False))
            .scalar_subquery()
        )
        statement = (
            select(
                Dispatch.id,
                Dispatch.dispatchNo,
                Customer.name,
                rolls,
                swaps,
                User.fullName,
                Dispatch.createdAt,
            )
            .join(Customer, Customer.id == Dispatch.customerId)
            .join(User, User.id == Dispatch.createdBy)
            .where(Dispatch.needsReview.is_(True), Dispatch.status == DispatchStatus.COMPLETED)
            .order_by(Dispatch.createdAt, Dispatch.id)
        )
        return [reviewOf(row) for row in await self.session.execute(statement)]

    # Closed counts waiting for approval, oldest first.
    async def countsWaiting(self) -> list[CountWaiting]:
        original = aliased(StockCount)
        statement = (
            select(StockCount, original.countNo)
            .join(original, original.id == StockCount.recountOfId, isouter=True)
            .where(StockCount.status == CountStatus.CLOSED)
            .order_by(StockCount.closedAt, StockCount.id)
        )
        rows = await self.session.execute(statement)
        return [CountWaiting(count, recountOfNo) for count, recountOfNo in rows]

    # Inwards whose current packing-list check has undecided differences,
    # oldest first.
    async def reconsWaiting(self) -> list[ReconWaiting]:
        undecided = (
            select(
                InwardReconLine.inwardId.label("inward_id"),
                func.count().label("differences"),
                func.min(InwardReconLine.createdAt).label("since"),
            )
            .where(
                InwardReconLine.supersededAt.is_(None),
                InwardReconLine.result != ReconResult.MATCHED,
                InwardReconLine.decision.is_(None),
            )
            .group_by(InwardReconLine.inwardId)
            .subquery()
        )
        statement = (
            select(
                Inward.id,
                Inward.inwardNo,
                Supplier.name,
                Inward.supplierInvoiceNo,
                Inward.receivedOn,
                undecided.c.differences,
                undecided.c.since,
            )
            .join(undecided, undecided.c.inward_id == Inward.id)
            .join(Supplier, Supplier.id == Inward.supplierId, isouter=True)
            .where(Inward.status == INWARD_STATUS_CONFIRMED)
            .order_by(undecided.c.since, Inward.id)
        )
        return [reconOf(row) for row in await self.session.execute(statement)]

    async def integrityAlert(self) -> Alert | None:
        statement = select(Alert).where(Alert.kind == KIND_INTEGRITY, Alert.state == ALERT_OPEN)
        return await self.session.scalar(statement.limit(1))


def reviewOf(row: Any) -> ReviewWaiting:
    dispatchId, dispatchNo, customer, rolls, swaps, loadedBy, since = row
    return ReviewWaiting(dispatchId, dispatchNo, customer, int(rolls), int(swaps), loadedBy, since)


def reconOf(row: Any) -> ReconWaiting:
    inwardId, inwardNo, supplier, invoiceNo, receivedOn, differences, since = row
    return ReconWaiting(
        inwardId, inwardNo, supplier, invoiceNo, receivedOn, int(differences), since
    )
