# Inwards (InwardRepository: create, list, detail, the same-file and
# same-invoice matches) and the rolls they bring (InwardRollRepository: rolls
# and their first movement made from a confirmed draft, the duplicate checks
# against stock, an inward's rolls).

from abc import ABC, abstractmethod
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Numeric,
    ScalarSelect,
    Select,
    case,
    cast,
    func,
    insert,
    literal,
    null,
    or_,
    select,
    union_all,
)
from sqlalchemy.orm import InstrumentedAttribute

from app.constants.const_inward import INWARD_STATUS_CONFIRMED
from app.constants.const_rolls import (
    MovementType,
    RollNumberMode,
    RollStatus,
    WeighStage,
    WeightBasis,
)
from app.core.pagination import PageParams, PageResult
from app.models.model_inwards import Inward, InwardDraftRow, Roll, RollMovement
from app.models.model_masters import Supplier
from app.models.model_users import User
from app.repositories.base_repository import BaseRepository, containsPattern, rowCount
from app.schemas.schema_inwards import InwardFilters

# A select of any columns (the helpers below build them).
type AnySelect = Select[*tuple[Any, ...]]


# An inward with what its list and detail show beside it.
@dataclass(frozen=True)
class InwardView:
    inward: Inward
    supplierName: str | None
    createdByName: str
    rollCount: int
    totalMillWeightKg: Decimal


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
# `mode`, `keys` being the delivery's roll numbers as roll_code_key() gives them.
@dataclass(frozen=True)
class ReceivedLookup:
    supplierId: int
    mode: RollNumberMode
    keys: Collection[str]


# A confirmed inward matched by something (the same file, the same invoice).
@dataclass(frozen=True)
class InwardMatch:
    id: int
    inwardNo: str
    receivedOn: date


class InwardRepositoryInf(ABC):
    @abstractmethod
    async def add(self, row: Inward) -> Inward: ...

    @abstractmethod
    async def reload(self, row: Inward) -> Inward: ...

    @abstractmethod
    async def byClientRequest(self, clientRequestId: UUID) -> Inward | None: ...

    @abstractmethod
    async def view(self, inwardId: int) -> InwardView | None: ...

    @abstractmethod
    async def pageViews(
        self, filters: InwardFilters, params: PageParams
    ) -> PageResult[InwardView]: ...

    @abstractmethod
    async def latestWithFile(self, sha256: str) -> InwardMatch | None: ...

    @abstractmethod
    async def latestWithInvoice(self, supplierId: int, invoiceNo: str) -> InwardMatch | None: ...


class InwardRollRepositoryInf(ABC):
    @abstractmethod
    async def pageRolls(self, inwardId: int, params: PageParams) -> PageResult[Roll]: ...

    @abstractmethod
    async def addRollsFromDraft(self, source: RollsFromDraft) -> int: ...

    @abstractmethod
    async def addInwardMovements(self, inwardId: int, userId: int) -> int: ...

    @abstractmethod
    async def receivedRollNumbers(self, lookup: ReceivedLookup) -> dict[str, str]: ...


class InwardRepository(BaseRepository[Inward], InwardRepositoryInf):
    model = Inward

    async def byClientRequest(self, clientRequestId: UUID) -> Inward | None:
        statement = select(Inward).where(Inward.clientRequestId == clientRequestId)
        return await self.session.scalar(statement)

    async def view(self, inwardId: int) -> InwardView | None:
        found = (await self.session.execute(viewStatement().where(Inward.id == inwardId))).first()
        return viewOf(found) if found else None

    # Newest first: by receipt date, then by inward number.
    async def pageViews(self, filters: InwardFilters, params: PageParams) -> PageResult[InwardView]:
        conditions = conditionsOf(filters)
        total = await self.session.scalar(
            select(func.count()).select_from(Inward).where(*conditions)
        )
        statement = (
            viewStatement()
            .where(*conditions)
            .order_by(Inward.receivedOn.desc(), Inward.id.desc())
            .limit(params.limit)
            .offset(params.offset)
        )
        rows = await self.session.execute(statement)
        return PageResult(items=[viewOf(row) for row in rows], total=total or 0)

    async def latestWithFile(self, sha256: str) -> InwardMatch | None:
        return await self.latestMatch(Inward.sourceFileSha256 == sha256)

    # Invoice numbers match ignoring case and outer spaces.
    async def latestWithInvoice(self, supplierId: int, invoiceNo: str) -> InwardMatch | None:
        return await self.latestMatch(
            Inward.supplierId == supplierId,
            func.lower(func.btrim(Inward.supplierInvoiceNo)) == invoiceNo.strip().lower(),
        )

    async def latestMatch(self, *conditions: ColumnElement[bool]) -> InwardMatch | None:
        statement = (
            select(Inward.id, Inward.inwardNo, Inward.receivedOn)
            .where(Inward.status == INWARD_STATUS_CONFIRMED, *conditions)
            .order_by(Inward.id.desc())
            .limit(1)
        )
        found = (await self.session.execute(statement)).first()
        return InwardMatch(id=found[0], inwardNo=found[1], receivedOn=found[2]) if found else None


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
        rows = await self.session.execute(union_all(byRollNo(lookup), byMillRollNo(lookup)))
        found: dict[str, str] = {}
        for key, inwardNo in rows:
            found.setdefault(key, inwardNo)
        return found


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


def rollCountOf() -> ScalarSelect[int]:
    return select(func.count(Roll.id)).where(Roll.inwardId == Inward.id).scalar_subquery()


def millWeightOf() -> ScalarSelect[Decimal]:
    return (
        select(func.coalesce(func.sum(Roll.millWeightKg), 0))
        .where(Roll.inwardId == Inward.id)
        .scalar_subquery()
    )


def viewStatement() -> AnySelect:
    return (
        select(Inward, Supplier.name, User.fullName, rollCountOf(), millWeightOf())
        .outerjoin(Supplier, Supplier.id == Inward.supplierId)
        .join(User, User.id == Inward.createdBy)
        .execution_options(populate_existing=True)
    )


def viewOf(row: Any) -> InwardView:
    inward, supplierName, createdByName, rollCount, millKg = row
    return InwardView(
        inward=inward,
        supplierName=supplierName,
        createdByName=createdByName,
        rollCount=rollCount,
        totalMillWeightKg=Decimal(millKg),
    )


# Search matches the inward number or the supplier's invoice number.
def conditionsOf(filters: InwardFilters) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    if filters.search:
        pattern = containsPattern(filters.search.strip())
        conditions.append(
            or_(Inward.inwardNo.ilike(pattern), Inward.supplierInvoiceNo.ilike(pattern))
        )
    if filters.supplierId is not None:
        conditions.append(Inward.supplierId == filters.supplierId)
    return conditions
