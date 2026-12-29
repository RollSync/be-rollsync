# Dispatches, read side: the history list with its totals, one dispatch with
# its swaps, the loading list it came from and what the caller may do, the
# Customer dropdown and transporter suggestions.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_dispatch import DISPATCH_NOT_FOUND, DispatchStatus, SwapResolution
from app.constants.const_loads import SwapReason
from app.constants.const_rolls import RollStatus
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import ResourceNotFound
from app.core.pagination import Page, PageResult
from app.core.permissions import Permission
from app.repositories.repo_dispatch import DispatchItemRow, DispatchRepositoryInf, DispatchRow
from app.repositories.repo_rolls import RollRepositoryInf, RollRow
from app.repositories.repo_swaps import LoadSummaryRow, SwapRepositoryInf, SwapRow
from app.schemas.schema_common import NamedRefOut, PersonOut
from app.schemas.schema_dispatch import (
    DispatchActionsOut,
    DispatchCustomerOut,
    DispatchDetailOut,
    DispatchFilterOptionsOut,
    DispatchHoldOut,
    DispatchHoldRefOut,
    DispatchListItemOut,
    DispatchLoadOut,
    DispatchPageOut,
    DispatchPageQuery,
    DispatchRollOut,
    DispatchSummaryOut,
    DispatchSwapOut,
    SwapRollOut,
    TransportersOut,
)
from app.services.service_date_order import ensureDateOrder
from app.services.service_roll_history import personOf
from app.services.service_roll_weights import expectedKgOf, saleKgOf
from app.services.service_spec_text import specKeyOf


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
    swaps: SwapRepositoryInf
    rolls: RollRepositoryInf


# What a dispatch's detail is built from besides its own row and rolls.
@dataclass(frozen=True)
class DispatchReview:
    swaps: list[SwapRow]
    rolls: dict[int, RollRow]
    load: LoadSummaryRow | None


class DispatchService(DispatchServiceInf):
    def __init__(self, deps: DispatchServiceDependencies) -> None:
        self.session = deps.session
        self.dispatches = deps.dispatches
        self.swaps = deps.swaps
        self.rolls = deps.rolls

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
            review = await self.reviewOf(row)
        dispatch = row.dispatch
        completed = dispatch.status == DispatchStatus.COMPLETED
        canChange = completed and context.can(Permission.CANCEL_DISPATCH)
        stillOut = sum(1 for item in items if not item.item.isCancelled)
        weights = {item.roll.id: item.item.weightKg for item in items}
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
            needsReview=dispatch.needsReview,
            load=loadOf(review.load),
            swaps=[swapOf(swap, review.rolls, weights) for swap in review.swaps],
            actions=DispatchActionsOut(
                cancel=canChange and not dispatch.needsReview,
                returnRolls=canChange and stillOut > 1,
                resolveSwaps=dispatch.needsReview and context.can(Permission.RESOLVE_SWAPS),
            ),
        )

    # The dispatch's swaps with both rolls as they are now, and its loading list.
    async def reviewOf(self, row: DispatchRow) -> DispatchReview:
        swaps = await self.swaps.rows(row.dispatch.id)
        rollIds = {rollId for found in swaps for rollId in rollIdsOf(found)}
        rolls = {found.roll.id: found for found in await self.rolls.rowsOf(sorted(rollIds))}
        loadId = row.dispatch.loadId
        load = await self.swaps.loadSummary(loadId) if loadId is not None else None
        return DispatchReview(swaps=swaps, rolls=rolls, load=load)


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
        needsReview=dispatch.needsReview,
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


def rollIdsOf(row: SwapRow) -> tuple[int, int]:
    return row.swap.heldRollId, row.swap.scannedRollId


def loadOf(row: LoadSummaryRow | None) -> DispatchLoadOut | None:
    if row is None:
        return None
    return DispatchLoadOut(
        id=row.loadId,
        loadNo=row.loadNo,
        finalizedAt=row.finalizedAt,
        matched=row.matched,
        swapped=row.swapped,
        loaded=row.matched + row.swapped,
    )


# A swap with both rolls; the scanned roll weighs what it went out as.
def swapOf(row: SwapRow, rolls: dict[int, RollRow], weights: dict[int, Decimal]) -> DispatchSwapOut:
    swap = row.swap
    held, scanned = rolls[swap.heldRollId].roll, rolls[swap.scannedRollId].roll
    return DispatchSwapOut(
        id=swap.id,
        held=swapRollOf(rolls[swap.heldRollId], saleKgOf(held)),
        scanned=swapRollOf(rolls[swap.scannedRollId], weights.get(scanned.id, saleKgOf(scanned))),
        sameSpec=specKeyOf(held) == specKeyOf(scanned),
        reason=SwapReason(swap.reason),
        reasonNote=swap.reasonNote,
        createdBy=PersonOut(id=swap.createdBy, fullName=row.createdByName),
        createdAt=swap.createdAt,
        resolution=SwapResolution(swap.resolution) if swap.resolution else None,
        resolutionNote=swap.resolutionNote,
        resolvedBy=personOf(swap.resolvedBy, row.resolvedByName),
        resolvedAt=swap.resolvedAt,
    )


def swapRollOf(row: RollRow, weightKg: Decimal) -> SwapRollOut:
    roll, hold = row.roll, row.hold
    return SwapRollOut(
        rollId=roll.id,
        rollNo=roll.rollNo,
        film=roll.film,
        treatment=roll.treatment,
        micron=roll.micron,
        widthMm=roll.widthMm,
        weightKg=weightKg,
        locationCode=roll.locationCode,
        status=RollStatus(roll.status),
        hold=DispatchHoldOut(
            id=hold.holdId,
            holdNo=hold.holdNo,
            customer=NamedRefOut(id=hold.customerId, name=hold.customerName),
        )
        if hold
        else None,
    )
