# Builders for dispatch, and the history filters read from the query string.

from datetime import date
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_dispatch import DISPATCH_SEARCH_MAX_LENGTH, DispatchStatus
from app.core.config import Settings
from app.dependencies.deps_common import AppSettings, DbSession, getAuditService, getSettingsService
from app.dependencies.deps_holds import buildHoldExpiryService, buildHoldMover, buildHoldNotices
from app.dependencies.deps_reports import buildWorkbookMaker
from app.dependencies.deps_rolls import ManyIds
from app.repositories.repo_dispatch import DispatchRepository
from app.repositories.repo_dispatch_rolls import DispatchRollRepository
from app.repositories.repo_holds import HoldRepository
from app.repositories.repo_masters import CustomerRepository
from app.repositories.repo_rolls import RollRepository
from app.schemas.schema_dispatch import DispatchFilters
from app.services.service_dispatch_changes import (
    DispatchChangeService,
    DispatchChangeServiceDependencies,
    DispatchChangeServiceInf,
)
from app.services.service_dispatch_check import DispatchChecker, DispatchCheckerDependencies
from app.services.service_dispatch_sheets import (
    DispatchSheetService,
    DispatchSheetServiceDependencies,
    DispatchSheetServiceInf,
)
from app.services.service_dispatches import (
    DispatchService,
    DispatchServiceDependencies,
    DispatchServiceInf,
)
from app.services.service_roll_state import RollStateMachine


def buildDispatchService(session: AsyncSession, settings: Settings) -> DispatchServiceInf:
    return DispatchService(
        DispatchServiceDependencies(session=session, dispatches=DispatchRepository(session))
    )


def getDispatchService(session: DbSession, settings: AppSettings) -> DispatchServiceInf:
    return buildDispatchService(session, settings)


def getDispatchChangeService(session: DbSession, settings: AppSettings) -> DispatchChangeServiceInf:
    return DispatchChangeService(
        DispatchChangeServiceDependencies(
            session=session,
            dispatches=DispatchRepository(session),
            holds=HoldRepository(session),
            rolls=RollRepository(session),
            customers=CustomerRepository(session),
            checker=DispatchChecker(
                DispatchCheckerDependencies(
                    rolls=RollRepository(session),
                    dispatchRolls=DispatchRollRepository(session),
                    settings=getSettingsService(session),
                )
            ),
            mover=buildHoldMover(session),
            reads=buildDispatchService(session, settings),
            expiry=buildHoldExpiryService(session, settings),
            notices=buildHoldNotices(session, settings),
            machine=RollStateMachine(),
            settings=getSettingsService(session),
            audit=getAuditService(session),
            zone=ZoneInfo(settings.timezone),
        )
    )


def getDispatchSheetService(session: DbSession, settings: AppSettings) -> DispatchSheetServiceInf:
    return DispatchSheetService(
        DispatchSheetServiceDependencies(
            session=session,
            dispatches=DispatchRepository(session),
            dispatchRolls=DispatchRollRepository(session),
            rolls=RollRepository(session),
            customers=CustomerRepository(session),
            workbooks=buildWorkbookMaker(),
            batchRows=settings.exportBatchRows,
            zone=ZoneInfo(settings.timezone),
        )
    )


# The history filters (dates are invoice dates). A search of only spaces is no search.
def getDispatchFilters(
    search: Annotated[str | None, Query(max_length=DISPATCH_SEARCH_MAX_LENGTH)] = None,
    customerId: ManyIds = None,
    status: DispatchStatus | None = None,
    dateFrom: date | None = None,
    dateTo: date | None = None,
) -> DispatchFilters:
    return DispatchFilters(
        search=search.strip() or None if search else None,
        customerIds=tuple(customerId or ()),
        status=status,
        dateFrom=dateFrom,
        dateTo=dateTo,
    )


DispatchFilterValues = Annotated[DispatchFilters, Depends(getDispatchFilters)]
