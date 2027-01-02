# Reading rolls: the Inventory list (one count query per page gives every
# tab's count and the page's total), the filter dropdowns, look-up by a
# scanned or typed number, and one roll with its history (status moves and
# edits, newest first) and what the caller may do with it now. The master
# export reads its rows through exportRows.

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from decimal import Decimal
from math import ceil

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import ROLL_FIELD_CHANGE_ACTIONS, AuditEntity
from app.constants.const_rolls import (
    EXPORT_TOO_MANY_ROWS,
    ROLL_FILTER_OPTIONS_LIMIT,
    ROLL_HISTORY_LIMIT,
    ROLL_LOOKUP_LIMIT,
    ROLL_NOT_FOUND,
    ROLL_NUMBER_NOT_FOUND,
    ROLL_TAB_STATUSES,
    MovementType,
    RollNumberMode,
    RollStatus,
    RollTab,
)
from app.constants.const_settings import SETTING_RECEIPT_WEIGHT_WARN_PCT
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import ResourceNotFound, ValidationError
from app.core.pagination import PageParams
from app.core.permissions import Permission
from app.models.model_inwards import Roll
from app.repositories.repo_dispatch_rolls import DispatchRollRepositoryInf
from app.repositories.repo_rolls import (
    ExportQuery,
    ExportRow,
    RollDetailRow,
    RollHoldRow,
    RollRepositoryInf,
    RollRow,
    StatusTotal,
)
from app.schemas.schema_audit import AuditFilters
from app.schemas.schema_common import NamedRefOut, PersonOut
from app.schemas.schema_rolls import (
    RollActionsOut,
    RollCountsOut,
    RollDetailOut,
    RollDispatchOut,
    RollEditFieldOut,
    RollEditRulesOut,
    RollEventOut,
    RollFilterOptionsOut,
    RollFilters,
    RollHoldOut,
    RollInwardOut,
    RollLabelOut,
    RollListItemOut,
    RollMatchesOut,
    RollOrder,
    RollPageOut,
    RollPageQuery,
    RollScaleCheckOut,
)
from app.services.service_audit import AuditLogServiceInf
from app.services.service_date_order import ensureDateOrder
from app.services.service_roll_history import (
    eventOfEdit,
    eventOfMovement,
    personOf,
    rollDispatchOf,
)
from app.services.service_roll_state import RollEditPolicy, labelOf, ruleOf
from app.services.service_roll_weights import scaleCheckOf
from app.services.service_settings import SettingsServiceInf


@dataclass(frozen=True)
class RollServiceDependencies:
    session: AsyncSession
    rolls: RollRepositoryInf
    dispatchRolls: DispatchRollRepositoryInf
    auditLog: AuditLogServiceInf
    policy: RollEditPolicy
    settings: SettingsServiceInf


# The rolls a download holds: the list's filters and order, rows read per
# batch, and the most rows it may hold.
@dataclass(frozen=True)
class RollExport:
    filters: RollFilters
    order: RollOrder
    batchRows: int
    maxRows: int


# What roll details are built from: the roll and its delivery, its history
# (newest first), what the caller may do, and its scale check.
@dataclass(frozen=True)
class RollDetailParts:
    row: RollDetailRow
    history: list[RollEventOut]
    actions: RollActionsOut
    scaleCheck: RollScaleCheckOut | None
    dispatch: RollDispatchOut | None


# One page of a tab's rolls as rows, with the totals per status and the tab's.
@dataclass(frozen=True)
class RollRowPage:
    rows: list[RollRow]
    totals: dict[str, StatusTotal]
    tab: StatusTotal


class RollServiceInf(ABC):
    @abstractmethod
    async def rowPage(self, query: RollPageQuery) -> RollRowPage: ...

    @abstractmethod
    async def listRolls(self, query: RollPageQuery) -> RollPageOut: ...

    @abstractmethod
    async def filterOptions(self, filters: RollFilters) -> RollFilterOptionsOut: ...

    @abstractmethod
    async def lookup(self, number: str) -> RollMatchesOut: ...

    @abstractmethod
    async def getRoll(self, context: AuthContext, rollId: int) -> RollDetailOut: ...

    @abstractmethod
    def exportRows(self, request: RollExport) -> AsyncIterator[Sequence[ExportRow]]: ...


class RollService(RollServiceInf):
    def __init__(self, deps: RollServiceDependencies) -> None:
        self.session = deps.session
        self.rolls = deps.rolls
        self.dispatchRolls = deps.dispatchRolls
        self.auditLog = deps.auditLog
        self.policy = deps.policy
        self.settings = deps.settings

    # The page is read only when the tab has rolls at or after its start.
    # Raises ValidationError for dates that can't match.
    async def rowPage(self, query: RollPageQuery) -> RollRowPage:
        ensureFiltersMakeSense(query.filters)
        async with transaction(self.session):
            totals = await self.rolls.statusTotals(query.filters)
            tab = tabTotal(totals, query.filters.tab)
            rows = await self.rolls.pageRows(query) if tab.count > query.params.offset else []
        return RollRowPage(rows=rows, totals=totals, tab=tab)

    async def listRolls(self, query: RollPageQuery) -> RollPageOut:
        page = await self.rowPage(query)
        return RollPageOut(
            items=[listItemOf(row) for row in page.rows],
            total=page.tab.count,
            totalKg=page.tab.kg,
            page=query.params.page,
            pages=max(1, ceil(page.tab.count / query.params.limit)),
            counts=countsOf(page.totals),
        )

    async def filterOptions(self, filters: RollFilters) -> RollFilterOptionsOut:
        ensureFiltersMakeSense(filters)
        async with transaction(self.session):
            options = await self.rolls.filterOptions(filters, ROLL_FILTER_OPTIONS_LIMIT)
        return RollFilterOptionsOut(
            films=options.films,
            treatments=options.treatments,
            microns=options.microns,
            widths=options.widths,
            suppliers=[NamedRefOut(id=key, name=name) for key, name in options.suppliers],
            customers=[NamedRefOut(id=key, name=name) for key, name in options.customers],
            locations=options.locations,
        )

    # Raises ResourceNotFound when no roll has the number.
    async def lookup(self, number: str) -> RollMatchesOut:
        async with transaction(self.session):
            rows = await self.rolls.byNumber(number.strip(), ROLL_LOOKUP_LIMIT)
        if not rows:
            raise ResourceNotFound(ROLL_NUMBER_NOT_FOUND)
        return RollMatchesOut(items=[listItemOf(row) for row in rows])

    # Raises ResourceNotFound.
    async def getRoll(self, context: AuthContext, rollId: int) -> RollDetailOut:
        async with transaction(self.session):
            detail = await self.rolls.detail(rollId)
            if detail is None:
                raise ResourceNotFound(ROLL_NOT_FOUND)
            movements = await self.rolls.movements(rollId, ROLL_HISTORY_LIMIT)
            dispatch = await self.dispatchRolls.liveDispatchOf(rollId)
            edits = await self.auditLog.listEntries(
                AuditFilters(
                    entityType=AuditEntity.ROLL,
                    entityId=rollId,
                    actions=ROLL_FIELD_CHANGE_ACTIONS,
                ),
                PageParams(page=1, limit=ROLL_HISTORY_LIMIT),
            )
        history = [eventOfMovement(row) for row in movements]
        history.extend(eventOfEdit(entry) for entry in edits.items)
        history.sort(key=lambda event: event.at, reverse=True)
        limitPct = await self.settings.getNumber(SETTING_RECEIPT_WEIGHT_WARN_PCT)
        return detailOf(
            RollDetailParts(
                row=detail,
                history=history[:ROLL_HISTORY_LIMIT],
                actions=self.actionsOf(detail.roll, context),
                scaleCheck=scaleCheckOf(detail.roll, limitPct),
                dispatch=rollDispatchOf(dispatch),
            )
        )

    # Every matching roll, a batch at a time, in one transaction. Raises
    # ValidationError before the first batch when more rolls match than a
    # download holds.
    async def exportRows(self, request: RollExport) -> AsyncIterator[Sequence[ExportRow]]:
        ensureFiltersMakeSense(request.filters)
        async with transaction(self.session):
            total = tabTotal(
                await self.rolls.statusTotals(request.filters), request.filters.tab
            ).count
            if total > request.maxRows:
                raise ValidationError(
                    EXPORT_TOO_MANY_ROWS.format(count=total, maxRows=request.maxRows),
                    data={"total": total, "maxRows": request.maxRows},
                )
            query = ExportQuery(
                filters=request.filters, order=request.order, batchRows=request.batchRows
            )
            async for batch in self.rolls.exportRows(query):
                yield batch

    def actionsOf(self, roll: Roll, context: AuthContext) -> RollActionsOut:
        rules = self.policy.editRules(roll, context)
        moves = self.policy.allowedMoves(roll, context)
        mode = RollNumberMode(roll.rollNoSource)
        return RollActionsOut(
            edit=RollEditRulesOut(
                fields=[editFieldOf(key, mode) for key in rules.fields],
                reasonRequired=rules.reasonRequired,
                note=rules.note,
            )
            if rules
            else None,
            writeOff=MovementType.WRITE_OFF in moves,
            restore=MovementType.RESTORE in moves,
            found=MovementType.FOUND in moves,
            hold=MovementType.HOLD in moves,
            printLabel=context.can(Permission.PRINT_LABELS),
        )


# Raises ValidationError when the received dates are the wrong way round.
def ensureFiltersMakeSense(filters: RollFilters) -> None:
    ensureDateOrder(filters.receivedFrom, filters.receivedTo, "receivedTo")


def editFieldOf(key: str, mode: RollNumberMode) -> RollEditFieldOut:
    rule = ruleOf(key)
    return RollEditFieldOut(
        key=key, label=labelOf(key), kind=rule.kind, required=rule.isRequired(mode)
    )


# The rolls the tab shows and their kg, from the totals per status.
def tabTotal(totals: dict[str, StatusTotal], tab: RollTab) -> StatusTotal:
    shown = [totals[status] for status in ROLL_TAB_STATUSES[tab] if status in totals]
    return StatusTotal(
        count=sum(total.count for total in shown),
        kg=sum((total.kg for total in shown), Decimal(0)),
    )


def countsOf(totals: dict[str, StatusTotal]) -> RollCountsOut:
    def countOf(status: RollStatus) -> int:
        total = totals.get(status)
        return total.count if total else 0

    available = countOf(RollStatus.AVAILABLE)
    onHold = countOf(RollStatus.ON_HOLD)
    return RollCountsOut(
        inStock=available + onHold,
        available=available,
        onHold=onHold,
        dispatched=countOf(RollStatus.DISPATCHED),
        writtenOff=countOf(RollStatus.WRITTEN_OFF),
        missing=countOf(RollStatus.MISSING),
    )


def supplierOf(supplierId: int | None, supplierName: str | None) -> NamedRefOut | None:
    if supplierId is None or supplierName is None:
        return None
    return NamedRefOut(id=supplierId, name=supplierName)


def listItemOf(row: RollRow) -> RollListItemOut:
    roll = row.roll
    return RollListItemOut(
        id=roll.id,
        rollNo=roll.rollNo,
        rollNoSource=roll.rollNoSource,
        millRollNo=roll.millRollNo,
        film=roll.film,
        treatment=roll.treatment,
        micron=roll.micron,
        widthMm=roll.widthMm,
        lengthM=roll.lengthM,
        millWeightKg=roll.millWeightKg,
        millWeightBasis=roll.millWeightBasis,
        scaleWeightKg=roll.scaleWeightKg,
        locationCode=roll.locationCode,
        status=roll.status,
        supplier=supplierOf(row.supplierId, row.supplierName),
        inwardId=roll.inwardId,
        inwardNo=row.inwardNo,
        receivedOn=row.receivedOn,
        hold=rollHoldOf(row.hold),
    )


def rollHoldOf(hold: RollHoldRow | None) -> RollHoldOut | None:
    if hold is None:
        return None
    return RollHoldOut(
        id=hold.holdId,
        holdNo=hold.holdNo,
        customer=NamedRefOut(id=hold.customerId, name=hold.customerName),
        expiresAt=hold.expiresAt,
    )


def inwardOf(row: RollDetailRow) -> RollInwardOut:
    inward = row.inward
    return RollInwardOut(
        id=inward.id,
        inwardNo=inward.inwardNo,
        supplier=supplierOf(inward.supplierId, row.supplierName),
        supplierInvoiceNo=inward.supplierInvoiceNo,
        supplierInvoiceDate=inward.supplierInvoiceDate,
        receivedOn=inward.receivedOn,
        source=inward.source,
        fileName=inward.sourceFileName,
        createdBy=PersonOut(id=inward.createdBy, fullName=row.receivedByName),
    )


def detailOf(parts: RollDetailParts) -> RollDetailOut:
    row = parts.row
    roll = row.roll
    return RollDetailOut(
        id=roll.id,
        rollNo=roll.rollNo,
        rollNoSource=roll.rollNoSource,
        millRollNo=roll.millRollNo,
        film=roll.film,
        treatment=roll.treatment,
        micron=roll.micron,
        widthMm=roll.widthMm,
        lengthM=roll.lengthM,
        millWeightKg=roll.millWeightKg,
        millWeightBasis=roll.millWeightBasis,
        coreWeightKg=roll.coreWeightKg,
        scaleWeightKg=roll.scaleWeightKg,
        scaleWeighedAt=roll.scaleWeighedAt,
        scaleWeighedBy=personOf(roll.scaleWeighedBy, row.weighedByName),
        scaleCheck=parts.scaleCheck,
        supplierRollNo=roll.supplierRollNo,
        locationCode=roll.locationCode,
        remarks=roll.remarks,
        status=roll.status,
        version=roll.version,
        createdAt=roll.createdAt,
        updatedAt=roll.updatedAt,
        inward=inwardOf(row),
        hold=rollHoldOf(row.hold),
        dispatch=parts.dispatch,
        label=(
            RollLabelOut(
                rollNo=roll.labelRollNo,
                printedAt=roll.labelPrintedAt,
                outdated=roll.labelRollNo != roll.rollNo,
            )
            if roll.labelRollNo is not None and roll.labelPrintedAt is not None
            else None
        ),
        history=parts.history,
        actions=parts.actions,
    )
