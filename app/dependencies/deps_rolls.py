# Builders for reading and changing rolls, and the Inventory filters read from
# the query string (shared by the list, the filter dropdowns and the export).

from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_rolls import (
    ROLL_FILTER_MAX_VALUES,
    ROLL_SEARCH_MAX_LENGTH,
    RollSort,
    RollTab,
    SortOrder,
)
from app.dependencies.deps_common import (
    DbSession,
    getAuditLogService,
    getAuditService,
    getSettingsService,
)
from app.dependencies.deps_masters import getFilmService, getTreatmentService
from app.repositories.repo_dispatch_rolls import DispatchRollRepository
from app.repositories.repo_rolls import RollRepository
from app.schemas.schema_rolls import RollFilters, RollOrder
from app.services.service_roll_edits import (
    RollEditService,
    RollEditServiceDependencies,
    RollEditServiceInf,
)
from app.services.service_roll_state import RollEditPolicy, RollStateMachine
from app.services.service_rolls import RollService, RollServiceDependencies, RollServiceInf

# Repeatable query parameters (?film=A&film=B) of at most ROLL_FILTER_MAX_VALUES values.
ManyTexts = Annotated[list[str] | None, Query(max_length=ROLL_FILTER_MAX_VALUES)]
ManyNumbers = Annotated[list[Decimal] | None, Query(max_length=ROLL_FILTER_MAX_VALUES)]
ManyIds = Annotated[list[int] | None, Query(max_length=ROLL_FILTER_MAX_VALUES)]


def buildRollService(session: AsyncSession) -> RollServiceInf:
    return RollService(
        RollServiceDependencies(
            session=session,
            rolls=RollRepository(session),
            dispatchRolls=DispatchRollRepository(session),
            auditLog=getAuditLogService(session),
            policy=RollEditPolicy(RollStateMachine()),
            settings=getSettingsService(session),
        )
    )


def getRollService(session: DbSession) -> RollServiceInf:
    return buildRollService(session)


def getRollEditService(session: DbSession) -> RollEditServiceInf:
    audit = getAuditService(session)
    machine = RollStateMachine()
    return RollEditService(
        RollEditServiceDependencies(
            session=session,
            rolls=RollRepository(session),
            reads=buildRollService(session),
            films=getFilmService(session, audit),
            treatments=getTreatmentService(session, audit),
            settings=getSettingsService(session),
            audit=audit,
            machine=machine,
            policy=RollEditPolicy(machine),
        )
    )


# The Inventory filters. A search of only spaces is no search.
def getRollFilters(
    tab: RollTab = RollTab.IN_STOCK,
    search: Annotated[str | None, Query(max_length=ROLL_SEARCH_MAX_LENGTH)] = None,
    film: ManyTexts = None,
    treatment: ManyTexts = None,
    micron: ManyNumbers = None,
    width: ManyNumbers = None,
    supplierId: ManyIds = None,
    customerId: ManyIds = None,
    location: ManyTexts = None,
    receivedFrom: date | None = None,
    receivedTo: date | None = None,
) -> RollFilters:
    return RollFilters(
        tab=tab,
        search=search.strip() or None if search else None,
        films=tuple(film or ()),
        treatments=tuple(treatment or ()),
        microns=tuple(micron or ()),
        widths=tuple(width or ()),
        supplierIds=tuple(supplierId or ()),
        customerIds=tuple(customerId or ()),
        locations=tuple(location or ()),
        receivedFrom=receivedFrom,
        receivedTo=receivedTo,
    )


def getRollOrder(
    sort: RollSort = RollSort.RECEIVED_ON, order: SortOrder = SortOrder.DESC
) -> RollOrder:
    return RollOrder(sort=sort, order=order)


# A scanned or typed roll number for GET /rolls/by-number.
LookupNumber = Annotated[str, Query(min_length=1, max_length=ROLL_SEARCH_MAX_LENGTH)]
Filters = Annotated[RollFilters, Depends(getRollFilters)]
Order = Annotated[RollOrder, Depends(getRollOrder)]
