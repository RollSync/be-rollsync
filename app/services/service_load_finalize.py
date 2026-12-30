# Finalize a loading list: the rolls on the truck are dispatched against the
# invoice through the same dispatch writer as a desktop dispatch, each swap
# becomes a dispatch_swaps row for an admin to decide (the dispatch then needs
# review and the admins get an urgent email), and the list is finalized.

from abc import ABC, abstractmethod
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import ACTION_LOAD_FINALIZE, AuditEntity
from app.constants.const_dispatch import DISPATCH_CUSTOMER, SWAP_SOURCE_SCAN
from app.constants.const_loads import (
    ACTIVE_LOAD_STATUSES,
    LOAD_FINALIZED_SUMMARY,
    LOAD_NOT_ACTIVE,
    LOAD_NOT_FOUND,
    LOAD_NOTHING_LOADED,
    LoadStatus,
)
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import ConflictError, ResourceNotFound, ValidationError
from app.models.model_dispatch import Dispatch, DispatchSwap
from app.models.model_loads import DispatchLoad, DispatchLoadScan
from app.models.model_masters import Customer
from app.pkg.utils.time import nowUtc
from app.repositories.repo_load_scans import LoadScanRepositoryInf
from app.repositories.repo_loads import LoadRepositoryInf
from app.repositories.repo_masters import PartyRepositoryInf
from app.repositories.repo_rolls import RollRepositoryInf
from app.repositories.repo_swaps import SwapRepositoryInf
from app.schemas.schema_dispatch import DispatchItemIn
from app.schemas.schema_loads import LoadDetailOut, LoadFinalizeIn
from app.services.service_audit import AuditEntry, AuditServiceInf
from app.services.service_customer_check import activeCustomer
from app.services.service_dispatch_writer import DispatchHeader, DispatchWrite, DispatchWriter
from app.services.service_loads import LoadChange, LoadServiceInf
from app.services.service_review_notices import DispatchReviewNotice, ReviewNoticesInf
from app.services.service_roll_weights import saleKgOf


class LoadFinalizerInf(ABC):
    @abstractmethod
    async def finalize(
        self, context: AuthContext, change: LoadChange[LoadFinalizeIn]
    ) -> LoadDetailOut: ...


@dataclass(frozen=True)
class LoadFinalizerDependencies:
    session: AsyncSession
    loads: LoadRepositoryInf
    scans: LoadScanRepositoryInf
    swaps: SwapRepositoryInf
    rolls: RollRepositoryInf
    customers: PartyRepositoryInf[Customer]
    writer: DispatchWriter
    notices: ReviewNoticesInf
    reads: LoadServiceInf
    audit: AuditServiceInf


class LoadFinalizer(LoadFinalizerInf):
    def __init__(self, deps: LoadFinalizerDependencies) -> None:
        self.session = deps.session
        self.loads = deps.loads
        self.scans = deps.scans
        self.swaps = deps.swaps
        self.rolls = deps.rolls
        self.customers = deps.customers
        self.writer = deps.writer
        self.notices = deps.notices
        self.reads = deps.reads
        self.audit = deps.audit

    # Lock order: the list, then (in the writer) the holds and the rolls.
    # Raises ResourceNotFound, ConflictError, ValidationError (the list is
    # finalized or abandoned, nothing is on the truck, the invoice, an
    # inactive customer) and RollsUnavailable (a roll on the truck can't go).
    async def finalize(
        self, context: AuthContext, change: LoadChange[LoadFinalizeIn]
    ) -> LoadDetailOut:
        body = change.body
        async with transaction(self.session):
            load = await self.loads.get(change.loadId, forUpdate=True)
            if load is None:
                raise ResourceNotFound(LOAD_NOT_FOUND)
            if load.status not in ACTIVE_LOAD_STATUSES:
                raise ValidationError(LOAD_NOT_ACTIVE.format(status=load.status))
            ConflictError.ensureCurrent(load.version, body.version)
            truck = await self.scans.onTruck(load.id)
            if not truck:
                raise ValidationError(LOAD_NOTHING_LOADED)
            customer = await activeCustomer(self.customers, load.customerId, DISPATCH_CUSTOMER)
            expected = await self.reads.expectedNow(load)
            dispatch = await self.writer.write(
                DispatchWrite(context, headerOf(customer, load, body), await self.itemsOf(truck))
            )
            swaps = await self.recordSwaps(context, dispatch, truck)
            self.close(context, load, body)
            load.expectedRolls = expected
            await self.record(context, load, dispatch)
            if swaps:
                notice = DispatchReviewNotice(
                    dispatchId=dispatch.id,
                    dispatchNo=dispatch.dispatchNo,
                    customer=customer.name,
                    loadNo=load.loadNo,
                    swaps=swaps,
                )
                await self.notices.dispatchNeedsReview(notice)
        return await self.reads.getLoad(context, change.loadId)

    # Each roll on the truck goes out at its sale weight.
    async def itemsOf(self, truck: list[DispatchLoadScan]) -> list[DispatchItemIn]:
        rollIds = [scan.rollId for scan in truck if scan.rollId is not None]
        rolls = {row.roll.id: row.roll for row in await self.rolls.rowsOf(rollIds)}
        return [
            DispatchItemIn(rollId=rollId, weightKg=saleKgOf(rolls[rollId])) for rollId in rollIds
        ]

    # A swap whose held roll didn't go on the truck too waits for an admin.
    # Returns how many.
    async def recordSwaps(
        self, context: AuthContext, dispatch: Dispatch, truck: list[DispatchLoadScan]
    ) -> int:
        loaded = {scan.rollId for scan in truck}
        swaps = [
            DispatchSwap(
                dispatchId=dispatch.id,
                source=SWAP_SOURCE_SCAN,
                loadId=scan.loadId,
                scanId=scan.id,
                heldRollId=scan.swapForRollId,
                scannedRollId=scan.rollId,
                reason=scan.swapReason,
                reasonNote=scan.swapNote,
                createdBy=scan.scannedBy,
            )
            for scan in truck
            if scan.swapForRollId is not None and scan.swapForRollId not in loaded
        ]
        if swaps:
            await self.swaps.addMany(swaps)
            dispatch.needsReview = True
        return len(swaps)

    # The list takes the invoice it went out on.
    def close(self, context: AuthContext, load: DispatchLoad, body: LoadFinalizeIn) -> None:
        now = nowUtc()
        load.status = LoadStatus.FINALIZED
        load.finalizedAt = now
        load.finalizedBy = context.userId
        load.lastActivityAt = now
        load.invoiceNo = body.invoiceNo
        load.dispatchDate = body.invoiceDate
        load.transporter = body.transporter
        load.vehicleNo = body.vehicleNo
        load.lrNo = body.lrNo
        load.version += 1

    async def record(self, context: AuthContext, load: DispatchLoad, dispatch: Dispatch) -> None:
        summary = LOAD_FINALIZED_SUMMARY.format(loadNo=load.loadNo, dispatchNo=dispatch.dispatchNo)
        entry = AuditEntry(
            action=ACTION_LOAD_FINALIZE,
            entityType=AuditEntity.LOAD,
            entityId=load.id,
            summary=summary,
        )
        await self.audit.record(context.actor(), entry)


def headerOf(customer: Customer, load: DispatchLoad, body: LoadFinalizeIn) -> DispatchHeader:
    return DispatchHeader(
        customer=customer,
        invoiceNo=body.invoiceNo,
        invoiceDate=body.invoiceDate,
        transporter=body.transporter,
        vehicleNo=body.vehicleNo,
        lrNo=body.lrNo,
        loadId=load.id,
    )
