# Scanning onto a loading list: every scan gets an answer (green: on the
# truck; amber: a swap or a repeat; red: not loaded) and is stored with it, so
# a retried scan gets the same answer back. Scanning never changes a roll's
# status; it only puts the roll on the truck, which locks it to this list.
# Lock order: the list, then the roll. Scans of one list take turns (they are
# quick), so a repeat, a second swap for the same held roll or a retry racing
# its first try is always seen.

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import ACTION_LOAD_UNSCAN, AuditEntity
from app.constants.const_loads import (
    LOAD_NOT_FOUND,
    LOAD_NOT_OPEN,
    LOAD_SCAN_NOT_FOUND,
    LOAD_SCAN_NOT_ON_TRUCK,
    LOAD_SCAN_REMOVED_SUMMARY,
    LOAD_SWAP_HELD_ROLL,
    SCAN_MESSAGES,
    SWAP_CHECK_MESSAGE,
    LoadStatus,
    ScanReason,
    ScanResult,
)
from app.constants.const_rolls import RollStatus
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import (
    ConflictError,
    ResourceNotFound,
    SwapCheckRequired,
    ValidationError,
)
from app.models.model_inwards import Roll
from app.models.model_loads import DispatchLoad, DispatchLoadScan
from app.pkg.utils.time import nowUtc
from app.repositories.repo_dispatch_rolls import DispatchRollRepositoryInf
from app.repositories.repo_holds import HolderRow, HoldRepositoryInf
from app.repositories.repo_load_scans import LoadScanRepositoryInf
from app.repositories.repo_loads import LoadRepositoryInf
from app.repositories.repo_rolls import RollRepositoryInf
from app.schemas.schema_loads import (
    LoadDetailOut,
    LoadScanIn,
    LoadScanRemoveIn,
    LoadScanResultOut,
    SwapCheckOut,
)
from app.services.service_audit import AuditEntry, AuditServiceInf
from app.services.service_loads import LoadChange, LoadServiceInf, loadRollOf
from app.services.service_spec_text import rollSpecText, specKeyOf

# A scanned code matches at most this many rolls; the first is the one meant
# (its own roll number wins over a mill number).
SCAN_LOOKUP_LIMIT = 1


# A scan to take off the truck, and why.
@dataclass(frozen=True)
class ScanRemoval:
    loadId: int
    scanId: int
    body: LoadScanRemoveIn


class LoadScanServiceInf(ABC):
    @abstractmethod
    async def scan(
        self, context: AuthContext, change: LoadChange[LoadScanIn]
    ) -> LoadScanResultOut: ...

    @abstractmethod
    async def removeScan(self, context: AuthContext, removal: ScanRemoval) -> LoadDetailOut: ...


@dataclass(frozen=True)
class LoadScanServiceDependencies:
    session: AsyncSession
    loads: LoadRepositoryInf
    scans: LoadScanRepositoryInf
    holds: HoldRepositoryInf
    rolls: RollRepositoryInf
    dispatchRolls: DispatchRollRepositoryInf
    reads: LoadServiceInf
    audit: AuditServiceInf


# Where a scanned roll stands against the list: the roll (None: unknown
# code), its open hold, the other active list it is on the truck of, and the
# list's own rolls (the hold's open ones, the planned ones, those on the truck
# and the held rolls swaps replaced).
@dataclass(frozen=True)
class ScanFacts:
    load: DispatchLoad
    roll: Roll | None
    holder: HolderRow | None
    otherLoadNo: str | None
    heldIds: frozenset[int]
    plannedIds: frozenset[int]
    truckIds: frozenset[int]
    swappedIds: frozenset[int] = field(default_factory=frozenset)


# A scan's answer, as stored.
@dataclass(frozen=True)
class ScanAnswer:
    result: ScanResult
    reason: ScanReason
    message: str
    onLoad: bool
    swapFor: Roll | None = None


class LoadScanService(LoadScanServiceInf):
    def __init__(self, deps: LoadScanServiceDependencies) -> None:
        self.session = deps.session
        self.loads = deps.loads
        self.scans = deps.scans
        self.holds = deps.holds
        self.rolls = deps.rolls
        self.dispatchRolls = deps.dispatchRolls
        self.reads = deps.reads
        self.audit = deps.audit

    # Raises ResourceNotFound, ValidationError (the list isn't open, a swap
    # naming a roll it can't replace), SwapCheckRequired and ConflictError
    # (a retried scan id that belongs to another list).
    async def scan(self, context: AuthContext, change: LoadChange[LoadScanIn]) -> LoadScanResultOut:
        async with transaction(self.session):
            scan = await self.scans.byClientScan(change.body.clientScanId)
            if scan is None:
                load = await self.openLoad(change.loadId)
                scan = await self.scans.byClientScan(change.body.clientScanId)
                scan = scan or await self.newScan(context, load, change.body)
            if scan.loadId != change.loadId:
                raise ConflictError()
        detail = await self.reads.getLoad(context, change.loadId)
        found = next(item for item in detail.scans if item.id == scan.id)
        return LoadScanResultOut(scan=found, load=detail)

    async def newScan(
        self, context: AuthContext, load: DispatchLoad, body: LoadScanIn
    ) -> DispatchLoadScan:
        facts = await self.factsOf(load, body.code)
        answer = judge(facts) or await self.swapAnswer(facts, body)
        roll = facts.roll
        scan = await self.scans.add(
            DispatchLoadScan(
                loadId=load.id,
                clientScanId=body.clientScanId,
                rawCode=body.code,
                rollId=roll.id if roll else None,
                result=answer.result,
                reason=answer.reason,
                message=answer.message,
                onLoad=answer.onLoad,
                swapForRollId=answer.swapFor.id if answer.swapFor else None,
                swapReason=body.swapReason if answer.swapFor else None,
                swapNote=body.swapNote if answer.swapFor else None,
                scannedBy=context.userId,
                deviceLabel=body.deviceLabel,
                deviceScannedAt=body.deviceScannedAt,
            )
        )
        load.lastActivityAt = nowUtc()
        return scan

    # The list, locked, and open. Raises ResourceNotFound and ValidationError.
    async def openLoad(self, loadId: int) -> DispatchLoad:
        load = await self.loads.get(loadId, forUpdate=True)
        if load is None:
            raise ResourceNotFound(LOAD_NOT_FOUND)
        if load.status != LoadStatus.OPEN:
            raise ValidationError(LOAD_NOT_OPEN.format(status=load.status))
        return load

    # The scanned roll, locked (after the list), and the list's own rolls.
    async def factsOf(self, load: DispatchLoad, code: str) -> ScanFacts:
        matches = await self.rolls.byNumber(code, SCAN_LOOKUP_LIMIT)
        roll = (await self.rolls.lockMany([matches[0].roll.id]))[0] if matches else None
        holders = await self.holds.holders([roll.id]) if roll else {}
        others = await self.dispatchRolls.onLoads([roll.id], load.id) if roll else {}
        truck = await self.scans.onTruck(load.id)
        held = await self.holds.openRollIds(load.holdId) if load.holdId is not None else []
        return ScanFacts(
            load=load,
            roll=roll,
            holder=holders.get(roll.id) if roll else None,
            otherLoadNo=others.get(roll.id) if roll else None,
            heldIds=frozenset(held),
            plannedIds=frozenset(await self.loads.plannedIds(load.id)),
            truckIds=frozenset(scan.rollId for scan in truck if scan.rollId is not None),
            swappedIds=frozenset(
                scan.swapForRollId for scan in truck if scan.swapForRollId is not None
            ),
        )

    # An available roll that is neither held nor planned: a swap for a held
    # roll of the same spec not loaded yet, or not for this list. Without a
    # held roll and a reason the phone is asked first (SwapCheckRequired).
    # Raises ValidationError when the held roll named can't be replaced.
    async def swapAnswer(self, facts: ScanFacts, body: LoadScanIn) -> ScanAnswer:
        roll = facts.roll
        free = sorted(facts.heldIds - facts.truckIds - facts.swappedIds)
        candidates = sameSpec(roll, [found.roll for found in await self.rolls.rowsOf(free)])
        if roll is None or not candidates:
            return redAnswer(ScanReason.OTHER_SPEC)
        if body.swapForRollId is None:
            raise swapCheckOf(roll, candidates[0])
        held = next((found for found in candidates if found.id == body.swapForRollId), None)
        if held is None:
            raise ValidationError.ofField("swapForRollId", LOAD_SWAP_HELD_ROLL)
        message = SCAN_MESSAGES[ScanReason.SWAP].format(heldRollNo=held.rollNo)
        return ScanAnswer(ScanResult.AMBER, ScanReason.SWAP, message, onLoad=True, swapFor=held)

    # Raises ResourceNotFound and ValidationError (the list isn't open, the
    # scan didn't put a roll on the truck or was already taken off).
    async def removeScan(self, context: AuthContext, removal: ScanRemoval) -> LoadDetailOut:
        async with transaction(self.session):
            load = await self.openLoad(removal.loadId)
            scan = await self.scans.get(removal.scanId, forUpdate=True)
            if scan is None or scan.loadId != load.id:
                raise ResourceNotFound(LOAD_SCAN_NOT_FOUND)
            if not scan.onLoad or scan.removedAt is not None:
                raise ValidationError(LOAD_SCAN_NOT_ON_TRUCK)
            now = nowUtc()
            scan.removedAt = now
            scan.removedBy = context.userId
            scan.removedReason = removal.body.reason
            load.lastActivityAt = now
            await self.record(context, load, scan)
        return await self.reads.getLoad(context, removal.loadId)

    async def record(
        self, context: AuthContext, load: DispatchLoad, scan: DispatchLoadScan
    ) -> None:
        roll = await self.rolls.get(scan.rollId) if scan.rollId is not None else None
        summary = LOAD_SCAN_REMOVED_SUMMARY.format(
            rollNo=roll.rollNo if roll else scan.rawCode,
            loadNo=load.loadNo,
            reason=scan.removedReason,
        )
        entry = AuditEntry(
            action=ACTION_LOAD_UNSCAN,
            entityType=AuditEntity.LOAD,
            entityId=load.id,
            summary=summary,
            reason=scan.removedReason,
        )
        await self.audit.record(context.actor(), entry)


# The answer a scan gets from where the roll stands, or None for an
# available roll neither held nor planned (a possible swap).
def judge(facts: ScanFacts) -> ScanAnswer | None:
    roll, holder = facts.roll, facts.holder
    if roll is None:
        return redAnswer(ScanReason.UNKNOWN)
    if roll.id in facts.truckIds:
        return ScanAnswer(
            ScanResult.AMBER, ScanReason.REPEAT, SCAN_MESSAGES[ScanReason.REPEAT], onLoad=False
        )
    closed = CLOSED_REASONS.get(RollStatus(roll.status))
    if closed is not None:
        return redAnswer(closed)
    if facts.otherLoadNo is not None:
        return redAnswer(ScanReason.OTHER_LOAD, loadNo=facts.otherLoadNo)
    if roll.id in facts.heldIds:
        return greenAnswer(ScanReason.IN_HOLD)
    if holder is not None:
        return redAnswer(
            ScanReason.OTHER_CUSTOMER_HOLD, customer=holder.customerName, holdNo=holder.holdNo
        )
    if roll.id in facts.plannedIds:
        return greenAnswer(ScanReason.ON_LIST)
    return None


# The reason a roll out of stock gets.
CLOSED_REASONS = {
    RollStatus.DISPATCHED: ScanReason.DISPATCHED,
    RollStatus.WRITTEN_OFF: ScanReason.WRITTEN_OFF,
    RollStatus.MISSING: ScanReason.MISSING,
}


def greenAnswer(reason: ScanReason) -> ScanAnswer:
    return ScanAnswer(ScanResult.GREEN, reason, SCAN_MESSAGES[reason], onLoad=True)


def redAnswer(reason: ScanReason, **names: str) -> ScanAnswer:
    return ScanAnswer(ScanResult.RED, reason, SCAN_MESSAGES[reason].format(**names), onLoad=False)


# The held rolls of the scanned roll's spec, in roll-number order.
def sameSpec(roll: Roll | None, held: Sequence[Roll]) -> list[Roll]:
    if roll is None or roll.status != RollStatus.AVAILABLE:
        return []
    key = specKeyOf(roll)
    return sorted(
        (found for found in held if specKeyOf(found) == key), key=lambda found: found.rollNoKey
    )


def swapCheckOf(roll: Roll, held: Roll) -> SwapCheckRequired:
    check = SwapCheckOut(
        scanned=loadRollOf(roll, planned=False),
        held=loadRollOf(held, planned=False),
        spec=rollSpecText(roll),
    )
    message = SWAP_CHECK_MESSAGE.format(rollNo=roll.rollNo, heldRollNo=held.rollNo)
    return SwapCheckRequired(message, data=check.model_dump(mode="json"))
