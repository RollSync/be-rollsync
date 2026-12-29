# Scans of a stock count: a scan by the phone's id (a retry), whether a roll
# was counted already, a counter's own scans and tallies, and what closing
# needs: the first scan of each roll (with where it went since) and of each
# unknown code.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, and_, distinct, exists, func, select
from sqlalchemy.dialects.postgresql import distinct_on

from app.constants.const_rolls import MovementType
from app.models.model_counts import StockCountLine
from app.models.model_inwards import Roll, RollMovement
from app.models.model_users import User
from app.repositories.base_repository import BaseRepository


# A counter's scan with its roll as it is now (None: unknown code). repeat:
# the roll was scanned before in this count.
@dataclass(frozen=True)
class CountLineRow:
    line: StockCountLine
    roll: Roll | None
    repeat: bool


@dataclass(frozen=True)
class CounterRow:
    userId: int
    fullName: str
    scanned: int


# A counter's recent scans in one count.
@dataclass(frozen=True)
class CounterScans:
    countId: int
    userId: int
    limit: int


# The first scan of a roll: the bay it was counted in, when, the roll's status
# and bay in RollSync now, and when it was last dispatched (if ever).
@dataclass(frozen=True)
class FirstRollScan:
    lineId: int
    rollId: int
    location: str | None
    scannedAt: datetime
    status: str
    rollLocation: str | None
    dispatchedAt: datetime | None


# The first scan of a code RollSync doesn't know.
@dataclass(frozen=True)
class FirstUnknownScan:
    lineId: int
    codeKey: str
    location: str | None


class CountLineRepositoryInf(ABC):
    @abstractmethod
    async def add(self, row: StockCountLine) -> StockCountLine: ...

    @abstractmethod
    async def byClientScan(self, clientScanId: UUID) -> StockCountLine | None: ...

    @abstractmethod
    async def counted(self, countId: int, rollId: int) -> bool: ...

    @abstractmethod
    async def lineRow(self, lineId: int) -> CountLineRow | None: ...

    @abstractmethod
    async def recent(self, query: CounterScans) -> list[CountLineRow]: ...

    @abstractmethod
    async def total(self, countId: int, userId: int | None) -> int: ...

    @abstractmethod
    async def rollsCounted(self, countId: int, userId: int | None) -> int: ...

    @abstractmethod
    async def counters(self, countId: int) -> list[CounterRow]: ...

    @abstractmethod
    async def firstRollScans(self, countId: int) -> list[FirstRollScan]: ...

    @abstractmethod
    async def firstUnknownScans(self, countId: int) -> list[FirstUnknownScan]: ...


class CountLineRepository(BaseRepository[StockCountLine], CountLineRepositoryInf):
    model = StockCountLine

    async def byClientScan(self, clientScanId: UUID) -> StockCountLine | None:
        statement = select(StockCountLine).where(StockCountLine.clientScanId == clientScanId)
        return (await self.session.scalars(statement)).first()

    async def counted(self, countId: int, rollId: int) -> bool:
        statement = select(
            exists().where(StockCountLine.countId == countId, StockCountLine.rollId == rollId)
        )
        return bool(await self.session.scalar(statement))

    async def lineRow(self, lineId: int) -> CountLineRow | None:
        statement = lineSelect().where(StockCountLine.id == lineId)
        found = (await self.session.execute(statement)).first()
        return lineRowOf(found) if found else None

    # Newest first.
    async def recent(self, query: CounterScans) -> list[CountLineRow]:
        statement = (
            lineSelect()
            .where(StockCountLine.countId == query.countId)
            .where(StockCountLine.countedBy == query.userId)
            .order_by(StockCountLine.id.desc())
            .limit(query.limit)
        )
        return [lineRowOf(found) for found in await self.session.execute(statement)]

    # Every scan of the count, or one person's (userId).
    async def total(self, countId: int, userId: int | None) -> int:
        statement = select(func.count()).where(StockCountLine.countId == countId)
        if userId is not None:
            statement = statement.where(StockCountLine.countedBy == userId)
        return await self.session.scalar(statement) or 0

    # Rolls counted (by userId, or by anyone): each roll once however often
    # it was scanned, and each unknown code once.
    async def rollsCounted(self, countId: int, userId: int | None) -> int:
        statement = select(rollsCountedOf()).where(StockCountLine.countId == countId)
        if userId is not None:
            statement = statement.where(StockCountLine.countedBy == userId)
        return await self.session.scalar(statement) or 0

    # Who scanned in the count and how many rolls each, most first.
    async def counters(self, countId: int) -> list[CounterRow]:
        scanned = rollsCountedOf()
        statement = (
            select(User.id, User.fullName, scanned)
            .join(User, User.id == StockCountLine.countedBy)
            .where(StockCountLine.countId == countId)
            .group_by(User.id, User.fullName)
            .order_by(scanned.desc(), User.fullName)
        )
        return [CounterRow(*found) for found in await self.session.execute(statement)]

    async def firstRollScans(self, countId: int) -> list[FirstRollScan]:
        dispatchedAt = (
            select(func.max(RollMovement.at))
            .where(
                RollMovement.rollId == StockCountLine.rollId,
                RollMovement.type == MovementType.DISPATCH,
            )
            .scalar_subquery()
        )
        statement = (
            select(
                StockCountLine.id,
                StockCountLine.rollId,
                StockCountLine.locationScanned,
                StockCountLine.scannedAt,
                Roll.status,
                Roll.locationCode,
                dispatchedAt,
            )
            .join(Roll, Roll.id == StockCountLine.rollId)
            .where(StockCountLine.countId == countId)
            .ext(distinct_on(StockCountLine.rollId))
            .order_by(StockCountLine.rollId, StockCountLine.id)
        )
        return [
            FirstRollScan(lineId, rollId, location, scannedAt, status, rollLocation, dispatchedAt)
            for lineId, rollId, location, scannedAt, status, rollLocation, dispatchedAt in (
                await self.session.execute(statement)
            )
            if rollId is not None
        ]

    async def firstUnknownScans(self, countId: int) -> list[FirstUnknownScan]:
        statement = (
            select(StockCountLine.id, StockCountLine.codeKey, StockCountLine.locationScanned)
            .where(StockCountLine.countId == countId, StockCountLine.rollId.is_(None))
            .ext(distinct_on(StockCountLine.codeKey))
            .order_by(StockCountLine.codeKey, StockCountLine.id)
        )
        return [FirstUnknownScan(*found) for found in await self.session.execute(statement)]


# A scan, its roll, and whether an earlier scan of the count had that roll.
def lineSelect() -> Any:
    earlier = StockCountLine.__table__.alias("earlier")
    repeat = exists().where(
        and_(
            earlier.c.count_id == StockCountLine.countId,
            earlier.c.roll_id == StockCountLine.rollId,
            earlier.c.id < StockCountLine.id,
        )
    )
    return select(StockCountLine, Roll, repeat).outerjoin(Roll, Roll.id == StockCountLine.rollId)


def lineRowOf(found: Any) -> CountLineRow:
    line, roll, repeat = found
    return CountLineRow(line=line, roll=roll, repeat=bool(repeat))


# Each roll once and each unknown code once, over the lines selected.
def rollsCountedOf() -> ColumnElement[int]:
    unknown = func.count(distinct(StockCountLine.codeKey)).filter(StockCountLine.rollId.is_(None))
    return func.count(distinct(StockCountLine.rollId)) + unknown
