# Holds, read side: the New hold rules, the Holds list with its counts and
# totals, the filter dropdowns and one hold with what the caller may do.

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from math import ceil
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_holds import (
    HOLD_FILTER_OPTIONS_LIMIT,
    HOLD_NOT_FOUND,
    HOLD_RELEASES_LIMIT,
    HoldTab,
)
from app.constants.const_rolls import MovementType
from app.core.auth import AuthContext
from app.core.database import transaction
from app.core.errors.domain import ResourceNotFound
from app.core.permissions import Permission
from app.pkg.utils.time import nowUtc
from app.repositories.repo_hold_departures import DepartureRow, HoldDepartureRepositoryInf
from app.repositories.repo_holds import (
    HoldCounts,
    HoldRepositoryInf,
    HoldRow,
    HoldScope,
)
from app.repositories.repo_rolls import RollRepositoryInf
from app.schemas.schema_common import NamedRefOut, PersonOut
from app.schemas.schema_holds import (
    HoldActionsOut,
    HoldCountsOut,
    HoldCustomerOut,
    HoldDetailOut,
    HoldFilterOptionsOut,
    HoldFilters,
    HoldListItemOut,
    HoldOfferOut,
    HoldPageOut,
    HoldPageQuery,
    HoldReleasedRollOut,
    HoldRollDispatchOut,
    HoldRulesOut,
)
from app.schemas.schema_rolls import RollListItemOut
from app.services.service_date_order import ensureDateOrder
from app.services.service_hold_rules import HoldClock, HoldPolicy, clockOf
from app.services.service_roll_history import personOf
from app.services.service_rolls import listItemOf
from app.services.service_settings import SettingsServiceInf


@dataclass(frozen=True)
class HoldServiceDependencies:
    session: AsyncSession
    holds: HoldRepositoryInf
    departures: HoldDepartureRepositoryInf
    rolls: RollRepositoryInf
    settings: SettingsServiceInf
    policy: HoldPolicy
    zone: ZoneInfo


# What hold details are built from: the hold with its names, its rolls now,
# the rolls that left it, what the caller may do and whether they may see
# offers (the offer it came from is named only to them).
@dataclass(frozen=True)
class HoldDetailParts:
    row: HoldRow
    rolls: list[RollListItemOut]
    released: list[HoldReleasedRollOut]
    actions: HoldActionsOut
    seesOffers: bool


class HoldServiceInf(ABC):
    @abstractmethod
    async def rules(self, context: AuthContext) -> HoldRulesOut: ...

    @abstractmethod
    async def listHolds(self, query: HoldPageQuery) -> HoldPageOut: ...

    @abstractmethod
    async def filterOptions(self, filters: HoldFilters) -> HoldFilterOptionsOut: ...

    @abstractmethod
    async def getHold(self, context: AuthContext, holdId: int) -> HoldDetailOut: ...


class HoldService(HoldServiceInf):
    def __init__(self, deps: HoldServiceDependencies) -> None:
        self.session = deps.session
        self.holds = deps.holds
        self.departures = deps.departures
        self.rolls = deps.rolls
        self.settings = deps.settings
        self.policy = deps.policy
        self.zone = deps.zone

    async def rules(self, context: AuthContext) -> HoldRulesOut:
        async with transaction(self.session):
            clock = await clockOf(self.settings, self.zone)
        return self.policy.rulesFor(context, clock)

    # The page is read only when the tab has holds at or after its start.
    # Raises ValidationError for target dates that can't match.
    async def listHolds(self, query: HoldPageQuery) -> HoldPageOut:
        ensureFiltersMakeSense(query.filters)
        endOfToday = self.endOfToday()
        async with transaction(self.session):
            scope = HoldScope(query.filters, endOfToday)
            counts = await self.holds.counts(scope)
            total = tabTotal(counts, query.filters.tab)
            rows = []
            if total > query.params.offset:
                rows = await self.holds.pageRows(query, endOfToday)
            held = await self.holds.heldTotal(scope)
        return HoldPageOut(
            items=[holdItemOf(row) for row in rows],
            total=total,
            page=query.params.page,
            pages=max(1, ceil(total / query.params.limit)),
            counts=HoldCountsOut(active=counts.active, endingToday=counts.endingToday),
            rollsOnHold=held.rolls,
            kgOnHold=held.kg,
        )

    async def filterOptions(self, filters: HoldFilters) -> HoldFilterOptionsOut:
        ensureFiltersMakeSense(filters)
        scope = HoldScope(filters, self.endOfToday())
        async with transaction(self.session):
            facets = await self.holds.facets(scope, HOLD_FILTER_OPTIONS_LIMIT)
        return HoldFilterOptionsOut(
            customers=[NamedRefOut(id=key, name=name) for key, name in facets.customers],
            creators=[PersonOut(id=key, fullName=name) for key, name in facets.creators],
        )

    # Raises ResourceNotFound.
    async def getHold(self, context: AuthContext, holdId: int) -> HoldDetailOut:
        async with transaction(self.session):
            row = await self.holds.row(holdId)
            if row is None:
                raise ResourceNotFound(HOLD_NOT_FOUND)
            rolls = await self.rolls.heldIn(holdId)
            departures = await self.departures.departures(holdId, HOLD_RELEASES_LIMIT)
        return detailOf(
            HoldDetailParts(
                row=row,
                rolls=[listItemOf(roll) for roll in rolls],
                released=[releasedOf(departure) for departure in departures],
                actions=self.policy.actionsOf(row.hold, context, nowUtc()),
                seesOffers=context.can(Permission.VIEW_PRICES),
            )
        )

    def endOfToday(self) -> datetime:
        return HoldClock(now=nowUtc(), defaultDays=0, zone=self.zone).endOfToday()


# Raises ValidationError when the target dates are the wrong way round.
def ensureFiltersMakeSense(filters: HoldFilters) -> None:
    ensureDateOrder(filters.targetFrom, filters.targetTo, "targetTo")


def tabTotal(counts: HoldCounts, tab: HoldTab) -> int:
    if tab == HoldTab.CLOSED:
        return counts.closed
    if tab == HoldTab.ENDING_TODAY:
        return counts.endingToday
    return counts.active


def customerOf(row: HoldRow) -> HoldCustomerOut:
    return HoldCustomerOut(id=row.hold.customerId, name=row.customerName, city=row.customerCity)


def holdItemOf(row: HoldRow) -> HoldListItemOut:
    hold = row.hold
    return HoldListItemOut(
        id=hold.id,
        holdNo=hold.holdNo,
        customer=customerOf(row),
        status=hold.status,
        rollCount=row.rollCount,
        totalKg=row.totalKg,
        createdBy=PersonOut(id=hold.createdBy, fullName=row.createdByName),
        createdAt=hold.createdAt,
        expiresAt=hold.expiresAt,
        expiryChanged=hold.expiryChangedAt is not None,
        targetDispatchDate=hold.targetDispatchDate,
        closedAt=hold.closedAt,
        closeReason=hold.closeReason,
    )


def releasedOf(row: DepartureRow) -> HoldReleasedRollOut:
    movement = row.movement
    return HoldReleasedRollOut(
        rollId=movement.rollId,
        rollNo=row.rollNo,
        at=movement.at,
        kind=MovementType(movement.type),
        by=personOf(movement.userId, row.userName),
        reason=movement.reason,
        dispatch=dispatchOf(row),
    )


def dispatchOf(row: DepartureRow) -> HoldRollDispatchOut | None:
    dispatchId = row.movement.dispatchId
    found = (row.dispatchNo, row.buyerName, row.dispatchKg)
    if dispatchId is None or None in found:
        return None
    return HoldRollDispatchOut(
        id=dispatchId,
        dispatchNo=row.dispatchNo,
        customerName=row.buyerName,
        weightKg=row.dispatchKg,
    )


def offerOf(parts: HoldDetailParts) -> HoldOfferOut | None:
    hold, offerNo = parts.row.hold, parts.row.offerNo
    if not parts.seesOffers or hold.offerId is None or offerNo is None:
        return None
    return HoldOfferOut(id=hold.offerId, offerNo=offerNo)


def detailOf(parts: HoldDetailParts) -> HoldDetailOut:
    row = parts.row
    hold = row.hold
    return HoldDetailOut(
        id=hold.id,
        holdNo=hold.holdNo,
        customer=customerOf(row),
        status=hold.status,
        expiresAt=hold.expiresAt,
        expiryChangedBy=personOf(hold.expiryChangedBy, row.expiryChangedByName),
        expiryChangedAt=hold.expiryChangedAt,
        targetDispatchDate=hold.targetDispatchDate,
        notes=hold.notes,
        createdBy=PersonOut(id=hold.createdBy, fullName=row.createdByName),
        createdAt=hold.createdAt,
        closedAt=hold.closedAt,
        closeReason=hold.closeReason,
        version=hold.version,
        rollCount=row.rollCount,
        totalKg=row.totalKg,
        rolls=parts.rolls,
        released=parts.released,
        offer=offerOf(parts),
        actions=parts.actions,
    )
