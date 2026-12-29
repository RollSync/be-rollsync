# The rolls inwards bring (InwardRollRepository): rolls and their first
# movement made from a confirmed draft, the duplicate checks of roll numbers
# against stock, an inward's rolls, and removing them when it is cancelled.

from abc import ABC, abstractmethod
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import (
    ColumnElement,
    CompoundSelect,
    Numeric,
    case,
    cast,
    delete,
    func,
    insert,
    literal,
    null,
    or_,
    select,
    union_all,
)
from sqlalchemy.orm import InstrumentedAttribute

from app.constants.const_rolls import (
    MovementType,
    RollNumberMode,
    RollStatus,
    WeighStage,
    WeightBasis,
)
from app.core.pagination import PageParams, PageResult
from app.models.model_counts import StockCountResult
from app.models.model_inwards import Inward, InwardDraftRow, Roll, RollMovement
from app.models.model_loads import DispatchLoadScan
from app.models.model_offers import OfferItem
from app.repositories.base_repository import AnySelect, BaseRepository, rowCount


# The rolls of draftId become rolls of inwardId: numbered by `mode` (with
# `prefix` in own mode), their mill weights read as `basis`, and any scale
# weight recorded as weighed at receipt by `weighedBy` at `weighedAt`.
@dataclass(frozen=True)
class RollsFromDraft:
    draftId: int
    inwardId: int
    mode: RollNumberMode
    prefix: str
    basis: WeightBasis
    weighedBy: int
    weighedAt: datetime


# Roll numbers already in stock for a delivery from supplierId: numbered by
# `mode`, `keys` being the delivery's roll numbers as roll_code_key() gives
# them. excludeRollId and excludeInwardId leave out the rolls being changed
# (one roll's number, or a whole inward moved to another supplier).
@dataclass(frozen=True)
class ReceivedLookup:
    supplierId: int | None
    mode: RollNumberMode
    keys: Collection[str]
    excludeRollId: int | None = None
    excludeInwardId: int | None = None


# How an inward's rolls are numbered (one mode per inward) and their mill numbers.
@dataclass(frozen=True)
class InwardNumbers:
    mode: RollNumberMode
    keys: set[str]


class InwardRollRepositoryInf(ABC):
    @abstractmethod
    async def pageRolls(self, inwardId: int, params: PageParams) -> PageResult[Roll]: ...

    @abstractmethod
    async def addRollsFromDraft(self, source: RollsFromDraft) -> int: ...

    @abstractmethod
    async def addInwardMovements(self, inwardId: int, userId: int) -> int: ...

    @abstractmethod
    async def receivedRollNumbers(self, lookup: ReceivedLookup) -> dict[str, str]: ...

    @abstractmethod
    async def inwardNumbers(self, inwardId: int) -> InwardNumbers | None: ...

    @abstractmethod
    async def touchedRollCount(self, inwardId: int) -> int: ...

    @abstractmethod
    async def lockRolls(self, inwardId: int) -> None: ...

    @abstractmethod
    async def deleteRolls(self, inwardId: int) -> int: ...


class InwardRollRepository(BaseRepository[Roll], InwardRollRepositoryInf):
    model = Roll

    # In the order they were received (the file's row order).
    async def pageRolls(self, inwardId: int, params: PageParams) -> PageResult[Roll]:
        statement = select(Roll).where(Roll.inwardId == inwardId).order_by(Roll.id)
        return await self.page(statement, params)

    # Insert one roll per draft row, in row order. Returns how many. Values are
    # the draft's checked text, cast to the rolls' column types.
    async def addRollsFromDraft(self, source: RollsFromDraft) -> int:
        statement = insert(Roll).from_select(ROLL_COLUMNS, rollsSelect(source))
        return rowCount(await self.session.execute(statement))

    # Record every roll of the inward arriving in stock. Returns how many.
    async def addInwardMovements(self, inwardId: int, userId: int) -> int:
        rolls = select(
            Roll.id,
            literal(MovementType.INWARD.value),
            literal(RollStatus.AVAILABLE.value),
            literal(inwardId),
            literal(userId),
        ).where(Roll.inwardId == inwardId)
        statement = insert(RollMovement).from_select(MOVEMENT_COLUMNS, rolls)
        return rowCount(await self.session.execute(statement))

    # Roll number key -> the inward number already holding it. In mill mode a
    # roll number is unique across all stock, and also may not be the mill
    # number of one of this supplier's own-numbered rolls; in own mode the mill's
    # number is checked against this supplier's rolls only.
    async def receivedRollNumbers(self, lookup: ReceivedLookup) -> dict[str, str]:
        if not lookup.keys:
            return {}
        rows = await self.session.execute(receivedSelect(lookup))
        found: dict[str, str] = {}
        for key, inwardNo in rows:
            found.setdefault(key, inwardNo)
        return found

    # How the inward's rolls are numbered and the numbers they are known by at
    # the mill, as roll_code_key() gives them (the mill's number of
    # RollSync-numbered rolls, the roll number of mill-numbered ones). None
    # when the inward has no rolls with such a number.
    async def inwardNumbers(self, inwardId: int) -> InwardNumbers | None:
        millKey = case(
            (Roll.rollNoSource == RollNumberMode.OWN.value, func.roll_code_key(Roll.millRollNo)),
            else_=Roll.rollNoKey,
        )
        statement = select(Roll.rollNoSource, millKey).distinct().where(Roll.inwardId == inwardId)
        rows = [(source, key) for source, key in await self.session.execute(statement) if key]
        if not rows:
            return None
        return InwardNumbers(mode=RollNumberMode(rows[0][0]), keys={key for _, key in rows})

    # Rolls of the inward that moved since they arrived (no longer available,
    # or with any movement besides their arrival), or that an offer, a loading
    # list or a stock count's results name (their rows keep the roll).
    async def touchedRollCount(self, inwardId: int) -> int:
        moved = (
            select(RollMovement.id)
            .where(RollMovement.rollId == Roll.id, RollMovement.type != MovementType.INWARD.value)
            .exists()
        )
        offered = select(OfferItem.rollId).where(OfferItem.rollId == Roll.id).exists()
        scanned = (
            select(DispatchLoadScan.id)
            .where(
                or_(DispatchLoadScan.rollId == Roll.id, DispatchLoadScan.swapForRollId == Roll.id)
            )
            .exists()
        )
        counted = select(StockCountResult.id).where(StockCountResult.rollId == Roll.id).exists()
        touched = or_(Roll.status != RollStatus.AVAILABLE.value, moved, offered, scanned, counted)
        statement = select(func.count()).select_from(Roll).where(Roll.inwardId == inwardId, touched)
        return await self.session.scalar(statement) or 0

    # Lock every roll of the inward, in id order, until the transaction ends.
    async def lockRolls(self, inwardId: int) -> None:
        statement = select(Roll.id).where(Roll.inwardId == inwardId).order_by(Roll.id)
        await self.session.execute(statement.with_for_update())

    # Delete the inward's rolls (their movements go with them). Returns how many.
    async def deleteRolls(self, inwardId: int) -> int:
        return rowCount(await self.session.execute(delete(Roll).where(Roll.inwardId == inwardId)))


ROLL_COLUMNS = [
    Roll.rollNo,
    Roll.rollNoSource,
    Roll.millRollNo,
    Roll.inwardId,
    Roll.film,
    Roll.treatment,
    Roll.micron,
    Roll.widthMm,
    Roll.lengthM,
    Roll.millWeightKg,
    Roll.millWeightBasis,
    Roll.coreWeightKg,
    Roll.scaleWeightKg,
    Roll.scaleWeighedAt,
    Roll.scaleWeighedBy,
    Roll.scaleWeighedStage,
    Roll.supplierRollNo,
    Roll.locationCode,
    Roll.remarks,
]

MOVEMENT_COLUMNS = [
    RollMovement.rollId,
    RollMovement.type,
    RollMovement.toStatus,
    RollMovement.inwardId,
    RollMovement.userId,
]


# The draft's rows as roll values, in ROLL_COLUMNS order and row order. Own
# mode takes a new number from next_own_roll_no() per row (Postgres computes it
# after the sort, so numbers follow the rows) and keeps the mill's number aside.
def rollsSelect(source: RollsFromDraft) -> AnySelect:
    row = InwardDraftRow
    own = source.mode == RollNumberMode.OWN
    weighed = row.scaleWeightKg.is_not(None)
    return (
        select(
            func.next_own_roll_no(source.prefix) if own else row.rollNo,
            literal(source.mode.value),
            row.rollNo if own else null(),
            literal(source.inwardId),
            row.film,
            row.treatment,
            cast(row.micron, Numeric),
            cast(row.widthMm, Numeric),
            cast(row.lengthM, Numeric),
            cast(row.millWeightKg, Numeric),
            literal(source.basis.value),
            cast(row.coreWeightKg, Numeric),
            cast(row.scaleWeightKg, Numeric),
            case((weighed, literal(source.weighedAt))),
            case((weighed, literal(source.weighedBy))),
            case((weighed, literal(WeighStage.RECEIPT.value))),
            row.supplierRollNo,
            row.locationCode,
            row.remarks,
        )
        .where(row.draftId == source.draftId)
        .order_by(row.rowNo)
    )


# Every roll already holding one of the lookup's numbers, as (key, inward number).
def receivedSelect(lookup: ReceivedLookup) -> CompoundSelect[*tuple[Any, ...]]:
    exclusions: list[ColumnElement[bool]] = []
    if lookup.excludeRollId is not None:
        exclusions.append(Roll.id != lookup.excludeRollId)
    if lookup.excludeInwardId is not None:
        exclusions.append(Roll.inwardId != lookup.excludeInwardId)
    return union_all(
        *(byRollNo(lookup).where(*exclusions), byMillRollNo(lookup).where(*exclusions))
    )


# Rolls whose own number is one of the keys: anywhere in stock (mill mode), or
# this supplier's mill-numbered rolls (own mode, where our numbers can't clash).
def byRollNo(lookup: ReceivedLookup) -> AnySelect:
    statement = rollsWithInward(Roll.rollNoKey).where(Roll.rollNoKey.in_(lookup.keys))
    if lookup.mode == RollNumberMode.OWN:
        statement = statement.where(
            Inward.supplierId == lookup.supplierId,
            Roll.rollNoSource == RollNumberMode.MILL.value,
        )
    return statement


# This supplier's own-numbered rolls whose mill number is one of the keys.
def byMillRollNo(lookup: ReceivedLookup) -> AnySelect:
    millKey = func.roll_code_key(Roll.millRollNo)
    return rollsWithInward(millKey).where(
        Roll.millRollNo.is_not(None),
        millKey.in_(lookup.keys),
        Inward.supplierId == lookup.supplierId,
    )


def rollsWithInward(key: ColumnElement[str] | InstrumentedAttribute[str]) -> AnySelect:
    return select(key, Inward.inwardNo).join(Inward, Inward.id == Roll.inwardId)
