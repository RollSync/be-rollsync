# The variance of a closed stock check: its rows with each roll as it is now
# (its hold, the dispatch it went out on), who counted it and who decided its
# fix; the totals per result; and the rows an approval or a recount works on.

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, and_, func, select
from sqlalchemy.orm import aliased

from app.constants.const_counts import CountResult, CountResultFilter
from app.core.pagination import PageParams, PageResult
from app.models.model_counts import StockCountLine, StockCountResult
from app.models.model_dispatch import Dispatch, DispatchItem
from app.models.model_inwards import Roll
from app.models.model_users import User
from app.repositories.base_repository import BaseRepository
from app.repositories.repo_rolls import RollHoldRow, holdOf, withHold


# Which rows of which count, a page at a time.
@dataclass(frozen=True)
class ResultSlice:
    countId: int
    result: CountResultFilter
    params: PageParams


# The dispatch a roll is out on now.
@dataclass(frozen=True)
class ResultDispatch:
    dispatchId: int
    dispatchNo: str
    at: datetime


# A variance row with its roll now (None: an unknown code) and the people on it.
@dataclass(frozen=True)
class ResultRow:
    result: StockCountResult
    roll: Roll | None
    countedById: int | None
    countedByName: str | None
    scannedAt: datetime | None
    decidedByName: str | None
    hold: RollHoldRow | None
    dispatch: ResultDispatch | None


class CountResultRepositoryInf(ABC):
    @abstractmethod
    async def addMany(self, rows: Sequence[StockCountResult]) -> None: ...

    @abstractmethod
    async def totals(self, countId: int) -> dict[CountResult, int]: ...

    @abstractmethod
    async def pageRows(self, query: ResultSlice) -> PageResult[ResultRow]: ...

    @abstractmethod
    async def toDecide(self, countId: int) -> list[StockCountResult]: ...

    @abstractmethod
    async def ofIds(self, countId: int, resultIds: Sequence[int]) -> list[StockCountResult]: ...


class CountResultRepository(BaseRepository[StockCountResult], CountResultRepositoryInf):
    model = StockCountResult

    async def addMany(self, rows: Sequence[StockCountResult]) -> None:
        self.session.add_all(rows)
        await self.session.flush()

    async def totals(self, countId: int) -> dict[CountResult, int]:
        statement = (
            select(StockCountResult.result, func.count())
            .where(StockCountResult.countId == countId)
            .group_by(StockCountResult.result)
        )
        found = {result: total for result, total in await self.session.execute(statement)}
        return {result: found.get(result, 0) for result in CountResult}

    # In result order, then roll number (unknown codes last).
    async def pageRows(self, query: ResultSlice) -> PageResult[ResultRow]:
        conditions = sliceConditions(query)
        total = await self.session.scalar(
            select(func.count()).select_from(StockCountResult).where(*conditions)
        )
        counter, decider = aliased(User), aliased(User)
        statement = (
            withHold(
                select(
                    StockCountResult,
                    Roll,
                    StockCountLine.countedBy,
                    counter.fullName,
                    StockCountLine.scannedAt,
                    decider.fullName,
                    Dispatch.id,
                    Dispatch.dispatchNo,
                    Dispatch.createdAt,
                ).outerjoin(Roll, Roll.id == StockCountResult.rollId)
            )
            .outerjoin(StockCountLine, StockCountLine.id == StockCountResult.firstScanId)
            .outerjoin(counter, counter.id == StockCountLine.countedBy)
            .outerjoin(decider, decider.id == StockCountResult.decidedBy)
            .outerjoin(
                DispatchItem,
                and_(DispatchItem.rollId == Roll.id, DispatchItem.isCancelled.is_(False)),
            )
            .outerjoin(Dispatch, Dispatch.id == DispatchItem.dispatchId)
            .where(*conditions)
            .order_by(
                StockCountResult.result,
                Roll.rollNoKey.asc().nulls_last(),
                StockCountResult.codeKey,
                StockCountResult.id,
            )
            .limit(query.params.limit)
            .offset(query.params.offset)
        )
        rows = [resultRowOf(found) for found in await self.session.execute(statement)]
        return PageResult(items=rows, total=total or 0)

    # The rows that take a fix (not matched, not gone during the count).
    async def toDecide(self, countId: int) -> list[StockCountResult]:
        statement = (
            select(StockCountResult)
            .where(
                StockCountResult.countId == countId,
                StockCountResult.result.in_(DECIDED_RESULTS),
            )
            .order_by(StockCountResult.id)
        )
        return list(await self.session.scalars(statement))

    async def ofIds(self, countId: int, resultIds: Sequence[int]) -> list[StockCountResult]:
        statement = select(StockCountResult).where(
            StockCountResult.countId == countId, StockCountResult.id.in_(resultIds)
        )
        return list(await self.session.scalars(statement))


# Results an admin decides.
DECIDED_RESULTS = (CountResult.MISSING, CountResult.WRONG_LOCATION, CountResult.UNEXPECTED)


def sliceConditions(query: ResultSlice) -> list[ColumnElement[bool]]:
    conditions = [StockCountResult.countId == query.countId]
    if query.result == CountResultFilter.DIFFERENCES:
        conditions.append(StockCountResult.result != CountResult.MATCHED)
    else:
        conditions.append(StockCountResult.result == query.result.value)
    return conditions


def resultRowOf(found: Any) -> ResultRow:
    result, roll, countedById, countedBy, scannedAt, decidedBy = found[:6]
    dispatchId, dispatchNo, dispatchedAt = found[6:9]
    dispatch = (
        ResultDispatch(dispatchId, dispatchNo, dispatchedAt) if dispatchId is not None else None
    )
    return ResultRow(
        result=result,
        roll=roll,
        countedById=countedById,
        countedByName=countedBy,
        scannedAt=scannedAt,
        decidedByName=decidedBy,
        hold=holdOf(found[9:]),
        dispatch=dispatch,
    )
