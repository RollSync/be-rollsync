# Dispatches, read side: the history list with its totals, one dispatch with
# what the caller may do, the Customer dropdown and transporter suggestions.

from abc import ABC, abstractmethod
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_dispatch import DISPATCH_NOT_FOUND, DispatchStatus
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import ResourceNotFound
from app.core.pagination import Page, PageResult
from app.core.permissions import Permission
from app.repositories.repo_dispatch import DispatchItemRow, DispatchRepositoryInf, DispatchRow
from app.schemas.schema_common import NamedRefOut, PersonOut
from app.schemas.schema_dispatch import (
    DispatchActionsOut,
    DispatchCustomerOut,
    DispatchDetailOut,
    DispatchFilterOptionsOut,
    DispatchHoldRefOut,
    DispatchListItemOut,
    DispatchPageOut,
    DispatchPageQuery,
    DispatchRollOut,
    DispatchSummaryOut,
    TransportersOut,
)
from app.services.service_date_order import ensureDateOrder
from app.services.service_roll_history import personOf
from app.services.service_roll_weights import expectedKgOf


class DispatchServiceInf(ABC):
    @abstractmethod
    async def listDispatches(self, query: DispatchPageQuery) -> DispatchPageOut: ...

    @abstractmethod
    async def filterOptions(self) -> DispatchFilterOptionsOut: ...

    @abstractmethod
    async def transporters(self, search: str | None) -> TransportersOut: ...

    @abstractmethod
    async def getDispatch(self, context: AuthContext, dispatchId: int) -> DispatchDetailOut: ...


@dataclass(frozen=True)
class DispatchServiceDependencies:
    session: AsyncSession
    dispatches: DispatchRepositoryInf


class DispatchService(DispatchServiceInf):
    def __init__(self, deps: DispatchServiceDependencies) -> None:
        self.session = deps.session
        self.dispatches = deps.dispatches

    # Raises ValidationError when the dates are the wrong way round.
    async def listDispatches(self, query: DispatchPageQuery) -> DispatchPageOut:
        ensureDateOrder(query.filters.dateFrom, query.filters.dateTo, "dateTo")
        async with transaction(self.session):
            result = await self.dispatches.pageRows(query)
            summary = await self.dispatches.summary(query.filters)
        page = Page[DispatchListItemOut].build(
            PageResult(items=[listItemOf(row) for row in result.items], total=result.total),
            query.params,
        )
        return DispatchPageOut(
            **page.model_dump(),
            summary=DispatchSummaryOut(
                dispatches=summary.dispatches, rolls=summary.rolls, weightKg=summary.weightKg
            ),
        )

    async def filterOptions(self) -> DispatchFilterOptionsOut:
        async with transaction(self.session):
            customers = await self.dispatches.customers()
        return DispatchFilterOptionsOut(
            customers=[NamedRefOut(id=rowId, name=name) for rowId, name in customers]
        )

    async def transporters(self, search: str | None) -> TransportersOut:
        async with transaction(self.session):
            names = await self.dispatches.transporters(search.strip() if search else None)
        return TransportersOut(names=names)

    # Raises ResourceNotFound.
    async def getDispatch(self, context: AuthContext, dispatchId: int) -> DispatchDetailOut:
        async with transaction(self.session):
            row = await self.dispatches.row(dispatchId)
            if row is None:
                raise ResourceNotFound(DISPATCH_NOT_FOUND)
            items = await self.dispatches.itemRows(dispatchId)
        dispatch = row.dispatch
        completed = dispatch.status == DispatchStatus.COMPLETED
        canChange = completed and context.can(Permission.CANCEL_DISPATCH)
        stillOut = sum(1 for item in items if not item.item.isCancelled)
        return DispatchDetailOut(
            id=dispatch.id,
            dispatchNo=dispatch.dispatchNo,
            customer=customerOf(row),
            invoiceNo=dispatch.invoiceNo,
            dispatchDate=dispatch.dispatchDate,
            transporter=dispatch.transporter,
            vehicleNo=dispatch.vehicleNo,
            lrNo=dispatch.lrNo,
            status=DispatchStatus(dispatch.status),
            createdBy=PersonOut(id=dispatch.createdBy, fullName=row.createdByName),
            createdAt=dispatch.createdAt,
            cancelledBy=personOf(dispatch.cancelledBy, row.cancelledByName),
            cancelledAt=dispatch.cancelledAt,
            cancelReason=dispatch.cancelReason,
            rollCount=row.rollCount,
            weightKg=row.weightKg,
            returnedCount=row.returnedCount,
            rolls=[rollOf(item) for item in items],
            actions=DispatchActionsOut(cancel=canChange, returnRolls=canChange and stillOut > 1),
        )


def customerOf(row: DispatchRow) -> DispatchCustomerOut:
    return DispatchCustomerOut(
        id=row.dispatch.customerId, name=row.customerName, city=row.customerCity
    )


def listItemOf(row: DispatchRow) -> DispatchListItemOut:
    dispatch = row.dispatch
    return DispatchListItemOut(
        id=dispatch.id,
        dispatchNo=dispatch.dispatchNo,
        dispatchDate=dispatch.dispatchDate,
        createdAt=dispatch.createdAt,
        invoiceNo=dispatch.invoiceNo,
        customer=customerOf(row),
        rollCount=row.rollCount,
        weightKg=row.weightKg,
        returnedCount=row.returnedCount,
        transporter=dispatch.transporter,
        vehicleNo=dispatch.vehicleNo,
        status=DispatchStatus(dispatch.status),
        cancelReason=dispatch.cancelReason,
    )


# A roll of the dispatch. Returned: taken back on its own, before any cancel
# (the rolls that came back with a cancel are not).
def rollOf(row: DispatchItemRow) -> DispatchRollOut:
    roll = row.roll
    returnedAt = row.item.returnedAt
    return DispatchRollOut(
        rollId=roll.id,
        rollNo=roll.rollNo,
        film=roll.film,
        treatment=roll.treatment,
        micron=roll.micron,
        widthMm=roll.widthMm,
        millWeightKg=roll.millWeightKg,
        expectedKg=expectedKgOf(roll),
        weightKg=row.item.weightKg,
        fromHold=DispatchHoldRefOut(id=row.item.fromHoldId, holdNo=row.holdNo)
        if row.item.fromHoldId is not None and row.holdNo is not None
        else None,
        returned=returnedAt is not None,
        returnedAt=returnedAt,
        returnReason=row.returnReason if returnedAt is not None else None,
    )
