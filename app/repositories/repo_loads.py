# Loading lists: one list with the names it shows, the list of lists with
# their tab counts, the holds a list can start from, the rolls the office
# planned onto a list, and the open lists nobody touched for a while.

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, and_, exists, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import aliased

from app.constants.const_holds import HoldStatus
from app.constants.const_loads import (
    ACTIVE_LOAD_STATUSES,
    LOAD_TAB_STATUSES,
    LoadStatus,
    LoadTab,
    ScanReason,
)
from app.core.pagination import PageResult
from app.models.model_dispatch import Dispatch
from app.models.model_holds import Hold, HoldItem
from app.models.model_inwards import Roll
from app.models.model_loads import DispatchLoad, DispatchLoadRoll, DispatchLoadScan
from app.models.model_masters import Customer
from app.models.model_users import User
from app.repositories.base_repository import BaseRepository, containsPattern
from app.schemas.schema_loads import LoadPageQuery


# A list with its customer, hold, dispatch and the people named on it.
@dataclass(frozen=True)
class LoadRow:
    load: DispatchLoad
    customerName: str
    customerCity: str | None
    holdNo: str | None
    holdExpiresAt: datetime | None
    openedByName: str
    loadedByName: str | None
    finalizedByName: str | None
    abandonedByName: str | None
    dispatchId: int | None
    dispatchNo: str | None


# A list as the list of lists shows it, with its scans on the truck counted.
@dataclass(frozen=True)
class LoadListRow:
    load: DispatchLoad
    customerName: str
    holdNo: str | None
    holdExpiresAt: datetime | None
    openedByName: str
    loaded: int
    swaps: int
    dispatchId: int | None
    dispatchNo: str | None


# An active hold no list is loading, with its rolls and their mill weight.
@dataclass(frozen=True)
class ReadyHoldRow:
    hold: Hold
    customerName: str
    rollCount: int
    weightKg: Decimal


# Rolls to plan onto a list, by whom.
@dataclass(frozen=True)
class LoadPlan:
    loadId: int
    rollIds: Sequence[int]
    userId: int


# A roll to take off a list's plan, and when.
@dataclass(frozen=True)
class PlanRemoval:
    loadId: int
    rollId: int
    at: datetime


class LoadRepositoryInf(ABC):
    @abstractmethod
    async def get(self, rowId: int, forUpdate: bool = False) -> DispatchLoad | None: ...

    @abstractmethod
    async def add(self, row: DispatchLoad) -> DispatchLoad: ...

    @abstractmethod
    async def reload(self, row: DispatchLoad) -> DispatchLoad: ...

    @abstractmethod
    async def byClientRequest(self, clientRequestId: UUID) -> DispatchLoad | None: ...

    @abstractmethod
    async def activeForHold(self, holdId: int) -> DispatchLoad | None: ...

    @abstractmethod
    async def row(self, loadId: int) -> LoadRow | None: ...

    @abstractmethod
    async def pageRows(self, query: LoadPageQuery) -> PageResult[LoadListRow]: ...

    @abstractmethod
    async def tabCounts(self, search: str | None) -> dict[LoadTab, int]: ...

    @abstractmethod
    async def readyHolds(self, search: str | None, limit: int) -> list[ReadyHoldRow]: ...

    @abstractmethod
    async def plannedIds(self, loadId: int) -> list[int]: ...

    @abstractmethod
    async def plan(self, plan: LoadPlan) -> None: ...

    @abstractmethod
    async def unplan(self, removal: PlanRemoval) -> int: ...

    @abstractmethod
    async def idleIds(self, before: datetime, limit: int) -> list[int]: ...


class LoadRepository(BaseRepository[DispatchLoad], LoadRepositoryInf):
    model = DispatchLoad

    async def byClientRequest(self, clientRequestId: UUID) -> DispatchLoad | None:
        statement = select(DispatchLoad).where(DispatchLoad.clientRequestId == clientRequestId)
        return (await self.session.scalars(statement)).first()

    async def activeForHold(self, holdId: int) -> DispatchLoad | None:
        statement = select(DispatchLoad).where(
            DispatchLoad.holdId == holdId, DispatchLoad.status.in_(ACTIVE_LOAD_STATUSES)
        )
        return (await self.session.scalars(statement)).first()

    async def row(self, loadId: int) -> LoadRow | None:
        loader, finalizer, abandoner = aliased(User), aliased(User), aliased(User)
        statement = (
            headSelect()
            .add_columns(
                Customer.city,
                loader.fullName,
                finalizer.fullName,
                abandoner.fullName,
            )
            .outerjoin(loader, loader.id == DispatchLoad.loadedBy)
            .outerjoin(finalizer, finalizer.id == DispatchLoad.finalizedBy)
            .outerjoin(abandoner, abandoner.id == DispatchLoad.abandonedBy)
            .where(DispatchLoad.id == loadId)
            .execution_options(populate_existing=True)
        )
        found = (await self.session.execute(statement)).first()
        if found is None:
            return None
        load, customer, holdNo, expiresAt, openedBy, dispatchId, dispatchNo = found[:7]
        city, loadedBy, finalizedBy, abandonedBy = found[7:]
        return LoadRow(
            load=load,
            customerName=customer,
            customerCity=city,
            holdNo=holdNo,
            holdExpiresAt=expiresAt,
            openedByName=openedBy,
            loadedByName=loadedBy,
            finalizedByName=finalizedBy,
            abandonedByName=abandonedBy,
            dispatchId=dispatchId,
            dispatchNo=dispatchNo,
        )

    # Newest first.
    async def pageRows(self, query: LoadPageQuery) -> PageResult[LoadListRow]:
        conditions = [*searchConditions(query.filters.search), tabCondition(query.filters.tab)]
        total = await self.session.scalar(
            select(func.count())
            .select_from(DispatchLoad)
            .join(Customer, Customer.id == DispatchLoad.customerId)
            .outerjoin(Hold, Hold.id == DispatchLoad.holdId)
            .where(*conditions)
        )
        tally = scanTally()
        statement = (
            headSelect()
            .add_columns(tally.c.loaded, tally.c.swaps)
            .outerjoin(tally, tally.c.loadId == DispatchLoad.id)
            .where(*conditions)
            .order_by(DispatchLoad.openedAt.desc(), DispatchLoad.id.desc())
            .limit(query.params.limit)
            .offset(query.params.offset)
        )
        rows = [listRowOf(found) for found in await self.session.execute(statement)]
        return PageResult(items=rows, total=total or 0)

    async def tabCounts(self, search: str | None) -> dict[LoadTab, int]:
        statement = (
            select(*(func.count().filter(tabCondition(tab)).label(tab.value) for tab in LoadTab))
            .select_from(DispatchLoad)
            .join(Customer, Customer.id == DispatchLoad.customerId)
            .outerjoin(Hold, Hold.id == DispatchLoad.holdId)
            .where(*searchConditions(search))
        )
        found = (await self.session.execute(statement)).one()
        return {tab: found[index] for index, tab in enumerate(LoadTab)}

    # Soonest ending first (holds with no end last), matching the hold number
    # or customer.
    async def readyHolds(self, search: str | None, limit: int) -> list[ReadyHoldRow]:
        loading = exists(
            select(DispatchLoad.id).where(
                DispatchLoad.holdId == Hold.id, DispatchLoad.status.in_(ACTIVE_LOAD_STATUSES)
            )
        )
        statement = (
            select(
                Hold,
                Customer.name,
                func.count(HoldItem.rollId),
                func.coalesce(func.sum(Roll.millWeightKg), 0),
            )
            .join(Customer, Customer.id == Hold.customerId)
            .join(HoldItem, and_(HoldItem.holdId == Hold.id, HoldItem.releasedAt.is_(None)))
            .join(Roll, Roll.id == HoldItem.rollId)
            .where(Hold.status == HoldStatus.ACTIVE, ~loading)
            .group_by(Hold.id, Customer.name)
            .order_by(Hold.expiresAt.asc().nulls_last(), Hold.id)
            .limit(limit)
        )
        if search:
            pattern = containsPattern(search)
            statement = statement.where(
                or_(Hold.holdNo.ilike(pattern), Customer.name.ilike(pattern))
            )
        return [ReadyHoldRow(*found) for found in await self.session.execute(statement)]

    # The rolls planned onto the list and not taken off the plan.
    async def plannedIds(self, loadId: int) -> list[int]:
        statement = (
            select(DispatchLoadRoll.rollId)
            .where(DispatchLoadRoll.loadId == loadId, DispatchLoadRoll.removedAt.is_(None))
            .order_by(DispatchLoadRoll.rollId)
        )
        return list(await self.session.scalars(statement))

    # A roll taken off the plan before comes back onto it.
    async def plan(self, plan: LoadPlan) -> None:
        statement = insert(DispatchLoadRoll).values(
            [
                {"load_id": plan.loadId, "roll_id": rollId, "added_by": plan.userId}
                for rollId in plan.rollIds
            ]
        )
        statement = statement.on_conflict_do_update(
            index_elements=["load_id", "roll_id"],
            set_={"removed_at": None, "added_by": plan.userId, "added_at": func.now()},
        )
        await self.session.execute(statement)

    # Returns 1 when the roll was on the plan, else 0.
    async def unplan(self, removal: PlanRemoval) -> int:
        key = (removal.loadId, removal.rollId)
        row = await self.session.get(DispatchLoadRoll, key, with_for_update=True)
        if row is None or row.removedAt is not None:
            return 0
        row.removedAt = removal.at
        await self.session.flush()
        return 1

    # Open lists with no scan or edit since before, oldest first, locked;
    # lists another worker holds are skipped.
    async def idleIds(self, before: datetime, limit: int) -> list[int]:
        statement = (
            select(DispatchLoad.id)
            .where(DispatchLoad.status == LoadStatus.OPEN, DispatchLoad.lastActivityAt < before)
            .order_by(DispatchLoad.lastActivityAt)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return list(await self.session.scalars(statement))


def headSelect() -> Any:
    opener = aliased(User)
    return (
        select(
            DispatchLoad,
            Customer.name,
            Hold.holdNo,
            Hold.expiresAt,
            opener.fullName,
            Dispatch.id,
            Dispatch.dispatchNo,
        )
        .join(Customer, Customer.id == DispatchLoad.customerId)
        .join(opener, opener.id == DispatchLoad.openedBy)
        .outerjoin(Hold, Hold.id == DispatchLoad.holdId)
        .outerjoin(Dispatch, Dispatch.loadId == DispatchLoad.id)
    )


# Per list: rolls on the truck (not taken off), and how many of them are swaps.
def scanTally() -> Any:
    live = DispatchLoadScan.onLoad.is_(True) & DispatchLoadScan.removedAt.is_(None)
    return (
        select(
            DispatchLoadScan.loadId.label("loadId"),
            func.count().filter(live).label("loaded"),
            func.count().filter(live & (DispatchLoadScan.reason == ScanReason.SWAP)).label("swaps"),
        )
        .group_by(DispatchLoadScan.loadId)
        .subquery()
    )


def listRowOf(found: Any) -> LoadListRow:
    load, customer, holdNo, expiresAt, openedBy, dispatchId, dispatchNo, loaded, swaps = found
    return LoadListRow(
        load=load,
        customerName=customer,
        holdNo=holdNo,
        holdExpiresAt=expiresAt,
        openedByName=openedBy,
        loaded=loaded or 0,
        swaps=swaps or 0,
        dispatchId=dispatchId,
        dispatchNo=dispatchNo,
    )


def tabCondition(tab: LoadTab) -> ColumnElement[bool]:
    return DispatchLoad.status.in_(LOAD_TAB_STATUSES[tab])


# The list number, hold number or customer contains the search.
def searchConditions(search: str | None) -> list[ColumnElement[bool]]:
    if not search:
        return []
    pattern = containsPattern(search)
    return [
        or_(
            DispatchLoad.loadNo.ilike(pattern),
            Hold.holdNo.ilike(pattern),
            Customer.name.ilike(pattern),
        )
    ]
