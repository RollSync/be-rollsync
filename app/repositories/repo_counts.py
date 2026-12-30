# Stock counts: one count with the people named on it, the list of counts,
# the open count, the bays rolls in stock sit in, and the rolls in stock a
# scope covers (or a recount's own rolls).

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, func, insert, select
from sqlalchemy.orm import aliased

from app.constants.const_counts import COUNT_START_LOCK_KEY, CountResult, CountStatus
from app.constants.const_rolls import ROLL_TAB_STATUSES, RollTab
from app.core.pagination import PageResult
from app.models.model_counts import StockCount, StockCountLine, StockCountResult, StockCountTarget
from app.models.model_inwards import Roll
from app.models.model_users import User
from app.repositories.base_repository import BaseRepository, prefixPattern
from app.repositories.repo_count_lines import rollsCountedOf
from app.schemas.schema_counts import CountPageQuery


# What a count covers: None = any. targetsOf: a recount checks that count's
# own rolls instead.
@dataclass(frozen=True)
class CountScopeKey:
    location: str | None
    film: str | None
    treatment: str | None
    micron: Decimal | None
    widthMm: Decimal | None
    targetsOf: int | None = None


# A roll in stock a count expects to find, where RollSync has it, and its status.
@dataclass(frozen=True)
class ExpectedRoll:
    rollId: int
    locationCode: str | None
    status: str


# A count with the people named on it and the count it rechecks.
@dataclass(frozen=True)
class CountRow:
    count: StockCount
    startedByName: str
    closedByName: str | None
    approvedByName: str | None
    cancelledByName: str | None
    recountOfNo: str | None


# A count as the list shows it. differences: None until it closes.
@dataclass(frozen=True)
class CountListRow:
    count: StockCount
    startedByName: str
    recountOfNo: str | None
    scanned: int
    differences: int | None


class CountRepositoryInf(ABC):
    @abstractmethod
    async def get(self, rowId: int, forUpdate: bool = False) -> StockCount | None: ...

    @abstractmethod
    async def add(self, row: StockCount) -> StockCount: ...

    @abstractmethod
    async def lockShared(self, countId: int) -> StockCount | None: ...

    @abstractmethod
    async def lockStarting(self) -> None: ...

    @abstractmethod
    async def byClientRequest(self, clientRequestId: UUID) -> StockCount | None: ...

    @abstractmethod
    async def openCount(self) -> StockCount | None: ...

    @abstractmethod
    async def row(self, countId: int) -> CountRow | None: ...

    @abstractmethod
    async def pageRows(self, query: CountPageQuery) -> PageResult[CountListRow]: ...

    @abstractmethod
    async def locations(self) -> list[str]: ...

    @abstractmethod
    async def expectedTotal(self, scope: CountScopeKey) -> int: ...

    @abstractmethod
    async def expectedRolls(self, scope: CountScopeKey) -> list[ExpectedRoll]: ...

    @abstractmethod
    async def addTargets(self, countId: int, rollIds: Sequence[int]) -> None: ...


class CountRepository(BaseRepository[StockCount], CountRepositoryInf):
    model = StockCount

    # The count, locked for share: counters scan side by side, and a close or
    # cancel waits for scans in flight (and they for it).
    async def lockShared(self, countId: int) -> StockCount | None:
        statement = (
            select(StockCount)
            .where(StockCount.id == countId)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        return (await self.session.scalars(statement)).first()

    # Starting a count takes turns (one may be open), until the transaction ends.
    async def lockStarting(self) -> None:
        await self.session.execute(select(func.pg_advisory_xact_lock(COUNT_START_LOCK_KEY)))

    async def byClientRequest(self, clientRequestId: UUID) -> StockCount | None:
        statement = select(StockCount).where(StockCount.clientRequestId == clientRequestId)
        return (await self.session.scalars(statement)).first()

    async def openCount(self) -> StockCount | None:
        statement = select(StockCount).where(StockCount.status == CountStatus.OPEN)
        return (await self.session.scalars(statement)).first()

    async def row(self, countId: int) -> CountRow | None:
        starter, closer, approver, canceller = (aliased(User) for _ in range(4))
        original = aliased(StockCount)
        statement = (
            select(
                StockCount,
                starter.fullName,
                closer.fullName,
                approver.fullName,
                canceller.fullName,
                original.countNo,
            )
            .join(starter, starter.id == StockCount.startedBy)
            .outerjoin(closer, closer.id == StockCount.closedBy)
            .outerjoin(approver, approver.id == StockCount.approvedBy)
            .outerjoin(canceller, canceller.id == StockCount.cancelledBy)
            .outerjoin(original, original.id == StockCount.recountOfId)
            .where(StockCount.id == countId)
            .execution_options(populate_existing=True)
        )
        found = (await self.session.execute(statement)).first()
        return CountRow(*found) if found else None

    # Newest first.
    async def pageRows(self, query: CountPageQuery) -> PageResult[CountListRow]:
        conditions = [] if query.status is None else [StockCount.status == query.status]
        total = await self.session.scalar(
            select(func.count()).select_from(StockCount).where(*conditions)
        )
        starter = aliased(User)
        original = aliased(StockCount)
        scans = (
            select(StockCountLine.countId.label("countId"), rollsCountedOf().label("scanned"))
            .group_by(StockCountLine.countId)
            .subquery()
        )
        differences = (
            select(StockCountResult.countId.label("countId"), func.count().label("differences"))
            .where(StockCountResult.result != CountResult.MATCHED)
            .group_by(StockCountResult.countId)
            .subquery()
        )
        statement = (
            select(
                StockCount,
                starter.fullName,
                original.countNo,
                scans.c.scanned,
                differences.c.differences,
            )
            .join(starter, starter.id == StockCount.startedBy)
            .outerjoin(original, original.id == StockCount.recountOfId)
            .outerjoin(scans, scans.c.countId == StockCount.id)
            .outerjoin(differences, differences.c.countId == StockCount.id)
            .where(*conditions)
            .order_by(StockCount.startedAt.desc(), StockCount.id.desc())
            .limit(query.params.limit)
            .offset(query.params.offset)
        )
        rows = [listRowOf(found) for found in await self.session.execute(statement)]
        return PageResult(items=rows, total=total or 0)

    # The bays rolls in stock sit in, in order.
    async def locations(self) -> list[str]:
        statement = (
            select(Roll.locationCode)
            .where(Roll.locationCode.is_not(None), inStock())
            .distinct()
            .order_by(Roll.locationCode)
        )
        return [location for location in await self.session.scalars(statement) if location]

    async def expectedTotal(self, scope: CountScopeKey) -> int:
        statement = select(func.count()).select_from(Roll).where(*scopeConditions(scope))
        return await self.session.scalar(statement) or 0

    async def expectedRolls(self, scope: CountScopeKey) -> list[ExpectedRoll]:
        statement = select(Roll.id, Roll.locationCode, Roll.status).where(*scopeConditions(scope))
        return [ExpectedRoll(*found) for found in await self.session.execute(statement)]

    async def addTargets(self, countId: int, rollIds: Sequence[int]) -> None:
        rows = [{"count_id": countId, "roll_id": rollId} for rollId in rollIds]
        await self.session.execute(insert(StockCountTarget).values(rows))


def listRowOf(found: Any) -> CountListRow:
    count, startedBy, recountOfNo, scanned, differences = found
    closed = count.closedAt is not None
    return CountListRow(
        count=count,
        startedByName=startedBy,
        recountOfNo=recountOfNo,
        scanned=scanned or 0,
        differences=(differences or 0) if closed else None,
    )


def inStock() -> ColumnElement[bool]:
    return Roll.status.in_(ROLL_TAB_STATUSES[RollTab.IN_STOCK])


# Rolls in stock in the scope: the bay code starts with the location (case
# ignored), the spec matches what is given; a recount's own rolls instead.
def scopeConditions(scope: CountScopeKey) -> list[ColumnElement[bool]]:
    conditions = [inStock()]
    if scope.targetsOf is not None:
        targets = select(StockCountTarget.rollId).where(StockCountTarget.countId == scope.targetsOf)
        return [*conditions, Roll.id.in_(targets)]
    if scope.location:
        conditions.append(Roll.locationCode.ilike(prefixPattern(scope.location)))
    if scope.film:
        conditions.append(Roll.film == scope.film)
    if scope.treatment:
        conditions.append(Roll.treatment == scope.treatment)
    if scope.micron is not None:
        conditions.append(Roll.micron == scope.micron)
    if scope.widthMm is not None:
        conditions.append(Roll.widthMm == scope.widthMm)
    return conditions
