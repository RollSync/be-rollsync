# Packing: the rolls of a hold (or chosen rolls) with what the scale should
# read, saving scale weights taken at packing, and the packing sheet.

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_audit import ACTION_ROLL_EDIT, AuditEntity
from app.constants.const_packing import (
    PACKING_CHOOSE_ROLLS,
    PACKING_HOLD_NOT_FOUND,
    PACKING_MAX_WEIGHTS,
    PACKING_ROLL_CANT_BE_WEIGHED,
    PACKING_ROLLS_CHANGED,
    PACKING_ROLLS_NOT_FOUND,
    PACKING_SHEET_COLUMNS,
    PACKING_SHEET_FILE_NAME,
    PACKING_SHEET_TITLE,
    PACKING_WEIGHED_SUMMARY,
)
from app.constants.const_reports import ROLL_STATUS_LABELS
from app.constants.const_rolls import (
    ROLL_TAB_STATUSES,
    RollStatus,
    RollTab,
    WeighStage,
    WeightBasis,
)
from app.constants.const_settings import SETTING_DISPATCH_VARIANCE_WARN_PCT
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import ConflictError, ResourceNotFound, ValidationError
from app.core.permissions import Permission
from app.core.response.factory import FileStream
from app.models.model_inwards import Roll
from app.pkg.excel.xlsx_writer import CellValue
from app.pkg.utils.text import pluralOf
from app.pkg.utils.time import nowUtc, todayIn
from app.repositories.repo_holds import HoldRepositoryInf
from app.repositories.repo_packing import PackingRepositoryInf, PackingRow
from app.repositories.repo_rolls import RollRepositoryInf
from app.schemas.schema_common import REPEATED_IDS
from app.schemas.schema_packing import (
    PackingHoldOut,
    PackingOut,
    PackingRowOut,
    PackingWeightIn,
    PackingWeightsIn,
)
from app.services.service_audit import AuditEntry, AuditServiceInf, changedFields
from app.services.service_roll_history import personOf
from app.services.service_roll_weights import expectedKgOf, scaleCheckOf
from app.services.service_settings import SettingsServiceInf
from app.services.service_workbooks import WorkbookMaker, WorkbookRequest, layoutOf, oneBatch


# Which rolls to pack: a hold's open rolls, or the chosen rolls.
@dataclass(frozen=True)
class PackingChoice:
    holdId: int | None
    rollIds: tuple[int, ...]


class PackingServiceInf(ABC):
    @abstractmethod
    async def packing(self, context: AuthContext, choice: PackingChoice) -> PackingOut: ...

    @abstractmethod
    async def saveWeights(self, context: AuthContext, body: PackingWeightsIn) -> PackingOut: ...

    @abstractmethod
    async def sheet(self, choice: PackingChoice) -> FileStream: ...


@dataclass(frozen=True)
class PackingServiceDependencies:
    session: AsyncSession
    packingRolls: PackingRepositoryInf
    rolls: RollRepositoryInf
    holds: HoldRepositoryInf
    settings: SettingsServiceInf
    audit: AuditServiceInf
    workbooks: WorkbookMaker
    zone: ZoneInfo


# The rolls to weigh and the hold they are packed for (None for chosen rolls).
@dataclass(frozen=True)
class PackingRolls:
    hold: PackingHoldOut | None
    rows: list[PackingRow]


class PackingService(PackingServiceInf):
    def __init__(self, deps: PackingServiceDependencies) -> None:
        self.session = deps.session
        self.packingRolls = deps.packingRolls
        self.rolls = deps.rolls
        self.holds = deps.holds
        self.settings = deps.settings
        self.audit = deps.audit
        self.workbooks = deps.workbooks
        self.zone = deps.zone

    # Raises ResourceNotFound (hold) and ValidationError (nothing chosen,
    # rolls that don't exist).
    async def packing(self, context: AuthContext, choice: PackingChoice) -> PackingOut:
        async with transaction(self.session):
            chosen = await self.chosenRolls(choice)
            limitPct = await self.settings.getNumber(SETTING_DISPATCH_VARIANCE_WARN_PCT)
        rows = [rowOut(row, limitPct) for row in chosen.rows]
        return PackingOut(
            hold=chosen.hold,
            rows=rows,
            weighedCount=sum(1 for row in rows if row.scaleWeightKg is not None),
            limitPct=limitPct,
            canSave=context.can(Permission.PACK),
            maxWeights=PACKING_MAX_WEIGHTS,
        )

    # Save each weight at the version the screen read, as a packing weighing.
    # Raises ValidationError (a roll listed twice, missing, or not in stock)
    # and ConflictError (data.rolls: the rolls changed since).
    async def saveWeights(self, context: AuthContext, body: PackingWeightsIn) -> PackingOut:
        weights = {weight.rollId: weight for weight in body.weights}
        if len(weights) < len(body.weights):
            raise ValidationError.ofField("weights", REPEATED_IDS)
        async with transaction(self.session):
            rolls = await self.rolls.lockMany(sorted(weights))
            ensureWeighable(weights, rolls)
            now = nowUtc()
            for roll in rolls:
                await self.weigh(context, roll, WeighingAt(weights[roll.id], now))
        choice = PackingChoice(holdId=body.holdId, rollIds=tuple(weights))
        return await self.packing(context, choice)

    async def sheet(self, choice: PackingChoice) -> FileStream:
        async with transaction(self.session):
            chosen = await self.chosenRolls(choice)
        day = todayIn(self.zone)
        preamble: tuple[tuple[str, CellValue], ...] = (("Date", day),)
        if chosen.hold is not None:
            preamble = (
                ("Hold", chosen.hold.holdNo),
                ("Customer", chosen.hold.customerName),
                *preamble,
            )
        return await self.workbooks.stream(
            WorkbookRequest(
                layout=layoutOf(PACKING_SHEET_TITLE, PACKING_SHEET_COLUMNS, preamble),
                batches=oneBatch([sheetRow(row.roll) for row in chosen.rows]),
                fileName=PACKING_SHEET_FILE_NAME.format(day=day.isoformat()),
            )
        )

    async def chosenRolls(self, choice: PackingChoice) -> PackingRolls:
        if choice.holdId is not None:
            found = await self.holds.row(choice.holdId)
            if found is None:
                raise ResourceNotFound(PACKING_HOLD_NOT_FOUND)
            hold = PackingHoldOut(
                id=found.hold.id, holdNo=found.hold.holdNo, customerName=found.customerName
            )
            return PackingRolls(hold=hold, rows=await self.packingRolls.heldRows(found.hold.id))
        if not choice.rollIds:
            raise ValidationError.ofField("rollId", PACKING_CHOOSE_ROLLS)
        rows = await self.packingRolls.rowsOf(choice.rollIds)
        missing = len(choice.rollIds) - len(rows)
        if missing:
            raise ValidationError.ofField("rollId", pluralOf(missing, PACKING_ROLLS_NOT_FOUND))
        return PackingRolls(hold=None, rows=rows)

    async def weigh(self, context: AuthContext, roll: Roll, weighing: "WeighingAt") -> None:
        old = {"scaleWeightKg": roll.scaleWeightKg}
        roll.scaleWeightKg = weighing.weight.scaleWeightKg
        roll.scaleWeighedAt = weighing.at
        roll.scaleWeighedBy = context.userId
        roll.scaleWeighedStage = WeighStage.PACKING
        roll.version += 1
        entry = AuditEntry(
            action=ACTION_ROLL_EDIT,
            entityType=AuditEntity.ROLL,
            entityId=roll.id,
            summary=PACKING_WEIGHED_SUMMARY.format(
                rollNo=roll.rollNo, weight=f"{roll.scaleWeightKg:,.2f}"
            ),
            changes=changedFields(old, {"scaleWeightKg": roll.scaleWeightKg}),
        )
        await self.audit.record(context.actor(), entry)


# One weight to save and when it was taken.
@dataclass(frozen=True)
class WeighingAt:
    weight: PackingWeightIn
    at: datetime


# Raises ValidationError for rolls that are missing or not in stock, and
# ConflictError (data.rolls) for rolls changed since the screen read them.
def ensureWeighable(weights: dict[int, PackingWeightIn], rolls: Sequence[Roll]) -> None:
    missing = len(weights) - len(rolls)
    if missing:
        raise ValidationError.ofField("weights", pluralOf(missing, PACKING_ROLLS_NOT_FOUND))
    for roll in rolls:
        if roll.status not in ROLL_TAB_STATUSES[RollTab.IN_STOCK]:
            status = ROLL_STATUS_LABELS[RollStatus(roll.status)].lower()
            reason = PACKING_ROLL_CANT_BE_WEIGHED.format(rollNo=roll.rollNo, status=status)
            raise ValidationError.ofField("weights", reason)
    stale = [roll for roll in rolls if roll.version != weights[roll.id].version]
    if stale:
        raise ConflictError(
            pluralOf(len(stale), PACKING_ROLLS_CHANGED),
            data={"rolls": [{"rollId": roll.id, "rollNo": roll.rollNo} for roll in stale]},
        )


def rowOut(row: PackingRow, limitPct: Decimal) -> PackingRowOut:
    roll = row.roll
    return PackingRowOut(
        rollId=roll.id,
        rollNo=roll.rollNo,
        film=roll.film,
        treatment=roll.treatment,
        micron=roll.micron,
        widthMm=roll.widthMm,
        locationCode=roll.locationCode,
        status=RollStatus(roll.status),
        millWeightKg=roll.millWeightKg,
        millWeightBasis=WeightBasis(roll.millWeightBasis),
        coreWeightKg=roll.coreWeightKg,
        expectedKg=expectedKgOf(roll),
        scaleWeightKg=roll.scaleWeightKg,
        scaleWeighedAt=roll.scaleWeighedAt,
        scaleWeighedBy=personOf(roll.scaleWeighedBy, row.weighedByName),
        scaleWeighedStage=WeighStage(roll.scaleWeighedStage) if roll.scaleWeighedStage else None,
        scaleCheck=scaleCheckOf(roll, limitPct),
        version=roll.version,
    )


def sheetRow(roll: Roll) -> list[CellValue]:
    return [
        roll.rollNo,
        roll.film,
        roll.treatment,
        roll.micron,
        roll.widthMm,
        roll.locationCode,
        roll.millWeightKg,
        roll.millWeightBasis,
        expectedKgOf(roll),
        roll.scaleWeightKg,
        None,
    ]
