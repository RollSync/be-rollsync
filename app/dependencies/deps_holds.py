# Builders for holds: the read and change services, the expiry and warning
# jobs' service, and the Holds list's filters and order.

from datetime import date
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_holds import HOLD_SEARCH_MAX_LENGTH, HoldSort, HoldTab
from app.constants.const_rolls import SortOrder
from app.core.config import Settings
from app.dependencies.deps_common import (
    AppSettings,
    DbSession,
    getAuditService,
    getNotifyService,
    getSettingsService,
)
from app.dependencies.deps_rolls import ManyIds
from app.repositories.repo_alerts import AlertRepository
from app.repositories.repo_dispatch_rolls import DispatchRollRepository
from app.repositories.repo_hold_departures import HoldDepartureRepository
from app.repositories.repo_holds import HoldRepository
from app.repositories.repo_masters import CustomerRepository
from app.repositories.repo_offers import OfferRepository
from app.repositories.repo_rolls import RollRepository
from app.repositories.repo_users import UserRepository
from app.schemas.schema_holds import HoldFilters, HoldOrder
from app.services.service_hold_changes import (
    HoldChangeService,
    HoldChangeServiceDependencies,
    HoldChangeServiceInf,
)
from app.services.service_hold_expiry import (
    HoldExpiryService,
    HoldExpiryServiceDependencies,
    HoldExpiryServiceInf,
)
from app.services.service_hold_moves import HoldMoverDependencies, HoldRollMover
from app.services.service_hold_notices import HoldNotices, HoldNoticesDependencies
from app.services.service_hold_rules import HoldPolicy
from app.services.service_holds import HoldService, HoldServiceDependencies, HoldServiceInf
from app.services.service_offer_acceptance import OfferAcceptance
from app.services.service_roll_state import RollStateMachine


def buildHoldService(session: AsyncSession, settings: Settings) -> HoldServiceInf:
    return HoldService(
        HoldServiceDependencies(
            session=session,
            holds=HoldRepository(session),
            departures=HoldDepartureRepository(session),
            rolls=RollRepository(session),
            settings=getSettingsService(session),
            policy=HoldPolicy(),
            zone=ZoneInfo(settings.timezone),
        )
    )


def buildHoldMover(session: AsyncSession) -> HoldRollMover:
    return HoldRollMover(
        HoldMoverDependencies(
            holds=HoldRepository(session),
            rolls=RollRepository(session),
            dispatchRolls=DispatchRollRepository(session),
            machine=RollStateMachine(),
        )
    )


# Also used by the holdExpiry and holdWarnings jobs.
def buildHoldExpiryService(session: AsyncSession, settings: Settings) -> HoldExpiryServiceInf:
    return HoldExpiryService(
        HoldExpiryServiceDependencies(
            session=session,
            holds=HoldRepository(session),
            mover=buildHoldMover(session),
            audit=getAuditService(session),
            notices=buildHoldNotices(session, settings),
            settings=getSettingsService(session),
        )
    )


def buildHoldNotices(session: AsyncSession, settings: Settings) -> HoldNotices:
    return HoldNotices(
        HoldNoticesDependencies(
            users=UserRepository(session),
            alerts=AlertRepository(session),
            notify=getNotifyService(session, settings),
        )
    )


def getHoldService(session: DbSession, settings: AppSettings) -> HoldServiceInf:
    return buildHoldService(session, settings)


def getHoldChangeService(session: DbSession, settings: AppSettings) -> HoldChangeServiceInf:
    return HoldChangeService(
        HoldChangeServiceDependencies(
            session=session,
            holds=HoldRepository(session),
            customers=CustomerRepository(session),
            reads=buildHoldService(session, settings),
            mover=buildHoldMover(session),
            expiry=buildHoldExpiryService(session, settings),
            notices=buildHoldNotices(session, settings),
            audit=getAuditService(session),
            settings=getSettingsService(session),
            policy=HoldPolicy(),
            acceptance=OfferAcceptance(OfferRepository(session), getAuditService(session)),
            zone=ZoneInfo(settings.timezone),
        )
    )


# The Holds filters. A search of only spaces is no search.
def getHoldFilters(
    tab: HoldTab = HoldTab.ACTIVE,
    search: Annotated[str | None, Query(max_length=HOLD_SEARCH_MAX_LENGTH)] = None,
    customerId: ManyIds = None,
    createdById: ManyIds = None,
    targetFrom: date | None = None,
    targetTo: date | None = None,
) -> HoldFilters:
    return HoldFilters(
        tab=tab,
        search=search.strip() or None if search else None,
        customerIds=tuple(customerId or ()),
        createdByIds=tuple(createdById or ()),
        targetFrom=targetFrom,
        targetTo=targetTo,
    )


def getHoldOrder(
    sort: HoldSort = HoldSort.EXPIRES_AT, order: SortOrder = SortOrder.ASC
) -> HoldOrder:
    return HoldOrder(sort=sort, order=order)


HoldFilterValues = Annotated[HoldFilters, Depends(getHoldFilters)]
HoldOrderValues = Annotated[HoldOrder, Depends(getHoldOrder)]
