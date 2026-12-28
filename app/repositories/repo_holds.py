# Holds as the Holds screen and the hold changes read them: the filtered list
# with its counts and totals, the filter dropdowns, one hold with the people
# named on it, its open items, the rolls that left it, and the holds the
# expiry job works on. Filters are built once here (holdConditions).

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, and_, exists, func, or_, select, true, union, update
from sqlalchemy.orm import aliased

from app.constants.const_holds import HoldItemRelease, HoldSort, HoldStatus, HoldTab
from app.constants.const_notify import ALERT_OPEN, HOLD_SUBJECT_PREFIX, KIND_HOLD_EXPIRING
from app.constants.const_rolls import MovementType, SortOrder
from app.models.model_holds import Hold, HoldItem
from app.models.model_inwards import Roll, RollMovement
from app.models.model_masters import Customer
from app.models.model_notify import Alert
from app.models.model_users import User
from app.repositories.base_repository import AnySelect, BaseRepository, containsPattern
from app.schemas.schema_holds import HoldFilters, HoldOrder, HoldPageQuery


# What the counts and dropdowns are worked out against: the filters, and
# when today ends in the business time zone (for the Ending today tab).
@dataclass(frozen=True)
class HoldScope:
    filters: HoldFilters
    endOfToday: datetime


# A hold with the names the list and details show. rollCount and totalKg: the
# rolls held now, or for a closed hold every roll it held.
@dataclass(frozen=True)
class HoldRow:
    hold: Hold
    customerName: str
    customerCity: str | None
    createdByName: str
    expiryChangedByName: str | None
    rollCount: int
    totalKg: Decimal


@dataclass(frozen=True)
class HoldCounts:
    active: int
    endingToday: int
    closed: int


@dataclass(frozen=True)
class HeldTotal:
    rolls: int
    kg: Decimal


@dataclass(frozen=True)
class HoldFacets:
    customers: list[tuple[int, str]]
    creators: list[tuple[int, str]]


# A roll that left a hold, with who released it (None = the system).
@dataclass(frozen=True)
class ReleaseRow:
    movement: RollMovement
    rollNo: str
    userName: str | None


# The open hold a roll is in, named for a refusal.
@dataclass(frozen=True)
class HolderRow:
    rollId: int
    holdId: int
    holdNo: str
    customerName: str


# Open items of one hold to close, why, and when.
@dataclass(frozen=True)
class ItemRelease:
    holdId: int
    rollIds: tuple[int, ...]
    reason: HoldItemRelease
    at: datetime


class HoldRepositoryInf(ABC):
    @abstractmethod
    async def get(self, rowId: int, forUpdate: bool = False) -> Hold | None: ...

    @abstractmethod
    async def reload(self, row: Hold) -> Hold: ...

    @abstractmethod
    async def add(self, row: Hold) -> Hold: ...

    @abstractmethod
    async def byClientRequest(self, clientRequestId: UUID) -> Hold | None: ...

    @abstractmethod
    async def counts(self, scope: HoldScope) -> HoldCounts: ...

    @abstractmethod
    async def heldTotal(self, scope: HoldScope) -> HeldTotal: ...

    @abstractmethod
    async def pageRows(self, query: HoldPageQuery, endOfToday: datetime) -> list[HoldRow]: ...

    @abstractmethod
    async def facets(self, scope: HoldScope, limit: int) -> HoldFacets: ...

    @abstractmethod
    async def row(self, holdId: int) -> HoldRow | None: ...

    @abstractmethod
    async def openRollIds(self, holdId: int) -> list[int]: ...

    @abstractmethod
    async def releases(self, holdId: int, limit: int) -> list[ReleaseRow]: ...

    @abstractmethod
    async def holders(self, rollIds: Sequence[int]) -> dict[int, HolderRow]: ...

    @abstractmethod
    async def addItems(self, holdId: int, rollIds: Sequence[int]) -> None: ...

    @abstractmethod
    async def releaseItems(self, release: ItemRelease) -> None: ...

    @abstractmethod
    async def dueIds(self, now: datetime, limit: int) -> list[int]: ...

    @abstractmethod
    async def dueHoldingIds(self, rollIds: Sequence[int], now: datetime) -> list[int]: ...

    @abstractmethod
    async def endingUnwarned(self, start: datetime, end: datetime, limit: int) -> list[HoldRow]: ...


class HoldRepository(BaseRepository[Hold], HoldRepositoryInf):
    model = Hold

    async def add(self, row: Hold) -> Hold:
        self.session.add(row)
        await self.session.flush()
        return await self.reload(row)

    async def byClientRequest(self, clientRequestId: UUID) -> Hold | None:
        statement = select(Hold).where(Hold.clientRequestId == clientRequestId)
        return await self.session.scalar(statement)

    # Holds per tab under every filter but the tab, in one pass.
    async def counts(self, scope: HoldScope) -> HoldCounts:
        filters = scope.filters
        active = Hold.status == HoldStatus.ACTIVE
        statement = (
            select(
                func.count().filter(active),
                func.count().filter(and_(active, endsBefore(scope.endOfToday))),
                func.count().filter(Hold.status == HoldStatus.CLOSED),
            )
            .select_from(Hold)
            .join(Customer, Customer.id == Hold.customerId)
            .where(*holdConditions(filters))
        )
        activeCount, endingToday, closed = (await self.session.execute(statement)).one()
        return HoldCounts(active=activeCount, endingToday=endingToday, closed=closed)

    # The rolls (and kg) still held by the holds of the tab that match the
    # filters (none on the closed tab).
    async def heldTotal(self, scope: HoldScope) -> HeldTotal:
        statement = (
            select(func.count(), func.coalesce(func.sum(Roll.millWeightKg), 0))
            .select_from(Hold)
            .join(Customer, Customer.id == Hold.customerId)
            .join(HoldItem, and_(HoldItem.holdId == Hold.id, HoldItem.releasedAt.is_(None)))
            .join(Roll, Roll.id == HoldItem.rollId)
            .where(*tabConditions(scope), *holdConditions(scope.filters))
        )
        rolls, kg = (await self.session.execute(statement)).one()
        return HeldTotal(rolls=rolls, kg=kg)

    async def pageRows(self, query: HoldPageQuery, endOfToday: datetime) -> list[HoldRow]:
        scope = HoldScope(filters=query.filters, endOfToday=endOfToday)
        statement = (
            rowSelect()
            .where(*tabConditions(scope), *holdConditions(query.filters))
            .order_by(*orderOf(query.order))
            .limit(query.params.limit)
            .offset(query.params.offset)
        )
        return [rowOf(found) for found in await self.session.execute(statement)]

    # Each dropdown follows every filter but its own, plus the chosen values.
    async def facets(self, scope: HoldScope, limit: int) -> HoldFacets:
        filters = scope.filters
        customers = await self.facet(
            FacetQuery(Customer.id, Customer.name, filters.customerIds, limit),
            replace(scope, filters=replace(filters, customerIds=())),
        )
        creators = await self.facet(
            FacetQuery(User.id, User.fullName, filters.createdByIds, limit),
            replace(scope, filters=replace(filters, createdByIds=())),
        )
        return HoldFacets(customers=customers, creators=creators)

    async def facet(self, facet: "FacetQuery", scope: HoldScope) -> list[tuple[int, str]]:
        matching = (
            select(facet.idColumn, facet.nameColumn)
            .select_from(Hold)
            .join(Customer, Customer.id == Hold.customerId)
            .join(User, User.id == Hold.createdBy)
            .where(*tabConditions(scope), *holdConditions(scope.filters))
        )
        chosen = select(facet.idColumn, facet.nameColumn).where(facet.idColumn.in_(facet.chosen))
        statement = union(matching, chosen).subquery()
        ordered = select(statement).order_by(statement.c[1], statement.c[0]).limit(facet.limit)
        return [(rowId, name) for rowId, name in await self.session.execute(ordered)]

    async def row(self, holdId: int) -> HoldRow | None:
        statement = rowSelect().where(Hold.id == holdId).execution_options(populate_existing=True)
        found = (await self.session.execute(statement)).first()
        return rowOf(found) if found else None

    # The rolls in the hold now, in id order (the order they are locked in).
    async def openRollIds(self, holdId: int) -> list[int]:
        statement = (
            select(HoldItem.rollId)
            .where(HoldItem.holdId == holdId, HoldItem.releasedAt.is_(None))
            .order_by(HoldItem.rollId)
        )
        return list(await self.session.scalars(statement))

    # Releases and expiries of the hold's rolls, newest first.
    async def releases(self, holdId: int, limit: int) -> list[ReleaseRow]:
        statement = (
            select(RollMovement, Roll.rollNo, User.fullName)
            .join(Roll, Roll.id == RollMovement.rollId)
            .outerjoin(User, User.id == RollMovement.userId)
            .where(
                RollMovement.holdId == holdId,
                RollMovement.type.in_([MovementType.RELEASE, MovementType.EXPIRE]),
            )
            .order_by(RollMovement.at.desc(), RollMovement.id.desc())
            .limit(limit)
        )
        return [ReleaseRow(*found) for found in await self.session.execute(statement)]

    # roll id -> the open hold it is in, for the rolls that are in one.
    async def holders(self, rollIds: Sequence[int]) -> dict[int, HolderRow]:
        statement = (
            select(HoldItem.rollId, Hold.id, Hold.holdNo, Customer.name)
            .join(Hold, Hold.id == HoldItem.holdId)
            .join(Customer, Customer.id == Hold.customerId)
            .where(HoldItem.rollId.in_(rollIds), HoldItem.releasedAt.is_(None))
        )
        rows = await self.session.execute(statement)
        return {found[0]: HolderRow(*found) for found in rows}

    async def addItems(self, holdId: int, rollIds: Sequence[int]) -> None:
        self.session.add_all(HoldItem(holdId=holdId, rollId=rollId) for rollId in rollIds)
        await self.session.flush()

    async def releaseItems(self, release: ItemRelease) -> None:
        statement = (
            update(HoldItem)
            .where(
                HoldItem.holdId == release.holdId,
                HoldItem.rollId.in_(release.rollIds),
                HoldItem.releasedAt.is_(None),
            )
            .values(releasedAt=release.at, releaseReason=release.reason.value)
        )
        await self.session.execute(statement)

    # Active holds past their expiry, oldest first; holds another worker is
    # expiring are skipped.
    async def dueIds(self, now: datetime, limit: int) -> list[int]:
        statement = (
            select(Hold.id)
            .where(Hold.status == HoldStatus.ACTIVE, Hold.expiresAt <= now)
            .order_by(Hold.expiresAt, Hold.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return list(await self.session.scalars(statement))

    # Active holds past their expiry that hold any of these rolls.
    async def dueHoldingIds(self, rollIds: Sequence[int], now: datetime) -> list[int]:
        statement = (
            select(Hold.id)
            .join(HoldItem, and_(HoldItem.holdId == Hold.id, HoldItem.releasedAt.is_(None)))
            .where(
                HoldItem.rollId.in_(rollIds),
                Hold.status == HoldStatus.ACTIVE,
                Hold.expiresAt <= now,
            )
            .distinct()
            .order_by(Hold.id)
        )
        return list(await self.session.scalars(statement))

    # Active holds ending after start and at or before end that have no open
    # ending-soon alert yet, soonest first.
    async def endingUnwarned(self, start: datetime, end: datetime, limit: int) -> list[HoldRow]:
        warned = exists(
            select(Alert.id).where(
                Alert.kind == KIND_HOLD_EXPIRING,
                Alert.state == ALERT_OPEN,
                Alert.subjectKey == func.concat(HOLD_SUBJECT_PREFIX, Hold.id),
            )
        )
        statement = (
            rowSelect()
            .where(
                Hold.status == HoldStatus.ACTIVE,
                Hold.expiresAt > start,
                Hold.expiresAt <= end,
                ~warned,
            )
            .order_by(Hold.expiresAt, Hold.id)
            .limit(limit)
        )
        return [rowOf(found) for found in await self.session.execute(statement)]


# One dropdown: its id and name columns, the values already chosen, and how
# many values it lists.
@dataclass(frozen=True)
class FacetQuery:
    idColumn: Any
    nameColumn: Any
    chosen: tuple[int, ...]
    limit: int


# The tab's conditions; Ending today is active holds ending before today ends.
def tabConditions(scope: HoldScope) -> list[ColumnElement[bool]]:
    tab = scope.filters.tab
    if tab == HoldTab.CLOSED:
        return [Hold.status == HoldStatus.CLOSED]
    conditions = [Hold.status == HoldStatus.ACTIVE]
    if tab == HoldTab.ENDING_TODAY:
        conditions.append(endsBefore(scope.endOfToday))
    return conditions


def endsBefore(moment: datetime) -> ColumnElement[bool]:
    return and_(Hold.expiresAt.is_not(None), Hold.expiresAt < moment)


# Every filter but the tab. Search matches the hold number or the customer's
# name anywhere, ignoring case.
def holdConditions(filters: HoldFilters) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    if filters.search:
        pattern = containsPattern(filters.search)
        conditions.append(or_(Hold.holdNo.ilike(pattern), Customer.name.ilike(pattern)))
    if filters.customerIds:
        conditions.append(Hold.customerId.in_(filters.customerIds))
    if filters.createdByIds:
        conditions.append(Hold.createdBy.in_(filters.createdByIds))
    conditions.extend(targetConditions(filters.targetFrom, filters.targetTo))
    return conditions


def targetConditions(start: date | None, end: date | None) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    if start is not None:
        conditions.append(Hold.targetDispatchDate >= start)
    if end is not None:
        conditions.append(Hold.targetDispatchDate <= end)
    return conditions


SORT_COLUMNS: dict[HoldSort, Any] = {
    HoldSort.EXPIRES_AT: Hold.expiresAt,
    HoldSort.CREATED_AT: Hold.createdAt,
}


# The sort column (holds without expiry last), then the id the same way.
def orderOf(order: HoldOrder) -> list[Any]:
    column = SORT_COLUMNS[order.sort]
    if order.order == SortOrder.DESC:
        return [column.desc().nulls_last(), Hold.id.desc()]
    return [column.asc().nulls_last(), Hold.id.asc()]


# A hold with its names and its rolls' count and kg (a lateral join, so only
# the page's holds are summed).
def rowSelect() -> AnySelect:
    creator = aliased(User)
    changer = aliased(User)
    counted = or_(HoldItem.releasedAt.is_(None), Hold.status == HoldStatus.CLOSED)
    stats = (
        select(
            func.count().label("rolls"),
            func.coalesce(func.sum(Roll.millWeightKg), 0).label("kg"),
        )
        .select_from(HoldItem)
        .join(Roll, Roll.id == HoldItem.rollId)
        .where(HoldItem.holdId == Hold.id, counted)
        .lateral()
    )
    return (
        select(
            Hold,
            Customer.name,
            Customer.city,
            creator.fullName,
            changer.fullName,
            stats.c.rolls,
            stats.c.kg,
        )
        .join(Customer, Customer.id == Hold.customerId)
        .join(creator, creator.id == Hold.createdBy)
        .outerjoin(changer, changer.id == Hold.expiryChangedBy)
        .join(stats, true())
    )


def rowOf(found: Any) -> HoldRow:
    return HoldRow(*found)
