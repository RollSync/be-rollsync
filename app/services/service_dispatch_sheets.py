# Dispatch sheets (Excel): the pre-dispatch sheet of rolls about to go, the
# sheet of one dispatch, and the export of the history list.

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_dispatch import (
    DISPATCH_CUSTOMER,
    DISPATCH_DRAFT_COLUMNS,
    DISPATCH_DRAFT_FILE_NAME,
    DISPATCH_EXPORT_COLUMNS,
    DISPATCH_EXPORT_FILE_NAME,
    DISPATCH_NOT_FOUND,
    DISPATCH_ROLLS_NOT_FOUND,
    DISPATCH_SHEET_COLUMNS,
    DISPATCH_SHEET_FILE_NAME,
    DISPATCH_SHEET_TITLE,
    DISPATCH_STATUS_LABELS,
    DispatchStatus,
)
from app.constants.const_reports import YES
from app.core.database import transaction
from app.core.errors.domain import ResourceNotFound, ValidationError
from app.core.response.factory import FileStream
from app.models.model_masters import Customer
from app.pkg.excel.xlsx_writer import CellValue
from app.pkg.utils.text import pluralOf
from app.pkg.utils.time import todayIn
from app.repositories.repo_dispatch import DispatchItemRow, DispatchRepositoryInf
from app.repositories.repo_dispatch_rolls import (
    DispatchExportQuery,
    DispatchExportRow,
    DispatchRollRepositoryInf,
)
from app.repositories.repo_masters import PartyRepositoryInf
from app.repositories.repo_rolls import RollRepositoryInf
from app.schemas.schema_dispatch import DispatchDraftSheetIn, DispatchFilters
from app.services.service_date_order import ensureDateOrder
from app.services.service_roll_weights import expectedKgOf
from app.services.service_workbooks import (
    RowBatch,
    WorkbookMaker,
    WorkbookRequest,
    layoutOf,
    oneBatch,
)


class DispatchSheetServiceInf(ABC):
    @abstractmethod
    async def draftSheet(self, body: DispatchDraftSheetIn) -> FileStream: ...

    @abstractmethod
    async def dispatchSheet(self, dispatchId: int) -> FileStream: ...

    @abstractmethod
    async def exportSheet(self, filters: DispatchFilters) -> FileStream: ...


@dataclass(frozen=True)
class DispatchSheetServiceDependencies:
    session: AsyncSession
    dispatches: DispatchRepositoryInf
    dispatchRolls: DispatchRollRepositoryInf
    rolls: RollRepositoryInf
    customers: PartyRepositoryInf[Customer]
    workbooks: WorkbookMaker
    # rows read and written per batch (EXPORT_BATCH_ROWS)
    batchRows: int
    zone: ZoneInfo


class DispatchSheetService(DispatchSheetServiceInf):
    def __init__(self, deps: DispatchSheetServiceDependencies) -> None:
        self.session = deps.session
        self.dispatches = deps.dispatches
        self.dispatchRolls = deps.dispatchRolls
        self.rolls = deps.rolls
        self.customers = deps.customers
        self.workbooks = deps.workbooks
        self.batchRows = deps.batchRows
        self.zone = deps.zone

    # The rolls about to go, in the order sent, with the weights typed so far.
    # Raises ValidationError (customer, rolls that don't exist).
    async def draftSheet(self, body: DispatchDraftSheetIn) -> FileStream:
        rollIds = [item.rollId for item in body.items]
        async with transaction(self.session):
            customer = await self.customers.getById(body.customerId)
            if customer is None:
                raise ValidationError.ofField("customerId", DISPATCH_CUSTOMER.notFound)
            rows = {row.roll.id: row for row in await self.rolls.rowsOf(rollIds)}
        missing = len(set(rollIds)) - len(rows)
        if missing:
            raise ValidationError.ofField("items", pluralOf(missing, DISPATCH_ROLLS_NOT_FOUND))
        day = todayIn(self.zone)
        preamble: tuple[tuple[str, CellValue], ...] = (
            ("Customer", customer.name),
            ("Invoice no.", body.invoiceNo),
            ("Invoice date", body.invoiceDate),
            ("Transporter", body.transporter),
            ("Vehicle no.", body.vehicleNo),
            ("LR no.", body.lrNo),
            ("Printed on", day),
        )
        sheetRows: list[list[CellValue]] = []
        for item in body.items:
            roll, hold = rows[item.rollId].roll, rows[item.rollId].hold
            sheetRows.append(
                [
                    roll.rollNo,
                    roll.film,
                    roll.treatment,
                    roll.micron,
                    roll.widthMm,
                    roll.locationCode,
                    roll.millWeightKg,
                    expectedKgOf(roll),
                    item.weightKg,
                    hold.holdNo if hold else None,
                ]
            )
        return await self.workbooks.stream(
            WorkbookRequest(
                layout=layoutOf(DISPATCH_SHEET_TITLE, DISPATCH_DRAFT_COLUMNS, preamble),
                batches=oneBatch(sheetRows),
                fileName=DISPATCH_DRAFT_FILE_NAME.format(day=day.isoformat()),
            )
        )

    # Raises ResourceNotFound.
    async def dispatchSheet(self, dispatchId: int) -> FileStream:
        async with transaction(self.session):
            row = await self.dispatches.row(dispatchId)
            if row is None:
                raise ResourceNotFound(DISPATCH_NOT_FOUND)
            items = await self.dispatches.itemRows(dispatchId)
        dispatch = row.dispatch
        completed = dispatch.status == DispatchStatus.COMPLETED
        preamble: tuple[tuple[str, CellValue], ...] = (
            ("Dispatch no.", dispatch.dispatchNo),
            ("Customer", row.customerName),
            ("Invoice no.", dispatch.invoiceNo),
            ("Invoice date", dispatch.dispatchDate),
            ("Transporter", dispatch.transporter),
            ("Vehicle no.", dispatch.vehicleNo),
            ("LR no.", dispatch.lrNo),
            ("Status", DISPATCH_STATUS_LABELS[DispatchStatus(dispatch.status)]),
        )
        return await self.workbooks.stream(
            WorkbookRequest(
                layout=layoutOf(DISPATCH_SHEET_TITLE, DISPATCH_SHEET_COLUMNS, preamble),
                batches=oneBatch([dispatchRow(item, completed) for item in items]),
                fileName=DISPATCH_SHEET_FILE_NAME.format(dispatchNo=dispatch.dispatchNo),
            )
        )

    # Raises ValidationError when the dates are the wrong way round.
    async def exportSheet(self, filters: DispatchFilters) -> FileStream:
        ensureDateOrder(filters.dateFrom, filters.dateTo, "dateTo")
        return await self.workbooks.stream(
            WorkbookRequest(
                layout=layoutOf(DISPATCH_SHEET_TITLE, DISPATCH_EXPORT_COLUMNS),
                batches=self.exportBatches(filters),
                fileName=DISPATCH_EXPORT_FILE_NAME.format(day=todayIn(self.zone).isoformat()),
            )
        )

    async def exportBatches(self, filters: DispatchFilters) -> AsyncIterator[RowBatch]:
        query = DispatchExportQuery(filters=filters, batchRows=self.batchRows)
        async with transaction(self.session):
            async for batch in self.dispatchRolls.exportRows(query):
                yield [exportRow(row) for row in batch]


def dispatchRow(row: DispatchItemRow, completed: bool) -> list[CellValue]:
    roll = row.roll
    return [
        roll.rollNo,
        roll.film,
        roll.treatment,
        roll.micron,
        roll.widthMm,
        roll.millWeightKg,
        expectedKgOf(roll),
        row.item.weightKg,
        row.holdNo,
        YES if completed and row.item.isCancelled else None,
    ]


def exportRow(row: DispatchExportRow) -> list[CellValue]:
    return [
        row.dispatchNo,
        row.dispatchDate,
        row.invoiceNo,
        row.customer,
        row.transporter,
        row.vehicleNo,
        row.lrNo,
        DISPATCH_STATUS_LABELS[DispatchStatus(row.status)],
        row.rollNo,
        row.film,
        row.treatment,
        row.micron,
        row.widthMm,
        row.weightKg,
        YES if row.returned else None,
    ]
