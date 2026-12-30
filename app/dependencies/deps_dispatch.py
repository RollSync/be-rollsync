# Builders for dispatch, and the history filters read from the query string.

from datetime import date
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_dispatch import DISPATCH_SEARCH_MAX_LENGTH, DispatchStatus
from app.core.config import Settings
from app.dependencies.deps_common import (
    AppSettings,
    DbSession,
    getAuditService,
    getNotifyService,
    getSettingsService,
)
from app.dependencies.deps_holds import buildHoldExpiryService, buildHoldMover, buildHoldNotices
from app.dependencies.deps_reports import buildWorkbookMaker
from app.dependencies.deps_rolls import ManyIds
from app.repositories.repo_dispatch import DispatchRepository
from app.repositories.repo_dispatch_rolls import DispatchRollRepository
from app.repositories.repo_holds import HoldRepository
from app.repositories.repo_masters import CustomerRepository
from app.repositories.repo_rolls import RollRepository
from app.repositories.repo_swaps import SwapRepository
from app.repositories.repo_users import UserRepository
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
from app.services.service_dispatch_writer import DispatchWriter, DispatchWriterDependencies
from app.services.service_dispatches import (
    DispatchService,
    DispatchServiceDependencies,
    DispatchServiceInf,
)
from app.services.service_review_notices import ReviewNotices, ReviewNoticesDependencies
from app.services.service_roll_state import RollStateMachine
from app.services.service_swaps import (
    SwapReviewService,
    SwapReviewServiceDependencies,
    SwapReviewServiceInf,
)


def buildDispatchService(session: AsyncSession, settings: Settings) -> DispatchServiceInf:
    return DispatchService(
        DispatchServiceDependencies(
            session=session,
            dispatches=DispatchRepository(session),
            swaps=SwapRepository(session),
            rolls=RollRepository(session),
        )
    )


def getDispatchService(session: DbSession, settings: AppSettings) -> DispatchServiceInf:
    return buildDispatchService(session, settings)


def buildDispatchChecker(session: AsyncSession) -> DispatchChecker:
    return DispatchChecker(
        DispatchCheckerDependencies(
            rolls=RollRepository(session),
            dispatchRolls=DispatchRollRepository(session),
            settings=getSettingsService(session),
        )
    )


def buildDispatchWriter(session: AsyncSession, settings: Settings) -> DispatchWriter:
    return DispatchWriter(
        DispatchWriterDependencies(
            dispatches=DispatchRepository(session),
            dispatchRolls=DispatchRollRepository(session),
            holds=HoldRepository(session),
            rolls=RollRepository(session),
            checker=buildDispatchChecker(session),
            mover=buildHoldMover(session),
            expiry=buildHoldExpiryService(session, settings),
            notices=buildHoldNotices(session, settings),
            machine=RollStateMachine(),
            audit=getAuditService(session),
            zone=ZoneInfo(settings.timezone),
        )
    )


def buildReviewNotices(session: AsyncSession, settings: Settings) -> ReviewNotices:
    return ReviewNotices(
        ReviewNoticesDependencies(
            users=UserRepository(session),
            notify=getNotifyService(session, settings),
        )
    )


def getDispatchChangeService(session: DbSession, settings: AppSettings) -> DispatchChangeServiceInf:
    return DispatchChangeService(
        DispatchChangeServiceDependencies(
            session=session,
            dispatches=DispatchRepository(session),
            rolls=RollRepository(session),
            customers=CustomerRepository(session),
            checker=buildDispatchChecker(session),
            writer=buildDispatchWriter(session, settings),
            reads=buildDispatchService(session, settings),
            machine=RollStateMachine(),
            settings=getSettingsService(session),
            audit=getAuditService(session),
        )
    )


def getSwapReviewService(session: DbSession, settings: AppSettings) -> SwapReviewServiceInf:
    return SwapReviewService(
        SwapReviewServiceDependencies(
            session=session,
            dispatches=DispatchRepository(session),
            dispatchRolls=DispatchRollRepository(session),
            swaps=SwapRepository(session),
            holds=HoldRepository(session),
            rolls=RollRepository(session),
            checker=buildDispatchChecker(session),
            mover=buildHoldMover(session),
            notices=buildHoldNotices(session, settings),
            machine=RollStateMachine(),
            reads=buildDispatchService(session, settings),
            audit=getAuditService(session),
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
    needsReview: bool = False,
    dateFrom: date | None = None,
    dateTo: date | None = None,
) -> DispatchFilters:
    return DispatchFilters(
        search=search.strip() or None if search else None,
        customerIds=tuple(customerId or ()),
        status=status,
        needsReview=needsReview,
        dateFrom=dateFrom,
        dateTo=dateTo,
    )


DispatchFilterValues = Annotated[DispatchFilters, Depends(getDispatchFilters)]
