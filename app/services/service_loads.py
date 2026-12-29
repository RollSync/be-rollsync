# Loading lists, read side: the holds a list can start from, the list of
# lists, and one list with its tally (the rolls still to load and every scan)
# and what the caller may do.

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_loads import (
    ACTIVE_LOAD_STATUSES,
    LOAD_NOT_FOUND,
    LOAD_SEARCH_MAX_LENGTH,
    READY_HOLDS_LIMIT,
    SCAN_CODE_MAX_LENGTH,
    LoadStatus,
    LoadTab,
    ScanReason,
    ScanResult,
    SwapReason,
)
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import ResourceNotFound
from app.core.pagination import Page, PageResult
from app.core.permissions import Permission
from app.models.model_inwards import Roll
from app.models.model_loads import DispatchLoad
from app.repositories.repo_holds import HoldRepositoryInf
from app.repositories.repo_load_scans import LoadScanRepositoryInf, ScanRow
from app.repositories.repo_loads import LoadListRow, LoadRepositoryInf, LoadRow, ReadyHoldRow
from app.repositories.repo_rolls import RollRepositoryInf
from app.schemas.schema_common import NamedRefOut, PersonOut
from app.schemas.schema_dispatch import DispatchCustomerOut
from app.schemas.schema_loads import (
    LoadActionsOut,
    LoadDetailOut,
    LoadDispatchOut,
    LoadHoldOut,
    LoadListItemOut,
    LoadPageOut,
    LoadPageQuery,
    LoadRollOut,
    LoadScanOut,
    LoadTabCountsOut,
    LoadTallyOut,
    ReadyHoldOut,
    ReadyHoldsOut,
    RollRefOut,
)
from app.services.service_roll_history import personOf
from app.services.service_roll_weights import saleKgOf
from app.services.service_spec_text import rollSpecText


# A request about one list: which list, and what was sent.
@dataclass(frozen=True)
class LoadChange[T]:
    loadId: int
    body: T


class LoadServiceInf(ABC):
    @abstractmethod
    async def readyHolds(self, search: str | None) -> ReadyHoldsOut: ...

    @abstractmethod
    async def listLoads(self, query: LoadPageQuery) -> LoadPageOut: ...

    @abstractmethod
    async def getLoad(self, context: AuthContext, loadId: int) -> LoadDetailOut: ...

    @abstractmethod
    async def expectedNow(self, load: DispatchLoad) -> int: ...


@dataclass(frozen=True)
class LoadServiceDependencies:
    session: AsyncSession
    loads: LoadRepositoryInf
    scans: LoadScanRepositoryInf
    holds: HoldRepositoryInf
    rolls: RollRepositoryInf


# What one list's detail is built from: its row, its scans, and the rolls it
# expects that are not on the truck yet (empty once it is no longer active).
@dataclass(frozen=True)
class LoadParts:
    row: LoadRow
    scans: list[ScanRow]
    toLoad: list[LoadRollOut]


class LoadService(LoadServiceInf):
    def __init__(self, deps: LoadServiceDependencies) -> None:
        self.session = deps.session
        self.loads = deps.loads
        self.scans = deps.scans
        self.holds = deps.holds
        self.rolls = deps.rolls

    async def readyHolds(self, search: str | None) -> ReadyHoldsOut:
        text = search.strip() if search else None
        async with transaction(self.session):
            rows = await self.loads.readyHolds(text or None, READY_HOLDS_LIMIT)
        return ReadyHoldsOut(holds=[readyHoldOf(row) for row in rows])

    async def listLoads(self, query: LoadPageQuery) -> LoadPageOut:
        search = query.filters.search
        async with transaction(self.session):
            result = await self.loads.pageRows(query)
            counts = await self.loads.tabCounts(search)
        page = Page[LoadListItemOut].build(
            PageResult(items=[listItemOf(row) for row in result.items], total=result.total),
            query.params,
        )
        return LoadPageOut(
            **page.model_dump(),
            counts=LoadTabCountsOut(
                active=counts[LoadTab.ACTIVE],
                finalized=counts[LoadTab.FINALIZED],
                abandoned=counts[LoadTab.ABANDONED],
            ),
            searchMaxLength=LOAD_SEARCH_MAX_LENGTH,
        )

    # Raises ResourceNotFound.
    async def getLoad(self, context: AuthContext, loadId: int) -> LoadDetailOut:
        async with transaction(self.session):
            row = await self.loads.row(loadId)
            if row is None:
                raise ResourceNotFound(LOAD_NOT_FOUND)
            scans = await self.scans.rows(loadId)
            toLoad = await self.stillToLoad(row.load, scans)
        return detailOf(LoadParts(row=row, scans=scans, toLoad=toLoad), context)

    # Rolls the active list expects now: those on the truck and those still to
    # load. Runs in the caller's transaction (kept when the list closes).
    async def expectedNow(self, load: DispatchLoad) -> int:
        scans = await self.scans.rows(load.id)
        toLoad = await self.stillToLoad(load, scans)
        return sum(1 for found in scans if isLive(found)) + len(toLoad)

    # The hold's open rolls and the planned ones, less those on the truck and
    # the held rolls a swap replaced; by location, then roll number.
    async def stillToLoad(self, load: DispatchLoad, scans: Sequence[ScanRow]) -> list[LoadRollOut]:
        if load.status not in ACTIVE_LOAD_STATUSES:
            return []
        held = await self.holds.openRollIds(load.holdId) if load.holdId is not None else []
        planned = set(await self.loads.plannedIds(load.id))
        done = {rollId for found in scans if isLive(found) for rollId in coveredBy(found)}
        wanted = [rollId for rollId in sorted(set(held) | planned) if rollId not in done]
        rows = await self.rolls.rowsOf(wanted)
        rolls = sorted((found.roll for found in rows), key=lambda roll: placeOf(roll))
        return [loadRollOf(roll, roll.id in planned and roll.id not in held) for roll in rolls]


def readyHoldOf(row: ReadyHoldRow) -> ReadyHoldOut:
    return ReadyHoldOut(
        id=row.hold.id,
        holdNo=row.hold.holdNo,
        customer=NamedRefOut(id=row.hold.customerId, name=row.customerName),
        rollCount=row.rollCount,
        weightKg=row.weightKg,
        expiresAt=row.hold.expiresAt,
    )


def listItemOf(row: LoadListRow) -> LoadListItemOut:
    load = row.load
    return LoadListItemOut(
        id=load.id,
        loadNo=load.loadNo,
        status=LoadStatus(load.status),
        customer=NamedRefOut(id=load.customerId, name=row.customerName),
        hold=holdOf(load, row.holdNo, row.holdExpiresAt),
        loaded=row.loaded,
        swaps=row.swaps,
        openedBy=PersonOut(id=load.openedBy, fullName=row.openedByName),
        openedAt=load.openedAt,
        lastActivityAt=load.lastActivityAt,
        dispatch=dispatchOf(row.dispatchId, row.dispatchNo),
    )


def detailOf(parts: LoadParts, context: AuthContext) -> LoadDetailOut:
    row, load = parts.row, parts.row.load
    tally = tallyOf(parts)
    return LoadDetailOut(
        id=load.id,
        loadNo=load.loadNo,
        status=LoadStatus(load.status),
        customer=DispatchCustomerOut(
            id=load.customerId, name=row.customerName, city=row.customerCity
        ),
        hold=holdOf(load, row.holdNo, row.holdExpiresAt),
        invoiceNo=load.invoiceNo,
        dispatchDate=load.dispatchDate,
        transporter=load.transporter,
        vehicleNo=load.vehicleNo,
        lrNo=load.lrNo,
        notes=load.notes,
        openedBy=PersonOut(id=load.openedBy, fullName=row.openedByName),
        openedAt=load.openedAt,
        lastActivityAt=load.lastActivityAt,
        loadedBy=personOf(load.loadedBy, row.loadedByName),
        loadedAt=load.loadedAt,
        finalizedBy=personOf(load.finalizedBy, row.finalizedByName),
        finalizedAt=load.finalizedAt,
        abandonedBy=personOf(load.abandonedBy, row.abandonedByName),
        abandonedAt=load.abandonedAt,
        abandonReason=load.abandonReason,
        dispatch=dispatchOf(row.dispatchId, row.dispatchNo),
        tally=tally,
        toLoad=parts.toLoad,
        scans=[scanOf(found) for found in parts.scans],
        actions=actionsOf(load, tally, context),
        version=load.version,
        scanCodeMaxLength=SCAN_CODE_MAX_LENGTH,
    )


# What is on the truck (matched rolls and swaps) and what is still to load.
def tallyOf(parts: LoadParts) -> LoadTallyOut:
    live = [found for found in parts.scans if isLive(found)]
    swaps = sum(1 for found in live if found.scan.reason == ScanReason.SWAP)
    matched = len(live) - swaps
    weights = (saleKgOf(found.roll) for found in live if found.roll is not None)
    kept = parts.row.load.expectedRolls
    expected = len(live) + len(parts.toLoad) if kept is None else kept
    return LoadTallyOut(
        expected=expected,
        loaded=len(live),
        matched=matched,
        swaps=swaps,
        left=max(expected - len(live), 0),
        weightKg=sum(weights, Decimal(0)),
    )


def actionsOf(load: DispatchLoad, tally: LoadTallyOut, context: AuthContext) -> LoadActionsOut:
    can = context.can(Permission.SCAN_LOADS)
    isOpen = can and load.status == LoadStatus.OPEN
    active = can and load.status in ACTIVE_LOAD_STATUSES
    return LoadActionsOut(
        scan=isOpen,
        plan=isOpen,
        edit=active,
        finish=isOpen,
        finalize=active and tally.loaded > 0,
        abandon=active,
    )


def scanOf(row: ScanRow) -> LoadScanOut:
    scan, roll = row.scan, row.roll
    return LoadScanOut(
        id=scan.id,
        code=scan.rawCode,
        rollId=scan.rollId,
        rollNo=roll.rollNo if roll else None,
        spec=rollSpecText(roll) if roll else None,
        result=ScanResult(scan.result),
        reason=ScanReason(scan.reason),
        message=scan.message,
        onLoad=scan.onLoad,
        weightKg=saleKgOf(roll) if roll and scan.onLoad else None,
        swapFor=RollRefOut(rollId=scan.swapForRollId, rollNo=row.swapForRollNo)
        if scan.swapForRollId is not None and row.swapForRollNo is not None
        else None,
        swapReason=SwapReason(scan.swapReason) if scan.swapReason else None,
        swapNote=scan.swapNote,
        scannedBy=PersonOut(id=scan.scannedBy, fullName=row.scannedByName),
        scannedAt=scan.scannedAt,
        removedBy=personOf(scan.removedBy, row.removedByName),
        removedAt=scan.removedAt,
        removedReason=scan.removedReason,
    )


# A roll to load, as the phone and the swap sheet show it.
def loadRollOf(roll: Roll, planned: bool) -> LoadRollOut:
    return LoadRollOut(
        rollId=roll.id,
        rollNo=roll.rollNo,
        film=roll.film,
        treatment=roll.treatment,
        micron=roll.micron,
        widthMm=roll.widthMm,
        weightKg=saleKgOf(roll),
        locationCode=roll.locationCode,
        planned=planned,
    )


def holdOf(
    load: DispatchLoad, holdNo: str | None, expiresAt: datetime | None
) -> LoadHoldOut | None:
    if load.holdId is None or holdNo is None:
        return None
    return LoadHoldOut(id=load.holdId, holdNo=holdNo, expiresAt=expiresAt)


def dispatchOf(dispatchId: int | None, dispatchNo: str | None) -> LoadDispatchOut | None:
    if dispatchId is None or dispatchNo is None:
        return None
    return LoadDispatchOut(id=dispatchId, dispatchNo=dispatchNo)


# The scan put a roll on the truck and wasn't taken off.
def isLive(row: ScanRow) -> bool:
    return row.scan.onLoad and row.scan.removedAt is None


# The expected rolls a live scan covers: its roll, and the held roll a swap replaced.
def coveredBy(row: ScanRow) -> tuple[int, ...]:
    scan = row.scan
    rolls = (scan.rollId, scan.swapForRollId)
    return tuple(rollId for rollId in rolls if rollId is not None)


# Rolls with no location sort last.
def placeOf(roll: Roll) -> tuple[bool, str, str]:
    return roll.locationCode is None, roll.locationCode or "", roll.rollNoKey
